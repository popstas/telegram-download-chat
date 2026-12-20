"""Settings tab for the Telegram Download Chat GUI."""

import asyncio
import logging
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Dict

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from telethon.errors import (
    PhoneCodeEmptyError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    SessionPasswordNeededError,
)

from ...core import TelegramChatDownloader, app_updater, update_checker
from ...core.auth_utils import TelegramAuth, TelegramAuthError
from ...paths import get_app_dir
from ..auth import SessionManager
from ..utils.config import ConfigManager
from ..widgets.scrollable_page import ScrollablePage


class SettingsTab(ScrollablePage):
    """Settings tab for the Telegram Download Chat GUI."""

    # Signal emitted when the API credentials are saved
    api_credentials_saved = Signal(dict)  # settings dict

    # Signal emitted when the user logs in or out
    auth_state_changed = Signal(bool)  # is_authenticated

    # Signals for code request completion
    code_request_done = Signal(str)
    code_request_error = Signal(str)
    # QR login runs on a worker thread and reports back through these.
    qr_code_issued = Signal(str)  # tg://login URL to draw
    qr_login_done = Signal(bool, str)  # succeeded, error message

    # Signal emitted when an update check finishes (request id + result dict
    # from update_checker.check_for_update). The id lets a stale, slower check
    # be ignored when a newer one has already been started.
    update_check_done = Signal(int, dict)

    # Signal emitted when an in-app update install finishes (request id + result
    # dict with keys: version | error).
    update_install_done = Signal(int, dict)

    def __init__(self, parent=None):
        """Initialize the settings tab.

        Args:
            parent: Parent widget
        """
        super().__init__(parent)
        self.config = ConfigManager()
        self.session_manager = SessionManager(self)
        self.telegram_auth = None
        self.downloader = None
        self._setup_ui()
        self._connect_signals()
        self._load_settings()

    def _setup_ui(self):
        """Set up the user interface."""
        # Main layout
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(10)

        # API Credentials Group
        self._setup_api_credentials_group(layout)

        # Session Management Group
        self._setup_session_group(layout)

        # Software Update Group
        self._setup_update_group(layout)

        # Add stretch to push everything to the top
        layout.addStretch()

        session_file = get_app_dir() / "session.session"
        is_session_exists = session_file.exists()
        self._set_logged_in(is_session_exists)

    def _setup_api_credentials_group(self, parent_layout):
        """Set up the API credentials group.

        Args:
            parent_layout: Parent layout to add the group to
        """
        # API Credentials Group
        api_group = QGroupBox("Telegram API Credentials")
        api_layout = QVBoxLayout(api_group)

        # Form layout for API ID and Hash
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        try:
            # API ID
            self.api_id_edit = QLineEdit()
            self.api_id_edit.setPlaceholderText("Enter your Telegram API ID")
            form.addRow("API ID:", self.api_id_edit)

            # API Hash with show/hide button
            self.api_hash_edit = QLineEdit()
            self.api_hash_edit.setPlaceholderText("Enter your Telegram API Hash")
            self.api_hash_edit.setEchoMode(QLineEdit.Password)

            # Create a container for the hash field and button
            hash_container = QWidget()
            hash_layout = QHBoxLayout(hash_container)
            hash_layout.setContentsMargins(0, 0, 0, 0)
            hash_layout.setSpacing(5)

            # Add hash field (expands) and button to container
            hash_layout.addWidget(self.api_hash_edit, 1)

            # Show/hide password button
            self.show_password_btn = QPushButton()
            # Use the correct enum value for the icon
            from PySide6.QtWidgets import QStyle

            self.show_password_btn.setIcon(
                self.style().standardIcon(
                    QStyle.StandardPixmap.SP_FileDialogDetailedView
                )
            )
            self.show_password_btn.setToolTip("Show/Hide API Hash")
            self.show_password_btn.setCheckable(True)
            self.show_password_btn.setFixedSize(24, 24)
            self.show_password_btn.setStyleSheet("""
                QPushButton {
                    border: none;
                    padding: 0;
                    background: transparent;
                }
                QPushButton:hover {
                    background: #f0f0f0;
                    border-radius: 3px;
                }
            """)

            # Connect the button
            self.show_password_btn.toggled.connect(self._toggle_password_visibility)

            # Add button to container
            hash_layout.addWidget(self.show_password_btn)

            # Add the container to the form
            form.addRow("API Hash:", hash_container)

            # Add form to API layout
            api_layout.addLayout(form)

        except Exception as e:
            logging.error(f"Error setting up API credentials group: {e}")
            error_label = QLabel(f"Error setting up API credentials: {str(e)}")
            error_label.setStyleSheet("color: red;")
            api_layout.addWidget(error_label)

        # Save button
        self.save_btn = QPushButton("Save API Credentials")
        self.save_btn.setStyleSheet("""
            QPushButton {
                padding: 8px 16px;
                font-weight: bold;
            }
        """)
        api_layout.addWidget(self.save_btn)

        # Help text
        help_text = (
            "<p>To get your API credentials:</p>"
            "<ol style='margin-top: 0; padding-left: 20px;'>"
            "<li>Don't use VPN while creating the app</li>"
            "<li>Login to <a href='https://my.telegram.org/apps'>my.telegram.org/apps</a> with your phone number</li>"
            "<li>Go to 'API development tools, create a new application</li>"
            "<li>Use only small letters for application name, select Desktop app</li>"
            "<li>Copy the API ID and API Hash</li>"
            "</ol>"
        )

        help_label = QLabel(help_text)
        help_label.setOpenExternalLinks(True)
        help_label.setWordWrap(True)
        help_label.setStyleSheet("margin: 5px 0;")
        api_layout.addWidget(help_label)

        # Add API group to parent layout
        parent_layout.addWidget(api_group)

        # Add a separator
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        line.setStyleSheet("margin: 10px 0;")
        parent_layout.addWidget(line)

    def _setup_session_group(self, parent_layout):
        """Set up the session management group."""
        # Session Management Group
        session_group = QGroupBox("Telegram Session")
        session_group.setStyleSheet("QGroupBox { margin-top: 5px; }")
        session_layout = QVBoxLayout(session_group)
        session_layout.setContentsMargins(5, 15, 5, 5)
        session_layout.setSpacing(10)

        # Login form (shown when not logged in)
        self.login_group = QGroupBox()
        self.login_group.setTitle("Login to Telegram")
        self.login_group.setStyleSheet("QGroupBox { margin-top: 5px; }")
        login_form = QFormLayout(self.login_group)
        login_form.setContentsMargins(5, 15, 5, 5)
        login_form.setSpacing(10)

        # Phone number
        self.phone_edit = QLineEdit()
        self.phone_edit.setPlaceholderText("+1234567890")

        # Get code button
        self.get_code_btn = QPushButton("Get Code")
        self.get_code_btn.setEnabled(False)

        # Phone layout
        phone_layout = QHBoxLayout()
        phone_layout.addWidget(self.phone_edit)
        phone_layout.addWidget(self.get_code_btn)
        login_form.addRow("Phone:", phone_layout)

        # Code input
        self.code_edit = QLineEdit()
        self.code_edit.setPlaceholderText("Enter the code from Telegram")
        login_form.addRow("Code:", self.code_edit)

        # Password (for 2FA)
        self.password_edit = QLineEdit()
        self.password_edit.setPlaceholderText("Enter your cloud password (if any)")
        self.password_edit.setEchoMode(QLineEdit.Password)
        self.password_edit.returnPressed.connect(
            self.session_manager.login
        )  # Add Enter key support
        login_form.addRow("Password:", self.password_edit)

        # Login button
        self.login_btn = QPushButton("Login")
        self.login_btn.setEnabled(False)
        login_form.addRow(self.login_btn)

        # QR login: works when Telegram does not deliver a code to this client
        self.qr_login_btn = QPushButton("Log in with QR code")
        self.qr_login_btn.setToolTip(
            "Scan a code with a Telegram app you are already logged into. "
            "Use this when the code never arrives.\n"
            "For accounts with two-step verification, fill the Password field first."
        )
        login_form.addRow(self.qr_login_btn)

        # Add login form to session layout
        session_layout.addWidget(self.login_group)

        # Logged in status (shown when logged in)
        self.logged_in_group = QGroupBox()
        self.logged_in_group.setTitle("Session Status")
        self.logged_in_group.setStyleSheet("QGroupBox { margin-top: 15px; }")
        logged_in_layout = QVBoxLayout(self.logged_in_group)
        logged_in_layout.setContentsMargins(5, 15, 5, 5)
        logged_in_layout.setSpacing(10)

        # Status label
        self.status_label = QLabel("You are logged in.")
        logged_in_layout.addWidget(self.status_label)

        # Logout button
        self.logout_btn = QPushButton("Logout")
        self.logout_btn.setStyleSheet("""
            QPushButton {
                padding: 8px 16px;
                font-weight: bold;
                color: #f44336;
            }
        """)
        logged_in_layout.addWidget(self.logout_btn)

        # Add logged in group to session layout (initially hidden)
        session_layout.addWidget(self.logged_in_group)
        self.logged_in_group.setVisible(False)

        # Add session group to parent layout
        parent_layout.addWidget(session_group)

    def _setup_update_group(self, parent_layout):
        """Set up the software update group."""
        update_group = QGroupBox("Software Update")
        update_group.setStyleSheet("QGroupBox { margin-top: 5px; }")
        update_layout = QVBoxLayout(update_group)
        update_layout.setContentsMargins(5, 15, 5, 5)
        update_layout.setSpacing(10)

        # URL of an available update (populated after a successful check)
        self._update_download_url = None
        # In-app update state: True when running from an embeddable install, so
        # the update is applied in place (app-<version>.zip) instead of opening
        # the browser. ``_update_app_url`` is the app-zip asset URL.
        self._in_app_update = False
        self._update_app_url = None
        self._update_install_id = 0

        # Monotonic id of the most recently started update check. Results from
        # any earlier check are ignored so a slow/stale response can't overwrite
        # the UI (or download URL) set by a newer one.
        self._update_request_id = 0

        # Status label showing the result of the last check
        self.update_status_label = QLabel(
            f"Current version: {update_checker.get_current_version()}"
        )
        self.update_status_label.setWordWrap(True)
        update_layout.addWidget(self.update_status_label)

        # "Check updates" / "Download" buttons (only one visible at a time)
        button_layout = QHBoxLayout()
        self.check_updates_btn = QPushButton("Check updates")
        self.check_updates_btn.clicked.connect(self._check_for_updates)
        button_layout.addWidget(self.check_updates_btn)

        self.download_update_btn = QPushButton("Download")
        self.download_update_btn.setStyleSheet("QPushButton { font-weight: bold; }")
        self.download_update_btn.clicked.connect(self._download_update)
        self.download_update_btn.setVisible(False)
        button_layout.addWidget(self.download_update_btn)
        button_layout.addStretch()

        update_layout.addLayout(button_layout)

        parent_layout.addWidget(update_group)

    def _connect_signals(self):
        """Connect signals to slots."""
        # API Credentials
        self.save_btn.clicked.connect(self._save_api_credentials)
        self.show_password_btn.toggled.connect(self._toggle_password_visibility)

        # Login
        self.phone_edit.textChanged.connect(self._update_login_button_state)
        self.code_edit.textChanged.connect(self._update_login_button_state)
        self.get_code_btn.clicked.connect(self._request_code)
        self.login_btn.clicked.connect(self.session_manager.login)
        self.qr_login_btn.clicked.connect(self.session_manager.login_qr)

        # Async results from background threads
        self.code_request_done.connect(self._on_code_request_done)
        self.code_request_error.connect(self._on_code_error)
        self.qr_login_done.connect(self._on_qr_login_done)

        # Update check result (from a background thread)
        self.update_check_done.connect(self._on_update_check_done)
        # In-app update install result (from a background thread)
        self.update_install_done.connect(self._on_update_install_done)

        # Logout
        self.logout_btn.clicked.connect(self.session_manager.logout)

    def _load_settings(self):
        """Load settings from config and check session status."""
        try:
            self.config.load()

            session_file = get_app_dir() / "session.session"
            is_session_exists = session_file.exists()
            if not self.config.get("session_path", ""):
                self.config.set("session_path", str(session_file))
            # Safely load API credentials if widgets exist
            if hasattr(self, "api_id_edit") and self.api_id_edit is not None:
                api_id = self.config.get("settings.api_id", "")
                self.api_id_edit.setText(str(api_id))

            if hasattr(self, "api_hash_edit") and self.api_hash_edit is not None:
                api_hash = self.config.get("settings.api_hash", "")
                self.api_hash_edit.setText(str(api_hash))

            # Load phone number if available and widget exists
            if hasattr(self, "phone_edit") and self.phone_edit is not None:
                phone = self.config.get("settings.phone", "")
                self.phone_edit.setText(phone)

            self._set_logged_in(is_session_exists, skip_validation=True)
            # Check if we have a valid session
            self._check_session_status()

        except Exception as e:
            logging.error(f"Error loading settings: {e}")
            QMessageBox.critical(self, "Error", f"Failed to load settings: {e}")

    def _check_session_status(self):
        """Check if we have a valid session and update UI accordingly."""
        # First check if we have API credentials
        if not (self.api_id_edit.text() and self.api_hash_edit.text()):
            self._set_logged_in(False, show_login=True)
            return

        # Then check if we have a session path
        session_path = self.config.get(
            "session_path", get_app_dir() / "session.session"
        )
        if not session_path:
            self._set_logged_in(False, show_login=True)
            return

        # Check if session file exists
        session_file = Path(session_path)
        if not session_file.exists():
            self._set_logged_in(False, show_login=True)
            return

        # If we got here, we have credentials and a session file
        # Validate the session immediately
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(self._validate_session_async())
            else:
                loop.run_until_complete(self._validate_session_async())
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(self._validate_session_async())
            loop.close()

    async def _validate_session_async(self):
        """Asynchronously validate the Telegram session."""
        try:
            # First ensure we have valid API credentials
            if not (self.api_id_edit.text() and self.api_hash_edit.text()):
                self._set_logged_in(False, show_login=True)
                return

            # Initialize or update the Telegram auth instance
            self._update_telegram_auth()
            telegram_auth = self.telegram_auth
            if not telegram_auth:
                self._set_logged_in(False, show_login=True)
                return

            # Try to connect and validate the session
            try:
                await telegram_auth.initialize()
                if not telegram_auth.client:
                    self._set_logged_in(False, show_login=True)
                    return
                is_valid = await telegram_auth.client.is_user_authorized()

                # Update UI based on validation result
                if is_valid:
                    # Successfully validated session
                    self._set_logged_in(True, skip_validation=True)
                else:
                    # Session exists but is not authorized - show login
                    self._set_logged_in(False, show_login=True)

            except Exception as auth_error:
                logging.error(f"Session validation error: {auth_error}")
                # If we can't validate (e.g., network issue), keep current UI state
                # but show an error message
                self.status_label.setText(
                    f"Error validating session: {str(auth_error)}\n"
                    "Please check your connection and try again."
                )
            finally:
                # Always close the Telegram client to unlock the session file
                await telegram_auth.close()

        except Exception as e:
            logging.error(f"Unexpected error during session validation: {e}")
            # On any unexpected error, show login form
            self._set_logged_in(False, show_login=True)

    def _save_api_credentials(self):
        """Save API credentials to config."""
        api_id = self.api_id_edit.text().strip()
        api_hash = self.api_hash_edit.text().strip()

        if not api_id or not api_hash:
            QMessageBox.warning(self, "Error", "Please enter both API ID and API Hash.")
            return

        try:
            # Validate API ID is a number
            int(api_id)
        except ValueError:
            QMessageBox.warning(self, "Error", "API ID must be a number.")
            return

        # Save to config
        self.config.set("settings.api_id", api_id)
        self.config.set("settings.api_hash", api_hash)
        self.config.save()

        # Update the Telegram auth instance
        self._update_telegram_auth()

        QMessageBox.information(self, "Success", "API credentials saved successfully!")

        # Emit signal
        self.api_credentials_saved.emit({"api_id": api_id, "api_hash": api_hash})

    def _toggle_password_visibility(self, checked: bool):
        """Toggle password visibility.

        Args:
            checked: Whether to show the password
        """
        if checked:
            self.api_hash_edit.setEchoMode(QLineEdit.Normal)
            self.show_password_btn.setIcon(QIcon.fromTheme("visibility-off"))
        else:
            self.api_hash_edit.setEchoMode(QLineEdit.Password)
            self.show_password_btn.setIcon(QIcon.fromTheme("visibility"))

    def _update_login_button_state(self):
        """Update the state of the login button based on input."""
        phone = self.phone_edit.text().strip()
        code = self.code_edit.text().strip()

        # Enable/disable get code button based on phone number
        self.get_code_btn.setEnabled(bool(phone))

        # Enable login button if we have both phone and code, regardless of password
        self.login_btn.setEnabled(bool(phone) and bool(code))

    def _update_telegram_auth(self):
        """Update the Telegram auth instance with current credentials."""
        api_id = self.api_id_edit.text().strip()
        api_hash = self.api_hash_edit.text().strip()

        if not api_id or not api_hash:
            return

        # Create or update the Telegram auth instance
        session_path = Path(self.config.get("session_path", ""))
        if not session_path:
            from telegram_download_chat.paths import get_app_dir

            session_path = get_app_dir() / "session.session"
            session_path.parent.mkdir(parents=True, exist_ok=True)
            self.config.set("session_path", str(session_path))

        proxy_url = self.config.get("settings.proxy_url") or None
        self.telegram_auth = TelegramAuth(
            api_id=int(api_id),
            api_hash=api_hash,
            session_path=session_path,
            proxy_url=proxy_url,
        )

    async def _request_code_async(self, phone):
        """Send the code request to Telegram using TelegramChatDownloader.

        This method handles the entire code request flow including validation,
        error handling, and UI updates.
        """
        logging.debug("Starting _request_code_async method")

        # Get credentials and phone number
        api_id = self.api_id_edit.text().strip()
        api_hash = self.api_hash_edit.text().strip()

        logging.debug(
            f"Using API ID: {api_id}, API Hash: {'*' * 8 + api_hash[-4:] if api_hash else 'None'}"
        )

        try:
            # Validate inputs
            if not all([api_id, api_hash]):
                error_msg = "API ID and API Hash are required"
                logging.error(error_msg)
                raise ValueError(error_msg)
            if not phone:
                error_msg = "Phone number is required"
                logging.error(error_msg)
                raise ValueError(error_msg)

            logging.debug("Creating TelegramChatDownloader instance")
            try:
                self.downloader = TelegramChatDownloader()
                logging.debug("TelegramChatDownloader instance created successfully")
            except Exception as e:
                error_msg = f"Failed to create TelegramChatDownloader: {str(e)}"
                logging.error(error_msg, exc_info=True)
                raise

            logging.debug("Initiating Telegram connection...")
            try:
                # Store the phone_code_hash from the downloader's client
                await self.downloader.connect(phone)
                # Get the phone_code_hash from the downloader's client
                if hasattr(self.downloader, "client") and hasattr(
                    self.downloader.client, "phone_code_hash"
                ):
                    self.phone_code_hash = self.downloader.client.phone_code_hash
                else:
                    self.phone_code_hash = getattr(
                        self.downloader, "phone_code_hash", None
                    )

                if not self.phone_code_hash:
                    logging.warning("No phone_code_hash received from downloader")
                else:
                    logging.info(
                        f"Successfully connected to Telegram, phone_code_hash: {self.phone_code_hash}"
                    )
            except Exception as e:
                error_msg = f"Failed to connect to Telegram: {str(e)}"
                logging.error(error_msg, exc_info=True)
                raise

            # Save phone number to config
            try:
                self.config.set("settings.phone", phone)
                self.config.save()
                logging.debug(f"Saved phone number to config: {phone}")
            except Exception as e:
                error_msg = f"Failed to save phone number to config: {str(e)}"
                logging.error(error_msg, exc_info=True)
                # Don't raise, as this isn't critical for the login flow

            logging.info("Verification code request completed successfully")
            logging.info(f"Successfully requested verification code for {phone}")
            return True

        except Exception as e:
            logging.error(f"Error in _request_code_async: {str(e)}", exc_info=True)
            # Re-raise the exception to be handled by the done callback
            raise
        finally:
            downloader = getattr(self, "downloader", None)
            if downloader is not None:
                try:
                    await downloader.close()
                finally:
                    self.downloader = None

    def _on_qr_login_done(self, succeeded: bool, message: str):
        """Finish a QR login on the UI thread (widgets are not thread-safe)."""
        self.session_manager.finish_qr_login(succeeded, message)

    def _request_code(self):
        """Request a login code from Telegram."""
        logging.debug("Get Code button clicked")
        try:
            # Get phone number and validate
            phone = self.phone_edit.text().strip()
            if not phone:
                error_msg = "Phone number is empty"
                logging.warning(error_msg)
                QMessageBox.warning(
                    self, "Error", "Please enter your phone number first."
                )
                return

            logging.debug(f"Starting code request for phone: {phone}")

            # Disable UI elements during code request
            self.phone_edit.setEnabled(False)
            self.code_edit.clear()
            self.login_btn.setEnabled(False)
            self.get_code_btn.setEnabled(False)
            self.get_code_btn.setText("Sending...")

            # Show loading state
            status_msg = f"Sending verification code to {phone}..."
            logging.debug(status_msg)
            if hasattr(self, "log_view"):
                self.log_view.append(status_msg)

            # Create a new task in the default executor to run the async code
            def run_async():
                try:
                    asyncio.run(
                        asyncio.wait_for(self._request_code_async(phone), timeout=60)
                    )
                    self.code_request_done.emit(phone)
                except Exception as e:
                    logging.error(f"Error in run_async: {e}", exc_info=True)
                    self.code_request_error.emit(str(e))

            # Start the async task in a separate thread
            import threading

            thread = threading.Thread(target=run_async, daemon=True)
            thread.start()
        except Exception as e:
            error_msg = f"Failed to start code request: {str(e)}"
            logging.error(error_msg, exc_info=True)
            if hasattr(self, "log_view"):
                self.log_view.append(error_msg)
            QMessageBox.critical(self, "Error", error_msg)
            # Reset UI on error
            self.phone_edit.setEnabled(True)
            self.get_code_btn.setEnabled(True)
            self.get_code_btn.setText("Get Code")

    def _on_code_error(self, error_msg):
        """Handle errors during code request.

        Args:
            error_msg: Error message to display
        """
        logging.error(f"Code request error: {error_msg}")
        if hasattr(self, "log_view"):
            self.log_view.append(f"Error: {error_msg}")

        # Re-enable UI elements
        self.phone_edit.setEnabled(True)
        self.get_code_btn.setEnabled(True)
        self.get_code_btn.setText("Get Code")

        # Show error message
        QMessageBox.critical(
            self, "Error", f"Failed to request verification code: {error_msg}"
        )

    def _on_code_request_done(self, phone: str) -> None:
        """Handle completion of the code request.

        Args:
            phone: The phone number the code was sent to
        """
        try:
            # Update UI first to show success state
            success_msg = (
                f"Verification code sent to {phone}. It usually arrives in the "
                '"Telegram" chat of an app where you are logged in.\n\n'
                'If it does not arrive, use "Log in with QR code" instead.'
            )
            if hasattr(self, "log_view"):
                self.log_view.append(success_msg)
            logging.info(success_msg)

            # Update UI
            self.code_edit.setFocus()
            self.phone_edit.setEnabled(True)
            self.get_code_btn.setEnabled(True)
            self.get_code_btn.setText("Get Code")
            self.login_btn.setEnabled(True)
            self.get_code_btn.setText("Resend Code")

            # Save phone number
            self.config.set("settings.phone", phone)
            self.config.save()

            # Show success message
            QMessageBox.information(self, "Code Sent", success_msg)

        except asyncio.CancelledError:
            self.log_view.append("Code request was cancelled")

        except TelegramAuthError as e:
            error_msg = f"Failed to send code: {str(e)}"
            self.log_view.append(error_msg)
            QMessageBox.critical(self, "Error", error_msg)

        except Exception as e:
            error_msg = f"Unexpected error: {str(e)}"
            self.log_view.append(error_msg)
            QMessageBox.critical(
                self, "Error", f"An unexpected error occurred: {str(e)}"
            )

        finally:
            # Always re-enable UI elements
            self.phone_edit.setEnabled(True)
            self.get_code_btn.setEnabled(True)
            self.get_code_btn.setText("Get Code")

    def _handle_async_exception(self, task):
        """Handle exceptions from async tasks."""
        try:
            # This will re-raise any exception that occurred in the task
            task.result()
        except Exception as e:
            logging.error(f"Error in async task: {e}")
            # Show error in the UI
            QMessageBox.critical(self, "Error", f"An error occurred: {str(e)}")

    def _check_for_updates(self):
        """Check GitHub for a newer release in a background thread.

        The button is intentionally left enabled so it can be clicked again.
        """
        self.update_status_label.setText("Checking for updates...")

        self._update_request_id += 1
        request_id = self._update_request_id

        def run_check():
            try:
                result = update_checker.check_for_update()
            except Exception as exc:  # pragma: no cover - defensive
                logging.error(f"Update check failed: {exc}", exc_info=True)
                result = {
                    "current": update_checker.get_current_version(),
                    "latest": None,
                    "update_available": False,
                    "download_url": None,
                    "error": str(exc),
                }
            self.update_check_done.emit(request_id, result)

        thread = threading.Thread(target=run_check, daemon=True)
        thread.start()

    def _on_update_check_done(self, request_id: int, result: dict):
        """Handle the result of an update check (runs on the GUI thread)."""
        # Drop results from a superseded check so a slow/stale response can't
        # clobber the state set by a newer one.
        if request_id != self._update_request_id:
            return
        self._apply_update_check_result(result)

    def _apply_update_check_result(self, result: dict):
        """Update the UI to reflect an update-check result.

        When an update is available the "Check updates" button is replaced with
        a "Download" button; otherwise "Check updates" stays visible (and
        clickable) so the user can re-check.
        """
        error = result.get("error")
        latest = result.get("latest")
        current = result.get("current") or update_checker.get_current_version()
        update_available = bool(result.get("update_available"))

        if error:
            self.update_status_label.setText(f"Update check failed: {error}")
            self._update_download_url = None
            self.download_update_btn.setVisible(False)
            self.check_updates_btn.setVisible(True)
            return

        if update_available and latest:
            install_dir = app_updater.find_app_install_dir()
            if install_dir is not None:
                # Two-part embeddable install: apply the tiny app-<version>.zip
                # in place ("Update now") instead of opening the browser.
                self._in_app_update = True
                self._update_app_url = update_checker.get_app_update_url(latest)
                self._update_download_url = None
                self.download_update_btn.setText("Update now")
            else:
                # download_url is a Windows installer asset; only follow it on
                # Windows. Other platforms open the releases page in the browser.
                self._in_app_update = False
                self._update_app_url = None
                if update_checker.is_windows():
                    self._update_download_url = (
                        result.get("download_url")
                        or update_checker.get_releases_page_url()
                    )
                else:
                    self._update_download_url = update_checker.get_releases_page_url()
                self.download_update_btn.setText("Download")
            self.update_status_label.setText(
                f"Update available: {latest} (current: {current})"
            )
            self.check_updates_btn.setVisible(False)
            self.download_update_btn.setVisible(True)
        else:
            self._in_app_update = False
            self._update_app_url = None
            self._update_download_url = None
            shown = latest or current
            self.update_status_label.setText(f"You're up to date (latest: {shown})")
            self.download_update_btn.setVisible(False)
            self.check_updates_btn.setVisible(True)

    def _download_update(self):
        """Handle the update button: in-app install (embeddable) or browser."""
        if self._in_app_update:
            self._install_app_update()
        else:
            self._open_download_url()

    def _open_download_url(self):
        """Open the available update build in the browser."""
        # URL was resolved in _apply_update_check_result (Windows installer
        # asset on Windows, releases page elsewhere).
        url = self._update_download_url or update_checker.get_releases_page_url()
        # QDesktopServices.openUrl reports failure by returning False (no
        # desktop URL handler), not by raising, so fall back on a falsy return
        # as well as on an exception.
        try:
            opened = QDesktopServices.openUrl(QUrl(url))
        except Exception:  # pragma: no cover - fallback
            opened = False
        if not opened:
            webbrowser.open(url)

    def _install_app_update(self):
        """Download and apply the app-<version>.zip in a background thread."""
        url = self._update_app_url
        if not url:  # pragma: no cover - defensive
            return
        self.download_update_btn.setEnabled(False)
        self.update_status_label.setText("Downloading update...")

        self._update_install_id += 1
        request_id = self._update_install_id

        def run_install():
            try:
                version = app_updater.perform_app_update(url)
                result = {"version": version, "error": None}
            except Exception as exc:  # pragma: no cover - defensive
                logging.error(f"In-app update failed: {exc}", exc_info=True)
                result = {"version": None, "error": str(exc)}
            self.update_install_done.emit(request_id, result)

        threading.Thread(target=run_install, daemon=True).start()

    def _on_update_install_done(self, request_id: int, result: dict):
        """Handle completion of an in-app update install (on the GUI thread)."""
        if request_id != self._update_install_id:
            return
        self.download_update_btn.setEnabled(True)
        error = result.get("error")
        if error:
            self.update_status_label.setText(f"Update failed: {error}")
            QMessageBox.critical(self, "Update failed", error)
            return

        version = result.get("version")
        self.update_status_label.setText(f"Updated to {version}. Restart to apply.")
        self.download_update_btn.setVisible(False)
        choice = QMessageBox.question(
            self,
            "Update installed",
            f"Version {version} installed. Restart now to apply?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if choice == QMessageBox.Yes:
            self._restart_application()

    def _restart_application(self):
        """Relaunch the GUI (a fresh process picks up the swapped app/ code)."""
        from PySide6.QtCore import QProcess
        from PySide6.QtWidgets import QApplication

        # sys.executable is the embeddable python; -m loads the new app code.
        QProcess.startDetached(sys.executable, ["-m", "telegram_download_chat", "gui"])
        QApplication.quit()

    def _set_logged_in(
        self, logged_in: bool, skip_validation: bool = False, show_login: bool = False
    ):
        """Update the UI based on login state.

        Args:
            logged_in: Whether the user is currently logged in
            skip_validation: If True, skip session validation
            show_login: If True, force show the login UI
        """
        # Tell the rest of the window, so a download is not started without a
        # session: the startup validation path never emitted this before. The
        # state is also stored, because the first emit happens while the tab is
        # being constructed, before MainWindow connects to the signal.
        self.is_logged_in = bool(logged_in) and not show_login
        self.auth_state_changed.emit(self.is_logged_in)

        # Force show login UI if requested
        if show_login:
            self.login_group.setVisible(True)
            self.logged_in_group.setVisible(False)

            # Enable all login-related fields
            self.phone_edit.setEnabled(True)
            self.code_edit.setEnabled(True)
            self.password_edit.setEnabled(True)
            self.get_code_btn.setEnabled(True)
            self.qr_login_btn.setEnabled(True)
            self.login_btn.setEnabled(False)  # Will be enabled when code is entered

            # Clear any sensitive data
            self.code_edit.clear()
            self.password_edit.clear()
            self.status_label.setText("Please log in to Telegram")
            return

        # Handle normal login state
        self.login_group.setVisible(not logged_in)
        self.logged_in_group.setVisible(logged_in)

        if logged_in:
            # Clear sensitive fields
            self.code_edit.clear()
            self.password_edit.clear()

            # Get session info
            phone = self.phone_edit.text().strip() or self.config.get(
                "settings.phone", ""
            )
            session_path = self.config.get(
                "session_path", get_app_dir() / "session.session"
            )
            session_name = (
                Path(session_path).name if session_path else "Unknown session"
            )

            # Show loading state while validating
            if not skip_validation:
                self.status_label.setText("Validating session...")
                self.logout_btn.setEnabled(False)
                return

            # Update status with session info
            self.status_label.setText(
                f"You are logged in as {phone or 'Unknown'}\n"
                f"Session: {session_name}"
            )
            self.logout_btn.setEnabled(True)

            # Save session path if available
            if (
                not session_path
                and hasattr(self, "telegram_auth")
                and self.telegram_auth
            ):
                self.config.set("session_path", self.telegram_auth.session_path)
                self.config.save()
        else:
            # Clear session data on logout
            if hasattr(self, "telegram_auth") and self.telegram_auth:
                self.telegram_auth = None
            self.status_label.setText("Not logged in")
            self.logout_btn.setEnabled(False)
