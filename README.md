# Waraq PDF

An offline PDF reader, editor and organiser for Windows 10 (1809 or later) and Windows 11, 64-bit.
No account, no subscription, no telemetry. Documents never leave the computer.

- What works and what does not: [FEATURES.md](FEATURES.md)
- How it is built: [ARCHITECTURE.md](ARCHITECTURE.md)

## Make the installer

The installer has to be built once on Windows. The computers you install it on need nothing extra, not even Python.

### Option A: on a Windows PC

1. Open **Terminal** and install the three build tools:
   ```
   winget install Python.Python.3.13
   winget install UB-Mannheim.TesseractOCR
   winget install JRSoftware.InnoSetup
   ```
2. Unzip this project, open the folder and double-click **build.bat**.
3. The script installs dependencies, runs all tests, builds the app, tests the built app and makes
   `dist\WaraqPDF-Setup-1.0.0.exe`.

To skip the tests: `build.bat -SkipTests`. Without Inno Setup you still get a portable app in `dist\Waraq PDF`.

### Option B: on GitHub, without a Windows PC

Put this folder in a GitHub repository whose main branch is `main`. The included workflow (**Actions > Windows build**)
tests and builds on two Windows versions, opens the real window once, and attaches the installer to the run under
**Artifacts**.

## Install

Run `WaraqPDF-Setup-1.0.0.exe`. It installs for your user account, so no administrator password is needed.

- The installer is not code-signed, so Windows SmartScreen may warn about an unknown publisher. Choose
  **More info > Run anyway**. Removing the warning requires a paid code-signing certificate.
- To make it the default reader: Settings > Apps > Default apps > `.pdf`.
- The window uses the Microsoft Edge WebView2 Runtime. Windows 11 includes it and most Windows 10 PCs have it. The
  installer checks and tells you if it is missing.

## Update

1. Replace the source with the new version, or edit it.
2. Raise `__version__` in `waraq/__init__.py`.
3. Run `build.bat` and run the new installer over the old one. Settings, signatures and recovery copies are kept.

Dependency versions are in `requirements.txt`. Change one, run `build.bat`, and the tests will tell you if anything broke.

## Add an OCR language

Download a `.traineddata` file from the official `tessdata_fast` repository and put it in
`%LOCALAPPDATA%\WaraqPDF\tessdata`. It appears the next time the app starts.

## Your data

Everything is in `%LOCALAPPDATA%\WaraqPDF`: `settings.json`, `signatures`, `work` (undo steps and recovery copies),
`logs`. Working copies are deleted when a document closes; unsaved work is kept so it can be recovered. Working copies
of password-protected files stay encrypted. Uninstalling leaves this folder; delete it to remove everything.

## Run from source

```
pip install -r requirements-dev.txt
python main.py
python -m playwright install chromium
python -m pytest tests
```
