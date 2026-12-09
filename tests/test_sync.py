import configparser
import logging
import os
import queue
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from mediavault import sync
from mediavault.config import ActivityQueueHandler


class FakeResponse:
    def __init__(self, status_code=200, body=None, reason="OK", headers=None):
        self.status_code = status_code
        self.body = body if body is not None else {"ok": True}
        self.reason = reason
        self.headers = headers or {}

    def json(self):
        return self.body


class SyncTests(unittest.TestCase):
    def test_activity_log_omits_traceback_details(self):
        handler = ActivityQueueHandler(queue.Queue())
        try:
            raise RuntimeError("low-level socket detail")
        except RuntimeError:
            record = logging.LogRecord(
                "mediavault",
                logging.ERROR,
                __file__,
                1,
                "Upload failed for %s.",
                ("report.pdf",),
                sys.exc_info(),
            )
        queued_record = handler.prepare(record)
        self.assertIn("Upload failed for report.pdf.", queued_record.getMessage())
        self.assertNotIn("Traceback", queued_record.getMessage())
        self.assertNotIn("low-level socket detail", queued_record.getMessage())
        self.assertIsNone(queued_record.exc_info)

    def test_classifies_known_media_and_folder_specific_documents(self):
        self.assertEqual(sync.classify_file("photo.JPG"), "IMAGE")
        self.assertEqual(sync.classify_file(os.path.join("mass_schedules", "week.pdf")),
                         "MASS_SCHEDULE")
        self.assertEqual(sync.classify_file("archive.zip"), "FILE")

    def test_sent_log_matches_exact_filename(self):
        with tempfile.TemporaryDirectory() as directory:
            log_path = os.path.join(directory, "sent_files.txt")
            with open(log_path, "w", encoding="utf-8") as sent_log:
                sent_log.write("--- Uploads for Monday ---\n")
                sent_log.write("IMAGE: first.jpg at 10:30 AM\n")
            self.assertTrue(sync.is_file_sent("C:/backup/first.jpg", log_path))
            self.assertFalse(sync.is_file_sent("C:/backup/first.jpg.copy", log_path))

    def test_connection_check_uses_long_timeout_and_retries(self):
        with mock.patch.object(
            sync._HTTP_SESSION,
            "head",
            side_effect=[
                sync.requests.ConnectTimeout("connection timed out"),
                mock.Mock(status_code=200),
            ],
        ) as head, mock.patch.object(sync.time, "sleep") as sleep:
            sync.test_ssl_connection()
        self.assertEqual(head.call_count, 2)
        self.assertEqual(
            head.call_args.kwargs["timeout"],
            sync.CONNECTION_CHECK_TIMEOUT,
        )
        sleep.assert_called_once_with(sync.CONNECTION_CHECK_RETRY_DELAY)

    def test_classifies_additional_media_and_document_extensions(self):
        self.assertEqual(sync.classify_file("clip.gif"), "IMAGE")
        self.assertEqual(sync.classify_file("track.FLAC"), "SONG")
        self.assertEqual(sync.classify_file("sheet.csv"), "DOCUMENT")

    def test_upload_rejects_missing_token(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "YOUR_BOT_TOKEN_HERE"}
            self.assertFalse(
                sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
            )

    def test_skips_upload_when_sent_history_already_contains_file(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}
            with mock.patch.object(
                sync, "is_file_sent", return_value=True
            ), mock.patch.object(sync._HTTP_SESSION, "post") as post:
                self.assertTrue(
                    sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
                )
            post.assert_not_called()

    def test_upload_uses_streaming_multipart_encoder(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}

            captured = {}

            def post(url, data, headers, timeout):
                captured["url"] = url
                captured["headers"] = headers
                captured["timeout"] = timeout
                chunks = []
                while True:
                    chunk = data.read(64 * 1024)
                    if not chunk:
                        break
                    chunks.append(chunk)
                captured["body"] = b"".join(chunks)
                return FakeResponse()

            with mock.patch.object(
                sync._HTTP_SESSION, "post", side_effect=post
            ), mock.patch.object(sync, "is_file_sent", return_value=False), mock.patch.object(
                sync, "log_entry"
            ) as log_entry:
                self.assertTrue(
                    sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
                )
            self.assertEqual(
                captured["url"],
                "https://api.telegram.org/bot123:token/sendDocument",
            )
            self.assertEqual(captured["timeout"], sync.UPLOAD_TIMEOUT)
            self.assertIn("multipart/form-data; boundary=", captured["headers"]["Content-Type"])
            self.assertIn(b'name="chat_id"', captured["body"])
            self.assertIn(b"-100123", captured["body"])
            self.assertIn(b"sample payload", captured["body"])
            log_entry.assert_called_once_with(file_path, "Alex")

    def test_upload_streams_a_nine_megabyte_pdf(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "manifest.pdf")
            payload = b"x" * (9 * 1024 * 1024)
            with open(file_path, "wb") as upload_file:
                upload_file.write(payload)
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}
            streamed_bytes = 0

            def post(_url, data, **_kwargs):
                nonlocal streamed_bytes
                while True:
                    chunk = data.read(64 * 1024)
                    if not chunk:
                        break
                    streamed_bytes += len(chunk)
                return FakeResponse()

            with mock.patch.object(
                sync._HTTP_SESSION, "post", side_effect=post
            ) as post_request, mock.patch.object(
                sync, "is_file_sent", return_value=False
            ), mock.patch.object(sync, "log_entry") as log_entry, mock.patch.object(
                sync.time, "sleep"
            ) as sleep:
                self.assertTrue(
                    sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
                )
            post_request.assert_called_once()
            self.assertGreaterEqual(streamed_bytes, len(payload))
            sleep.assert_not_called()
            log_entry.assert_called_once_with(file_path, "Alex")

    def test_pptx_is_uploaded_as_a_telegram_document(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "presentation.pptx")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"presentation data")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}
            captured = {}

            def post(url, data, headers, timeout):
                captured["url"] = url
                captured["headers"] = headers
                captured["body"] = data.read()
                return FakeResponse()

            with mock.patch.object(
                sync._HTTP_SESSION, "post", side_effect=post
            ), mock.patch.object(
                sync, "is_file_sent", return_value=False
            ), mock.patch.object(sync, "log_entry"):
                self.assertTrue(
                    sync.send_file_to_telegram(
                        file_path, "-100123", "Alex", config
                    )
                )

            self.assertTrue(captured["url"].endswith("/sendDocument"))
            self.assertIn(b'name="document"; filename="presentation.pptx"', captured["body"])
            self.assertIn(
                b"application/vnd.openxmlformats-officedocument.presentationml.presentation",
                captured["body"],
            )

    def test_waits_until_file_size_and_modified_time_stay_stable(self):
        service = sync.MediaSyncService(
            configparser.ConfigParser(),
            stable_interval=0,
            stable_checks=2,
        )
        states = iter(
            [
                (100, 1),
                (100, 1),
                (200, 2),
                (200, 2),
                (200, 2),
            ]
        )
        stop_event = mock.Mock()
        stop_event.is_set.return_value = False
        stop_event.wait.return_value = False
        with mock.patch.object(
            service, "_file_state", side_effect=lambda _path: next(states)
        ) as file_state:
            self.assertTrue(service._wait_until_stable("in-progress.pptx", stop_event))
        self.assertEqual(file_state.call_count, 5)

    def test_watcher_coalesces_events_for_file_being_uploaded(self):
        with tempfile.TemporaryDirectory() as directory:
            subfolder = os.path.join(directory, "documents")
            os.makedirs(subfolder)
            file_path = os.path.join(subfolder, "report.pdf")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"ready")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {
                "main_path": directory,
                "bot_token": "123:token",
            }
            config["CHANNELS"] = {"documents": "-100123"}
            stop_event = threading.Event()
            handlers = []

            class FakeObserver:
                def schedule(self, handler, _path, recursive):
                    self.assert_recursive = recursive
                    handlers.append(handler)

                def start(self):
                    event = SimpleNamespace(is_directory=False, src_path=file_path)
                    handlers[0].on_created(event)
                    handlers[0].on_modified(event)
                    handlers[0].on_modified(event)

                def stop(self):
                    pass

                def join(self, timeout=None):
                    pass

            service = sync.MediaSyncService(config, max_workers=1)
            with mock.patch.object(sync, "Observer", FakeObserver), mock.patch.object(
                service, "_walk_files", return_value={}
            ), mock.patch.object(
                service, "_send_if_pending", side_effect=lambda *_args: stop_event.set()
            ) as send_pending:
                service.run("Alex", stop_event)
            send_pending.assert_called_once()

    def test_retries_connection_timeout_and_logs_success_once(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}
            with mock.patch.object(
                sync._HTTP_SESSION,
                "post",
                side_effect=[
                    sync.requests.ConnectTimeout("connection timed out"),
                    FakeResponse(),
                ],
            ) as post, mock.patch.object(
                sync, "is_file_sent", return_value=False
            ), mock.patch.object(sync, "log_entry") as log_entry, mock.patch.object(
                sync.time, "sleep"
            ) as sleep:
                self.assertTrue(
                    sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
                )
            self.assertEqual(post.call_count, 2)
            self.assertEqual(post.call_args.kwargs["timeout"], sync.UPLOAD_TIMEOUT)
            sleep.assert_called_once_with(sync.UPLOAD_RETRY_DELAY)
            log_entry.assert_called_once_with(file_path, "Alex")

    def test_does_not_retry_connection_error_with_unknown_delivery(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}
            with mock.patch.object(
                sync._HTTP_SESSION,
                "post",
                side_effect=sync.requests.ConnectionError("connection aborted"),
            ) as post, mock.patch.object(
                sync, "is_file_sent", return_value=False
            ), mock.patch.object(sync.time, "sleep") as sleep:
                self.assertFalse(
                    sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
                )
            post.assert_called_once()
            sleep.assert_not_called()

    def test_retries_explicit_telegram_rate_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            file_path = os.path.join(directory, "sample.txt")
            with open(file_path, "wb") as upload_file:
                upload_file.write(b"sample payload")
            config = configparser.ConfigParser()
            config["SETTINGS"] = {"bot_token": "123:token"}
            rate_limited = FakeResponse(
                status_code=429,
                body={"ok": False, "parameters": {"retry_after": 3}},
            )
            with mock.patch.object(
                sync._HTTP_SESSION,
                "post",
                side_effect=[rate_limited, FakeResponse()],
            ) as post, mock.patch.object(
                sync, "is_file_sent", return_value=False
            ), mock.patch.object(sync, "log_entry") as log_entry, mock.patch.object(
                sync.time, "sleep"
            ) as sleep:
                self.assertTrue(
                    sync.send_file_to_telegram(file_path, "-100123", "Alex", config)
                )
            self.assertEqual(post.call_count, 2)
            sleep.assert_called_once_with(3)
            log_entry.assert_called_once_with(file_path, "Alex")


if __name__ == "__main__":
    unittest.main()
