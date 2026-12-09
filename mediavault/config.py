import configparser
import copy
import logging
import os
import sys
from logging.handlers import QueueHandler


APPLICATION_PATH = (
    os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False)
    else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
RESOURCE_PATH = getattr(sys, "_MEIPASS", APPLICATION_PATH)
ICON_DIRECTORY = os.path.join(RESOURCE_PATH, "icons")
CONFIG_FILE = os.path.join(APPLICATION_PATH, "config.ini")
LOG_FILE = os.path.join(APPLICATION_PATH, "sent_files.txt")
APP_LOG_FILE = os.path.join(APPLICATION_PATH, "app_log.log")
LICENSE_FILE = os.path.join(RESOURCE_PATH, "LICENSE.md")
MAX_FILE_SIZE = 1000 * 1024 * 1024
DEFAULT_BOT_TOKEN = "YOUR_BOT_TOKEN_HERE"
DEFAULT_PASSWORD = "00000000"

logger = logging.getLogger("mediavault")
logger.setLevel(logging.INFO)
logger.propagate = False
logger.addHandler(logging.NullHandler())


class ActivityQueueHandler(QueueHandler):
    def prepare(self, record):
        record = copy.copy(record)
        record.exc_info = None
        record.exc_text = None
        return super().prepare(record)


def icon_path(filename):
    return os.path.join(ICON_DIRECTORY, filename)


def load_config(path=CONFIG_FILE):
    config = configparser.ConfigParser()
    if os.path.exists(path):
        config.read(path, encoding="utf-8")
    else:
        config["SETTINGS"] = {
            "main_path": os.path.join(os.path.expanduser("~"), "Media-Team-Backup"),
            "bot_token": DEFAULT_BOT_TOKEN,
            "password": DEFAULT_PASSWORD,
            "eula_accepted": "False",
        }
        config["CHANNELS"] = {
            "mass_schedules": "-100YOUR_CHANNEL_ID_1",
            "media": "-100YOUR_CHANNEL_ID_2",
            "readings_and_announcements": "-100YOUR_CHANNEL_ID_3",
            "songs": "-100YOUR_CHANNEL_ID_4",
        }
        save_config(config, path)
        logger.warning(
            "Initial setup created a default password. Change it in Settings."
        )

    if "SETTINGS" not in config:
        config["SETTINGS"] = {}
    if "CHANNELS" not in config:
        config["CHANNELS"] = {}
    config["SETTINGS"].setdefault("main_path", "")
    config["SETTINGS"].setdefault("bot_token", DEFAULT_BOT_TOKEN)
    config["SETTINGS"].setdefault("password", DEFAULT_PASSWORD)
    config["SETTINGS"].setdefault("eula_accepted", "False")
    config["SETTINGS"].setdefault("appearance", "light")
    return config


def save_config(config, path=CONFIG_FILE):
    with open(path, "w", encoding="utf-8") as config_file:
        config.write(config_file)
    logger.info("Configuration saved.")


def configure_logging(log_queue):
    if not any(
        isinstance(handler, logging.FileHandler) for handler in logger.handlers
    ):
        file_handler = logging.FileHandler(APP_LOG_FILE, encoding="utf-8")
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
        )
        logger.addHandler(file_handler)

    if not any(
        isinstance(handler, QueueHandler) for handler in logger.handlers
    ):
        queue_handler = ActivityQueueHandler(log_queue)
        queue_handler.setFormatter(
            logging.Formatter("%(asctime)s  %(levelname)s  %(message)s", "%H:%M:%S")
        )
        logger.addHandler(queue_handler)


def get_current_settings(config):
    settings = config["SETTINGS"]
    main_path = settings.get("main_path", "")
    folder_channel_map = {
        os.path.abspath(os.path.join(main_path, folder_name)): channel_id
        for folder_name, channel_id in config.items("CHANNELS")
        if main_path
    }
    return (
        main_path,
        settings.get("bot_token", ""),
        settings.get("password", ""),
        folder_channel_map,
        config.getboolean("SETTINGS", "eula_accepted", fallback=False),
    )
