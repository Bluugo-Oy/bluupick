# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
"""Jakelupaketti ilman salaisuuksia: zip lähdekoodista, pois .env* (paitsi .env.example), data/ (kanta, avain, static),
.git ja välimuistit.
Käyttö: python3 tools/package.py [kohde.zip]  (oletus ../bluupick.zip)"""
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {"data", "__pycache__", ".git", "__MACOSX"}
SKIP_FILES = {".env", ".DS_Store", "secret_key"}


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "bluupick.zip"
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for dirpath, dirs, files in os.walk(ROOT):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            for f in sorted(files):
                if f in SKIP_FILES or (f.startswith(".env") and f != ".env.example") or \
                        f.endswith((".pyc", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm")):
                    continue
                p = Path(dirpath) / f
                z.write(p, Path("epcis") / p.relative_to(ROOT))
                n += 1
    print(f"{out}: {n} files, no .env / data")


if __name__ == "__main__":
    main()
