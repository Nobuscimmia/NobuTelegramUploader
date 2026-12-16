#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ricomponi.py  -  ricompone un file diviso da NobuTelegramUploader
                 e (se disponibile) verifica il checksum SHA-256.

Uso:
    python ricomponi.py nomefile.part001
    python ricomponi.py nomefile.part001 --sha256 <hash>

Cerca automaticamente tutte le parti nomefile.partNNN nella stessa cartella,
le unisce in "nomefile" e verifica l'integrita' se passi lo SHA-256
(lo trovi nel messaggio MANIFEST inviato dopo l'ultima parte).
"""

import os
import re
import sys
import hashlib


def main():
    if len(sys.argv) < 2:
        print("Uso: python ricomponi.py nomefile.part001 [--sha256 HASH]")
        sys.exit(1)

    first = sys.argv[1]
    expected = None
    if "--sha256" in sys.argv:
        i = sys.argv.index("--sha256")
        if i + 1 < len(sys.argv):
            expected = sys.argv[i + 1].strip().lower()

    m = re.match(r"^(.*)\.part\d+$", first)
    if not m:
        print("Il file deve terminare con .partNNN (es. video.mp4.part001)")
        sys.exit(1)
    base = m.group(1)
    directory = os.path.dirname(os.path.abspath(first)) or "."
    stem = os.path.basename(base)

    # cerca nomefile.partNNN nella stessa cartella e ordina per numero di parte
    pat = re.compile(r"^" + re.escape(stem) + r"\.part(\d+)$")
    found = []
    for f in os.listdir(directory):
        mm = pat.match(f)
        if mm:
            found.append((int(mm.group(1)), os.path.join(directory, f)))
    found.sort()
    parts = [p for _n, p in found]

    if not parts:
        print("Nessuna parte trovata per:", stem)
        sys.exit(1)

    # avvisa se manca una parte in mezzo (altrimenti il file esce corrotto)
    numeri = [n for n, _p in found]
    mancanti = [n for n in range(1, numeri[-1] + 1) if n not in numeri]
    if mancanti:
        print("ATTENZIONE: parti mancanti:",
              ", ".join(f"part{n:03d}" for n in mancanti))
        if input("Continuo comunque? (s/N) ").strip().lower() != "s":
            sys.exit(1)

    print(f"Trovate {len(parts)} parti. Ricompongo in: {stem}")
    out_path = os.path.join(directory, stem)

    totale = sum(os.path.getsize(p) for p in parts)
    fatto = 0
    h = hashlib.sha256()
    with open(out_path, "wb") as out:
        for p in parts:
            print("  +", os.path.basename(p))
            with open(p, "rb") as f:
                while True:
                    chunk = f.read(8 * 1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    h.update(chunk)
                    fatto += len(chunk)
                    pct = fatto * 100 // totale if totale else 100
                    print(f"\r    {pct}%  ({fatto // (1024*1024)} MB)",
                          end="", flush=True)
    print()

    digest = h.hexdigest()
    print("File ricomposto:", out_path)
    print("SHA-256:", digest)

    if expected:
        if digest == expected:
            print("VERIFICA OK: il file e' integro.")
        else:
            print("ATTENZIONE: checksum NON corrisponde! File corrotto o parti mancanti.")
            print("Atteso:", expected)
            sys.exit(2)
    else:
        print("(nessun SHA-256 fornito: verifica saltata)")


if __name__ == "__main__":
    main()
