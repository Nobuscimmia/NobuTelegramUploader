#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build.py  -  Script di build per NobuTelegramUploader
Nobuscimmia / artianova

Cosa fa:
  1. Verifica i tool (pyinstaller, ISCC opzionale)
  2. Controlla che il sorgente sia compatibile cp1252 (problema ricorrente Windows)
  3. Pulisce build/ dist/ precedenti
  4. Esegue PyInstaller con lo .spec
  5. (Opzionale) esegue Inno Setup per generare l'installer

Uso:
  python build.py              # build exe
  python build.py --installer  # build exe + installer Inno Setup
  python build.py --check      # solo controllo cp1252 del sorgente
"""

import os
import re
import sys
import shutil
import subprocess

SRC = "nobu_telegram_uploader.py"
SPEC = "nobu_telegram_uploader.spec"
ISS = "installer.iss"

# percorsi comuni del compilatore Inno Setup
ISCC_CANDIDATES = [
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
    r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe",
]


def check_cp1252(path):
    """Verifica che il file sia codificabile in cp1252 (encoding di default
    delle console Windows legacy). Se fallisce, segnala riga e carattere."""
    print(f"[check] Verifico compatibilita' cp1252 di {path} ...")
    with open(path, "r", encoding="utf-8") as f:
        lines = f.readlines()
    problems = []
    for i, line in enumerate(lines, 1):
        for j, ch in enumerate(line):
            try:
                ch.encode("cp1252")
            except UnicodeEncodeError:
                problems.append((i, j, ch, hex(ord(ch))))
    if problems:
        print(f"[check] ATTENZIONE: {len(problems)} caratteri non-cp1252 trovati:")
        for i, j, ch, code in problems[:40]:
            print(f"   riga {i}, col {j}: {ch!r} ({code})")
        if len(problems) > 40:
            print(f"   ... e altri {len(problems) - 40}")
        print("[check] Sostituiscili (es. accenti -> ' , frecce -> ->) prima della build.")
        return False
    print("[check] OK: nessun carattere problematico.")
    return True


def read_version():
    """Legge MyAppVersion da installer.iss cosi' il messaggio finale non mente."""
    try:
        with open(ISS, "r", encoding="utf-8") as f:
            m = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', f.read())
        if m:
            return m.group(1)
    except Exception:
        pass
    return "?"


def find_iscc():
    for c in ISCC_CANDIDATES:
        if os.path.exists(c):
            return c
    # prova nel PATH
    found = shutil.which("ISCC.exe") or shutil.which("ISCC")
    return found


def clean():
    for d in ("build", "dist"):
        if os.path.isdir(d):
            print(f"[clean] Rimuovo {d}/ ...")
            shutil.rmtree(d, ignore_errors=True)


def run_pyinstaller():
    print("[build] Eseguo PyInstaller ...")
    cmd = [sys.executable, "-m", "PyInstaller", SPEC, "--clean", "--noconfirm"]
    r = subprocess.run(cmd)
    if r.returncode != 0:
        print("[build] PyInstaller FALLITO.")
        sys.exit(1)
    print("[build] OK: cartella dist/NobuTelegramUploader pronta.")


def run_inno():
    iscc = find_iscc()
    if not iscc:
        print("[installer] ISCC.exe non trovato. Installa Inno Setup 6 oppure")
        print("            compila a mano:  ISCC.exe installer.iss")
        return
    print(f"[installer] Uso {iscc}")
    os.makedirs("installer_output", exist_ok=True)
    r = subprocess.run([iscc, ISS])
    if r.returncode != 0:
        print("[installer] Inno Setup FALLITO.")
        sys.exit(1)
    print("[installer] OK: installer in installer_output/")


def main():
    args = sys.argv[1:]

    if not os.path.exists(SRC):
        print(f"Errore: {SRC} non trovato nella cartella corrente.")
        sys.exit(1)

    # controllo encoding sempre
    ok = check_cp1252(SRC)
    if "--check" in args:
        sys.exit(0 if ok else 1)
    if not ok:
        print("Build interrotta per problemi di encoding. Usa --check per dettagli.")
        # non blocco hard: avviso ma proseguo solo se forzato
        if "--force" not in args:
            sys.exit(1)

    # verifica pyinstaller
    try:
        import PyInstaller  # noqa
    except ImportError:
        print("PyInstaller non installato. Esegui:  pip install pyinstaller")
        sys.exit(1)

    clean()
    run_pyinstaller()

    if "--installer" in args:
        run_inno()

    print("\n=== FATTO ===")
    print("Eseguibile: dist/NobuTelegramUploader/NobuTelegramUploader.exe")
    if "--installer" in args:
        print(f"Installer:  installer_output/NobuTelegramUploader_Setup_v{read_version()}.exe")


if __name__ == "__main__":
    main()
