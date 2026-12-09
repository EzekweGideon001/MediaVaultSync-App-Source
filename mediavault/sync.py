import datetime
import http.client
import json
import mimetypes
import os
import queue
import threading
import urllib.parse
import uuid

import requests
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from .config import (
    DEFAULT_BOT_TOKEN,
    LOG_FILE,
    MAX_FILE_SIZE,
    get_current_settings,
    logger,
)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".aac", ".flac"}
DOCUMENT_EXTENSIONS = {
    ".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt",
    ".rtf", ".epub", ".csv", ".ewsx",
}


def classify_file(file_path):
    extension = os.path.splitext(file_path)[1].lower()
    if extension in IMAGE_EXTENSIONS:
        return "IMAGE"
    if extension in VIDEO_EXTENSIONS:
        return "VIDEO"
    if extension in AUDIO_EXTENSIONS:
        return "SONG"
    if extension in DOCUMENT_EXTENSIONS:
        parent_name = os.path.basename(os.path.dirname(file_path)).upper()
        if "MASS" in parent_name:
            return "MASS_SCHEDULE"
        if "READINGS" in parent_name or "ANNOUNCEMENTS" in parent_name:
            return "READINGS_AND_ANNOUNCEMENTS"
        if "SONGS" in parent_name:
            return "SONG"
        return "DOCUMENT"
    return "FILE"


def is_file_sent(file_path, log_file=LOG_FILE):
    filename = os.path.basename(file_path)
    try:
        with open(log_file, "r", encoding="utf-8") as sent_log:
            for line in sent_log:
                entry = line.strip()
                if entry.startswith("--- Uploads for"):
                    continue
                if " at " in entry:
                    logged_name = entry.split(": ", 1)[-1].rsplit(" at ", 1)[0]
                    if logged_name == filename:
                        return True
    except FileNotFoundError:
        return False
    return False


def log_entry(file_path, username, log_file=LOG_FILE):
    timestamp = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
    filename = os.path.basename(file_path)
    today_header = (
        f"--- Uploads for {datetime.date.today().strftime('%A, %Y-%m-%d')} "
        f"by {username} ---"
    )
    try:
        file_size = os.path.getsize(log_file) if os.path.exists(log_file) else 0
        header_exists = False
        if file_size:
            with open(log_file, "rb") as sent_log:
                sent_log.seek(max(0, file_size - 4096))
                header_exists = today_header in sent_log.read().decode(
                    "utf-8", errors="replace"
                )
        with open(log_file, "a", encoding="utf-8") as sent_log:
            if not header_exists:
                sent_log.write(("\n\n" if file_size else "") + today_header + "\n")
            sent_log.write(
                f"{classify_file(file_path)}: {filename} at {timestamp}\n"
            )
    except OSError:
        logger.exception("Could not write to the sent-file log.")


def test_ssl_connection():
    logger.info("Checking the Telegram API connection...")
    try:
        response = requests.head("https://api.telegram.org/", timeout=10)
        logger.info("Telegram API connection responded with HTTP %s.", response.status_code)
    except requests.RequestException:
        logger.exception("Telegram API connection check failed.")


def send_file_to_telegram(file_path, channel_id, username, config):
    try:
        file_size = os.path.getsize(file_path)
    except OSError:
        logger.exception("Could not access file: %s", file_path)
        return False
    filename = os.path.basename(file_path)
    if file_size > MAX_FILE_SIZE:
        logger.warning("Skipped %s: the file exceeds the 1 GB upload limit.", filename)
        return False

    token = config.get("SETTINGS", "bot_token", fallback="")
    if not token or token == DEFAULT_BOT_TOKEN:
        logger.error("Telegram Bot Token is not configured.")
        return False

    extension = os.path.splitext(filename)[1].lower()
    if extension in {".jpg", ".jpeg", ".png", ".webp"}:
        endpoint, file_field = "sendPhoto", "photo"
    elif extension == ".gif":
        endpoint, file_field = "sendAnimation", "animation"
    elif extension in {".mp4", ".mov", ".mkv"}:
        endpoint, file_field = "sendVideo", "video"
    elif extension in {".mp3", ".wav", ".aac", ".flac"}:
        endpoint, file_field = "sendAudio", "audio"
    else:
        endpoint, file_field = "sendDocument", "document"

    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    boundary = f"----MediaVaultSync{uuid.uuid4().hex}"
    field_prefix = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
        f"{channel_id}\r\n"
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; '
        f'filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode("utf-8")
    closing = f"\r\n--{boundary}--\r\n".encode("utf-8")
    content_length = len(field_prefix) + file_size + len(closing)
    parsed_url = urllib.parse.urlparse(f"/bot{token}/{endpoint}")
    try:
        with open(file_path, "rb") as upload_file:
            connection = http.client.HTTPSConnection(
                "api.telegram.org", timeout=600
            )
            connection.putrequest("POST", parsed_url.path)
            connection.putheader("Host", "api.telegram.org")
            connection.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            connection.putheader("Content-Length", str(content_length))
            connection.endheaders()
            connection.send(field_prefix)
            while True:
                chunk = upload_file.read(1024 * 1024)
                if not chunk:
                    break
                connection.send(chunk)
            connection.send(closing)
            response = connection.getresponse()
            response_body = response.read()
            connection.close()

        try:
            result = json.loads(response_body.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            result = {}
        if not isinstance(result, dict):
            result = {}

        if 200 <= response.status < 300 and result.get("ok") is True:
            logger.info("Uploaded: %s", filename)
            log_entry(file_path, username)
            return True

        message = result.get("description") or getattr(
            response, "reason", "Unknown Telegram API error"
        )
        logger.error("Telegram rejected %s: %s", filename, message)
    except (http.client.HTTPException, OSError):
        logger.exception("Upload failed for %s.", filename)
    return False


class FileHandler(FileSystemEventHandler):
    def __init__(self, file_queue):
        super().__init__()
        self.file_queue = file_queue
        self.pending_paths = set()
        self.pending_lock = threading.Lock()

    def _enqueue(self, path):
        absolute_path = os.path.abspath(path)
        normalized_path = os.path.normcase(absolute_path)
        with self.pending_lock:
            if normalized_path in self.pending_paths:
                return
            self.pending_paths.add(normalized_path)
        self.file_queue.put(absolute_path)

    def on_created(self, event):
        if not event.is_directory:
            self._enqueue(event.src_path)

    def on_modified(self, event):
        if not event.is_directory:
            self._enqueue(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            self._enqueue(event.dest_path)

    def complete(self, path):
        with self.pending_lock:
            self.pending_paths.discard(os.path.normcase(os.path.abspath(path)))


class MediaSyncService:
    def __init__(self, config, stable_interval=0.5):
        self.config = config
        self.stable_interval = stable_interval

    def _configured_folders(self):
        main_path, _, _, folder_channel_map, _ = get_current_settings(self.config)
        folders = []
        for folder_path, channel_id in folder_channel_map.items():
            if os.path.isdir(folder_path):
                folders.append((os.path.abspath(folder_path), channel_id))
            else:
                logger.warning("Configured folder does not exist: %s", folder_path)
        return main_path, folders

    @staticmethod
    def _walk_files(folders):
        files = {}
        for folder_path, channel_id in folders:
            for root, _, names in os.walk(folder_path):
                for name in names:
                    path = os.path.abspath(os.path.join(root, name))
                    try:
                        if os.path.commonpath((path, folder_path)) == folder_path:
                            current = files.get(path)
                            if current is None or len(folder_path) > len(current[0]):
                                files[path] = (folder_path, channel_id)
                    except ValueError:
                        continue
        return files

    @staticmethod
    def _file_state(path):
        stat = os.stat(path)
        return stat.st_size, stat.st_mtime_ns

    def _channel_for_path(self, path, folders):
        normalized_path = os.path.normcase(os.path.abspath(path))
        matches = []
        for folder_path, channel_id in folders:
            normalized_folder = os.path.normcase(os.path.abspath(folder_path))
            try:
                if os.path.commonpath((normalized_path, normalized_folder)) == normalized_folder:
                    matches.append((len(normalized_folder), channel_id))
            except ValueError:
                continue
        return max(matches, default=(0, None))[1]

    def _wait_until_stable(self, path, stop_event):
        previous_state = None
        unchanged_checks = 0
        while not stop_event.is_set():
            try:
                current_state = self._file_state(path)
            except OSError:
                return False
            if current_state == previous_state:
                unchanged_checks += 1
                if unchanged_checks >= 2:
                    return True
            else:
                previous_state = current_state
                unchanged_checks = 0
            if stop_event.wait(self.stable_interval):
                return False
        return False

    def _send_if_pending(self, path, channel_id, username, stop_event):
        if channel_id is None or stop_event.is_set() or is_file_sent(path):
            return
        if self._wait_until_stable(path, stop_event):
            send_file_to_telegram(path, channel_id, username, self.config)

    def run(self, username, stop_event):
        main_path, folders = self._configured_folders()
        _, token, _, _, _ = get_current_settings(self.config)
        if not token or token == DEFAULT_BOT_TOKEN:
            logger.error("Monitoring cannot start: configure a Telegram Bot Token in Settings.")
            return
        if not main_path or not os.path.isdir(main_path):
            logger.error("Monitoring cannot start: choose an existing backup folder in Settings.")
            return
        if not folders:
            logger.error("Monitoring cannot start: add at least one existing folder mapping.")
            return

        file_queue = queue.Queue()
        event_handler = FileHandler(file_queue)
        observer = Observer()
        for folder_path, _ in folders:
            observer.schedule(event_handler, folder_path, recursive=True)
        observer.start()

        try:
            logger.info("Scanning mapped folders for existing files...")
            previous_files = self._walk_files(folders)
            for path, (_, channel_id) in previous_files.items():
                if stop_event.is_set():
                    logger.info("Initial scan stopped.")
                    return
                self._send_if_pending(path, channel_id, username, stop_event)

            logger.info("Monitoring %d mapped folder(s).", len(folders))
            while not stop_event.is_set():
                try:
                    path = file_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                try:
                    channel_id = self._channel_for_path(path, folders)
                    if channel_id is not None and not is_file_sent(path):
                        logger.info("New file detected: %s", os.path.basename(path))
                        self._send_if_pending(path, channel_id, username, stop_event)
                finally:
                    event_handler.complete(path)
                    file_queue.task_done()
        finally:
            observer.stop()
            observer.join(timeout=5)
            logger.info("Monitoring stopped.")
