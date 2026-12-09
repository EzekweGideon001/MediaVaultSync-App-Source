# Media Vault Sync

A desktop application for monitoring mapped media folders and backing up new
files to Telegram channels.

## Install and run

Install the application dependencies with Python's package manager:

```powershell
py -m pip install -r requirements.txt
py mediaVaultSync.py
```

The interface uses PySide6 with a Material theme. File watching uses Watchdog;
Telegram uploads use Requests with a streaming multipart encoder to support
large files without loading the complete upload into memory.

The interface uses a rounded Material You-inspired style with this palette:
`#03045E`, `#0077B6`, `#00B4D8`, `#90E0EF`, and `#CAF0F8`. The Dark mode
setting keeps the same palette with dark surfaces.

## Build a Windows executable

Install the requirements and build with the included PyInstaller spec:

```powershell
py -m pip install -r requirements.txt
py -m PyInstaller --clean --noconfirm mediaVaultSync.spec
```

The executable is created at `dist\mediaVaultSync.exe`.

## First sign-in

On a fresh install, enter any name as the username and use this initial password:

```text
00000000
```

Change the password in **Settings** after signing in. If `config.ini` already
exists, use the password configured in that file instead.

## Configuration

On first launch, the app creates `config.ini` beside the application. Open
**Settings** to choose the backup folder, configure a Telegram bot token, and
map subfolders to channel IDs. The monitor polls the mapped folders for new
files while the app is running.

The application keeps its activity log in `app_log.log` and the successful
upload history in `sent_files.txt`, also beside the application. The EULA
dialog displays the contents of `LICENSE.md`.
