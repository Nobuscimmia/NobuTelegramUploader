<div align="center">

# NobuTelegramUploader

**Upload files and whole folders to your Telegram channels and groups, of any size, as playable videos.**
A Windows desktop app that sends through your own Telegram account (Telethon), not a bot.

**English** · [Italiano](README.it.md)

[**⬇ Download for Windows**](../../releases/latest) · [First start](#first-start)

![Version](https://img.shields.io/badge/version-3.0-3b7ddd)
![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![Telethon](https://img.shields.io/badge/Telegram-Telethon-26A5E4?logo=telegram&logoColor=white)
![UI](https://img.shields.io/badge/UI-CustomTkinter-3b7ddd)
![Platform](https://img.shields.io/badge/platform-Windows-444)
![ffmpeg](https://img.shields.io/badge/video-ffmpeg-007808?logo=ffmpeg&logoColor=white)

<img src="docs/screenshots/upload.jpg" width="860" alt="NobuTelegramUploader upload queue">

</div>

---

## What it is

Telegram's own apps are fine for a few files, but not for an archive of
hundreds of videos. NobuTelegramUploader takes files or **whole folders**,
puts them in a **queue** and sends them one after another to the channel or
group you choose, **logged in as you** (so the limit is 2 GB per file, or
4 GB with Premium, instead of the 50 MB of bots).

Files that are too big are **split** automatically and followed by a
**manifest** with the SHA-256 checksum and the command to join them again.
Video formats that Telegram cannot play (`.ts`, `.mkv`, `.avi`…) are
**remuxed into MP4** first, in seconds and without losing quality, so they
arrive as real streamable videos with duration, preview and seeking.

## Features

| | |
|---|---|
| 📤 **Files and folders** | Add files, a whole folder (with subfolders) or drag & drop them onto the window. The relative path can go into the caption. |
| 📺 **Any channel or group** | Lists every channel and group of your account, with a search filter. Remembers the last destination. |
| ✂️ **Automatic split** | Files above the threshold (1950 MB, or 3950 MB on Premium accounts, adjusted automatically) are sent in `.part001`, `.part002`… pieces, read straight from disk without temporary copies. |
| 🔐 **SHA-256 + manifest** | After the last piece a message lists size, parts, tags, SHA-256 and the `copy /b` command to rebuild the file. `ricomponi.py` joins the parts and checks the hash. |
| 🎞️ **Playable MP4** | `.ts .m2ts .mts .mpg .mpeg .vob .avi .wmv .flv .mkv .webm .ogv .divx .asf .rmvb` are remuxed to MP4 with ffmpeg (`-c copy`, faststart). If a remux is impossible it falls back to H.264 re-encoding. |
| 🖼️ **Video metadata and thumbnail** | Reads duration, resolution and codec with ffprobe, generates a thumbnail and sends the video as streamable. |
| 🗜️ **Optional H.264 compression** | libx264 with CRF, preset, downscale to 1080p / 720p / 480p and a minimum size. |
| 🏷️ **Captions and hashtags** | Caption template with `{name} {size} {rel} {date} {duration} {res} {codec} {tags}`, your own tags plus automatic ones (`#1080p #h264 #mp4 #folder`). |
| ⏯️ **Reliable queue** | Start / Pause / Skip / Stop, per-row progress, speed and ETA, global progress bar, *Retry failed*, *Clear completed*. The queue is saved and comes back at the next start. |
| 🌊 **FloodWait and retries** | Waits out Telegram's FloodWait automatically, retries with backoff, optional upload speed limit (MB/s). |
| 🧹 **Deduplication and cleanup** | Can skip files already sent to the same channel, and move the original to the Recycle Bin (or delete it) after a successful upload. |
| 🔒 **Encrypted config** | The saved session can be protected with a password (PBKDF2 + Fernet). |

<p align="center">
<img src="docs/screenshots/settings.jpg" width="49%" alt="Settings">
<img src="docs/screenshots/account.jpg" width="49%" alt="Account">
</p>

> The interface is in Italian.

## Download & install

The release contains a **portable** build: no installation and no Python needed.

1. Download **`NobuTelegramUploader_v3.0.0_portable_win64.zip`** from the
   **[Releases](../../releases/latest)** page.
2. Unzip it anywhere (for example in `Documents`). Keep the
   `NobuTelegramUploader.exe` file **together with** the `_internal` folder:
   the exe does not work on its own.
3. Start **`NobuTelegramUploader.exe`**. It is not code-signed, so Windows may
   show *"Windows protected your PC"*: click **More info → Run anyway**.
   The first start can take a few seconds while the antivirus scans it.
4. *(Recommended)* Install **ffmpeg** for the MP4 conversion, metadata and
   thumbnails. The quickest way, in a terminal:
   ```powershell
   winget install Gyan.FFmpeg
   ```
   or download it from [ffmpeg.org](https://ffmpeg.org/download.html) and
   add its `bin` folder to the `PATH`. Under *Impostazioni* the app tells you
   whether it found `ffmpeg/ffprobe`. Without ffmpeg files are still uploaded,
   just as they are.

To remove it, delete the folder (and, if you want, the data files listed below).

## First start

1. Go to **[my.telegram.org](https://my.telegram.org)** → *API development
   tools* and create an app: you get an **API ID** and an **API HASH**.
2. In the app open **Account**, enter API ID, API HASH and your phone number
   in international format (`+39…`).
3. Press **1) Invia codice** (*send code*), type the code Telegram sends you
   (and your two-step password, if you have one) and press **2) Accedi**
   (*log in*). The next time the app connects by itself.
4. In **Upload** choose the destination channel or group, add files with
   **+ File**, **+ Cartella** or drag & drop, then press **Avvia upload**.
   The queue only starts when you press it.

**Where it keeps its data** (in your user folder, `%USERPROFILE%`):

| File | Content |
|---|---|
| `.nobu_tg_uploader.json` | settings, API ID/HASH and the **Telegram session** (full access to your account: protect it with *Imposta password* if the PC is shared) |
| `.nobu_tg_queue.json` | the pending queue |
| `.nobu_tg_uploaded.json` | signatures of uploaded files, for deduplication |
| `.nobu_tg_tmp\` | default work folder for conversions and thumbnails (can be changed in *Impostazioni*) |

## Joining split files

Download all the `.partNNN` pieces into one folder, then either use the
`copy /b` command written in the manifest message, or:

```powershell
python ricomponi.py video.mp4.part001 --sha256 <hash from the manifest>
```

It finds the other parts on its own, rebuilds `video.mp4` and checks it.

## Running from source

```powershell
pip install -r requirements.txt
python nobu_telegram_uploader.py
```

(or double-click `avvia.bat`, which uses `pythonw` so no console window appears).

To build the exe folder with PyInstaller and, optionally, the per-user
installer with [Inno Setup 6](https://jrsoftware.org/isinfo.php):

```powershell
pip install pyinstaller
python build.py              # dist\NobuTelegramUploader\
python build.py --installer  # + installer_output\NobuTelegramUploader_Setup_v3.0.0.exe
python build.py --check      # only check the source for non-cp1252 characters
```

| File | What it does |
|---|---|
| `nobu_telegram_uploader.py` | the whole app: UI, Telegram login, queue, split, ffmpeg conversion, encrypted config |
| `ricomponi.py` | joins `.partNNN` pieces and verifies the SHA-256 |
| `nobu_telegram_uploader.spec` | PyInstaller spec (one-folder build, no console) |
| `build.py` | checks the source encoding, runs PyInstaller and Inno Setup |
| `installer.iss` | Inno Setup script: per-user install, no admin rights |
| `avvia.bat` | starts the source with `pythonw` |

`build.py` refuses to build if the source contains characters outside cp1252:
keep the source ASCII (`gia'`, `piu'`, no emoji or arrows).

## Notes

- Use it only with content you have the right to share, and within
  Telegram's terms of service.
- NobuTelegramUploader is an independent tool and is not affiliated with or
  endorsed by Telegram.
- This source was recovered from the development history after the original
  folder was lost. Every file is complete, and the main script was checked
  against the released v3.0.0 exe: its compiled code is identical. The source
  also has one small later fix that is not in the exe yet: during the final
  phase of the MP4 conversion the row says *"Finalizzo MP4"* (finalising MP4)
  instead of looking stuck on the last percentage.

---

<div align="center">
<sub>© 2026 Nobuscimmia. All rights reserved.</sub>
</div>
