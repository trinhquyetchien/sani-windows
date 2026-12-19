# Sani for Windows

Sani for Windows is a quick translation window with a system-tray icon and a global keyboard shortcut. It translates text into Japanese, English, Simplified Chinese, Korean, and Vietnamese, with optional offline furigana and Pinyin readings.

## Features

- Toggle the translation window with `Ctrl+Shift+Space` by default.
- Run from the system tray; closing the window hides it instead of quitting.
- Translate with local Ollama or Google Translate, with Gemini as an optional fallback when Google is rate-limited.
- Copy each translation independently.
- Generate Japanese furigana and Chinese Pinyin locally.
- Scan installed Ollama models; saving the Ollama provider waits for its model to load.
- Saving a switch from Ollama to Google Translate unloads currently loaded Ollama models to release memory.
- Configure the global shortcut in Settings.

## Download

Download `Sani.exe` from the [latest GitHub Release](https://github.com/trinhquyetchien/sani-windows/releases/latest). The executable is a portable Windows build; no Python installation is required.

## Run from source

Install Python 3.12 or newer, then:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python windows_app.py
```

The app opens when started normally. Use `python windows_app.py --background` to start hidden in the tray. To run it when you sign in, create a shortcut to `Sani.exe --background` in the Windows Startup folder (`shell:startup`).

## Translation providers

Ollama is available at `http://127.0.0.1:11434` by default. Install and start Ollama separately, then use **Scan models** in Settings to choose a local model. Switching to Google Translate unloads the loaded models through Ollama's API, but leaves the Ollama service running.

Google Translate uses its unofficial, keyless endpoint and may be rate-limited. Add a Gemini API key in Settings to enable fallback for rate-limited languages. Settings, including the key, are stored in `%APPDATA%\Sani\config.json` under the current Windows user account.

## Build and release

Push a version tag such as `v0.1.0`. GitHub Actions runs the tests on Windows, builds `Sani.exe` with PyInstaller, and attaches it to a GitHub Release.

```powershell
git tag v0.1.0
git push origin v0.1.0
```

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+Shift+Space` | Show or hide Sani (customizable) |
| `Enter` | Translate the current text |
| `Shift+Enter` | Add a new line |
| `Esc` | Hide the window |
| `Ctrl+Q` | Quit Sani |

Use the tray menu to open Settings or quit while the window is hidden.
