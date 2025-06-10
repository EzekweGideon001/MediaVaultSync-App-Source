import os
import sys
import time
import datetime
import requests
import certifi
import http.client
import threading
import queue
import customtkinter as ctk
from tkinter import messagebox, scrolledtext, filedialog
from tkinter import font as tkFont # Alias to avoid conflict with ctk.CTkFont
import configparser # For configuration file management
import logging # For robust logging
from watchdog.observers import Observer # For file system monitoring
from watchdog.events import FileSystemEventHandler # For handling file system events

# --- Copyright Notice ---
# Copyright (c) 2025 | Ezekwe Somtochukwu Gideon. All Rights Reserved.
# Unauthorized copying, distribution, or reverse engineering of this file,
# via any medium, is strictly prohibited.

# --- Configuration of File Path ---
# Determine the base path for config and log files, crucial for packaged apps

if getattr(sys, 'frozen', False):
    # Running in a PyInstaller bundle (e.g., as an .exe)
    APPLICATION_PATH = os.path.dirname(sys.executable)
else:
    # Running in a normal Python environment (e.g., using 'python your_script.py')
    APPLICATION_PATH = os.path.dirname(os.path.abspath(__file__))

# Define your config and log file paths relative to the application's base path
CONFIG_FILE = os.path.join(APPLICATION_PATH, "config.ini")
LOG_FILE = os.path.join(APPLICATION_PATH, "sent_files.txt") # Log for sent files, distinct from app_log.log
APP_LOG_FILE = os.path.join(APPLICATION_PATH, "app_log.log") # Log
for _file in [LOG_FILE, APP_LOG_FILE]:
    if not os.path.exists(_file):
        try:
            with open(_file, 'w') as f:
                f.write("") # Create an empty file
        except Exception as e:
            # Log to console if logger isn't ready yet, or simply pass
            print(f"Warning: Could not create log file {_file}: {e}")
            pass

MAX_FILE_SIZE = 1000 * 1024 * 1024  # 1GB

# --- Global Variables for GUI and Monitoring ---
app_instance = None # To hold the main application instance
observer = None # Watchdog observer instance
stop_event = threading.Event() # Event to signal threads to stop

# --- Logging Setup ---
# Custom handler to send log messages to the GUI's scrolled text widget
class GUILogHandler(logging.Handler):
    def __init__(self, log_queue): 
        super().__init__()
        self.log_queue = log_queue

    def emit(self, record):
        log_entry = self.format(record)
        self.log_queue.put(log_entry + '\n') # Add newline for display

log_queue = queue.Queue() # Thread-safe queue for logging messages to the GUI
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO) # Set default logging level

# File handler for general application logs
file_handler = logging.FileHandler(APP_LOG_FILE)
file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
logger.addHandler(file_handler)

# GUI handler for displaying logs in the app
gui_handler = GUILogHandler(log_queue)
gui_handler.setFormatter(logging.Formatter('%(message)s')) # Removed %(levelname)s for cleaner GUI logs
logger.addHandler(gui_handler)

# --- Configuration Management ---
def load_config():
    config = configparser.ConfigParser()
    config_exists = os.path.exists(CONFIG_FILE)

    if config_exists:
        config.read(CONFIG_FILE)
    else:
        logger.info(f"Creating default {CONFIG_FILE} as it does not exist.")
        config['SETTINGS'] = {
            'main_path': 'C:\\Users\\User\\Desktop\\Media-Team-Backup',
            'bot_token': 'YOUR_BOT_TOKEN_HERE',
            'password': '00000000', # Default password
            'eula_accepted': 'False' # Setting for EULA state
        }
        config['CHANNELS'] = {
            'mass_schedules': '-100YOUR_CHANNEL_ID_1',
            'media': '-100YOUR_CHANNEL_ID_2',
            'readings_and_announcements': '-100YOUR_CHANNEL_ID_3',
            'songs': '-100YOUR_CHANNEL_ID_4'
        }
        with open(CONFIG_FILE, 'w') as f:
            config.write(f)
        logger.warning(f"🚨 Initial setup: Default password is '{config['SETTINGS']['password']}'. Please change it in Settings! 🚨")


    # Ensure sections exist even if they were empty in existing config
    if 'SETTINGS' not in config:
        config['SETTINGS'] = {}
    if 'CHANNELS' not in config:
        config['CHANNELS'] = {}
    
    # Ensure eula_accepted is always present in settings
    if 'eula_accepted' not in config['SETTINGS']:
        config['SETTINGS']['eula_accepted'] = 'False'
    
    # Ensure password is always present in settings
    if 'password' not in config['SETTINGS']:
        config['SETTINGS']['password'] = '00000000' # Add if somehow missing from an old config

    return config

def save_config(config):
    with open(CONFIG_FILE, 'w') as f:
        config.write(f)
    logger.info(f"Configuration saved to {CONFIG_FILE}.")

# Load config at startup
app_config = load_config()

# --- Backend Functions (Modified to integrate with GUI and config) ---

def get_current_settings():
    main_path = app_config.get('SETTINGS', 'main_path', fallback='')
    bot_token = app_config.get('SETTINGS', 'bot_token', fallback='')
    correct_password = app_config.get('SETTINGS', 'password', fallback='')
    eula_accepted = app_config.getboolean('SETTINGS', 'eula_accepted', fallback=False) # Get as boolean

    folder_channel_map = {}

    # Build folder_channel_map carefully, ensuring main_path is considered
    current_main_path = app_config.get('SETTINGS', 'main_path', fallback='')
    if current_main_path:
        for folder_name, channel_id in app_config.items('CHANNELS'):
            full_path = os.path.join(current_main_path, folder_name)
            # Only include if path exists OR if it's a new entry (not yet created on disk)
            # This allows configuration of paths that don't yet exist
            folder_channel_map[full_path] = channel_id

    return main_path, bot_token, correct_password, folder_channel_map, eula_accepted

def is_file_sent(file_path):
    """Checks if the file has already been logged as sent by looking for its filename
       and a plausible file type in the sent_files.txt.
       It's robust enough to find
       entries that might be missing their file type prefix in older logs."""
    filename = os.path.basename(file_path)

    # Predict the file_type that log_entry would generate for this file
    ext = os.path.splitext(file_path)[1].lower()

    predicted_file_type = "FILE" # Default generic type

    if ext in [".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"]:
        predicted_file_type = "IMAGE"
    elif ext in [".mp4", ".mov", ".mkv", ".avi", ".webm"]:
        predicted_file_type = "VIDEO"
    elif ext in [".mp3", ".wav", ".aac", ".flac"]:
        predicted_file_type = "SONG"
    elif ext in [".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".rtf", ".epub", ".ewsx"]:
        parent_folder_name = os.path.basename(os.path.dirname(file_path)).upper()
        if "MASS" in parent_folder_name:
            predicted_file_type = "MASS_SCHEDULE"
        elif "READINGS" in parent_folder_name or "ANNOUNCEMENTS" in parent_folder_name:
            predicted_file_type = "READINGS_AND_ANNOUNCEMENTS"
        elif "SONGS" in parent_folder_name:
            predicted_file_type = "SONG"
        else:
            predicted_file_type = "DOCUMENT"

    try:
        with open(LOG_FILE, "r") as f:
            for line in f:
                # --- Robust Search Logic ---
                # 1. Try to find an exact match including the predicted file type prefix
                if line.strip().startswith(f"{predicted_file_type}:") and filename in line:
                    return True
                # 2. Fallback: If exact match not found, check if the filename exists anywhere on the line.
                # This catches older log entries that might be missing the type prefix.
                elif filename in line and f"--- Uploads for" not in line: # Exclude header lines
                     # Add a very basic check to see if it looks like a file entry (contains " at ")
                     if " at " in line and len(line.split(" at ")[0]) > 0:
                         return True
        return False # File not found in log
    except FileNotFoundError:
        return False # Log file doesn't exist yet


def log_entry(file_path, username):
    """Logs each successful file upload entry with timestamp and derived type.
       Ensures new entries are always appended at the very end of the file,
       adding a date header if it doesn't exist for the current day."""

    timestamp = datetime.datetime.now().strftime("%#I:%M")
    filename = os.path.basename(file_path)
    ext = os.path.splitext(file_path)[1].lower()

    file_type = "FILE" # Default generic type

    if ext in [".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"]:
        file_type = "IMAGE"
    elif ext in [".mp4", ".mov", ".mkv", ".avi", ".webm"]:
        file_type = "VIDEO"
    elif ext in [".mp3", ".wav", ".aac", ".flac"]:
        file_type = "SONG"
    elif ext in [".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".rtf", ".epub", ".ewsx"]:
        parent_folder_name = os.path.basename(os.path.dirname(file_path)).upper()
        if "MASS" in parent_folder_name:
            file_type = "MASS_SCHEDULE"
        elif "READINGS" in parent_folder_name or "ANNOUNCEMENTS" in parent_folder_name:
            file_type = "READINGS_AND_ANNOUNCEMENTS"
        elif "SONGS" in parent_folder_name:
            file_type = "SONG"
        else:
            file_type = "DOCUMENT"

    log_line_to_write = f"{file_type}: {filename} at {timestamp}\n"

    try:
        current_date_header = f"--- Uploads for {datetime.date.today().strftime('%A, %Y-%m-%d')} by {username} ---"

        header_exists = False
        # Check if the header exists by reading only the end of the file
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 0:
            with open(LOG_FILE, "rb") as f: # Use binary mode for seeking from end
                f.seek(0, os.SEEK_END) # Go to end of file
                file_size = f.tell()

                # Read the last 4KB (or less if file is smaller) to find the header
                # Headers for the current day should be at the end.
                read_bytes = min(file_size, 4096)
                f.seek(file_size - read_bytes, os.SEEK_SET)
                tail_content = f.read().decode('utf-8', errors='ignore') # Decode to string

                if current_date_header in tail_content:
                    header_exists = True

        # Append header if it doesn't exist for today
        if not header_exists:
            # Add a separator newline if the file is not empty
            separator = "\n\n" if os.path.getsize(LOG_FILE) > 0 else ""
            with open(LOG_FILE, "a") as f:
                f.write(f"{separator}{current_date_header}\n")

        # Always append the log line
        with open(LOG_FILE, "a") as f:
            f.write(log_line_to_write)

    except Exception as e:
        logger.error(f"❌ Error writing to log file {LOG_FILE}: {e}")


def test_ssl_connection():
    """Test to confirm SSL connection works, logging to GUI."""
    logger.info("⏳ Running an SSL test...")
    try:
        conn = http.client.HTTPSConnection("api.telegram.org", timeout=10)
        conn.request("HEAD", "/")
        res = conn.getresponse()
        logger.info(f"🔐 SSL Test Passed — {res.status} {res.reason}")
    except Exception as e:
        logger.error(f"🚫 SSL Test Failed: {e}")

def send_file_to_telegram(file_path, channel_id, username):
    """Sends file to Telegram based on extension, with SSL verification."""
    if os.path.getsize(file_path) > MAX_FILE_SIZE:
        logger.warning(f"⚠ Sorry {username}, this file is too large to upload: {os.path.basename(file_path)}")
        return

    ext = os.path.splitext(file_path)[1].lower()
    filename = os.path.basename(file_path)
    bot_token_val = app_config.get('SETTINGS', 'bot_token', fallback='')

    if not bot_token_val or bot_token_val == "YOUR_BOT_TOKEN_HERE":
        logger.error("❌ Telegram Bot Token is not configured. Cannot upload file.")
        return

    if ext in [".jpg", ".jpeg", ".png", ".webp"]:
        url = f"https://api.telegram.org/bot{bot_token_val}/sendPhoto"
        file_key = "photo"
    elif ext in [".mp4", ".mov", ".mkv"]:
        url = f"https://api.telegram.org/bot{bot_token_val}/sendVideo"
        file_key = "video"
    else:
        url = f"https://api.telegram.org/bot{bot_token_val}/sendDocument"
        file_key = "document"

    with open(file_path, "rb") as file:
        try:
            response = requests.post(
                url,
                data={"chat_id": channel_id},
                files={file_key: file},
                timeout=600,
                verify=certifi.where()
            )
        except requests.exceptions.SSLError as ssl_err:
            logger.error(f"❌ Oh no! You came across an SSL error while uploading {filename}: {ssl_err}")
            logger.warning("💡 You can try running from a different network (VPN or hotspot).")
            return
        except requests.exceptions.RequestException as e:
            logger.error(f"❌ Upload failed for {filename} (exception): {e}")
            return

    if response.status_code == 200:
        logger.info(f"✅ Successfully uploaded: {filename}")
        log_entry(file_path, username)
    else:
        logger.error(f"❌ Failed to upload {filename}: {response.text}")


class FileHandler(FileSystemEventHandler):
    def __init__(self, username): 
        super().__init__()
        self.username = username

    def on_created(self, event):
        if not event.is_directory:
            file_path = event.src_path
            time.sleep(1) # Give the file system a moment to finish writing the file

            _, _, _, folder_channel_map, _ = get_current_settings() # Get updated settings including EULA status

            for folder, channel_id in folder_channel_map.items():
                # Check if the created file is within any of the monitored folders
                if os.path.commonpath([file_path, folder]) == folder:
                    if not is_file_sent(file_path): # Check if this exact file path has been logged
                        logger.info(f"📥 Detected new file: {os.path.basename(file_path)} — Attempting upload.")
                        threading.Thread(target=send_file_to_telegram,
                                         args=(file_path, channel_id, self.username)).start()
                    else:
                        logger.info(f"ℹ File already sent: {os.path.basename(file_path)}")
                    break # Stop after finding the first matching monitored folder

def start_monitoring(username):
    """Starts the watchdog observer in a separate thread."""
    global observer, stop_event
    logger.info("📡 Starting monitoring...")

    main_path, bot_token_val, _, folder_channel_map, _ = get_current_settings()

    # Pre-flight checks
    if not bot_token_val or bot_token_val == "YOUR_BOT_TOKEN_HERE":
        logger.error("🚫 Monitoring cannot start: Telegram Bot Token is not configured. Please go to Settings.")
        if app_instance: # Check if app_instance exists before showing messagebox
            app_instance.after(0, lambda: messagebox.showerror("Configuration Error", "Telegram Bot Token is not configured. Please go to Settings and enter your token."))
        return
    if not main_path or not os.path.isdir(main_path):
        logger.error(f"🚫 Monitoring cannot start: Main Path '{main_path}' is not configured or does not exist. Please go to Settings.")
        if app_instance:
            app_instance.after(0, lambda: messagebox.showerror("Configuration Error", f"Main Backup Path '{main_path}' is not configured or does not exist. Please go to Settings and select a valid path."))
        return

    # Check if any valid folders to monitor exist
    can_monitor_anything = False
    # Check explicitly if main_path itself is a directory and could be monitored non-recursively
    if os.path.isdir(main_path):
        can_monitor_anything = True

    for folder_abs_path in folder_channel_map.keys():
        if os.path.isdir(folder_abs_path):
            can_monitor_anything = True
            break

    if not can_monitor_anything:
        logger.warning("⚠ No valid specific subfolders configured for monitoring and main path is not a directory. Only files directly in the main path will be considered.")
        # If main path itself is not a directory, we really have nothing to monitor
        if not os.path.isdir(main_path):
             logger.error("❌ No valid folders or main path to monitor based on current configuration.")
             if app_instance:
                 app_instance.after(0, lambda:
                 messagebox.showerror("Configuration Error", "No valid folders or main path to monitor based on current configuration. Please configure settings."))
             return


    # Clear stop event for a new monitoring session
    stop_event.clear()

    # Process existing files in a thread to avoid blocking GUI
    logger.info("🔍 Scanning existing files...")
    threading.Thread(target=process_existing_files, args=(username,)).start()

    observer = Observer()
    event_handler = FileHandler(username)

    monitored_any_path = False
    for folder_abs_path, _ in folder_channel_map.items():
        if not os.path.exists(folder_abs_path):
            logger.warning(f"⚠ Warning: I can't find this folder: {folder_abs_path}. Skipping monitoring...")
            continue
        observer.schedule(event_handler, folder_abs_path, recursive=True)
        logger.info(f"📂 Monitoring: {folder_abs_path}")
        monitored_any_path = True

    # Monitor the main path itself non-recursively if it hasn't been covered by subfolders, and it exists
    if os.path.isdir(main_path) and not monitored_any_path: # simplified condition: if main_path is the only thing to monitor
         observer.schedule(event_handler, main_path, recursive=False) # Only files directly in main_path
         logger.info(f"📂 Monitoring (non-recursive): {main_path}")
         monitored_any_path = True


    if not monitored_any_path:
        logger.error("❌ No valid folders to monitor based on current configuration.")
        if app_instance:
             app_instance.after(0, lambda: messagebox.showerror("Monitoring Error", "No valid folders were found to monitor. Please check your settings."))
        return

    observer.start()
    logger.info("\n👀 Observer started. Waiting for file changes.")

    # Keep the observer thread alive until stop_event is set
    try:
        while not stop_event.is_set():
            time.sleep(1)
    except KeyboardInterrupt: # This block is mostly for console-run testing, less for GUI
        logger.info("🛑 Observer received KeyboardInterrupt (ignoring in GUI context).")
    finally:
        if observer and observer.is_alive():
            observer.stop()
            observer.join(timeout=5) # Wait for thread to finish
            if observer.is_alive():
                logger.warning("⚠ Observer thread did not stop gracefully.")
            else:
                logger.info("🛑 Monitoring stopped.")
        else:
            logger.info("🛑 No active observer to stop.")

def process_existing_files(username):
    """Processes all existing files in the folders at startup, in a thread."""
    main_path, _, _, folder_channel_map, _ = get_current_settings()

    for base_folder, channel_id in folder_channel_map.items():
        if not os.path.exists(base_folder):
            logger.warning(f"⚠ Warning: I can't find this folder: {base_folder}. Skipping processing existing files in it.")
            continue

        for root, _, files in os.walk(base_folder):
            for file in files:
                file_path = os.path.join(root, file)
                if not stop_event.is_set(): # Check stop event before processing each file
                    if not is_file_sent(file_path): # Check if this exact file path has been logged
                        logger.info(f"📦 Found existing file: {file} in {root} — Attempting upload.")
                        send_file_to_telegram(file_path, channel_id, username)
                else:
                    logger.info(f"🛑 Stopping existing file scan due to user request.")
                    return # Exit the function if stop event is set


# --- GUI Application Classes ---

# --- EULA Wizard Class ---
class EULAWizard(ctk.CTkToplevel):
    def __init__(self, master, on_eula_accepted, on_eula_declined, default_font, large_font):
        super().__init__(master)
        self.master = master
        self.on_eula_accepted = on_eula_accepted
        self.on_eula_declined = on_eula_declined
        self.default_font = default_font
        self.large_font = large_font

        self.title("End-User License Agreement")
        self.geometry("800x600")
        self.transient(master) # Make it appear on top of the main window
        self.grab_set() # Modal window - block interaction with master

        self.protocol("WM_DELETE_WINDOW", self.on_closing) # Handle close button

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=0) # Title
        self.grid_rowconfigure(1, weight=1) # Text area
        self.grid_rowconfigure(2, weight=0) # Buttons

        ctk.CTkLabel(self, text="End-User License Agreement", font=self.large_font).grid(row=0, column=0, pady=10)

        # ScrolledText for EULA content
        self.eula_text_widget = scrolledtext.ScrolledText(self, wrap=ctk.WORD, state="normal",
                                                          bg=self._get_appearance_mode_color("text_bg"),
                                                          fg=self._get_appearance_mode_color("text_fg"),
                                                          font=tkFont.Font(family=("Segoe UI", "Segoe UI Emoji"), size=12))
        self.eula_text_widget.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")
        self.eula_text_widget.insert(ctk.END, self._get_eula_content())
        self.eula_text_widget.configure(state="disabled")

        # Buttons frame
        self.button_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.button_frame.grid(row=2, column=0, padx=20, pady=10, sticky="ew")
        self.button_frame.grid_columnconfigure((0, 1), weight=1)

        self.accept_button = ctk.CTkButton(self.button_frame, text="Accept", command=self._accept_eula, font=self.default_font)
        self.accept_button.grid(row=0, column=0, padx=10, pady=5, sticky="ew")

        self.decline_button = ctk.CTkButton(self.button_frame, text="Decline", command=self._decline_eula, font=self.default_font)
        self.decline_button.grid(row=0, column=1, padx=10, pady=5, sticky="ew")

    def _get_appearance_mode_color(self, element):
        # Helper to get colors based on current theme for ScrolledText
        if ctk.get_appearance_mode() == "Dark":
            colors = {
                "text_bg": "#242424", # Dark background for scrolled text
                "text_fg": "#EAEAEA"  # Light foreground for text
            }
        else:
            colors = {
                "text_bg": "#EAEAEA", # Light background
                "text_fg": "#242424"  # Dark foreground
            }
        return colors.get(element, None)

    def _get_eula_content(self):
        # Modified EULA content
        return """
END-USER LICENSE AGREEMENT FOR MEDIA VAULT SYNC

IMPORTANT: READ CAREFULLY

This End-User License Agreement ("EULA") is a legal agreement between you,
the end-user, and Ezekwe Somtochukwu Gideon ("Licensor") for the
Media Vault Sync software product ("Software").

By installing, copying, or otherwise using the Software, you agree to be
bound by the terms of this EULA. If you do not agree to the terms of
this EULA, do not install or use the Software.

1. GRANT OF LICENSE.
The Licensor grants you a non-exclusive, non-transferable, revocable
license to use the Software solely for your personal or internal business
operations in accordance with the terms herein.

2. COPYRIGHT.
The Software is protected by copyright laws and international copyright
treaties, as well as other intellectual property laws and treaties. The
Software is licensed, not sold. All rights, title, and interest in and to
the Software (including, but not limited to, any images, photographs,
animations, video, audio, music, text, and "applets" incorporated into
the Software), and any copies of the Software, are owned by the Licensor.

3. RESTRICTIONS ON USE.
You may not:
    a) Reverse engineer, decompile, or disassemble the Software, except
       and only to the extent that such activity is expressly permitted
       by applicable law notwithstanding this limitation.
    b) Rent, lease, lend, sell, sublicense, or distribute the Software to
       any third party.
    c) Modify, adapt, or create derivative works based on the Software.
    d) Remove or alter any copyright or other proprietary notices from the
       Software.
    e) Use the Software for any unlawful purpose.

4. DISCLAIMER OF WARRANTY.
THE SOFTWARE IS PROVIDED "AS IS" WITHOUT WARRANTY OF ANY KIND, EITHER
EXPRESS OR IMPLIED, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES
OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE. THE ENTIRE RISK AS
TO THE QUALITY AND PERFORMANCE OF THE SOFTWARE IS WITH YOU.

5. LIMITATION OF LIABILITY.
IN NO EVENT SHALL LICENSOR BE LIABLE FOR ANY DAMAGES WHATSOEVER (INCLUDING,
WITHOUT LIMITATION, DAMAGES FOR LOSS OF BUSINESS PROFITS, BUSINESS
INTERRUPTION, LOSS OF BUSINESS INFORMATION, OR OTHER PECUNIARY LOSS)
ARISING OUT OF THE USE OF OR INABILITY TO USE THIS SOFTWARE, EVEN IF
LICENSOR HAS BEEN ADVISED OF THE POSSIBILITY OF SUCH DAMAGES.

6. TERMINATION.
This EULA is effective until terminated. Your rights under this EULA will
terminate automatically without notice from the Licensor if you fail to
comply with any term(s) of this EULA. Upon termination of this EULA, you
must cease all use of the Software and destroy all copies of the Software
and all of its component parts.

7. ACKNOWLEDGEMENTS AND WARNINGS.
    a) Purpose of Software: This Software is specifically designed and
       intended to assist smaller parishes and organizations that may not
       have the resources or budget to acquire more robust, higher-end
       commercial backup and archiving solutions. It offers a simple,
       cost-effective method for automating file backups to Telegram channels.
    b) Risks of Using Telegram for Backup: You acknowledge and understand
       that using Telegram as a primary or sole backup solution carries
       inherent risks. Telegram is primarily a messaging application, not a
       dedicated, enterprise-grade data storage or backup service. Key risks
       include, but are not limited to:
        i. Data Loss: While Telegram is generally reliable, there is no
           guarantee against data loss or corruption, particularly for very
           large volumes of data or over extended periods. It is not designed
           for long-term archival with the same guarantees as dedicated
           backup solutions.
        ii. Data Retrieval Limitations: Retrieving large quantities of data
            from Telegram channels can be cumbersome, time-consuming, and
            may be subject to API rate limits or future changes in Telegram's
            service terms.
        iii. Privacy and Security: While Telegram uses encryption for
             communications, the nature of cloud storage always carries some
             level of risk. For highly sensitive or confidential data, a
             dedicated, secure backup solution is always recommended.
        iv. Service Changes: Telegram's service, features, and terms of use
            may change over time, potentially impacting the functionality or
            reliability of this Software's backup capabilities.
    c) Recommendation: The Licensor strongly recommends that you implement
       additional, more robust backup strategies (e.g., local hard drives,
       network-attached storage, professional cloud backup services) for
       critical data. This Software should be considered a supplementary
       backup tool, not a replacement for comprehensive data protection.

By clicking "Accept", you acknowledge that you have read, understood, and
agree to be bound by this EULA.
"""

    def _accept_eula(self):
        global app_config # Access the global config
        app_config['SETTINGS']['eula_accepted'] = 'True' # Mark EULA as accepted
        save_config(app_config) # Save the updated config
        messagebox.showinfo("EULA Accepted", "Thank you for accepting the End-User License Agreement.", parent=self)
        self.on_eula_accepted() # Call the callback for success
        self.destroy() # Close EULA window

    def _decline_eula(self):
        messagebox.showerror("EULA Declined", "You must accept the EULA to use this application. Exiting.", parent=self)
        self.on_eula_declined() # Call the callback for decline
        self.destroy() # Close EULA window

    def on_closing(self):
        # If user clicks the close button on the EULA window, treat as decline
        self._decline_eula()


class LoginWindow(ctk.CTkToplevel):
    # CORRECTED: Added small_font to the __init__ arguments
    def __init__(self, master, on_login_success, default_font, large_font, small_font): 
        super().__init__(master)
        self.master = master
        self.on_login_success = on_login_success
        self.default_font = default_font # Store fonts
        self.large_font = large_font # Store fonts
        self.small_font = small_font # Store small_font

        self.title("Login to File Monitor")
        self.geometry("700x450") 
        self.transient(master) # Make it appear on top of the main window
        self.grab_set() # Modal window - block interaction with master

        self.protocol("WM_DELETE_WINDOW", self.on_closing) # Handle close button

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure((0, 1, 2, 3, 4, 5, 6), weight=1) # Added a row for the warning

        self.header_label = ctk.CTkLabel(self, text="Welcome to the Media Team Automated Backup Process!", font=self.large_font)
        self.header_label.grid(row=0, column=0, pady=10)

        self.username_label = ctk.CTkLabel(self, text="👤 Enter your name:", font=self.default_font)
        self.username_label.grid(row=1, column=0, pady=(10,0))
        self.username_entry = ctk.CTkEntry(self, placeholder_text="Your Name", font=self.default_font)
        self.username_entry.grid(row=2, column=0, pady=(0,10), padx=20, sticky="ew")
        self.username_entry.bind("<Return>", lambda event: self.password_entry.focus_set()) # Move focus on Enter

        self.password_label = ctk.CTkLabel(self, text="🔑 Enter the password:", font=self.default_font)
        self.password_label.grid(row=3, column=0, pady=(10,0))
        self.password_entry = ctk.CTkEntry(self, show="*", placeholder_text="********", font=self.default_font) 
        self.password_entry.grid(row=4, column=0, pady=(0,5), padx=20, sticky="ew")
        self.password_entry.bind("<Return>", self.check_password_event) # Bind Enter to login

        # --- Default Password Warning Label ---
        # Using self.small_font now that it's correctly passed and stored
        self.default_password_warning = ctk.CTkLabel(self, text="", font=self.small_font, text_color="red")
        self.default_password_warning.grid(row=5, column=0, pady=(0, 10), padx=20, sticky="ew")
        self._check_and_display_default_password_warning()

        self.login_button = ctk.CTkButton(self, text="Login", command=self.check_password, font=self.default_font)
        self.login_button.grid(row=6, column=0, pady=10)

        self.attempts = 3 # Login attempts
        self.username = "" # Will be set on successful login

    def _check_and_display_default_password_warning(self):
        # This method is called when the login window is initialized
        correct_password = app_config.get('SETTINGS', 'password', fallback='')
        if correct_password == '00000000':
            self.default_password_warning.configure(text=f"WARNING: Default password is '00000000'. Please change it in Settings after logging in.")
        else:
            self.default_password_warning.configure(text="") # Clear if not default

    def check_password_event(self, event=None):
        self.check_password()

    def check_password(self):
        self.username = self.username_entry.get().strip().title()
        entered_password = self.password_entry.get()
        correct_password = app_config.get('SETTINGS', 'password', fallback='')

        if not self.username:
            messagebox.showwarning("Input Error", "Please enter your name.", parent=self)
            return

        if entered_password == correct_password:
            messagebox.showinfo("Success", f"Welcome, {self.username} 👍. You may now proceed.", parent=self)
            self.on_login_success(self.username)
            self.destroy() # Close login window
        else:
            self.attempts -= 1
            if self.attempts > 0:
                messagebox.showerror("Login Failed", f"Incorrect password 🤧.\nAttempts left: {self.attempts}", parent=self)
                self.password_entry.delete(0, ctk.END) # Clear password field
            else:
                messagebox.showerror("Access Denied", f"You have been denied access, {self.username} 👎.\nExiting application.", parent=self)
                self.master.destroy() # Close main window if attempts exhausted

    def on_closing(self):
        # If user closes login window,
        self.master.destroy() # exit the app


class SettingsWindow(ctk.CTkToplevel):
    def __init__(self, master, app_config, default_font, large_font, small_font): 
        super().__init__(master)
        self.master = master
        self.app_config = app_config
        self.default_font = default_font
        self.large_font = large_font
        self.small_font = small_font

        self.title("Application Settings")
        self.geometry("700x700")
        self.transient(master)
        self.grab_set()

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=0) # General Settings
        self.grid_rowconfigure(1, weight=1) # Channel Mappings
        self.grid_rowconfigure(2, weight=0) # Buttons

        # --- General Settings Frame ---
        self.general_frame = ctk.CTkFrame(self)
        self.general_frame.grid(row=0, column=0, padx=20, pady=10, sticky="nsew")
        self.general_frame.grid_columnconfigure(0,
        weight=0)
        self.general_frame.grid_columnconfigure(1, weight=1)
        self.general_frame.grid_columnconfigure(2, weight=0)

        ctk.CTkLabel(self.general_frame, text="General Settings", font=large_font).grid(row=0, column=0, columnspan=3, pady=(0, 10))

        ctk.CTkLabel(self.general_frame, text="Main Backup Path:", font=default_font).grid(row=1, column=0, padx=5, pady=5, sticky="w")
        self.main_path_entry = ctk.CTkEntry(self.general_frame, font=default_font)
        self.main_path_entry.grid(row=1, column=1, padx=5, pady=5, sticky="ew")
        self.main_path_entry.insert(0, self.app_config.get('SETTINGS', 'main_path', fallback=''))

        ctk.CTkButton(self.general_frame, text="Browse", command=self.browse_main_path, font=small_font).grid(row=1, column=2, padx=5, pady=5)

        ctk.CTkLabel(self.general_frame, text="Telegram Bot Token:", font=default_font).grid(row=2, column=0, padx=5, pady=5, sticky="w")
        self.bot_token_entry = ctk.CTkEntry(self.general_frame, font=default_font)
        self.bot_token_entry.grid(row=2, column=1, padx=5, pady=5, sticky="ew")
        self.bot_token_entry.insert(0, self.app_config.get('SETTINGS', 'bot_token', fallback=''))

        ctk.CTkLabel(self.general_frame, text="Login Password:", font=default_font).grid(row=3, column=0, padx=5, pady=5, sticky="w")
        self.password_entry = ctk.CTkEntry(self.general_frame, font=default_font, show="*")
        self.password_entry.grid(row=3, column=1, padx=5, pady=5, sticky="ew")
        self.password_entry.insert(0, self.app_config.get('SETTINGS', 'password', fallback=''))

        # --- Channel Mappings Frame ---
        self.mappings_frame = ctk.CTkFrame(self)
        self.mappings_frame.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")
        self.mappings_frame.grid_columnconfigure(0, weight=1) # For scrollable frame

        ctk.CTkLabel(self.mappings_frame, text="Folder to Telegram Channel Mappings", font=large_font).grid(row=0, column=0, pady=(0,10))

        self.scrollable_frame = ctk.CTkScrollableFrame(self.mappings_frame)
        self.scrollable_frame.grid(row=1, column=0, sticky="nsew", padx=10, pady=5)
        self.scrollable_frame.grid_columnconfigure(0, weight=1) # Folder path entry
        self.scrollable_frame.grid_columnconfigure(1, weight=1) # Channel ID entry
        self.scrollable_frame.grid_columnconfigure(2, weight=0) # Browse button
        self.scrollable_frame.grid_columnconfigure(3, weight=0) # Delete button

        self.scrollable_current_row = 0 # To manage row indices

        self.mapping_rows = [] # List to hold (folder_entry, channel_entry, delete_button) tuples

        self.load_channel_mappings()

        ctk.CTkButton(self.mappings_frame, text="Add New Mapping", command=self.add_mapping_row, font=default_font).grid(row=2, column=0, pady=(10, 0))


        # Save/Cancel Buttons ---
        self.button_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.button_frame.grid(row=2, column=0, padx=20, pady=10, sticky="nsew")
        self.button_frame.grid_columnconfigure((0, 1), weight=1)

        self.save_button = ctk.CTkButton(self.button_frame, text="Save Settings", command=self.save_settings, font=default_font)
        self.save_button.grid(row=0, column=0, padx=10, pady=5, sticky="ew")

        self.cancel_button = ctk.CTkButton(self.button_frame, text="Cancel", command=self.on_closing, font=default_font)
        self.cancel_button.grid(row=0, column=1, padx=10, pady=5, sticky="ew")

    def load_channel_mappings(self):
        for widget in self.scrollable_frame.winfo_children():
            widget.destroy() # Clear existing widgets
        self.mapping_rows = []
        self.scrollable_current_row = 0

        # Create a temporary dictionary from app_config.items('CHANNELS')
        # to avoid issues if items are removed during iteration
        current_channels = list(self.app_config.items('CHANNELS'))
        for folder_name, channel_id in current_channels:
            self.add_mapping_row_internal(folder_name=folder_name, channel_id=channel_id)


    def add_mapping_row(self):
        # Public method to add an empty row for new mapping
        self.add_mapping_row_internal()

    def add_mapping_row_internal(self, folder_name="", channel_id=""):
        row_idx = self.scrollable_current_row
        self.scrollable_current_row += 1

        folder_entry = ctk.CTkEntry(self.scrollable_frame, font=self.small_font, placeholder_text="Subfolder Name (e.g., mass_schedules)")
        folder_entry.grid(row=row_idx, column=0, padx=5, pady=5, sticky="ew")
        folder_entry.insert(0, folder_name)

        channel_entry = ctk.CTkEntry(self.scrollable_frame, font=self.small_font, placeholder_text="Telegram Channel ID (e.g., -100...)")
        channel_entry.grid(row=row_idx, column=1, padx=5, pady=5, sticky="ew")
        channel_entry.insert(0, channel_id)

        browse_button = ctk.CTkButton(self.scrollable_frame, text="Browse", command=lambda e=folder_entry: self.browse_sub_folder(e), font=self.small_font)
        browse_button.grid(row=row_idx, column=2, padx=5, pady=5)

        # Store the current row index within the lambda to ensure correct row is deleted
        delete_button = ctk.CTkButton(self.scrollable_frame, text="X", command=lambda current_row=row_idx: self.remove_mapping_row(current_row), width=30, font=self.small_font)
        delete_button.grid(row=row_idx, column=3, padx=5, pady=5)

        self.mapping_rows.append({"row_id": row_idx, "folder_entry": folder_entry, "channel_entry": channel_entry, "delete_button": delete_button, "browse_button": browse_button})

    def remove_mapping_row(self, row_id_to_delete):
        # Find the row to delete by its unique row_id
        row_to_pop = None
        for i, row_data in enumerate(self.mapping_rows):
            if row_data["row_id"] == row_id_to_delete:
                row_to_pop = i
                break

        if row_to_pop is not None:
            # Destroy the widgets for the row being removed
            self.mapping_rows[row_to_pop]["folder_entry"].destroy()
            self.mapping_rows[row_to_pop]["channel_entry"].destroy()
            self.mapping_rows[row_to_pop]["delete_button"].destroy()
            self.mapping_rows[row_to_pop]["browse_button"].destroy()
            self.mapping_rows.pop(row_to_pop)

            # Re-grid remaining rows to fill the gap and update their row_ids
            for i, row_data in enumerate(self.mapping_rows):
                # Update visual grid position
                row_data["folder_entry"].grid(row=i, column=0)
                row_data["channel_entry"].grid(row=i, column=1)
                row_data["browse_button"].grid(row=i, column=2)
                row_data["delete_button"].grid(row=i, column=3)
                # Update the row_id in the internal list and the lambda for the button
                row_data["row_id"] = i
                row_data["delete_button"].configure(command=lambda current_row=i: self.remove_mapping_row(current_row))

            self.scrollable_current_row = len(self.mapping_rows) # Update next available index


    def browse_main_path(self):
        folder_selected = filedialog.askdirectory(parent=self, title="Select Main Backup Folder")
        if folder_selected:
            self.main_path_entry.delete(0, ctk.END)
            self.main_path_entry.insert(0, folder_selected)
            # When main path changes, re-evaluate relative paths in mappings
            # This is complex, for simplicity, we'll suggest reloading mappings or re-entering subfolders
            messagebox.showinfo("Main Path Updated", "Main Backup Path changed. Please review existing folder mappings to ensure they are still correct, or re-add them if needed.", parent=self)


    def browse_sub_folder(self, folder_entry_widget):
        main_path_val = self.main_path_entry.get()

        if not main_path_val or not os.path.isdir(main_path_val):
            messagebox.showwarning("Configuration Error", "Please set a valid 'Main Backup Path' first in General Settings before Browse for subfolders.", parent=self)
            return

        initial_dir = main_path_val # Start Browse from the main path
        folder_selected = filedialog.askdirectory(parent=self, title="Select Subfolder", initialdir=initial_dir)

        if folder_selected:
            try:
                # Get the relative path to the main path
                relative_path = os.path.relpath(folder_selected, main_path_val)
                folder_entry_widget.delete(0, ctk.END)
                folder_entry_widget.insert(0, relative_path)
            except ValueError:
                messagebox.showwarning("Path Error", f"Selected folder '{folder_selected}' is not inside the Main Backup Path '{main_path_val}'. Please select a subfolder.", parent=self)


    def save_settings(self):
        new_main_path = self.main_path_entry.get().strip()
        new_bot_token = self.bot_token_entry.get().strip()
        new_password = self.password_entry.get().strip()

        # Basic validation for essential settings
        if not new_main_path:
            messagebox.showwarning("Validation Error", "Main Backup Path cannot be empty.", parent=self)
            return
        if not new_bot_token or new_bot_token == "YOUR_BOT_TOKEN_HERE":
            messagebox.showwarning("Validation Error", "Please provide a valid Telegram Bot Token.", parent=self)
            return
        if not new_password:
            messagebox.showwarning("Validation Error", "Login Password cannot be empty.", parent=self)
            return

        # Update app_config with new settings
        self.app_config['SETTINGS']['main_path'] = new_main_path
        self.app_config['SETTINGS']['bot_token'] = new_bot_token
        self.app_config['SETTINGS']['password'] = new_password

        # Clear existing channel mappings before adding new ones
        if 'CHANNELS' in self.app_config:
            del self.app_config['CHANNELS']
        self.app_config['CHANNELS'] = {} # Create a fresh section

        for row_data in self.mapping_rows:
            folder_name = row_data["folder_entry"].get().strip()
            channel_id = row_data["channel_entry"].get().strip()
            if folder_name and channel_id: # Only save valid entries
                self.app_config['CHANNELS'][folder_name] = channel_id
            elif folder_name or channel_id:
                # Warn user about incomplete entries if any part is filled
                logger.warning(f"Skipping incomplete mapping: Folder='{folder_name}', Channel='{channel_id}'")

        save_config(self.app_config)
        messagebox.showinfo("Settings Saved", "Application settings have been saved. Restart monitoring to apply changes.", parent=self)
        self.destroy() # Close settings window

    def on_closing(self):
        self.destroy()


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        global app_instance
        app_instance = self

        self.username = "" # Will be set after successful login

        # --- Define custom fonts here ---
        self.default_font = ctk.CTkFont(family=("Segoe UI", "Segoe UI Emoji"), size=14)
        self.large_font = ctk.CTkFont(family=("Segoe UI", "Segoe UI Emoji"), size=16, weight="bold")
        self.small_font = ctk.CTkFont(family=("Segoe UI", "Segoe UI Emoji"), size=12)

        self.title("Telegram File Monitor")
        self.geometry("800x600")
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

        # Configure grid layout (1 column, several rows)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=0) # Controls
        self.grid_rowconfigure(1, weight=1) # Log area

        # --- Controls Frame ---
        self.control_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.control_frame.grid(row=0, column=0, padx=20, pady=10, sticky="nsew")
        self.control_frame.grid_columnconfigure((0, 1, 2, 3, 4), weight=1) # Add a column for Settings

        self.start_button = ctk.CTkButton(self.control_frame, text="Start Monitoring", command=self.start_monitoring_action, font=self.default_font)
        self.start_button.grid(row=0, column=0, padx=5, pady=5, sticky="ew")

        self.stop_button = ctk.CTkButton(self.control_frame, text="Stop Monitoring", command=self.stop_monitoring_action, state="disabled", font=self.default_font)
        self.stop_button.grid(row=0, column=1, padx=5, pady=5, sticky="ew")

        self.clear_log_button = ctk.CTkButton(self.control_frame, text="Clear Log View", command=self.clear_log_view, font=self.default_font)
        self.clear_log_button.grid(row=0, column=2, padx=5, pady=5, sticky="ew")

        self.view_log_file_button = ctk.CTkButton(self.control_frame, text="Open Sent Log", command=self.open_sent_log_file, font=self.default_font)
        self.view_log_file_button.grid(row=0, column=3, padx=5, pady=5, sticky="ew")

        self.settings_button = ctk.CTkButton(self.control_frame, text="Settings", command=self.open_settings_window, font=self.default_font)
        self.settings_button.grid(row=0, column=4, padx=5, pady=5, sticky="ew")


        # --- Log Display Area ---
        self.log_text = scrolledtext.ScrolledText(self, wrap=ctk.WORD, state="disabled",
                                                 bg=self._get_appearance_mode_color("text_bg"),
                                                 fg=self._get_appearance_mode_color("text_fg"),
                                                 font=tkFont.Font(family=("Segoe UI", "Segoe UI Emoji"), size=12)) # Tkinter font for ScrolledText
        self.log_text.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")

        # Start checking the log queue for updates
        self.after(100, self.process_log_queue) # Check every 100ms

        # Hide main window initially and show EULA or Login
        self.withdraw()
        self.check_eula_and_login()

    def _get_appearance_mode_color(self, element):
        # Helper to get colors based on current theme
        if ctk.get_appearance_mode() == "Dark":
            colors = {
                "text_bg": "#242424", # Dark background for scrolled text
                "text_fg": "#EAEAEA"  # Light foreground for text
            }
        else:
            colors = {
                "text_bg": "#EAEAEA", # Light background
                "text_fg": "#242424"  # Dark foreground
            }
        return colors.get(element, None)

    def check_eula_and_login(self):
        # Load the latest config to check EULA status
        global app_config
        app_config = load_config()
        _, _, _, _, eula_accepted = get_current_settings()

        if not eula_accepted:
            # If EULA not accepted, show EULA window
            self.eula_window = EULAWizard(self, self.on_eula_accepted_callback, self.on_eula_declined_callback,
                                         self.default_font, self.large_font)
        else:
            # If EULA accepted, proceed to login
            # CORRECTED: Passing self.small_font to LoginWindow
            self.login_window = LoginWindow(self, self.on_login_success, self.default_font, self.large_font, self.small_font)


    def on_eula_accepted_callback(self):
        # Callback when EULA is accepted, proceed to login
        # CORRECTED: Passing self.small_font to LoginWindow
        self.login_window = LoginWindow(self, self.on_login_success, self.default_font, self.large_font, self.small_font)

    def on_eula_declined_callback(self):
        # Callback when EULA is declined, close the app
        logger.info("EULA declined. Application exiting.")
        self.destroy()

    def on_login_success(self, username):
        self.username = username
        self.deiconify() # Show the main window
        logger.info(f"Welcome, {self.username} 👍. You may now proceed.")
        # Run SSL test after login
        threading.Thread(target=test_ssl_connection).start()
        self.start_button.configure(state="normal") # Enable start button after successful login

    def process_log_queue(self):
        # This function runs in the main GUI thread
        while not log_queue.empty():
            message = log_queue.get()
            self.log_text.configure(state="normal")
            self.log_text.insert(ctk.END, message)
            self.log_text.see(ctk.END) # Scroll to the bottom
            self.log_text.configure(state="disabled")
        self.after(100, self.process_log_queue) # Schedule itself again

    def start_monitoring_action(self):
        # Update config before starting monitoring to ensure latest settings are used
        global app_config # Ensure we modify the global app_config
        app_config = load_config() # Reload latest config from file

        main_path, bot_token_val, _, folder_channel_map, _ = get_current_settings()

        # Basic validation for starting monitoring
        if not bot_token_val or bot_token_val == "YOUR_BOT_TOKEN_HERE":
            messagebox.showwarning("Configuration Error", "Telegram Bot Token is not configured. Please go to Settings.", parent=self)
            logger.warning("Monitoring not started: Telegram Bot Token is not configured.")
            return
        if not main_path or not os.path.isdir(main_path):
            messagebox.showwarning("Configuration Error", f"Main Backup Path '{main_path}' is not configured or does not exist. Please go to Settings.", parent=self)
            logger.warning(f"Monitoring not started: Main Path '{main_path}' is invalid.")
            return

        # Check if at least one subfolder or the main path itself can be monitored
        can_monitor_anything = False
        if os.path.isdir(main_path):
            can_monitor_anything = True # Can at least monitor main_path non-recursively

        for folder_abs_path in folder_channel_map.keys():
            if os.path.isdir(folder_abs_path):
                can_monitor_anything = True
                break

        if not can_monitor_anything:
            messagebox.showwarning("Configuration Error", "No valid folders or main path to monitor. Please check your Settings.", parent=self)
            logger.warning("Monitoring not started: No valid paths to monitor.")
            return


        logger.info("Starting monitoring process...")
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        # Start monitoring in a separate thread to keep GUI responsive
        threading.Thread(target=start_monitoring, args=(self.username,)).start()

    def stop_monitoring_action(self):
        global observer, stop_event
        logger.info("Attempting to stop monitoring...")
        self.stop_button.configure(state="disabled")
        self.start_button.configure(state="normal")

        # Signal all background threads to stop
        stop_event.set()

        # Wait for the observer to finish (optional, but good practice)
        if observer and observer.is_alive():
            observer.stop()
            observer.join(timeout=5) # Give it 5 seconds to stop gracefully
            if observer.is_alive():
                logger.warning("⚠ Observer thread did not stop gracefully.")
            else:
                logger.info("🛑 Monitoring stopped.")
        else:
            logger.info("🛑 No active observer to stop.")

    def clear_log_view(self):
        self.log_text.configure(state="normal")
        self.log_text.delete(1.0, ctk.END)
        self.log_text.configure(state="disabled")
        logger.info("Log view cleared.")

    def open_sent_log_file(self):
        try:
            os.startfile(LOG_FILE) # Opens the log file with default associated program
            logger.info(f"Opened sent log file: {LOG_FILE}")
        except FileNotFoundError:
            logger.error(f"❌ Error: Sent log file not found at {LOG_FILE}")
        except Exception as e:
            logger.error(f"❌ Error opening sent log file: {e}")

    def open_settings_window(self):
        # Always reload config before opening settings to ensure it's up-to-date
        global app_config
        app_config = load_config()
        SettingsWindow(self, app_config, self.default_font, self.large_font, self.small_font)

    def on_closing(self):
        if messagebox.askokcancel("Quit", "Do you want to stop monitoring and quit the application?"):
            self.stop_monitoring_action() # Ensure monitoring stops before closing
            logger.info("Application exiting.")
            self.destroy()

if __name__ == "__main__":
    ctk.set_appearance_mode("System")  # Modes: "System", "Dark", "Light"
    ctk.set_default_color_theme("blue") # Themes: "blue", "dark-blue", "green"

    app = App()
    app.mainloop()
