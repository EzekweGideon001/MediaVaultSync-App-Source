import logging
import os
import queue
import sys
import threading

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)
from qt_material import apply_stylesheet

from .config import (
    DEFAULT_BOT_TOKEN,
    LOG_FILE,
    configure_logging,
    get_current_settings,
    icon_path,
    load_config,
    logger,
    save_config,
)
from .dialogs import EULADialog, LoginDialog, SettingsDialog
from .sync import MediaSyncService, test_ssl_connection


def _apply_palette(application, dark_mode):
    if dark_mode:
        colors = {
            "background": "#111821",
            "surface": "#1a2633",
            "surface_alt": "#233241",
            "foreground": "#e8edf2",
            "muted": "#a6b3c2",
            "primary": "#6bc4d1",
            "primary_hover": "#82d0db",
            "on_primary": "#10212a",
            "border": "#394a5b",
            "selection": "#34566a",
            "warning": "#ffd166",
            "success": "#52d39b",
            "error": "#ff777a",
        }
    else:
        colors = {
            "background": "#caf0f8",
            "surface": "#ffffff",
            "surface_alt": "#eaf8fb",
            "foreground": "#03045e",
            "muted": "#46677a",
            "primary": "#0077b6",
            "primary_hover": "#00649a",
            "on_primary": "#ffffff",
            "border": "#b7dfe9",
            "selection": "#90e0ef",
            "warning": "#885900",
            "success": "#18794e",
            "error": "#b42318",
        }

    application.setStyleSheet(
        f"""
        QWidget {{
            color: {colors["foreground"]};
            font-family: "Segoe UI";
            font-size: 10pt;
        }}
        QMainWindow, QWidget#appSurface, QDialog {{
            background-color: {colors["background"]};
        }}
        QFrame#contentCard, QWidget#dialogCard {{
            background-color: {colors["surface"]};
            border: 1px solid {colors["border"]};
            border-radius: 22px;
        }}
        QLabel#appTitle, QLabel#dialogTitle {{
            color: {colors["foreground"]};
        }}
        QLabel#mutedLabel {{
            color: {colors["muted"]};
        }}
        QLabel#warningLabel {{
            background-color: {colors["surface_alt"]};
            color: {colors["warning"]};
            border: 1px solid {colors["border"]};
            border-radius: 10px;
            padding: 8px 10px;
        }}
        QLabel#statusLabel {{
            background-color: {colors["surface_alt"]};
            color: {colors["primary"]};
            border: 1px solid {colors["border"]};
            border-radius: 12px;
            padding: 5px 12px;
        }}
        QPushButton {{
            background-color: {colors["surface_alt"]};
            color: {colors["foreground"]};
            border: 1px solid {colors["border"]};
            border-radius: 16px;
            padding: 9px 16px;
            min-height: 20px;
        }}
        QPushButton:hover {{
            background-color: {colors["selection"]};
        }}
        QPushButton:pressed {{
            background-color: {colors["border"]};
        }}
        QPushButton:disabled {{
            background-color: {colors["surface_alt"]};
            color: {colors["muted"]};
            border-color: {colors["border"]};
        }}
        QPushButton#primaryButton {{
            background-color: {colors["primary"]};
            color: {colors["on_primary"]};
            border: none;
            font-weight: 600;
        }}
        QPushButton#primaryButton:hover {{
            background-color: {colors["primary_hover"]};
        }}
        QLineEdit, QPlainTextEdit, QTableWidget, QTabWidget::pane {{
            background-color: {colors["surface"]};
            color: {colors["foreground"]};
            border: 1px solid {colors["border"]};
            border-radius: 12px;
            padding: 8px;
            selection-background-color: {colors["selection"]};
        }}
        QTableWidget::item {{
            background-color: {colors["surface"]};
            color: {colors["foreground"]};
            padding: 6px;
        }}
        QTableWidget::item:alternate {{
            background-color: {colors["surface_alt"]};
        }}
        QTableWidget::item:selected, QTableWidget::item:selected:active,
        QTableWidget::item:selected:!active {{
            background-color: {colors["selection"]};
            color: {colors["foreground"]};
        }}
        QPushButton#tableActionButton {{
            padding: 4px;
            min-width: 34px;
            min-height: 30px;
            border-radius: 12px;
        }}
        QHeaderView::section {{
            background-color: {colors["surface_alt"]};
            color: {colors["foreground"]};
            border: none;
            padding: 8px;
        }}
        QTabBar::tab {{
            background-color: {colors["surface_alt"]};
            color: {colors["muted"]};
            border-radius: 12px;
            padding: 9px 16px;
            margin: 3px;
        }}
        QTabBar::tab:selected {{
            background-color: {colors["selection"]};
            color: {colors["foreground"]};
        }}
        QCheckBox::indicator {{
            width: 18px;
            height: 18px;
        }}
        QCheckBox::indicator:unchecked {{
            border: 2px solid {colors["muted"]};
            border-radius: 6px;
            background-color: {colors["surface"]};
        }}
        QCheckBox::indicator:checked {{
            border: 2px solid {colors["primary"]};
            border-radius: 6px;
            background-color: {colors["primary"]};
        }}
        QScrollBar:vertical {{
            background: {colors["surface_alt"]};
            width: 10px;
            margin: 4px;
            border-radius: 5px;
        }}
        QScrollBar::handle:vertical {{
            background: {colors["primary"]};
            min-height: 24px;
            border-radius: 5px;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0;
        }}
        """
    )


class App(QMainWindow):
    def __init__(self, application, config, log_queue):
        super().__init__()
        self.qt_application = application
        self.config_data = config
        self.log_queue = log_queue
        self.event_queue = queue.Queue()
        self.activity_records = []
        self.stop_event = threading.Event()
        self.monitor_thread = None
        self.username = ""
        self._closing_from_setup = False

        self.setWindowTitle("Media Vault Sync")
        self.setWindowIcon(QIcon(icon_path("main-icon.ico")))
        self.resize(1060, 740)
        self.setMinimumSize(820, 580)
        self._build_layout()

        self.queue_timer = QTimer(self)
        self.queue_timer.timeout.connect(self._process_queues)
        self.queue_timer.start(100)

    def _build_layout(self):
        central = QWidget()
        central.setObjectName("appSurface")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(30, 24, 30, 22)
        layout.setSpacing(16)

        header = QHBoxLayout()
        title_block = QVBoxLayout()
        title_block.setSpacing(3)
        title = QLabel("Media Vault Sync")
        title.setObjectName("appTitle")
        title.setFont(QFont("Segoe UI", 22, QFont.Weight.DemiBold))
        subtitle = QLabel(
            "Automated media backup to your configured Telegram channels"
        )
        subtitle.setObjectName("mutedLabel")
        title_block.addWidget(title)
        title_block.addWidget(subtitle)
        header.addLayout(title_block, 1)

        self.dark_mode_toggle = QCheckBox("Dark mode")
        self.dark_mode_toggle.setChecked(
            self.config_data.get("SETTINGS", "appearance", fallback="light").lower()
            == "dark"
        )
        self.dark_mode_toggle.toggled.connect(self._set_dark_mode)
        header.addWidget(self.dark_mode_toggle, 0, Qt.AlignmentFlag.AlignRight)
        self.settings_button = QPushButton("Settings")
        self.settings_button.setObjectName("secondaryButton")
        self.settings_button.clicked.connect(self._open_settings)
        header.addWidget(self.settings_button)
        layout.addLayout(header)

        toolbar = QHBoxLayout()
        self.start_button = QPushButton("Start monitoring")
        self.start_button.setObjectName("primaryButton")
        self.start_button.clicked.connect(self._start_monitoring)
        toolbar.addWidget(self.start_button)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("secondaryButton")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self._stop_monitoring)
        toolbar.addWidget(self.stop_button)
        toolbar.addSpacing(8)
        self.history_button = QPushButton("Open sent-file history")
        self.history_button.setObjectName("secondaryButton")
        self.history_button.clicked.connect(self._open_sent_log)
        toolbar.addWidget(self.history_button)
        self.clear_button = QPushButton("Clear activity")
        self.clear_button.setObjectName("secondaryButton")
        self.clear_button.clicked.connect(self._clear_log)
        toolbar.addWidget(self.clear_button)
        toolbar.addStretch(1)
        layout.addLayout(toolbar)

        card = QFrame()
        card.setObjectName("contentCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 18, 22, 18)
        card_layout.setSpacing(12)

        status_row = QHBoxLayout()
        status_title = QLabel("Monitor status")
        status_title.setFont(QFont("Segoe UI", 12, QFont.Weight.DemiBold))
        status_row.addWidget(status_title)
        status_row.addStretch(1)
        self.status_label = QLabel("READY")
        self.status_label.setObjectName("statusLabel")
        self.status_label.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        status_row.addWidget(self.status_label)
        card_layout.addLayout(status_row)

        self.status_detail = QLabel(
            "Start monitoring to scan mapped folders and watch for new files."
        )
        self.status_detail.setObjectName("mutedLabel")
        card_layout.addWidget(self.status_detail)

        activity_row = QHBoxLayout()
        activity_title = QLabel("Activity")
        activity_title.setFont(QFont("Segoe UI", 11, QFont.Weight.DemiBold))
        activity_row.addWidget(activity_title)
        activity_row.addStretch(1)
        activity_hint = QLabel("Latest messages appear at the bottom")
        activity_hint.setObjectName("mutedLabel")
        activity_row.addWidget(activity_hint)
        card_layout.addLayout(activity_row)

        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.log_text.setFont(QFont("Cascadia Mono", 9))
        self.log_text.setPlaceholderText("Application activity will appear here.")
        card_layout.addWidget(self.log_text, 1)
        layout.addWidget(card, 1)

        footer = QHBoxLayout()
        self.folder_summary = QLabel()
        self.folder_summary.setObjectName("mutedLabel")
        footer.addWidget(self.folder_summary, 1)
        footer_label = QLabel("Media Vault Sync")
        footer_label.setObjectName("mutedLabel")
        footer.addWidget(footer_label)
        layout.addLayout(footer)
        self._update_icons(
            self.config_data.get("SETTINGS", "appearance", fallback="light").lower()
            == "dark"
        )
        self._refresh_summary()

    def _update_icons(self, dark_mode):
        variant = "light" if dark_mode else "dark"
        stop_icon = "stp-light.svg" if dark_mode else "stop-dark.svg"
        self.start_button.setIcon(QIcon(icon_path(f"start-{variant}.svg")))
        self.stop_button.setIcon(QIcon(icon_path(stop_icon)))
        self.settings_button.setIcon(QIcon(icon_path(f"settings-{variant}.svg")))
        self.history_button.setIcon(QIcon(icon_path(f"upload-{variant}.svg")))
        self.clear_button.setIcon(QIcon(icon_path(f"clear-all-{variant}.svg")))

    def _set_dark_mode(self, enabled):
        theme = "dark_blue.xml" if enabled else "light_blue.xml"
        apply_stylesheet(self.qt_application, theme=theme)
        _apply_palette(self.qt_application, enabled)
        self._update_icons(enabled)
        self.config_data["SETTINGS"]["appearance"] = "dark" if enabled else "light"
        self._render_activity_log()
        try:
            save_config(self.config_data)
        except OSError as error:
            logger.exception("Could not save appearance preference.")
            QMessageBox.warning(
                self, "Preference not saved", f"Could not save appearance:\n{error}"
            )

    def _show_first_run_flow(self):
        if not self.config_data.getboolean(
            "SETTINGS", "eula_accepted", fallback=False
        ):
            try:
                eula_dialog = EULADialog(self.config_data, self)
            except OSError as error:
                logger.exception("Could not load the license document.")
                QMessageBox.critical(
                    self,
                    "License document unavailable",
                    f"Could not read LICENSE.md:\n{error}",
                )
                self._close_from_setup()
                return
            if eula_dialog.exec() != EULADialog.DialogCode.Accepted:
                self._close_from_setup()
                return

        login_dialog = LoginDialog(self.config_data, self)
        if login_dialog.exec() != LoginDialog.DialogCode.Accepted:
            self._close_from_setup()
            return
        self._on_login_success(login_dialog.username)

    def _close_from_setup(self):
        self._closing_from_setup = True
        self.close()

    def _on_login_success(self, username):
        self.username = username
        logger.info("Signed in as %s.", username)
        threading.Thread(target=test_ssl_connection, daemon=True).start()

    def _process_queues(self):
        while True:
            try:
                record = self.log_queue.get_nowait()
            except queue.Empty:
                break
            if not isinstance(record, logging.LogRecord):
                continue
            message = record.getMessage()
            self.activity_records.append((record.levelno, message))
            self._insert_activity_record(record.levelno, message)
        while True:
            try:
                event = self.event_queue.get_nowait()
            except queue.Empty:
                break
            if event == "stopped":
                self._set_monitoring_state(False)

    def _render_activity_log(self):
        self.log_text.clear()
        for levelno, message in self.activity_records:
            self._insert_activity_record(levelno, message)

    def _insert_activity_record(self, levelno, message):
        lowered_message = message.lower()
        if levelno >= logging.ERROR:
            color = self._palette_color("error")
        elif levelno >= logging.WARNING:
            color = self._palette_color("warning")
        elif any(
            phrase in lowered_message
            for phrase in ("uploaded:", "responded with http", "signed in as")
        ):
            color = self._palette_color("success")
        else:
            color = self._palette_color("foreground")
        text_format = QTextCharFormat()
        text_format.setForeground(QColor(color))
        cursor = self.log_text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(message + "\n", text_format)
        self.log_text.setTextCursor(cursor)
        self.log_text.ensureCursorVisible()

    def _palette_color(self, name):
        dark_mode = (
            self.config_data.get("SETTINGS", "appearance", fallback="light").lower()
            == "dark"
        )
        if dark_mode:
            return {
                "foreground": "#e8edf2",
                "warning": "#ffd166",
                "success": "#52d39b",
                "error": "#ff777a",
            }[name]
        return {
            "foreground": "#03045e",
            "warning": "#885900",
            "success": "#18794e",
            "error": "#b42318",
        }[name]

    def _start_monitoring(self):
        self.config_data = load_config()
        main_path, token, _, folder_map, _ = get_current_settings(self.config_data)
        if not token or token == DEFAULT_BOT_TOKEN:
            QMessageBox.warning(
                self, "Configuration required",
                "Add a Telegram bot token in Settings before starting.",
            )
            return
        if not main_path or not os.path.isdir(main_path):
            QMessageBox.warning(
                self, "Configuration required",
                "Choose an existing main backup folder in Settings.",
            )
            return
        if not any(os.path.isdir(path) for path in folder_map):
            QMessageBox.warning(
                self, "Configuration required",
                "Add a folder mapping that points to an existing folder.",
            )
            return

        self.stop_event.clear()
        self._set_monitoring_state(True)
        self.monitor_thread = threading.Thread(
            target=self._run_monitor, args=(self.config_data,), daemon=True
        )
        self.monitor_thread.start()

    def _run_monitor(self, config):
        try:
            MediaSyncService(config).run(self.username, self.stop_event)
        except Exception:
            logger.exception("The monitor stopped because of an unexpected error.")
        finally:
            self.event_queue.put("stopped")

    def _set_monitoring_state(self, running):
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        if running:
            self.status_label.setText("MONITORING")
            self.status_detail.setText(
                "Scanning mapped folders and waiting for file changes."
            )
        else:
            self.status_label.setText("READY")
            self.status_detail.setText("Monitoring is stopped.")

    def _stop_monitoring(self):
        if not self.stop_event.is_set():
            logger.info("Stopping monitor...")
            self.status_label.setText("STOPPING")
            self.stop_button.setEnabled(False)
            self.stop_event.set()

    def _clear_log(self):
        self.activity_records.clear()
        self.log_text.clear()

    def _open_sent_log(self):
        try:
            if not os.path.exists(LOG_FILE):
                with open(LOG_FILE, "a", encoding="utf-8"):
                    pass
        except OSError as error:
            logger.exception("Could not create the sent-file history.")
            QMessageBox.warning(
                self, "Could not open history", f"Could not create history:\n{error}"
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(LOG_FILE))):
            QMessageBox.warning(
                self, "Could not open history",
                "No application is available to open the sent-file history.",
            )

    def _open_settings(self):
        if self.status_label.text() != "READY":
            QMessageBox.information(
                self, "Stop monitoring first",
                "Stop monitoring before changing settings.",
            )
            return
        self.config_data = load_config()
        dialog = SettingsDialog(self.config_data, self._refresh_summary, self)
        dialog.exec()

    def _refresh_summary(self):
        main_path, _, _, mappings, _ = get_current_settings(self.config_data)
        self.folder_summary.setText(
            f"Backup folder: {main_path or 'Not configured'}"
            f"   |   Mapped destinations: {len(mappings)}"
        )

    def closeEvent(self, event):
        if self._closing_from_setup:
            self.stop_event.set()
            event.accept()
            return
        answer = QMessageBox.question(
            self,
            "Quit Media Vault Sync",
            "Stop monitoring and close the application?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.stop_event.set()
            logger.info("Application closing.")
            event.accept()
        else:
            event.ignore()


def run():
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    application = QApplication(sys.argv)
    application.setApplicationName("Media Vault Sync")
    application.setFont(QFont("Segoe UI", 10))

    log_queue = queue.Queue()
    configure_logging(log_queue)
    config = load_config()
    theme = config.get("SETTINGS", "appearance", fallback="light").lower()
    application.setWindowIcon(QIcon(icon_path("main-icon.ico")))
    apply_stylesheet(
        application,
        theme="dark_blue.xml" if theme == "dark" else "light_blue.xml",
    )
    _apply_palette(application, theme == "dark")

    window = App(application, config, log_queue)
    window.show()
    QTimer.singleShot(0, window._show_first_run_flow)
    return application.exec()
