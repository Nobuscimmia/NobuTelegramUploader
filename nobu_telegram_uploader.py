#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NobuTelegramUploader  v3.0
--------------------------
Carica file e cartelle su un canale/gruppo Telegram (Telethon).

NOVITA' v3.0
  - Interfaccia ridisegnata: sidebar di navigazione, schede a card, coda
    con colonne, barra di avanzamento globale, pannello Log
  - Conversione automatica in MP4 dei contenitori che Telegram non
    riconosce (.ts, .m2ts, .mkv, .avi, .flv, ...) tramite REMUX veloce
    con ffmpeg (-c copy): nessuna perdita di qualita', pochi secondi.
    Fallback automatico a ricodifica H264 se il remux non e' possibile
  - Miniatura (thumbnail) generata da ffmpeg e allegata al video
  - Downscale opzionale in compressione (1080p / 720p / 480p)
  - Il pulsante "Avvia" avvia davvero: coda ferma finche' non lo premi
  - Riga per riga: rimozione singola, riprova falliti, pulizia completati
  - Filtro di ricerca sui canali, soglia split automatica per Premium
  - Nessuna finestra console che lampeggia quando gira ffmpeg

Gia' presenti:
  - Split automatico streaming oltre soglia + checksum SHA-256 + manifest
  - FloodWait automatico, retry con backoff, coda persistente
  - Drag&drop, velocita'/ETA, deduplica, config cifrabile, cestino

Brand: Nobuscimmia / artianova

DIPENDENZE base:      pip install telethon customtkinter
DIPENDENZE opzionali: pip install tkinterdnd2 cryptography send2trash
ESTERNI (conversione/metadati/miniature): ffmpeg e ffprobe nel PATH
"""

import os
import re
import json
import math
import time
import queue
import base64
import shutil
import hashlib
import asyncio
import threading
import subprocess
import traceback
from datetime import datetime

import customtkinter as ctk
from tkinter import filedialog, messagebox

from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon import errors as tg_errors
from telethon.tl.types import DocumentAttributeVideo

# ---- dipendenze opzionali --------------------------------------------------
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    DND_AVAILABLE = True
except Exception:
    DND_AVAILABLE = False

try:
    from cryptography.fernet import Fernet
    CRYPTO_AVAILABLE = True
except Exception:
    CRYPTO_AVAILABLE = False

try:
    from send2trash import send2trash
    TRASH_AVAILABLE = True
except Exception:
    TRASH_AVAILABLE = False


def _win_recycle(path):
    """Sposta nel cestino di Windows senza dipendenze (API shell SHFileOperationW)."""
    import ctypes
    from ctypes.wintypes import HWND, UINT, LPCWSTR, BOOL, LPVOID

    FO_DELETE = 3
    FOF_ALLOWUNDO = 0x40
    FOF_NOCONFIRMATION = 0x10
    FOF_SILENT = 0x04
    FOF_NOERRORUI = 0x400

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", HWND),
            ("wFunc", UINT),
            ("pFrom", LPCWSTR),
            ("pTo", LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", BOOL),
            ("hNameMappings", LPVOID),
            ("lpszProgressTitle", LPCWSTR),
        ]

    op = SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    # pFrom deve terminare con doppio NUL
    op.pFrom = os.path.abspath(path) + "\x00\x00"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0:
        raise RuntimeError(f"SHFileOperation errore {res}")


def move_to_trash(path):
    """Cestino: usa send2trash se presente, altrimenti API native su Windows."""
    if TRASH_AVAILABLE:
        send2trash(path)
        return
    if os.name == "nt":
        _win_recycle(path)
        return
    raise RuntimeError("cestino non disponibile: pip install send2trash")


# ----------------------------------------------------------------------------
APP_NAME = "NobuTelegramUploader"
APP_VER = "3.0"
HOME = os.path.expanduser("~")
CONFIG_PATH = os.path.join(HOME, ".nobu_tg_uploader.json")
QUEUE_PATH = os.path.join(HOME, ".nobu_tg_queue.json")
UPLOADED_PATH = os.path.join(HOME, ".nobu_tg_uploaded.json")
TMP_DIR = os.path.join(HOME, ".nobu_tg_tmp")

DEFAULT_PART_MB = 1950
PREMIUM_PART_MB = 3950
MAX_ROWS = 400   # righe grafiche massime (i file oltre restano in coda, senza riga)
ENC_MAGIC = b"NOBUENC1"

VIDEO_EXTS = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v",
              ".ts", ".m2ts", ".mts", ".mpg", ".mpeg", ".vob", ".3gp", ".ogv",
              ".divx", ".rmvb", ".asf"}

# contenitori che Telegram NON riproduce: vanno rimessi in MP4
DEFAULT_FIX_EXTS = ".ts .m2ts .mts .mpg .mpeg .vob .avi .wmv .flv .mkv .webm .ogv .divx .asf .rmvb"

PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast",
           "medium", "slow", "slower", "veryslow"]
SCALES = ["originale", "1080p", "720p", "480p"]

# stati macchina della coda
ST_QUEUED = "queued"
ST_WORK = "work"
ST_DONE = "done"
ST_ERR = "error"
ST_SKIP = "skipped"
ST_CANCEL = "cancelled"

# impostazioni condivise coi processi esterni (modificate dalle preferenze)
RUNTIME = {"low_priority": True}

_CREATE_NO_WINDOW = 0x08000000
_BELOW_NORMAL = 0x00004000


def _popen_kw():
    """Niente finestra console, e per default priorita' ridotta: ffmpeg cede la
    CPU al resto del sistema invece di saturare tutti i core."""
    if os.name != "nt":
        return {}
    flags = _CREATE_NO_WINDOW
    if RUNTIME.get("low_priority", True):
        flags |= _BELOW_NORMAL
    return {"creationflags": flags}

# ---- palette ---------------------------------------------------------------
COL_BG = "#14161b"
COL_SIDE = "#1b1e25"
COL_CARD = "#1f232b"
COL_ROW = "#262b35"
COL_ROW_ALT = "#222630"
COL_ACC = "#3b7ddd"
COL_ACC_H = "#5591e6"
COL_OK = "#2f9e5f"
COL_OK_H = "#38b56d"
COL_WARN = "#c98a2b"
COL_WARN_H = "#dda03f"
COL_DANGER = "#a83c37"
COL_DANGER_H = "#c24a44"
COL_NEUTRAL = "#3a404c"
COL_NEUTRAL_H = "#4a5160"
COL_TXT = "#e6e9ef"
COL_MUT = "#8b93a1"
FONT_FAM = "Segoe UI"

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


def F(size=13, bold=False):
    return (FONT_FAM, size, "bold") if bold else (FONT_FAM, size)


# ---- util ------------------------------------------------------------------
def human_size(n):
    if n is None:
        return "?"
    n = float(n)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def human_speed(bps):
    return human_size(bps) + "/s" if bps else "-"


def human_eta(seconds):
    if not seconds or seconds <= 0 or seconds == float("inf"):
        return "-"
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h{m:02d}m"
    if m:
        return f"{m}m{s:02d}s"
    return f"{s}s"


def human_dur(seconds):
    if not seconds:
        return "-"
    seconds = int(seconds)
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def is_video(path):
    return os.path.splitext(path)[1].lower() in VIDEO_EXTS


def sanitize_tag(s):
    return re.sub(r"\W", "", s, flags=re.UNICODE)


def parse_ext_list(text):
    """'.ts .mkv, avi' -> {'.ts', '.mkv', '.avi'}"""
    out = set()
    for tok in re.split(r"[ ,;]+", text or ""):
        tok = tok.strip().lower()
        if not tok:
            continue
        if not tok.startswith("."):
            tok = "." + tok
        out.add(tok)
    return out


def sha256_file(path, chunk=8 * 1024 * 1024, progress=None):
    h = hashlib.sha256()
    total = os.path.getsize(path)
    done = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
            done += len(b)
            if progress:
                progress(done, total)
    return h.hexdigest()


def quick_sig(path):
    size = os.path.getsize(path)
    h = hashlib.sha256()
    h.update(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(1024 * 1024))
        if size > 2 * 1024 * 1024:
            f.seek(-1024 * 1024, os.SEEK_END)
            h.update(f.read(1024 * 1024))
    return h.hexdigest()


def unique_path(path):
    """Evita collisioni nella cartella temporanea."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{base}_{i}{ext}"):
        i += 1
    return f"{base}_{i}{ext}"


class UploadCancelled(Exception):
    pass


# ---- ffmpeg / ffprobe ------------------------------------------------------
_TIME_RE = re.compile(r"\btime=(\d+):(\d+):(\d+\.?\d*)")
# ffmpeg stampa "size=  1234KiB" durante e "Lsize=  1234KiB" alla fine
_SIZE_RE = re.compile(r"\bL?size=\s*(\d+(?:\.\d+)?)\s*([kKmMgG]?)i?B")
_MULT = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
STALL_SECS = 4.0     # dopo quanti secondi di immobilita' si avvisa l'utente


def _run_ffmpeg(cmd, total_dur=None, progress=None, should_cancel=None,
                expected_bytes=None):
    """Esegue ffmpeg seguendone l'avanzamento.

    stderr viene svuotato da un thread dedicato: il ciclo principale resta
    libero di aggiornare l'interfaccia e di controllare l'annullamento anche
    quando ffmpeg sta zitto per minuti (tipico della fase +faststart, che
    riscrive il file per portare l'indice in testa).

    progress viene chiamato come progress(frazione, testo_informativo).
    Ritorna (returncode, ultime righe di stderr).
    """
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            universal_newlines=True, encoding="utf-8",
                            errors="ignore", **_popen_kw())
    righe = queue.Queue()

    def _svuota():
        try:
            for line in proc.stderr:
                righe.put(line.rstrip())
        except Exception:
            pass
        righe.put(None)

    th = threading.Thread(target=_svuota, daemon=True)
    th.start()

    tail = []
    inizio = time.time()
    ultimo_movimento = inizio
    frac = 0.0
    fatti = 0
    finito = False
    try:
        while not finito:
            try:
                line = righe.get(timeout=0.4)
            except queue.Empty:
                line = ""          # silenzio: aggiorniamo comunque la UI
            if line is None:
                finito = True
            elif line:
                tail.append(line)
                if len(tail) > 25:
                    tail.pop(0)
                nuova = None
                ms = _SIZE_RE.search(line)
                if ms:
                    fatti = int(float(ms.group(1)) * _MULT[ms.group(2).lower()])
                # Per il remux misuriamo i byte scritti: nei .ts la durata
                # dichiarata e' spesso falsa e la percentuale calcolata sul tempo
                # saturerebbe in pochi secondi, restando ferma per tutto il resto
                # del lavoro. Il tetto e' 0.99: l'MP4 in uscita pesa meno del .ts
                # di partenza, quindi il rapporto non arriverebbe mai a 1 da solo.
                # Al 100% ci pensa la chiamata finale, a processo concluso.
                if expected_bytes:
                    nuova = min(fatti / float(expected_bytes), 0.99)
                elif total_dur:
                    mt = _TIME_RE.search(line)
                    if mt:
                        h, mn, s = mt.groups()
                        cur = int(h) * 3600 + int(mn) * 60 + float(s)
                        nuova = min(cur / total_dur, 1.0)
                if nuova is not None and nuova > frac + 0.0005:
                    frac = nuova
                    ultimo_movimento = time.time()

            if should_cancel and should_cancel():
                try:
                    proc.terminate()
                except Exception:
                    pass
                proc.wait()
                raise UploadCancelled()

            if progress and not finito:
                ora = time.time()
                fermo = ora - ultimo_movimento
                trascorso = human_eta(ora - inizio) or "-"
                if fermo > STALL_SECS:
                    # ffmpeg ha smesso di riportare: o la durata dichiarata dal
                    # file e' sbagliata (frequente nei .ts) o siamo nella
                    # riscrittura finale dell'indice. Il segnale e' il silenzio,
                    # NON la percentuale: coi byte quella si ferma al rapporto
                    # fra i due file (anche 0.83) e non arriverebbe mai a soglia.
                    info = (f"{human_size(fatti)} scritti, {trascorso}"
                            if fatti else f"in lavorazione, {trascorso}")
                    if frac > 0.05:
                        info = f"finalizzo il file - {info}"
                else:
                    info = f"{human_size(fatti)} - {trascorso}" if fatti else trascorso
                progress(frac, info)
    finally:
        try:
            proc.wait()
        except Exception:
            pass
        th.join(timeout=1.0)
    if progress and proc.returncode == 0:
        progress(1.0, "")     # chiude la barra, che coi byte si ferma prima
    return proc.returncode, "\n".join(tail[-6:])


def probe_video(ffprobe, path):
    """Restituisce dict(duration,width,height,codec,acodec,bitrate) o None."""
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, encoding="utf-8", errors="ignore",
            stdin=subprocess.DEVNULL, **_popen_kw())
        data = json.loads(out.stdout or "{}")
        vstream = None
        astream = None
        for s in data.get("streams", []):
            if s.get("codec_type") == "video" and vstream is None:
                vstream = s
            elif s.get("codec_type") == "audio" and astream is None:
                astream = s
        if not vstream:
            return None
        try:
            dur = float(data.get("format", {}).get("duration")
                        or vstream.get("duration") or 0) or None
        except Exception:
            dur = None
        return {
            "duration": dur,
            "width": int(vstream.get("width") or 0),
            "height": int(vstream.get("height") or 0),
            "codec": vstream.get("codec_name") or "",
            "acodec": (astream or {}).get("codec_name") or "",
            "bitrate": data.get("format", {}).get("bit_rate"),
        }
    except Exception:
        return None


def remux_to_mp4(ffmpeg, src, dst, meta, progress=None, should_cancel=None,
                 faststart=True):
    """Cambia SOLO il contenitore in MP4 (-c copy): niente ricodifica, niente
    perdita di qualita'. Serve per .ts e simili, che Telegram non riproduce.
    Ritorna (True, '') se riesce, (False, motivo) altrimenti."""
    total = (meta or {}).get("duration")
    acodec = ((meta or {}).get("acodec") or "").lower()

    head = [ffmpeg, "-y", "-nostdin", "-fflags", "+genpts", "-i", src,
            "-map", "0:v:0?", "-map", "0:a:0?"]
    # +faststart porta l'indice in testa (Telegram lo vuole per lo streaming)
    # ma costa una riscrittura completa del file: su file enormi si puo' evitare
    tail = ["-c", "copy"] + (["-movflags", "+faststart"] if faststart else []) + [dst]

    attempts = []
    if acodec in ("aac", ""):
        # l'AAC dentro un .ts e' in formato ADTS: va convertito in ASC per MP4
        attempts.append(head + ["-bsf:a", "aac_adtstoasc"] + tail)
    attempts.append(head + tail)

    try:
        atteso = os.path.getsize(src)
    except Exception:
        atteso = None

    last = "errore sconosciuto"
    for cmd in attempts:
        rc, err = _run_ffmpeg(cmd, total, progress, should_cancel,
                              expected_bytes=atteso)
        if rc == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
            return True, ""
        last = err or f"codice {rc}"
        if os.path.exists(dst):
            try:
                os.remove(dst)
            except Exception:
                pass
    return False, last


def encode_h264(ffmpeg, src, dst, crf, preset, scale, meta,
                progress=None, should_cancel=None, faststart=True):
    """Ricodifica in H264/AAC dentro MP4, con downscale opzionale."""
    total = (meta or {}).get("duration")
    cmd = [ffmpeg, "-y", "-nostdin", "-i", src, "-map", "0:v:0?", "-map", "0:a:0?"]
    if scale and scale != "originale":
        h = {"1080p": 1080, "720p": 720, "480p": 480}.get(scale)
        if h:
            # non ingrandisce mai: scala solo se il video e' piu' alto
            cmd += ["-vf", f"scale=-2:'min(ih,{h})'"]
    cmd += ["-c:v", "libx264", "-crf", str(crf), "-preset", preset,
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k"]
    if faststart:
        cmd += ["-movflags", "+faststart"]
    cmd += [dst]
    rc, err = _run_ffmpeg(cmd, total, progress, should_cancel)
    if rc != 0:
        raise RuntimeError(f"ffmpeg fallito (codice {rc}): {err}")


def make_thumb(ffmpeg, src, dst, duration=None):
    """Estrae un fotogramma come JPEG 320px per l'anteprima Telegram."""
    if not ffmpeg:
        return None
    at = 1.0
    if duration and duration > 4:
        at = min(duration * 0.1, 60.0)
    cmd = [ffmpeg, "-y", "-nostdin", "-ss", f"{at:.2f}", "-i", src, "-frames:v", "1",
           "-vf", "scale=320:-2", "-q:v", "4", dst]
    try:
        rc, _ = _run_ffmpeg(cmd)
        if rc == 0 and os.path.exists(dst) and 0 < os.path.getsize(dst) < 200 * 1024:
            return dst
    except Exception:
        pass
    if os.path.exists(dst):
        try:
            os.remove(dst)
        except Exception:
            pass
    return None


# ---- config plain / cifrata ------------------------------------------------
def read_config_raw():
    if not os.path.exists(CONFIG_PATH):
        return None, False
    with open(CONFIG_PATH, "rb") as f:
        blob = f.read()
    return blob, blob.startswith(ENC_MAGIC)


def _derive_key(password, salt):
    raw = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return base64.urlsafe_b64encode(raw)


def decrypt_config(blob, password):
    salt = blob[len(ENC_MAGIC):len(ENC_MAGIC) + 16]
    token = blob[len(ENC_MAGIC) + 16:]
    return json.loads(Fernet(_derive_key(password, salt)).decrypt(token).decode("utf-8"))


def encrypt_config(cfg, password):
    salt = os.urandom(16)
    token = Fernet(_derive_key(password, salt)).encrypt(json.dumps(cfg).encode("utf-8"))
    return ENC_MAGIC + salt + token


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception as e:
        print("Errore salvataggio", path, e)


# ----------------------------------------------------------------------------
class AsyncLoop:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)


class SliceReader:
    def __init__(self, fh, length):
        self.fh = fh
        self.remaining = length

    def read(self, n=-1):
        if self.remaining <= 0:
            return b""
        if n is None or n < 0:
            n = self.remaining
        data = self.fh.read(min(n, self.remaining))
        self.remaining -= len(data)
        return data


class QueueItem:
    def __init__(self, path, rel_caption=None):
        self.path = path
        self.name = os.path.basename(path)
        self.size = os.path.getsize(path) if os.path.isfile(path) else 0
        self.rel_caption = rel_caption or self.name
        self.state = ST_QUEUED
        self.status = "In coda"
        self.progress = 0.0
        self.row = None
        self.speed = ""
        self.eta = ""
        self.sig = None


# ----------------------------------------------------------------------------
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        if DND_AVAILABLE:
            try:
                self.TkdndVersion = TkinterDnD._require(self)
            except Exception:
                pass

        self.title(f"{APP_NAME} v{APP_VER}  -  Nobuscimmia / artianova")
        self.geometry("1180x820")
        self.minsize(1040, 700)
        self.configure(fg_color=COL_BG)

        self.aloop = AsyncLoop()
        self.client = None
        self.me = None
        self.is_premium = False
        self.authorized = False       # vero solo dopo un login andato a buon fine
        self.connecting = False       # connessione automatica in corso all'avvio

        self.ffmpeg = shutil.which("ffmpeg")
        self.ffprobe = shutil.which("ffprobe")

        self.master_password = None
        self.cfg = self._startup_load_config()
        RUNTIME["low_priority"] = bool(self.cfg.get("low_prio", True))
        self.uploaded = load_json(UPLOADED_PATH, {})

        self.dialogs = []
        self.dialog_map = {}
        self.selected_entity = None
        self.selected_id = None

        self.queue = []
        self.current_item = None
        self.started = False          # la coda parte solo con "Avvia"
        self.paused = False
        self.consumer_started = False
        self.cancel_current = False
        self.cur_speed = 0.0
        self.log_lines = []
        self._rows_shown = 0
        self._hidden_count = 0
        self._phone_code_hash = None

        self._build_ui()
        self._register_dnd()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.after(200, self._restore_queue)
        self.after(600, self._tick)
        self.log(f"{APP_NAME} v{APP_VER} avviato.")
        if not self.ffmpeg:
            self.log("ATTENZIONE: ffmpeg non trovato: conversione, miniature e "
                     "metadati disattivati.")

        if self.cfg.get("session"):
            self.after(500, self.connect)

    # ===== Config cifrata all'avvio ========================================
    def _startup_load_config(self):
        blob, encrypted = read_config_raw()
        if blob is None:
            return {}
        if not encrypted:
            try:
                return json.loads(blob.decode("utf-8"))
            except Exception:
                return {}
        if not CRYPTO_AVAILABLE:
            messagebox.showerror(APP_NAME, "Config cifrata ma 'cryptography' non installato.")
            return {}
        for _ in range(3):
            pwd = self._ask_password("Config protetta. Password:")
            if pwd is None:
                break
            try:
                cfg = decrypt_config(blob, pwd)
                self.master_password = pwd
                return cfg
            except Exception:
                messagebox.showerror(APP_NAME, "Password errata.")
        return {}

    def _ask_password(self, prompt):
        dlg = ctk.CTkToplevel(self)
        dlg.title(APP_NAME)
        dlg.geometry("420x180")
        dlg.configure(fg_color=COL_CARD)
        dlg.transient(self)
        dlg.grab_set()
        try:
            dlg.geometry("+%d+%d" % (self.winfo_rootx() + 260, self.winfo_rooty() + 220))
        except Exception:
            pass
        ctk.CTkLabel(dlg, text=prompt, wraplength=370, font=F(13)).pack(padx=18, pady=(20, 8))
        e = ctk.CTkEntry(dlg, show="*", width=340, height=34)
        e.pack(padx=18, pady=6)
        e.focus()
        result = {"v": None}

        def ok():
            result["v"] = e.get()
            dlg.destroy()

        def cancel():
            result["v"] = None
            dlg.destroy()

        row = ctk.CTkFrame(dlg, fg_color="transparent")
        row.pack(pady=12)
        ctk.CTkButton(row, text="OK", width=110, fg_color=COL_ACC,
                      hover_color=COL_ACC_H, command=ok).pack(side="left", padx=8)
        ctk.CTkButton(row, text="Annulla", width=110, fg_color=COL_NEUTRAL,
                      hover_color=COL_NEUTRAL_H, command=cancel).pack(side="left", padx=8)
        e.bind("<Return>", lambda _e: ok())
        self.wait_window(dlg)
        return result["v"]

    # ===== costruzione UI ===================================================
    def _build_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew")

        self.pages = {}
        self.pages["upload"] = self._build_upload_page()
        self.pages["account"] = self._build_account_page()
        self.pages["settings"] = self._build_settings_page()
        self.pages["log"] = self._build_log_page()
        self._nav("upload")

    def _build_sidebar(self):
        side = ctk.CTkFrame(self, width=214, corner_radius=0, fg_color=COL_SIDE)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)

        ctk.CTkLabel(side, text="NOBU", font=(FONT_FAM, 26, "bold"),
                     text_color=COL_ACC).pack(anchor="w", padx=22, pady=(26, 0))
        ctk.CTkLabel(side, text="Telegram Uploader", font=F(12),
                     text_color=COL_MUT).pack(anchor="w", padx=22, pady=(0, 2))
        ctk.CTkLabel(side, text=f"v{APP_VER}", font=F(11),
                     text_color=COL_NEUTRAL_H).pack(anchor="w", padx=22, pady=(0, 22))

        self.nav_buttons = {}
        for key, label in (("upload", "Upload"), ("account", "Account"),
                           ("settings", "Impostazioni"), ("log", "Log")):
            b = ctk.CTkButton(side, text="   " + label, anchor="w", height=42,
                              corner_radius=8, font=F(14),
                              fg_color="transparent", text_color=COL_MUT,
                              hover_color=COL_ROW,
                              command=lambda k=key: self._nav(k))
            b.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[key] = b

        bottom = ctk.CTkFrame(side, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=16, pady=18)
        self.lbl_conn = ctk.CTkLabel(bottom, text="  non connesso", font=F(12),
                                     text_color=COL_MUT, anchor="w")
        self.lbl_conn.pack(fill="x")
        self.dot_conn = ctk.CTkFrame(bottom, width=10, height=10, corner_radius=5,
                                     fg_color=COL_DANGER)
        self.dot_conn.place(x=0, y=4)
        ctk.CTkLabel(bottom, text="Nobuscimmia / artianova", font=F(10),
                     text_color=COL_NEUTRAL_H, anchor="w").pack(fill="x", pady=(14, 0))

    def _nav(self, key):
        for k, b in self.nav_buttons.items():
            act = (k == key)
            b.configure(fg_color=COL_ACC if act else "transparent",
                        text_color="#ffffff" if act else COL_MUT,
                        hover_color=COL_ACC_H if act else COL_ROW)
        for k, p in self.pages.items():
            p.pack_forget()
        self.pages[key].pack(fill="both", expand=True)

    # --- helper grafici -----------------------------------------------------
    def _page(self):
        return ctk.CTkFrame(self.content, fg_color="transparent")

    def _title(self, parent, text, sub=None):
        ctk.CTkLabel(parent, text=text, font=(FONT_FAM, 22, "bold"),
                     text_color=COL_TXT).pack(anchor="w", padx=24, pady=(22, 0))
        if sub:
            ctk.CTkLabel(parent, text=sub, font=F(12),
                         text_color=COL_MUT).pack(anchor="w", padx=24, pady=(2, 8))

    def _card(self, parent, title=None, expand=False):
        f = ctk.CTkFrame(parent, fg_color=COL_CARD, corner_radius=12)
        f.pack(fill="both" if expand else "x", expand=expand, padx=20, pady=7)
        if title:
            ctk.CTkLabel(f, text=title.upper(), font=(FONT_FAM, 11, "bold"),
                         text_color=COL_MUT).pack(anchor="w", padx=16, pady=(13, 0))
        return f

    def _entry(self, parent, width=200, show=None):
        return ctk.CTkEntry(parent, width=width, height=32, font=F(13),
                            fg_color=COL_ROW, border_color=COL_NEUTRAL,
                            border_width=1, corner_radius=7, show=show)

    def _btn(self, parent, text, cmd, color=COL_ACC, hover=COL_ACC_H, width=140):
        return ctk.CTkButton(parent, text=text, command=cmd, width=width, height=34,
                             corner_radius=8, font=F(13, True),
                             fg_color=color, hover_color=hover)

    def _lbl(self, parent, text, mut=False, bold=False, size=13):
        return ctk.CTkLabel(parent, text=text, font=F(size, bold),
                            text_color=COL_MUT if mut else COL_TXT)

    # ===== pagina UPLOAD ====================================================
    def _build_upload_page(self):
        p = self._page()
        self._title(p, "Upload", "Trascina i file nella coda o usa i pulsanti qui sotto.")

        # --- destinazione
        c = self._card(p, "Destinazione")
        r = ctk.CTkFrame(c, fg_color="transparent")
        r.pack(fill="x", padx=16, pady=(8, 14))
        self.dd_channel = ctk.CTkOptionMenu(r, values=["(connettiti prima)"], width=420,
                                            height=34, font=F(13), corner_radius=8,
                                            fg_color=COL_ROW, button_color=COL_NEUTRAL,
                                            button_hover_color=COL_NEUTRAL_H,
                                            command=self.on_channel_select)
        self.dd_channel.pack(side="left")
        self.e_filter = self._entry(r, 190)
        self.e_filter.pack(side="left", padx=(10, 0))
        try:
            self.e_filter.configure(placeholder_text="filtra canali...")
        except Exception:
            pass
        self.e_filter.bind("<KeyRelease>", lambda _e: self._apply_dialog_filter())
        self._btn(r, "Aggiorna", self.load_dialogs, COL_NEUTRAL, COL_NEUTRAL_H,
                  110).pack(side="left", padx=10)
        self.lbl_dest = self._lbl(r, "nessuna destinazione", mut=True, size=12)
        self.lbl_dest.pack(side="left", padx=10)

        # --- caption e tag
        c = self._card(p, "Caption e hashtag")
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=(8, 12))
        g.grid_columnconfigure(1, weight=1)
        self._lbl(g, "Caption", mut=True, size=12).grid(row=0, column=0, sticky="w", pady=4)
        self.e_caption = self._entry(g)
        self.e_caption.grid(row=0, column=1, sticky="ew", padx=10, pady=4)
        self.e_caption.insert(0, self.cfg.get("caption_tpl", "{name}  -  {size}  {tags}"))
        self._lbl(g, "Variabili: {name} {size} {rel} {date} {duration} {res} {codec} {tags}",
                  mut=True, size=11).grid(row=1, column=1, sticky="w", padx=10)
        self._lbl(g, "Tag", mut=True, size=12).grid(row=2, column=0, sticky="w", pady=4)
        self.e_tags = self._entry(g)
        self.e_tags.grid(row=2, column=1, sticky="ew", padx=10, pady=(8, 4))
        self.e_tags.insert(0, self.cfg.get("tags", ""))

        # --- coda
        c = ctk.CTkFrame(p, fg_color=COL_CARD, corner_radius=12)
        c.pack(fill="both", expand=True, padx=20, pady=7)

        bar = ctk.CTkFrame(c, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(12, 6))
        self._btn(bar, "+ File", self.add_files, width=100).pack(side="left")
        self._btn(bar, "+ Cartella", self.add_folder, width=115).pack(side="left", padx=8)
        self._btn(bar, "Riprova falliti", self.retry_failed, COL_WARN, COL_WARN_H,
                  135).pack(side="left", padx=8)
        self._btn(bar, "Pulisci completati", self.clear_done, COL_NEUTRAL,
                  COL_NEUTRAL_H, 155).pack(side="left", padx=8)
        self._btn(bar, "Svuota", self.clear_queue, COL_NEUTRAL, COL_NEUTRAL_H,
                  90).pack(side="left", padx=8)
        self.btn_start = self._btn(bar, "Avvia upload", self.start_uploads,
                                   COL_OK, COL_OK_H, 150)
        self.btn_start.pack(side="left", padx=(24, 8))
        self.lbl_queue_info = self._lbl(bar, "", mut=True, size=12)
        self.lbl_queue_info.pack(side="right")

        hdr = ctk.CTkFrame(c, fg_color="transparent", height=22)
        hdr.pack(fill="x", padx=22, pady=(4, 0))
        hdr.grid_columnconfigure(0, weight=1)
        self._lbl(hdr, "FILE", mut=True, size=10, bold=True).grid(row=0, column=0, sticky="w")
        self._lbl(hdr, "DIMENSIONE", mut=True, size=10, bold=True).grid(row=0, column=1, padx=8)
        self._lbl(hdr, "AVANZAMENTO", mut=True, size=10, bold=True).grid(row=0, column=2, padx=8)
        self._lbl(hdr, "STATO", mut=True, size=10, bold=True).grid(row=0, column=3, padx=8, sticky="w")
        hdr.grid_columnconfigure(1, minsize=100)
        hdr.grid_columnconfigure(2, minsize=170)
        hdr.grid_columnconfigure(3, minsize=250)
        hdr.grid_columnconfigure(4, minsize=40)

        self.queue_frame = ctk.CTkScrollableFrame(c, fg_color="transparent")
        self.queue_frame.pack(fill="both", expand=True, padx=12, pady=(4, 12))

        # --- barra inferiore
        foot = ctk.CTkFrame(p, fg_color=COL_CARD, corner_radius=12)
        foot.pack(fill="x", padx=20, pady=(7, 18))

        prow = ctk.CTkFrame(foot, fg_color="transparent")
        prow.pack(fill="x", padx=16, pady=(12, 2))
        self.pb_global = ctk.CTkProgressBar(prow, height=10, corner_radius=5,
                                            progress_color=COL_ACC, fg_color=COL_ROW)
        self.pb_global.set(0)
        self.pb_global.pack(fill="x")
        self.lbl_global = self._lbl(foot, "Nessun file in coda.", mut=True, size=12)
        self.lbl_global.pack(anchor="w", padx=16, pady=(6, 2))

        crow = ctk.CTkFrame(foot, fg_color="transparent")
        crow.pack(fill="x", padx=16, pady=(4, 14))
        self.btn_pause = self._btn(crow, "Pausa", self.toggle_pause,
                                   COL_NEUTRAL, COL_NEUTRAL_H, 110)
        self.btn_pause.pack(side="left")
        self._btn(crow, "Salta corrente", self.skip_current, COL_WARN, COL_WARN_H,
                  135).pack(side="left", padx=8)
        self._btn(crow, "Ferma", self.stop_uploads, COL_DANGER, COL_DANGER_H,
                  100).pack(side="left", padx=8)
        self.lbl_status = self._lbl(crow, "Pronto.", mut=True, size=12)
        self.lbl_status.pack(side="right")
        return p

    # ===== pagina ACCOUNT ===================================================
    def _build_account_page(self):
        p = self._page()
        self._title(p, "Account", "Credenziali da my.telegram.org (API development tools).")

        c = self._card(p, "Credenziali")
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=(10, 14))
        self._lbl(g, "API ID", mut=True, size=12).grid(row=0, column=0, sticky="w", pady=6)
        self.e_api_id = self._entry(g, 250)
        self.e_api_id.grid(row=0, column=1, sticky="w", padx=12, pady=6)
        self.e_api_id.insert(0, str(self.cfg.get("api_id", "")))
        self._lbl(g, "API HASH", mut=True, size=12).grid(row=1, column=0, sticky="w", pady=6)
        self.e_api_hash = self._entry(g, 400)
        self.e_api_hash.grid(row=1, column=1, sticky="w", padx=12, pady=6)
        self.e_api_hash.insert(0, self.cfg.get("api_hash", ""))
        self._lbl(g, "Telefono", mut=True, size=12).grid(row=2, column=0, sticky="w", pady=6)
        self.e_phone = self._entry(g, 250)
        self.e_phone.grid(row=2, column=1, sticky="w", padx=12, pady=6)
        self.e_phone.insert(0, self.cfg.get("phone", ""))
        self._lbl(g, "formato internazionale, es. +39...", mut=True,
                  size=11).grid(row=3, column=1, sticky="w", padx=12)

        c = self._card(p, "Accesso")
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=(10, 14))
        self._btn(g, "1) Invia codice", self.send_code, width=150).grid(row=0, column=0, pady=6)
        self._lbl(g, "Codice", mut=True, size=12).grid(row=0, column=1, padx=(18, 6))
        self.e_code = self._entry(g, 110)
        self.e_code.grid(row=0, column=2)
        self._lbl(g, "Password 2FA", mut=True, size=12).grid(row=0, column=3, padx=(18, 6))
        self.e_2fa = self._entry(g, 160, show="*")
        self.e_2fa.grid(row=0, column=4)
        self._btn(g, "2) Accedi", self.do_login, COL_OK, COL_OK_H,
                  120).grid(row=0, column=5, padx=14)
        self._btn(g, "Disconnetti", self.logout, COL_DANGER, COL_DANGER_H,
                  120).grid(row=0, column=6)

        self.lbl_account = self._lbl(p, "Stato: non connesso", size=14, bold=True)
        self.lbl_account.pack(anchor="w", padx=26, pady=(10, 4))

        c = self._card(p, "Sicurezza")
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=(10, 14))
        state = "cifrata" if self.master_password else "in chiaro"
        self.lbl_sec = self._lbl(g, f"Config attuale: {state}", size=13)
        self.lbl_sec.grid(row=0, column=0, sticky="w", padx=(0, 20))
        self._btn(g, "Imposta password", self.set_password, width=160).grid(row=0, column=1, padx=6)
        self._btn(g, "Rimuovi password", self.remove_password, COL_NEUTRAL,
                  COL_NEUTRAL_H, 160).grid(row=0, column=2, padx=6)
        msg = ("La sessione salvata da' accesso pieno al tuo account Telegram: "
               "proteggila con una password se il PC e' condiviso.")
        if not CRYPTO_AVAILABLE:
            msg += "  (per cifrare: pip install cryptography)"
        self._lbl(c, msg, mut=True, size=11).pack(anchor="w", padx=16, pady=(0, 12))
        return p

    # ===== pagina IMPOSTAZIONI ==============================================
    def _build_settings_page(self):
        outer = self._page()
        self._title(outer, "Impostazioni")
        p = ctk.CTkScrollableFrame(outer, fg_color="transparent")
        p.pack(fill="both", expand=True, padx=4, pady=(4, 14))

        # --- upload / rete
        c = self._card(p, "Upload e rete")
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=(10, 6))
        self._lbl(g, "Soglia split (MB)", mut=True, size=12).grid(row=0, column=0, sticky="w", pady=6)
        self.e_part = self._entry(g, 100)
        self.e_part.grid(row=0, column=1, padx=10, pady=6)
        self.e_part.insert(0, str(self.cfg.get("part_mb", DEFAULT_PART_MB)))
        self._lbl(g, "Tentativi retry", mut=True, size=12).grid(row=0, column=2, sticky="w", padx=(24, 0))
        self.e_retries = self._entry(g, 80)
        self.e_retries.grid(row=0, column=3, padx=10)
        self.e_retries.insert(0, str(self.cfg.get("retries", 3)))
        self._lbl(g, "Backoff (s)", mut=True, size=12).grid(row=0, column=4, sticky="w", padx=(24, 0))
        self.e_backoff = self._entry(g, 80)
        self.e_backoff.grid(row=0, column=5, padx=10)
        self.e_backoff.insert(0, str(self.cfg.get("retry_base", 3)))
        self._lbl(g, "Limite upload (MB/s)", mut=True,
                  size=12).grid(row=1, column=0, sticky="w", pady=6)
        self.e_rate = self._entry(g, 100)
        self.e_rate.grid(row=1, column=1, padx=10, pady=6)
        self.e_rate.insert(0, str(self.cfg.get("rate_limit_mb", 0)))
        self._lbl(g, "0 = nessun limite. Mettine uno se l'upload ti satura la linea.",
                  mut=True, size=11).grid(row=1, column=2, columnspan=4, sticky="w", padx=10)

        self.var_autopart = ctk.BooleanVar(value=self.cfg.get("auto_part", True))
        self._check(c, "Adatta la soglia al tipo di account "
                       f"(standard {DEFAULT_PART_MB} MB, Premium {PREMIUM_PART_MB} MB)",
                    self.var_autopart)
        self.var_checksum = ctk.BooleanVar(value=self.cfg.get("checksum", True))
        self._check(c, "SHA-256 + manifest per i file divisi", self.var_checksum)
        self.var_dedup = ctk.BooleanVar(value=self.cfg.get("dedup", False))
        self._check(c, "Deduplica: salta i file gia' caricati sullo stesso canale",
                    self.var_dedup, pady=(4, 14))

        # --- conversione MP4
        c = self._card(p, "Compatibilita' Telegram (conversione MP4)")
        ffok = bool(self.ffmpeg and self.ffprobe)
        self._lbl(c, "ffmpeg/ffprobe: " + ("trovati" if ffok else
                  "NON trovati - installa ffmpeg e mettilo nel PATH"),
                  size=12).pack(anchor="w", padx=16, pady=(8, 2))
        self._lbl(c, "Telegram non riproduce i .ts e altri contenitori: vengono rimessi "
                     "in MP4 con un remux (-c copy), veloce e senza perdita di qualita'.",
                  mut=True, size=11).pack(anchor="w", padx=16, pady=(0, 4))
        self.var_fixmp4 = ctk.BooleanVar(value=self.cfg.get("fix_mp4", True))
        self._check(c, "Converti in MP4 i contenitori non supportati (consigliato)",
                    self.var_fixmp4)
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=4)
        self._lbl(g, "Estensioni", mut=True, size=12).grid(row=0, column=0, sticky="w")
        self.e_fixexts = self._entry(g, 620)
        self.e_fixexts.grid(row=0, column=1, padx=10)
        self.e_fixexts.insert(0, self.cfg.get("fix_exts", DEFAULT_FIX_EXTS))
        self.var_reencode = ctk.BooleanVar(value=self.cfg.get("fix_reencode", True))
        self._check(c, "Se il remux fallisce, ricodifica in H264 (piu' lento ma sicuro)",
                    self.var_reencode)
        self.var_thumb = ctk.BooleanVar(value=self.cfg.get("thumbnail", True))
        self._check(c, "Genera la miniatura del video (anteprima su Telegram)",
                    self.var_thumb)
        self.var_lowprio = ctk.BooleanVar(value=self.cfg.get("low_prio", True))
        self._check(c, "Priorita' ridotta per ffmpeg (il PC resta reattivo "
                       "durante la conversione)", self.var_lowprio)
        self.var_faststart = ctk.BooleanVar(value=self.cfg.get("faststart", True))
        self._check(c, "Ottimizza per lo streaming (faststart)", self.var_faststart)
        self._lbl(c, "Il faststart porta l'indice in testa al file: serve a Telegram per "
                     "avviare il video senza scaricarlo tutto. Misurato su questo PC "
                     "costa circa il 10% di tempo in piu', quindi conviene tenerlo.",
                  mut=True, size=11).pack(anchor="w", padx=34, pady=(0, 6))
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=(4, 14))
        self._lbl(g, "Cartella di lavoro", mut=True, size=12).grid(row=0, column=0, sticky="w")
        self.e_tmpdir = self._entry(g, 480)
        self.e_tmpdir.grid(row=0, column=1, padx=10)
        self.e_tmpdir.insert(0, self.cfg.get("tmp_dir", "") or TMP_DIR)
        self._btn(g, "Sfoglia", self.pick_tmp, COL_NEUTRAL, COL_NEUTRAL_H,
                  100).grid(row=0, column=2)
        self._lbl(g, "Mettila su un disco diverso da quello dei video: dimezza il "
                     "carico e il PC resta usabile.",
                  mut=True, size=11).grid(row=1, column=1, sticky="w", padx=10)

        # --- video / metadati
        c = self._card(p, "Metadati e hashtag")
        self.var_metadata = ctk.BooleanVar(value=self.cfg.get("metadata", True))
        self._check(c, "Invia i video come video streamabile (durata, anteprima, seek)",
                    self.var_metadata, pady=(10, 4))
        self.var_autotags = ctk.BooleanVar(value=self.cfg.get("autotags", True))
        self._check(c, "Hashtag automatici (#1080p #h264 #mp4 #cartella)",
                    self.var_autotags, pady=(4, 14))

        # --- compressione
        c = self._card(p, "Compressione H264")
        self.var_compress = ctk.BooleanVar(value=self.cfg.get("compress", False))
        self._check(c, "Comprimi i video con libx264 prima dell'upload",
                    self.var_compress, pady=(10, 4))
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=16, pady=4)
        self._lbl(g, "CRF (18-28)", mut=True, size=12).grid(row=0, column=0, sticky="w", pady=6)
        self.e_crf = self._entry(g, 80)
        self.e_crf.grid(row=0, column=1, padx=10, pady=6)
        self.e_crf.insert(0, str(self.cfg.get("crf", 23)))
        self._lbl(g, "Preset", mut=True, size=12).grid(row=0, column=2, sticky="w", padx=(24, 0))
        self.dd_preset = ctk.CTkOptionMenu(g, values=PRESETS, width=130, height=32,
                                           fg_color=COL_ROW, button_color=COL_NEUTRAL,
                                           button_hover_color=COL_NEUTRAL_H, font=F(12))
        self.dd_preset.grid(row=0, column=3, padx=10)
        self.dd_preset.set(self.cfg.get("preset", "medium"))
        self._lbl(g, "Risoluzione", mut=True, size=12).grid(row=0, column=4, sticky="w", padx=(24, 0))
        self.dd_scale = ctk.CTkOptionMenu(g, values=SCALES, width=130, height=32,
                                          fg_color=COL_ROW, button_color=COL_NEUTRAL,
                                          button_hover_color=COL_NEUTRAL_H, font=F(12))
        self.dd_scale.grid(row=0, column=5, padx=10)
        self.dd_scale.set(self.cfg.get("scale", "originale"))
        self._lbl(g, "Solo se > (MB)", mut=True, size=12).grid(row=1, column=0, sticky="w", pady=6)
        self.e_cmin = self._entry(g, 80)
        self.e_cmin.grid(row=1, column=1, padx=10, pady=6)
        self.e_cmin.insert(0, str(self.cfg.get("compress_min_mb", 50)))
        self._lbl(c, "CRF piu' alto = file piu' piccolo e qualita' minore. "
                     "La compressione produce sempre un MP4, quindi copre anche i .ts.",
                  mut=True, size=11).pack(anchor="w", padx=16, pady=(2, 14))

        # --- dopo l'upload
        c = self._card(p, "Dopo l'upload")
        self.var_delete = ctk.BooleanVar(value=self.cfg.get("delete_original", False))
        self._check(c, "Elimina l'originale dopo un upload riuscito",
                    self.var_delete, cmd=self._on_delete_toggle, pady=(10, 4))
        self.var_delmode = ctk.StringVar(value=self.cfg.get("delete_mode", "trash"))
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=30, pady=4)
        ctk.CTkRadioButton(g, text="Sposta nel cestino (consigliato)", font=F(13),
                           variable=self.var_delmode, value="trash",
                           command=self._on_delmode).pack(side="left", padx=(0, 24))
        ctk.CTkRadioButton(g, text="Elimina definitivamente", font=F(13),
                           variable=self.var_delmode, value="permanent",
                           command=self._on_delmode).pack(side="left")
        if not TRASH_AVAILABLE and os.name != "nt":
            self._lbl(c, "(cestino su non-Windows: pip install send2trash)",
                      mut=True, size=11).pack(anchor="w", padx=16)
        self.var_autostop = ctk.BooleanVar(value=self.cfg.get("auto_stop", True))
        self._check(c, "Ferma la coda automaticamente quando finisce",
                    self.var_autostop, pady=(6, 14))

        g = ctk.CTkFrame(p, fg_color="transparent")
        g.pack(fill="x", padx=20, pady=(6, 20))
        self._btn(g, "Salva impostazioni", self.save_settings, width=170).pack(side="left")
        self._btn(g, "Apri cartella temp", self.open_tmp, COL_NEUTRAL,
                  COL_NEUTRAL_H, 160).pack(side="left", padx=10)
        return outer

    def _check(self, parent, text, var, cmd=None, pady=(4, 4)):
        cb = ctk.CTkCheckBox(parent, text=text, variable=var, font=F(13),
                             checkbox_width=20, checkbox_height=20,
                             corner_radius=5, fg_color=COL_ACC,
                             hover_color=COL_ACC_H, command=cmd)
        cb.pack(anchor="w", padx=16, pady=pady)
        return cb

    # ===== pagina LOG =======================================================
    def _build_log_page(self):
        p = self._page()
        self._title(p, "Log", "Cronologia della sessione corrente.")
        c = ctk.CTkFrame(p, fg_color=COL_CARD, corner_radius=12)
        c.pack(fill="both", expand=True, padx=20, pady=7)
        self.txt_log = ctk.CTkTextbox(c, font=("Consolas", 12), fg_color=COL_ROW_ALT,
                                      corner_radius=8, wrap="none")
        self.txt_log.pack(fill="both", expand=True, padx=12, pady=12)
        self.txt_log.configure(state="disabled")
        g = ctk.CTkFrame(p, fg_color="transparent")
        g.pack(fill="x", padx=20, pady=(0, 18))
        self._btn(g, "Salva log", self.save_log, width=130).pack(side="left")
        self._btn(g, "Pulisci", self.clear_log, COL_NEUTRAL, COL_NEUTRAL_H,
                  110).pack(side="left", padx=10)
        return p

    def log(self, text):
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {text}"
        self.log_lines.append(line)
        if len(self.log_lines) > 2000:
            del self.log_lines[:500]

        def _do():
            try:
                self.txt_log.configure(state="normal")
                self.txt_log.insert("end", line + "\n")
                self.txt_log.see("end")
                self.txt_log.configure(state="disabled")
            except Exception:
                pass
        self.ui(_do)

    def clear_log(self):
        self.log_lines = []
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.configure(state="disabled")

    def save_log(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".txt", initialfile="nobu_uploader_log.txt",
            filetypes=[("Testo", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(self.log_lines))
            messagebox.showinfo(APP_NAME, "Log salvato.")
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Errore: {e}")

    def _tmpdir(self):
        """Cartella di lavoro per conversioni e miniature. Metterla su un disco
        diverso da quello dei video riduce di molto il rallentamento del PC."""
        d = (self.cfg.get("tmp_dir") or "").strip() or TMP_DIR
        try:
            os.makedirs(d, exist_ok=True)
            return d
        except Exception:
            os.makedirs(TMP_DIR, exist_ok=True)
            return TMP_DIR

    def pick_tmp(self):
        d = filedialog.askdirectory(title="Cartella temporanea per le conversioni")
        if d:
            self.e_tmpdir.delete(0, "end")
            self.e_tmpdir.insert(0, d)
            self.cfg["tmp_dir"] = d
            self._write_config()

    def open_tmp(self):
        d = self._tmpdir()
        try:
            if os.name == "nt":
                os.startfile(d)
            else:
                subprocess.Popen(["xdg-open", d])
        except Exception as e:
            messagebox.showerror(APP_NAME, str(e))

    # ===== Drag and drop ====================================================
    def _register_dnd(self):
        if not DND_AVAILABLE:
            return
        try:
            self.queue_frame.drop_target_register(DND_FILES)
            self.queue_frame.dnd_bind("<<Drop>>", self._on_drop)
        except Exception:
            pass

    def _on_drop(self, event):
        try:
            paths = self.tk.splitlist(event.data)
        except Exception:
            paths = [event.data]
        added = 0
        for p in paths:
            p = p.strip("{}")
            if os.path.isdir(p):
                added += self._add_folder_path(p)
            elif os.path.isfile(p):
                self._enqueue(QueueItem(p))
                added += 1
        self._save_queue()
        self.set_status(f"Aggiunti {added} file (drag and drop).")
        self.log(f"Drag and drop: {added} file aggiunti.")

    # ===== Helpers UI =======================================================
    def ui(self, fn):
        try:
            self.after(0, fn)
        except Exception:
            pass

    def set_status(self, text):
        self.ui(lambda: self.lbl_status.configure(text=text))

    def set_account(self, text, color=None):
        def _do():
            self.lbl_account.configure(text=text)
            self.lbl_conn.configure(text="  " + (text.split(":")[-1].strip()[:22]))
            if color:
                self.dot_conn.configure(fg_color=color)
        self.ui(_do)

    # ===== Config persist ===================================================
    def _write_config(self):
        if self.master_password and CRYPTO_AVAILABLE:
            with open(CONFIG_PATH, "wb") as f:
                f.write(encrypt_config(self.cfg, self.master_password))
        else:
            save_json(CONFIG_PATH, self.cfg)

    def persist(self):
        self.cfg["api_id"] = self.e_api_id.get().strip()
        self.cfg["api_hash"] = self.e_api_hash.get().strip()
        self.cfg["phone"] = self.e_phone.get().strip()
        self.cfg["caption_tpl"] = self.e_caption.get()
        self.cfg["tags"] = self.e_tags.get()
        self._write_config()

    def _sync_settings_from_ui(self):
        """Legge tutte le impostazioni dai widget e le mette in cfg.
        Va chiamato dal thread GUI (Salva impostazioni / Avvia upload)."""
        self.cfg["part_mb"] = max(1, int(self.e_part.get().strip()))
        self.cfg["retries"] = max(1, int(self.e_retries.get().strip()))
        self.cfg["retry_base"] = float(self.e_backoff.get().strip())
        self.cfg["rate_limit_mb"] = max(0.0, float(self.e_rate.get().strip() or 0))
        self.cfg["low_prio"] = bool(self.var_lowprio.get())
        self.cfg["faststart"] = bool(self.var_faststart.get())
        self.cfg["tmp_dir"] = self.e_tmpdir.get().strip()
        RUNTIME["low_priority"] = self.cfg["low_prio"]
        self.cfg["crf"] = int(self.e_crf.get().strip())
        self.cfg["compress_min_mb"] = int(self.e_cmin.get().strip())
        self.cfg["auto_part"] = bool(self.var_autopart.get())
        self.cfg["checksum"] = bool(self.var_checksum.get())
        self.cfg["dedup"] = bool(self.var_dedup.get())
        self.cfg["fix_mp4"] = bool(self.var_fixmp4.get())
        self.cfg["fix_exts"] = self.e_fixexts.get()
        self.cfg["fix_reencode"] = bool(self.var_reencode.get())
        self.cfg["thumbnail"] = bool(self.var_thumb.get())
        self.cfg["metadata"] = bool(self.var_metadata.get())
        self.cfg["autotags"] = bool(self.var_autotags.get())
        self.cfg["compress"] = bool(self.var_compress.get())
        self.cfg["preset"] = self.dd_preset.get()
        self.cfg["scale"] = self.dd_scale.get()
        self.cfg["delete_original"] = bool(self.var_delete.get())
        self.cfg["delete_mode"] = self.var_delmode.get()
        self.cfg["auto_stop"] = bool(self.var_autostop.get())
        # caption e tag: letti qui una volta, cosi' il worker non tocca Tk
        self.cfg["caption_tpl"] = self.e_caption.get()
        self.cfg["tags"] = self.e_tags.get()

    def save_settings(self):
        try:
            self._sync_settings_from_ui()
        except ValueError:
            messagebox.showerror(APP_NAME, "Valori numerici non validi.")
            return
        self._write_config()
        messagebox.showinfo(APP_NAME, "Impostazioni salvate.")
        self.log("Impostazioni salvate.")

    def _persist_delete_prefs(self):
        self.cfg["delete_original"] = bool(self.var_delete.get())
        self.cfg["delete_mode"] = self.var_delmode.get()
        self._write_config()

    def _on_delete_toggle(self):
        if self.var_delete.get() and self.var_delmode.get() == "permanent":
            self._confirm_permanent()
        self._persist_delete_prefs()

    def _on_delmode(self):
        if self.var_delete.get() and self.var_delmode.get() == "permanent":
            self._confirm_permanent()
        self._persist_delete_prefs()

    def _confirm_permanent(self):
        ok = messagebox.askyesno(
            APP_NAME,
            "ATTENZIONE: l'eliminazione DEFINITIVA cancella l'originale senza cestino, "
            "in modo irreversibile, subito dopo l'upload.\n\n"
            "Sei sicuro? (consigliato: usa il cestino)")
        if not ok:
            self.var_delmode.set("trash")
            self._persist_delete_prefs()

    def set_password(self):
        if not CRYPTO_AVAILABLE:
            messagebox.showerror(APP_NAME, "Installa 'cryptography' prima.")
            return
        p1 = self._ask_password("Nuova password:")
        if not p1:
            return
        if p1 != self._ask_password("Conferma password:"):
            messagebox.showerror(APP_NAME, "Le password non coincidono.")
            return
        self.master_password = p1
        self.persist()
        self.lbl_sec.configure(text="Config attuale: cifrata")
        messagebox.showinfo(APP_NAME, "Config cifrata.")

    def remove_password(self):
        self.master_password = None
        self.persist()
        self.lbl_sec.configure(text="Config attuale: in chiaro")
        messagebox.showinfo(APP_NAME, "Password rimossa.")

    # ===== Connessione / login =============================================
    def _get_client(self):
        try:
            api_id = int(self.e_api_id.get().strip())
        except ValueError:
            raise ValueError("API ID deve essere numerico.")
        api_hash = self.e_api_hash.get().strip()
        if not api_hash:
            raise ValueError("API HASH mancante.")
        return TelegramClient(StringSession(self.cfg.get("session", "")), api_id, api_hash)

    def connect(self):
        self.persist()
        self.connecting = True

        async def _co():
            try:
                self.client = self._get_client()
                await self.client.connect()
                if await self.client.is_user_authorized():
                    await self._post_auth()
                else:
                    self.set_account("Stato: non autorizzato, esegui il login.", COL_WARN)
            except Exception as e:
                self.set_account(f"Errore connessione: {e}", COL_DANGER)
                self.log(f"Errore connessione: {e}")
            finally:
                self.connecting = False

        self.aloop.submit(_co())

    def send_code(self):
        self.persist()

        async def _co():
            try:
                if self.client is None:
                    self.client = self._get_client()
                if not self.client.is_connected():
                    await self.client.connect()
                sent = await self.client.send_code_request(self.e_phone.get().strip())
                self._phone_code_hash = sent.phone_code_hash
                self.set_account("Codice inviato su Telegram.", COL_WARN)
                self.log("Codice di accesso inviato.")
            except Exception as e:
                self.set_account(f"Errore invio codice: {e}", COL_DANGER)
                self.log(f"Errore invio codice: {e}")

        self.aloop.submit(_co())

    def do_login(self):
        phone = self.e_phone.get().strip()
        code = self.e_code.get().strip()
        pwd = self.e_2fa.get().strip()

        async def _co():
            try:
                if self.client is None or not self.client.is_connected():
                    self.client = self._get_client()
                    await self.client.connect()
                try:
                    await self.client.sign_in(phone=phone, code=code,
                                              phone_code_hash=self._phone_code_hash)
                except tg_errors.SessionPasswordNeededError:
                    if not pwd:
                        self.set_account("Serve la password 2FA.", COL_WARN)
                        return
                    await self.client.sign_in(password=pwd)
                await self._post_auth()
            except tg_errors.PhoneCodeInvalidError:
                self.set_account("Codice errato.", COL_DANGER)
            except Exception as e:
                self.set_account(f"Errore login: {e}", COL_DANGER)
                self.log(f"Errore login: {e}")

        self.aloop.submit(_co())

    async def _post_auth(self):
        self.me = await self.client.get_me()
        self.authorized = True
        self.is_premium = bool(getattr(self.me, "premium", False))
        self.cfg["session"] = self.client.session.save()
        # soglia split coerente col tipo di account
        if self.cfg.get("auto_part", True):
            want = PREMIUM_PART_MB if self.is_premium else DEFAULT_PART_MB
            self.cfg["part_mb"] = want
            self.ui(lambda: (self.e_part.delete(0, "end"), self.e_part.insert(0, str(want))))
        self._write_config()
        uname = self.me.username or self.me.first_name or "utente"
        kind = "Premium" if self.is_premium else "standard"
        self.set_account(f"Connesso: @{uname} ({kind})", COL_OK)
        self.log(f"Connesso come @{uname} ({kind}), soglia split "
                 f"{self.cfg.get('part_mb')} MB.")
        await self._load_dialogs_async()
        if not self.consumer_started:
            self.consumer_started = True
            self.aloop.submit(self._consumer())

    def logout(self):
        async def _co():
            try:
                if self.client:
                    await self.client.log_out()
            except Exception:
                pass
            self.cfg["session"] = ""
            self._write_config()
            self.client = None
            self.authorized = False
            self.started = False
            self.set_account("Disconnesso.", COL_DANGER)
            self.log("Disconnesso.")

        self.aloop.submit(_co())

    # ===== Canali ===========================================================
    def load_dialogs(self):
        if not self.client:
            messagebox.showwarning(APP_NAME, "Connettiti prima.")
            return
        self.aloop.submit(self._load_dialogs_async())

    async def _load_dialogs_async(self):
        try:
            found = []
            async for d in self.client.iter_dialogs():
                if d.is_channel or d.is_group:
                    found.append((d.name or str(d.id), d.entity, d.id))
            self.dialogs = []
            used = set()
            for name, ent, cid in found:
                disp = name
                if disp in used:
                    disp = f"{name} [{cid}]"
                used.add(disp)
                self.dialogs.append((disp, ent, cid))
            self.dialog_map = {d[0]: d for d in self.dialogs}

            last = self.cfg.get("last_channel_id")
            chosen = None
            for tup in self.dialogs:
                if tup[2] == last:
                    chosen = tup
                    break
            if chosen is None and self.dialogs:
                chosen = self.dialogs[0]

            def _do():
                self._apply_dialog_filter()
                if chosen:
                    self.dd_channel.set(chosen[0])
                    self.selected_entity = chosen[1]
                    self.selected_id = chosen[2]
                    self.lbl_dest.configure(text=f"id {chosen[2]}")
            self.ui(_do)
            self.set_status(f"{len(self.dialogs)} destinazioni caricate.")
            self.log(f"{len(self.dialogs)} canali/gruppi caricati.")
        except Exception as e:
            self.set_status(f"Errore canali: {e}")
            self.log(f"Errore caricamento canali: {e}")

    def _apply_dialog_filter(self):
        txt = self.e_filter.get().strip().lower()
        names = [n for n, _, _ in self.dialogs if not txt or txt in n.lower()]
        if not names:
            names = ["(nessun risultato)"]
        self.dd_channel.configure(values=names)

    def on_channel_select(self, name):
        tup = self.dialog_map.get(name)
        if not tup:
            return
        self.selected_entity = tup[1]
        self.selected_id = tup[2]
        self.cfg["last_channel_id"] = tup[2]
        self._write_config()
        self.lbl_dest.configure(text=f"id {tup[2]}")

    # ===== Coda =============================================================
    def add_files(self):
        paths = filedialog.askopenfilenames(title="Seleziona file")
        for p in paths:
            self._enqueue(QueueItem(p))
        if paths:
            self._save_queue()
            self.log(f"Aggiunti {len(paths)} file.")

    def add_folder(self):
        folder = filedialog.askdirectory(title="Seleziona cartella")
        if folder:
            n = self._add_folder_path(folder)
            self.set_status(f"Aggiunti {n} file.")
            self.log(f"Cartella '{os.path.basename(folder)}': {n} file aggiunti.")
            self._save_queue()

    def _add_folder_path(self, folder):
        base = os.path.dirname(folder)
        count = 0
        for root, _dirs, files in os.walk(folder):
            for fn in sorted(files):
                full = os.path.join(root, fn)
                self._enqueue(QueueItem(full, rel_caption=os.path.relpath(full, base)))
                count += 1
        return count

    def _enqueue(self, item):
        self.queue.append(item)
        # la riga grafica esiste solo fino al limite: gli altri file restano in
        # coda (dati) ma senza widget, per non far crashare Tk con migliaia di righe
        if self._rows_shown < MAX_ROWS:
            self._add_queue_row(item)
            self._rows_shown += 1
        else:
            self._hidden_count += 1
        self._update_queue_info()

    def _update_queue_info(self):
        tot = len(self.queue)
        done = sum(1 for i in self.queue if i.state == ST_DONE)
        err = sum(1 for i in self.queue if i.state == ST_ERR)
        parts = [f"{tot} file"]
        if done:
            parts.append(f"{done} completati")
        if err:
            parts.append(f"{err} errori")
        if self._hidden_count:
            parts.append(f"{self._hidden_count} righe nascoste")
        try:
            self.lbl_queue_info.configure(text="   -   ".join(parts) if tot else "")
        except Exception:
            pass

    def _add_queue_row(self, item):
        row = ctk.CTkFrame(self.queue_frame, fg_color=COL_ROW, corner_radius=8)
        row.pack(fill="x", padx=4, pady=2)
        row.grid_columnconfigure(0, weight=1)
        row.grid_columnconfigure(1, minsize=100)
        row.grid_columnconfigure(2, minsize=170)
        row.grid_columnconfigure(3, minsize=250)
        row.grid_columnconfigure(4, minsize=40)
        item.row = row

        name = item.name if len(item.name) <= 52 else item.name[:49] + "..."
        lab = ctk.CTkLabel(row, text=name, anchor="w", font=F(12))
        lab.grid(row=0, column=0, padx=(12, 6), pady=8, sticky="ew")
        ctk.CTkLabel(row, text=human_size(item.size), anchor="e", font=F(11),
                     text_color=COL_MUT).grid(row=0, column=1, padx=6, sticky="e")
        bar = ctk.CTkProgressBar(row, width=150, height=8, corner_radius=4,
                                 progress_color=COL_ACC, fg_color=COL_ROW_ALT)
        bar.set(item.progress)
        bar.grid(row=0, column=2, padx=10)
        st = ctk.CTkLabel(row, text=item.status, anchor="w", font=F(11),
                          text_color=COL_MUT)
        st.grid(row=0, column=3, padx=6, sticky="w")
        x = ctk.CTkButton(row, text="x", width=26, height=24, corner_radius=6,
                          font=F(12, True), fg_color=COL_NEUTRAL,
                          hover_color=COL_DANGER,
                          command=lambda it=item: self._remove_item(it))
        x.grid(row=0, column=4, padx=(4, 10))
        item._bar = bar
        item._status_lbl = st

    def _update_row(self, item):
        if not item.row:
            return

        def _do():
            try:
                item._bar.set(item.progress)
                item._status_lbl.configure(text=item.status)
                if item.state == ST_DONE:
                    item._bar.configure(progress_color=COL_OK)
                    item._status_lbl.configure(text_color=COL_OK)
                elif item.state == ST_ERR:
                    item._bar.configure(progress_color=COL_DANGER)
                    item._status_lbl.configure(text_color=COL_DANGER)
                elif item.state in (ST_SKIP, ST_CANCEL):
                    item._bar.configure(progress_color=COL_WARN)
                    item._status_lbl.configure(text_color=COL_WARN)
                else:
                    item._bar.configure(progress_color=COL_ACC)
                    item._status_lbl.configure(text_color=COL_MUT)
            except Exception:
                pass
        self.ui(_do)

    def _remove_item(self, item):
        if item is self.current_item:
            messagebox.showinfo(APP_NAME, "File in corso: usa 'Salta corrente'.")
            return
        try:
            self.queue.remove(item)
        except ValueError:
            pass
        if item.row:
            item.row.destroy()
            self._rows_shown = max(0, self._rows_shown - 1)
        self._update_queue_info()
        self._save_queue()

    def clear_done(self):
        gone = [i for i in self.queue if i.state in (ST_DONE, ST_SKIP)]
        for i in gone:
            if i.row:
                i.row.destroy()
                self._rows_shown = max(0, self._rows_shown - 1)
            self.queue.remove(i)
        self._update_queue_info()
        self._save_queue()
        self.set_status(f"Rimossi {len(gone)} elementi completati.")

    def retry_failed(self):
        n = 0
        for i in self.queue:
            if i.state in (ST_ERR, ST_CANCEL):
                i.state = ST_QUEUED
                i.status = "In coda"
                i.progress = 0.0
                self._update_row(i)
                n += 1
        self._save_queue()
        self.set_status(f"{n} file rimessi in coda.")
        self.log(f"Riprova: {n} file rimessi in coda.")

    def clear_queue(self):
        if self.current_item:
            messagebox.showinfo(APP_NAME, "Upload in corso: metti in pausa o salta prima.")
            return
        self.queue.clear()
        for w in self.queue_frame.winfo_children():
            w.destroy()
        self._rows_shown = 0
        self._hidden_count = 0
        self._update_queue_info()
        self._save_queue()
        self.set_status("Coda svuotata.")

    def _save_queue(self):
        pending = [{"path": it.path, "rel": it.rel_caption}
                   for it in self.queue if it.state in (ST_QUEUED, ST_WORK, ST_ERR)]
        save_json(QUEUE_PATH, pending)

    def _restore_queue(self):
        data = load_json(QUEUE_PATH, [])
        n = 0
        for entry in data:
            try:
                p = entry.get("path")
                if p and os.path.isfile(p):
                    self._enqueue(QueueItem(p, rel_caption=entry.get("rel")))
                    n += 1
            except Exception:
                continue
        self._update_queue_info()
        if n:
            self.set_status(f"Ripristinati {n} file dalla coda precedente.")
            self.log(f"Coda precedente ripristinata: {n} file.")

    # ===== Controlli ========================================================
    def start_uploads(self):
        # all'avvio la connessione automatica impiega qualche secondo: senza
        # questo controllo il pulsante rispondeva "Connettiti prima" a chi era
        # gia' loggato e aveva solo premuto troppo presto.
        if not self.authorized:
            if self.connecting or (self.cfg.get("session") and not self.client):
                messagebox.showinfo(APP_NAME, "Connessione in corso, riprova tra un istante.")
            else:
                messagebox.showwarning(APP_NAME, "Connettiti prima (scheda Account).")
            return
        if not self.selected_entity:
            messagebox.showwarning(APP_NAME, "Seleziona una destinazione.")
            return
        pend = sum(1 for i in self.queue if i.state == ST_QUEUED)
        if not pend:
            fall = sum(1 for i in self.queue if i.state in (ST_ERR, ST_CANCEL))
            if fall:
                messagebox.showinfo(
                    APP_NAME, f"Nessun file da caricare: {fall} sono in errore o "
                              "annullati.\nUsa 'Riprova falliti' per rimetterli in coda.")
            else:
                messagebox.showinfo(APP_NAME, "Nessun file in coda.")
            return
        try:
            self._sync_settings_from_ui()
            self._write_config()
        except ValueError:
            messagebox.showerror(APP_NAME, "Impostazioni non valide (valori numerici).")
            return
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Impossibile salvare le impostazioni: {e}")
            return
        # rete di sicurezza: se per qualsiasi motivo il consumer non e' mai
        # partito, il pulsante sarebbe un buco nero. Lo avviamo qui.
        if not self.consumer_started:
            self.consumer_started = True
            self.aloop.submit(self._consumer())
            self.log("Consumer avviato dal pulsante Avvia.")
        self.paused = False
        self.started = True
        self.btn_pause.configure(text="Pausa", fg_color=COL_NEUTRAL,
                                 hover_color=COL_NEUTRAL_H)
        self.btn_start.configure(text="In esecuzione", fg_color=COL_NEUTRAL,
                                 hover_color=COL_NEUTRAL_H)
        self.set_status(f"Upload avviato: {pend} file da caricare.")
        self.log(f"Coda avviata: {pend} file.")

    def stop_uploads(self):
        self.started = False
        self.cancel_current = True
        self.btn_start.configure(text="Avvia upload", fg_color=COL_OK, hover_color=COL_OK_H)
        self.set_status("Coda fermata.")
        self.log("Coda fermata dall'utente.")

    def _queue_finished(self):
        self.started = False
        self.ui(lambda: self.btn_start.configure(text="Avvia upload", fg_color=COL_OK,
                                                 hover_color=COL_OK_H))
        self.set_status("Coda completata.")
        self.log("Coda completata.")

    def toggle_pause(self):
        self.paused = not self.paused
        self.btn_pause.configure(text="Riprendi" if self.paused else "Pausa",
                                 fg_color=COL_WARN if self.paused else COL_NEUTRAL,
                                 hover_color=COL_WARN_H if self.paused else COL_NEUTRAL_H)
        self.set_status("In pausa." if self.paused else "Ripreso.")

    def skip_current(self):
        if self.current_item:
            self.cancel_current = True
            self.set_status("Annullo il file corrente...")

    # ===== tick UI (statistiche globali) ====================================
    def _tick(self):
        try:
            total = sum(i.size for i in self.queue) or 0
            done_b = 0.0
            for i in self.queue:
                if i.state == ST_DONE:
                    done_b += i.size
                elif i.state == ST_WORK:
                    done_b += i.size * i.progress
            frac = (done_b / total) if total else 0.0
            self.pb_global.set(min(frac, 1.0))
            ndone = sum(1 for i in self.queue if i.state == ST_DONE)
            if self.queue:
                rem = max(total - done_b, 0)
                eta = human_eta(rem / self.cur_speed) if self.cur_speed > 0 else "-"
                self.lbl_global.configure(
                    text=f"{ndone}/{len(self.queue)} file   -   "
                         f"{human_size(done_b)} / {human_size(total)}   -   "
                         f"{human_speed(self.cur_speed)}   -   ETA totale {eta}")
            else:
                self.lbl_global.configure(text="Nessun file in coda.")
            self._update_queue_info()
            # il pulsante viene riallineato qui, sul thread grafico: cosi' non
            # puo' restare bloccato su "In esecuzione" se un aggiornamento
            # lanciato dal thread di upload va perso.
            atteso = "In esecuzione" if self.started else "Avvia upload"
            if self.btn_start.cget("text") != atteso:
                self.btn_start.configure(
                    text=atteso,
                    fg_color=COL_NEUTRAL if self.started else COL_OK,
                    hover_color=COL_NEUTRAL_H if self.started else COL_OK_H)
        except Exception:
            pass
        self.after(700, self._tick)

    # ===== Consumer =========================================================
    async def _consumer(self):
        while True:
            if not self.started or self.paused or not self.selected_entity:
                await asyncio.sleep(0.3)
                continue
            item = None
            for it in self.queue:
                if it.state == ST_QUEUED:
                    item = it
                    break
            if item is None:
                if self.cfg.get("auto_stop", True):
                    self._queue_finished()
                await asyncio.sleep(0.5)
                continue

            self.current_item = item
            self.cancel_current = False
            item.state = ST_WORK
            try:
                await self._upload_item(item)
            except UploadCancelled:
                item.state = ST_CANCEL
                item.status = "Annullato"
                self._update_row(item)
                self.log(f"Annullato: {item.name}")
            except Exception as e:
                item.state = ST_ERR
                item.status = f"Errore: {str(e)[:60]}"
                self._update_row(item)
                self.set_status(f"Errore {item.name}: {e}")
                self.log(f"ERRORE {item.name}: {e}")
                traceback.print_exc()
            finally:
                self.current_item = None
                self.cur_speed = 0.0
                self._save_queue()
            await asyncio.sleep(0.2)

    # ===== Tag / caption ====================================================
    def _build_tags(self, item, meta, out_ext=None):
        tags = []
        if self.cfg.get("autotags", True):
            if meta:
                h = meta.get("height") or 0
                if h >= 2000:
                    tags.append("#4k")
                elif h >= 1000:
                    tags.append("#1080p")
                elif h >= 700:
                    tags.append("#720p")
                elif h:
                    tags.append(f"#{h}p")
                codec = sanitize_tag(meta.get("codec") or "")
                if codec:
                    tags.append("#" + codec)
            ext = (out_ext or os.path.splitext(item.name)[1]).lstrip(".").lower()
            if ext:
                tags.append("#" + sanitize_tag(ext))
            folder = os.path.dirname(item.rel_caption)
            if folder:
                top = sanitize_tag(folder.replace("\\", "/").split("/")[0])
                if top:
                    tags.append("#" + top)
        for tok in re.split(r"[ ,]+", self.cfg.get("tags", "") or ""):
            if tok:
                tags.append(tok if tok.startswith("#") else "#" + sanitize_tag(tok))
        seen, out = set(), []
        for tg in tags:
            if tg not in seen and tg != "#":
                seen.add(tg)
                out.append(tg)
        return out

    def _build_caption(self, item, meta, tags, display_name=None, extra=""):
        tpl = self.cfg.get("caption_tpl") or "{name}"
        res = f"{meta['width']}x{meta['height']}" if meta and meta.get("width") else "-"
        dur = human_dur(meta.get("duration")) if meta else "-"
        codec = meta.get("codec") if meta else "-"
        try:
            cap = tpl.format(name=display_name or item.name,
                             size=human_size(item.size), rel=item.rel_caption,
                             date=datetime.now().strftime("%Y-%m-%d %H:%M"),
                             duration=dur, res=res, codec=codec, tags=" ".join(tags))
        except Exception:
            cap = display_name or item.name
        return (cap + extra)[:1024]

    # ===== Deduplica ========================================================
    def _dedup_key(self):
        return str(self.selected_id)

    def _is_duplicate(self, sig):
        return sig in self.uploaded.get(self._dedup_key(), [])

    def _mark_uploaded(self, sig):
        k = self._dedup_key()
        self.uploaded.setdefault(k, [])
        if sig not in self.uploaded[k]:
            self.uploaded[k].append(sig)
            save_json(UPLOADED_PATH, self.uploaded)

    # ===== Progress =========================================================
    def _make_progress(self, item, base=0.0, span=1.0):
        state = {"last_t": time.time(), "last_b": 0, "t0": time.time()}
        # limite di banda: MB/s, 0 = nessun limite
        limite = float(self.cfg.get("rate_limit_mb", 0) or 0) * 1024 * 1024

        def cb(current, total):
            if self.cancel_current:
                raise UploadCancelled()
            frac = (current / total) if total else 0
            item.progress = base + frac * span
            now = time.time()
            dt = now - state["last_t"]
            if dt >= 0.5:
                speed = (current - state["last_b"]) / dt
                state["last_t"] = now
                state["last_b"] = current
                self.cur_speed = speed
                item.speed = human_speed(speed)
                item.eta = human_eta((total - current) / speed if speed > 0 else None)
            item.status = f"Carico {int(item.progress*100)}%   {item.speed or '-'}   ETA {item.eta or '-'}"
            self._update_row(item)
            if limite > 0:
                # Telethon attende il valore restituito se e' awaitable: cosi'
                # rallentiamo l'upload senza bloccare il resto dell'app.
                atteso = current / limite
                ritardo = atteso - (now - state["t0"])
                if ritardo > 0:
                    return asyncio.sleep(min(ritardo, 5.0))
            return None
        return cb

    # ===== Retry + floodwait ================================================
    async def _run_with_retry(self, factory, item):
        attempts = int(self.cfg.get("retries", 3))
        base = float(self.cfg.get("retry_base", 3))
        tries = 0
        while True:
            if self.cancel_current:
                raise UploadCancelled()
            while self.paused:
                await asyncio.sleep(0.4)
            try:
                return await factory()
            except UploadCancelled:
                raise
            except tg_errors.FloodWaitError as e:
                wait = int(e.seconds) + 1
                self.log(f"FloodWait di {wait}s su {item.name}")
                for s in range(wait):
                    if self.cancel_current:
                        raise UploadCancelled()
                    item.status = f"FloodWait: {wait - s}s"
                    self._update_row(item)
                    await asyncio.sleep(1)
            except (ConnectionError, asyncio.TimeoutError, OSError, tg_errors.RPCError):
                tries += 1
                if tries >= attempts:
                    raise
                wait = base * (2 ** (tries - 1))
                item.status = f"Errore rete: retry {tries}/{attempts} tra {int(wait)}s"
                self._update_row(item)
                self.log(f"Retry {tries}/{attempts} su {item.name} tra {int(wait)}s")
                await asyncio.sleep(wait)

    # ===== Preparazione media (conversione MP4) =============================
    async def _prepare_media(self, item, temps):
        """Applica compressione o remux. Ritorna (percorso_da_caricare, nome_mostrato)."""
        loop = asyncio.get_event_loop()
        path = item.path
        name = item.name
        ext = os.path.splitext(name)[1].lower()
        base_no_ext = os.path.splitext(name)[0]

        if not self.ffmpeg or not is_video(path):
            return path, name

        meta0 = await loop.run_in_executor(None, probe_video, self.ffprobe, path)
        lavoro = self._tmpdir()
        veloce = bool(self.cfg.get("faststart", True))

        # 1) compressione esplicita: produce sempre un MP4, copre anche i .ts
        if (self.cfg.get("compress", False)
                and item.size >= int(self.cfg.get("compress_min_mb", 50)) * 1024 * 1024):
            dst = unique_path(os.path.join(lavoro, base_no_ext + ".nobu_h264.mp4"))

            def _p(frac, info=""):
                item.progress = frac
                fase = "Finalizzo MP4" if info.startswith("finalizzo") else "Comprimo H264"
                item.status = f"{fase} {min(100, int(round(frac*100)))}%"
                # il dettaglio va in basso: nella riga allargherebbe la colonna
                self.set_status(f"{item.name}  -  compressione H264 "
                                f"{min(100, int(round(frac*100)))}%   {info}")
                self._update_row(item)

            item.status = "Comprimo H264 0%"
            self._update_row(item)
            self.log(f"Compressione H264: {name}")
            await loop.run_in_executor(None, lambda: encode_h264(
                self.ffmpeg, path, dst,
                int(self.cfg.get("crf", 23)), self.cfg.get("preset", "medium"),
                self.cfg.get("scale", "originale"), meta0, _p,
                lambda: self.cancel_current, veloce))
            temps.append(dst)
            item.progress = 0.0
            self.log(f"Compresso: {human_size(item.size)} -> "
                     f"{human_size(os.path.getsize(dst))}")
            return dst, base_no_ext + ".mp4"

        # 2) remux: cambia solo il contenitore, senza ricodificare
        fix_exts = parse_ext_list(self.cfg.get("fix_exts", DEFAULT_FIX_EXTS))
        if self.cfg.get("fix_mp4", True) and ext in fix_exts:
            dst = unique_path(os.path.join(lavoro, base_no_ext + ".nobu_mp4.mp4"))

            def _p(frac, info=""):
                item.progress = frac
                # quando ffmpeg smette di stampare siamo nella riscrittura finale
                # dell'indice: la riga deve dirlo, non restare su "Converto"
                fase = "Finalizzo MP4" if info.startswith("finalizzo") else "Converto in MP4"
                item.status = f"{fase} {min(100, int(round(frac*100)))}%"
                self.set_status(f"{item.name}  -  conversione MP4 "
                                f"{min(100, int(round(frac*100)))}%   {info}")
                self._update_row(item)

            item.status = "Converto in MP4..."
            self._update_row(item)
            self.log(f"Remux {ext} -> .mp4: {name} ({human_size(item.size)})")
            t_conv = time.time()
            ok, why = await loop.run_in_executor(None, lambda: remux_to_mp4(
                self.ffmpeg, path, dst, meta0, _p, lambda: self.cancel_current,
                veloce))
            if ok:
                temps.append(dst)
                item.progress = 0.0
                self.log("Convertito in MP4: %s (%s -> %s in %s)"
                         % (base_no_ext + ".mp4", human_size(item.size),
                            human_size(os.path.getsize(dst)),
                            human_eta(time.time() - t_conv)))
                return dst, base_no_ext + ".mp4"

            self.log(f"Remux fallito ({why[:120]})")
            if self.cfg.get("fix_reencode", True):
                dst2 = unique_path(os.path.join(lavoro, base_no_ext + ".nobu_fix.mp4"))

                def _p2(frac, info=""):
                    item.progress = frac
                    fase = "Finalizzo MP4" if info.startswith("finalizzo") else "Ricodifico in MP4"
                    item.status = f"{fase} {min(100, int(round(frac*100)))}%"
                    self.set_status(f"{item.name}  -  ricodifica MP4 "
                                    f"{min(100, int(round(frac*100)))}%   {info}")
                    self._update_row(item)

                item.status = "Ricodifico in MP4..."
                self._update_row(item)
                self.log(f"Ricodifica H264 di ripiego: {name}")
                await loop.run_in_executor(None, lambda: encode_h264(
                    self.ffmpeg, path, dst2,
                    int(self.cfg.get("crf", 23)), self.cfg.get("preset", "veryfast"),
                    self.cfg.get("scale", "originale"), meta0, _p2,
                    lambda: self.cancel_current, veloce))
                temps.append(dst2)
                item.progress = 0.0
                return dst2, base_no_ext + ".mp4"

            self.log("Carico il file originale senza conversione.")
        return path, name

    # ===== Upload item ======================================================
    async def _upload_item(self, item):
        loop = asyncio.get_event_loop()
        temps = []
        thumb = None
        try:
            # deduplica sull'originale
            if self.cfg.get("dedup", False):
                item.status = "Firma..."
                self._update_row(item)
                sig = await loop.run_in_executor(None, quick_sig, item.path)
                if self._is_duplicate(sig):
                    item.progress = 1.0
                    item.state = ST_SKIP
                    item.status = "Duplicato, saltato"
                    self._update_row(item)
                    self.log(f"Duplicato saltato: {item.name}")
                    return
                item.sig = sig

            upload_path, display_name = await self._prepare_media(item, temps)

            # metadati sul file finale
            meta = None
            if self.cfg.get("metadata", True) and self.ffprobe and is_video(upload_path):
                # stato esplicito: senza, la riga restava sull'ultima percentuale
                # della conversione e sembrava bloccata li'
                item.status = "Leggo i metadati..."
                self._update_row(item)
                self.set_status(f"{item.name}  -  lettura metadati")
                meta = await loop.run_in_executor(None, probe_video, self.ffprobe, upload_path)

            # miniatura
            if (self.cfg.get("thumbnail", True) and self.ffmpeg
                    and is_video(upload_path) and meta):
                item.status = "Creo la miniatura..."
                self._update_row(item)
                self.set_status(f"{item.name}  -  creazione miniatura")
                tp = unique_path(os.path.join(self._tmpdir(),
                                              "thumb_%d.jpg" % int(time.time() * 1000)))
                thumb = await loop.run_in_executor(
                    None, make_thumb, self.ffmpeg, upload_path, tp, meta.get("duration"))

            out_ext = os.path.splitext(display_name)[1]
            tags = self._build_tags(item, meta, out_ext)
            up_size = os.path.getsize(upload_path)
            threshold = int(self.cfg.get("part_mb", DEFAULT_PART_MB)) * 1024 * 1024

            if up_size <= threshold:
                item.status = "Caricamento"
                self._update_row(item)
                cb = self._make_progress(item)
                caption = self._build_caption(item, meta, tags, display_name)

                attrs = None
                supports_streaming = False
                force_document = True
                if self.cfg.get("metadata", True) and meta and is_video(upload_path):
                    attrs = [DocumentAttributeVideo(
                        int(meta.get("duration") or 0),
                        meta.get("width") or 0, meta.get("height") or 0,
                        supports_streaming=True)]
                    supports_streaming = True
                    force_document = False

                await self._run_with_retry(
                    lambda: self.client.send_file(
                        self.selected_entity, upload_path, caption=caption,
                        progress_callback=cb, force_document=force_document,
                        supports_streaming=supports_streaming, attributes=attrs,
                        thumb=thumb),
                    item)
            else:
                await self._upload_split(item, upload_path, up_size, display_name,
                                         threshold, meta, tags)

            item.progress = 1.0
            item.state = ST_DONE
            item.status = "Completato"
            self._update_row(item)
            self.log(f"Caricato: {display_name} ({human_size(up_size)})")

            if self.cfg.get("dedup", False) and item.sig:
                self._mark_uploaded(item.sig)

            # elimina originale
            if self.cfg.get("delete_original", False):
                last_err = None
                for _attempt in range(3):
                    try:
                        self._remove_original(item.path)
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        await asyncio.sleep(1.0)   # file forse ancora bloccato
                if last_err is None:
                    dest = "cestino" if self.cfg.get("delete_mode", "trash") == "trash" \
                        else "eliminato"
                    item.status = f"Completato (originale: {dest})"
                    self.log(f"Originale rimosso ({dest}): {item.name}")
                else:
                    item.status = f"Completato (NO delete: {last_err})"
                    self.log(f"Impossibile rimuovere l'originale: {last_err}")
                self._update_row(item)
        finally:
            if thumb:
                temps.append(thumb)
            for t in temps:
                if t and os.path.exists(t):
                    try:
                        os.remove(t)
                    except Exception:
                        pass

    def _remove_original(self, path):
        mode = self.cfg.get("delete_mode", "trash")
        if mode == "trash":
            move_to_trash(path)
        else:
            os.remove(path)

    async def _upload_split(self, item, upload_path, up_size, display_name,
                            threshold, meta, tags):
        loop = asyncio.get_event_loop()
        digest = None
        if self.cfg.get("checksum", True):
            item.status = "Calcolo checksum..."
            self._update_row(item)

            def _hp(done, total):
                item.progress = 0.0
                item.status = f"Checksum {int(done/total*100)}%"
                self._update_row(item)

            digest = await loop.run_in_executor(
                None, lambda: sha256_file(upload_path, progress=_hp))

        total_parts = math.ceil(up_size / threshold)
        self.log(f"Split di {display_name} in {total_parts} parti.")
        for idx in range(1, total_parts + 1):
            if self.cancel_current:
                raise UploadCancelled()
            start = (idx - 1) * threshold
            length = min(threshold, up_size - start)
            part_name = f"{display_name}.part{idx:03d}"
            base = (idx - 1) / total_parts
            span = 1.0 / total_parts
            cap = self._build_caption(item, meta, tags, display_name,
                                      extra=f"  [parte {idx}/{total_parts}]")

            async def factory(_s=start, _l=length, _n=part_name, _c=cap, _b=base, _sp=span):
                cb = self._make_progress(item, base=_b, span=_sp)
                fh = open(upload_path, "rb")
                try:
                    fh.seek(_s)
                    handle = await self.client.upload_file(
                        SliceReader(fh, _l), file_size=_l, file_name=_n,
                        progress_callback=cb)
                    await self.client.send_file(self.selected_entity, handle,
                                                caption=_c, force_document=True)
                finally:
                    fh.close()

            await self._run_with_retry(factory, item)
            item.status = f"Parte {idx}/{total_parts} inviata"
            self._update_row(item)

        reassemble = "copy /b " + "+".join(
            f"{display_name}.part{j:03d}" for j in range(1, total_parts + 1)) + f" {display_name}"
        manifest = (f"MANIFEST - {display_name}\n"
                    f"Dimensione: {up_size} byte ({human_size(up_size)})\n"
                    f"Parti: {total_parts}\n")
        if tags:
            manifest += "Tag: " + " ".join(tags) + "\n"
        if digest:
            manifest += f"SHA-256: {digest}\n"
        manifest += f"Ricomponi (Windows):\n{reassemble}\n"
        manifest += f"Oppure: python ricomponi.py {display_name}.part001"
        try:
            await self.client.send_message(self.selected_entity, manifest[:4096])
        except Exception:
            pass

    # ===== Chiusura =========================================================
    def _on_close(self):
        try:
            self._sync_settings_from_ui()
        except Exception:
            pass
        try:
            self._save_queue()
            self.persist()
        except Exception:
            pass
        try:
            if self.client:
                self.aloop.submit(self.client.disconnect())
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
