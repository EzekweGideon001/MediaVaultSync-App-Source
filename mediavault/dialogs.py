import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .config import (
    DEFAULT_BOT_TOKEN,
    DEFAULT_PASSWORD,
    LICENSE_FILE,
    icon_path,
    logger,
    save_config,
)


class EULADialog(QDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.setWindowTitle("End-User License Agreement")
        self.setWindowIcon(QIcon(icon_path("main-icon.ico")))
        self.setMinimumSize(720, 540)
        self.setModal(True)

        layout = QVBoxLayout(self)
        title = QLabel("End-User License Agreement")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)

        self.license_text = QPlainTextEdit()
        self.license_text.setReadOnly(True)
        self.license_text.setPlainText(self._read_license())
        layout.addWidget(self.license_text, 1)

        buttons = QDialogButtonBox()
        self.accept_button = buttons.addButton(
            "Accept", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.decline_button = buttons.addButton(
            "Decline", QDialogButtonBox.ButtonRole.RejectRole
        )
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _read_license():
        with open(LICENSE_FILE, "r", encoding="utf-8") as license_file:
            return license_file.read()

    def _accept(self):
        self.config["SETTINGS"]["eula_accepted"] = "True"
        try:
            save_config(self.config)
        except OSError as error:
            logger.exception("Could not save EULA acceptance.")
            QMessageBox.critical(
                self, "Could not save", f"Could not save your choice:\n{error}"
            )
            return
        self.accept()


class LoginDialog(QDialog):
    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.config = config
        self.username = ""
        self.attempts = 3
        self.setWindowTitle("Sign in")
        self.setWindowIcon(QIcon(icon_path("main-icon.ico")))
        self.setFixedWidth(440)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 30, 34, 28)
        title = QLabel("Media Vault Sync")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        subtitle = QLabel("Sign in to manage your media backup monitor.")
        subtitle.setObjectName("mutedLabel")
        layout.addWidget(subtitle)

        form = QFormLayout()
        self.username_entry = QLineEdit()
        self.username_entry.setPlaceholderText("Your name")
        self.username_entry.addAction(
            QIcon(
                icon_path(
                    "person-light.svg"
                    if config.get("SETTINGS", "appearance", fallback="light").lower()
                    == "dark"
                    else "person-dark.svg"
                )
            ),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        form.addRow("Your name", self.username_entry)
        self.password_entry = QLineEdit()
        self.password_entry.setPlaceholderText("Password")
        self.password_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_entry.returnPressed.connect(self._check_password)
        form.addRow("Password", self.password_entry)
        layout.addLayout(form)

        warning = (
            "The default password is active. Change it in Settings after signing in."
            if config.get("SETTINGS", "password", fallback="") == DEFAULT_PASSWORD
            else ""
        )
        self.warning_label = QLabel(warning)
        self.warning_label.setObjectName("warningLabel")
        self.warning_label.setWordWrap(True)
        self.warning_label.setVisible(bool(warning))
        layout.addWidget(self.warning_label)

        self.sign_in_button = QPushButton("Sign in")
        self.sign_in_button.setObjectName("primaryButton")
        self.sign_in_button.setAutoDefault(False)
        self.sign_in_button.setDefault(False)
        self.sign_in_button.clicked.connect(self._check_password)
        layout.addWidget(self.sign_in_button)
        self.username_entry.returnPressed.connect(self.password_entry.setFocus)
        self.username_entry.setFocus()

    def _check_password(self):
        username = self.username_entry.text().strip().title()
        if not username:
            QMessageBox.warning(self, "Sign in", "Enter your name to continue.")
            self.username_entry.setFocus()
            return

        password = self.config.get("SETTINGS", "password", fallback="")
        if self.password_entry.text() == password:
            self.username = username
            self.accept()
            return

        self.attempts -= 1
        self.password_entry.clear()
        if self.attempts:
            QMessageBox.warning(
                self,
                "Sign in failed",
                f"Incorrect password. {self.attempts} attempt(s) remaining.",
            )
            self.password_entry.setFocus()
        else:
            QMessageBox.critical(
                self, "Access denied", "Too many failed attempts. The app will close."
            )
            self.reject()


class SettingsDialog(QDialog):
    def __init__(self, config, on_saved, parent=None):
        super().__init__(parent)
        self.config = config
        self.on_saved = on_saved
        self.setWindowTitle("Settings")
        self.setWindowIcon(QIcon(icon_path("main-icon.ico")))
        self.dark_mode = (
            config.get("SETTINGS", "appearance", fallback="light").lower() == "dark"
        )
        self.resize(820, 650)
        self.setMinimumSize(680, 520)
        self.setModal(True)

        root = QVBoxLayout(self)
        heading = QLabel("Settings")
        heading.setObjectName("dialogTitle")
        root.addWidget(heading)
        subtitle = QLabel(
            "Configure the backup location, credentials, and Telegram destinations."
        )
        subtitle.setObjectName("mutedLabel")
        root.addWidget(subtitle)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_general_tab()
        self._build_mapping_tab()

        actions = QDialogButtonBox()
        actions.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        self.save_button = actions.addButton(
            "Save settings", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.save_button.setObjectName("primaryButton")
        actions.rejected.connect(self.reject)
        actions.accepted.connect(self._save)
        root.addWidget(actions)

    def _build_general_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        path_row = QHBoxLayout()
        self.main_path_entry = QLineEdit(
            self.config.get("SETTINGS", "main_path", fallback="")
        )
        browse_path = QPushButton("Browse")
        browse_path.setIcon(self._icon("folder"))
        browse_path.clicked.connect(self._browse_main_path)
        path_row.addWidget(self.main_path_entry, 1)
        path_row.addWidget(browse_path)
        form.addRow("Main backup folder", path_row)

        self.token_entry = QLineEdit(
            self.config.get("SETTINGS", "bot_token", fallback="")
        )
        self.token_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_entry.setPlaceholderText("Telegram bot token")
        form.addRow("Telegram bot token", self.token_entry)

        self.password_entry = QLineEdit(
            self.config.get("SETTINGS", "password", fallback="")
        )
        self.password_entry.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_entry.setPlaceholderText("Login password")
        form.addRow("Login password", self.password_entry)

        note = QLabel(
            "The token and login password remain in config.ini beside the app."
        )
        note.setObjectName("mutedLabel")
        note.setWordWrap(True)
        form.addRow("", note)
        self.tabs.addTab(tab, "General")

    def _build_mapping_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        hint = QLabel("Map backup subfolders to Telegram channel IDs.")
        hint.setObjectName("mutedLabel")
        layout.addWidget(hint)

        self.mapping_table = QTableWidget(0, 3)
        self.mapping_table.setHorizontalHeaderLabels(
            ["Subfolder", "Telegram channel ID", "Actions"]
        )
        self.mapping_table.horizontalHeader().setStretchLastSection(False)
        self.mapping_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        self.mapping_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.mapping_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.mapping_table.verticalHeader().setVisible(False)
        self.mapping_table.verticalHeader().setDefaultSectionSize(54)
        self.mapping_table.verticalHeader().setMinimumSectionSize(54)
        self.mapping_table.setShowGrid(False)
        self.mapping_table.setColumnWidth(2, 190)
        self.mapping_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Fixed
        )
        self.mapping_table.setAlternatingRowColors(True)
        layout.addWidget(self.mapping_table, 1)

        add_button = QPushButton("Add mapping")
        add_button.setIcon(self._icon("folder"))
        add_button.clicked.connect(self._add_mapping)
        layout.addWidget(add_button, 0, Qt.AlignmentFlag.AlignLeft)
        for folder, channel in self.config.items("CHANNELS"):
            self._add_mapping(folder, channel)
        self.tabs.addTab(tab, "Folder mappings")

    def _add_mapping(self, folder="", channel=""):
        row = self.mapping_table.rowCount()
        self.mapping_table.insertRow(row)
        self.mapping_table.setItem(row, 0, QTableWidgetItem(folder))
        self.mapping_table.setItem(row, 1, QTableWidgetItem(channel))

        actions = QWidget()
        actions_layout = QHBoxLayout(actions)
        actions_layout.setContentsMargins(4, 4, 4, 4)
        actions_layout.setSpacing(8)
        browse_button = QPushButton()
        browse_button.setObjectName("tableActionButton")
        browse_button.setIcon(self._icon("folder"))
        browse_button.setIconSize(QSize(20, 20))
        browse_button.setToolTip("Browse for subfolder")
        browse_button.clicked.connect(
            lambda _checked=False, button=browse_button: self._browse_subfolder(button)
        )
        remove_button = QPushButton()
        remove_button.setObjectName("tableActionButton")
        remove_button.setIcon(self._icon("clear-all"))
        remove_button.setIconSize(QSize(20, 20))
        remove_button.setToolTip("Remove mapping")
        remove_button.clicked.connect(
            lambda _checked=False, button=remove_button: self._remove_mapping(button)
        )
        actions_layout.addWidget(browse_button)
        actions_layout.addWidget(remove_button)
        self.mapping_table.setCellWidget(row, 2, actions)

    def _icon(self, name):
        variant = "light" if self.dark_mode else "dark"
        return QIcon(icon_path(f"{name}-{variant}.svg"))

    def _remove_mapping(self, button):
        for row in range(self.mapping_table.rowCount()):
            cell = self.mapping_table.cellWidget(row, 2)
            if cell is not None and button in cell.findChildren(QPushButton):
                self.mapping_table.removeRow(row)
                return

    def _browse_main_path(self):
        selected = QFileDialog.getExistingDirectory(
            self, "Select main backup folder", self.main_path_entry.text()
        )
        if selected:
            self.main_path_entry.setText(selected)

    def _browse_subfolder(self, button):
        row = self._row_for_button(button)
        if row is None:
            return
        main_path = self.main_path_entry.text().strip()
        if not main_path or not os.path.isdir(main_path):
            QMessageBox.warning(
                self,
                "Select a backup folder",
                "Choose an existing main backup folder first.",
            )
            return
        selected = QFileDialog.getExistingDirectory(
            self, "Select mapped subfolder", main_path
        )
        if not selected:
            return
        try:
            relative = os.path.relpath(selected, main_path)
            if relative == os.pardir or relative.startswith(os.pardir + os.sep):
                raise ValueError("Folder is outside the configured backup folder.")
        except ValueError:
            QMessageBox.warning(
                self,
                "Invalid folder",
                "Select a folder inside the main backup folder.",
            )
            return
        self.mapping_table.item(row, 0).setText(relative)

    def _row_for_button(self, button):
        for row in range(self.mapping_table.rowCount()):
            cell = self.mapping_table.cellWidget(row, 2)
            if cell is not None and button in cell.findChildren(QPushButton):
                return row
        return None

    def _validated_mappings(self):
        mappings = {}
        for row in range(self.mapping_table.rowCount()):
            folder_item = self.mapping_table.item(row, 0)
            channel_item = self.mapping_table.item(row, 1)
            folder = folder_item.text().strip() if folder_item else ""
            channel = channel_item.text().strip() if channel_item else ""
            if not folder and not channel:
                continue
            if not folder or not channel:
                raise ValueError("Each mapping needs both a subfolder and channel ID.")
            if "YOUR_CHANNEL_ID" in channel.upper():
                raise ValueError(
                    f"The channel ID for '{folder}' is still a placeholder."
                )
            if folder in mappings:
                raise ValueError(f"The folder '{folder}' is mapped more than once.")
            mappings[folder] = channel
        return mappings

    def _save(self):
        main_path = self.main_path_entry.text().strip()
        token = self.token_entry.text().strip()
        password = self.password_entry.text().strip()
        if not main_path:
            QMessageBox.warning(self, "Settings", "Main backup folder cannot be empty.")
            return
        if not os.path.isdir(main_path):
            QMessageBox.warning(
                self,
                "Settings",
                "Choose an existing main backup folder.",
            )
            return
        if not token or token == DEFAULT_BOT_TOKEN:
            QMessageBox.warning(self, "Settings", "Enter a valid Telegram bot token.")
            return
        if not password:
            QMessageBox.warning(self, "Settings", "Login password cannot be empty.")
            return
        try:
            mappings = self._validated_mappings()
        except ValueError as error:
            QMessageBox.warning(self, "Invalid mapping", str(error))
            return

        self.config["SETTINGS"]["main_path"] = main_path
        self.config["SETTINGS"]["bot_token"] = token
        self.config["SETTINGS"]["password"] = password
        self.config.remove_section("CHANNELS")
        self.config.add_section("CHANNELS")
        for folder, channel in mappings.items():
            self.config["CHANNELS"][folder] = channel
        try:
            save_config(self.config)
        except OSError as error:
            logger.exception("Could not save application settings.")
            QMessageBox.critical(
                self, "Could not save", f"Could not save application settings:\n{error}"
            )
            return
        logger.info("Settings updated.")
        self.accept()
        self.on_saved()
