"""Build MANIFEST.json: the file inventory with sizes and sha256.

Also enforces the challenge limits on the submission package: at most 50 UTF-8 text files,
500 KB each and 2 MB in total, no symlinks, no binary documents. Run before submitting.

    python3 scripts/manifest.py            # writes MANIFEST.json next to SKILL.md
    python3 scripts/manifest.py --check    # verify only, non-zero exit on a violation
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "node_modules", ".idea", ".vscode"}
SKIP_FILES = {"MANIFEST.json", ".DS_Store", "Thumbs.db"}
MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024
BINARY_EXT = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".docx", ".pptx", ".xlsx", ".xls",
              ".zip", ".gz", ".tar", ".whl", ".pyc", ".so", ".dll", ".exe", ".db", ".sqlite"}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def walk(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            if name in SKIP_FILES:
                continue
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                yield full, "symlink"
                continue
            yield full, "file"


def is_text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in BINARY_EXT:
        return False
    try:
        with open(path, "rb") as fh:
            data = fh.read(4096)
    except OSError:
        return False
    if b"\x00" in data:
        return False
    # a 4 KiB window can cut a multi-byte UTF-8 sequence in half, which is not evidence
    # that the file is binary, so decode leniently and look at the damage instead
    decoded = data.decode("utf-8", errors="replace")
    return decoded.count("\ufffd") <= 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify only, do not write")
    ap.add_argument("--root", default=ROOT)
    args = ap.parse_args(argv)

    entries = []
    problems = []
    total = 0
    n_text = 0
    for full, kind in walk(args.root):
        rel = os.path.relpath(full, args.root).replace("\\", "/")
        if kind == "symlink":
            problems.append("symlink not allowed: %s" % rel)
            continue
        size = os.path.getsize(full)
        text = is_text(full)
        if text:
            n_text += 1
            total += size
            if size > MAX_FILE_BYTES:
                problems.append("file over 500 KB: %s (%d bytes)" % (rel, size))
        else:
            problems.append("non-text file in the package: %s" % rel)
        entries.append({"path": rel, "bytes": size, "text": text, "sha256": sha256(full)})
    if n_text > MAX_FILES:
        problems.append("too many text files: %d (limit %d)" % (n_text, MAX_FILES))
    if total > MAX_TOTAL_BYTES:
        problems.append("package too large: %d bytes (limit %d)" % (total, MAX_TOTAL_BYTES))

    payload = {
        "$comment": "Inventory of the submission package. Regenerate with python3 scripts/manifest.py.",
        "root": ".",
        "n_files": len(entries),
        "n_text_files": n_text,
        "total_text_bytes": total,
        "limits": {"max_files": MAX_FILES, "max_file_bytes": MAX_FILE_BYTES,
                   "max_total_bytes": MAX_TOTAL_BYTES},
        "violations": problems,
        "files": entries,
    }
    print("files=%d text=%d total=%d bytes violations=%d" % (len(entries), n_text, total, len(problems)))
    for p in problems:
        print("  VIOLATION " + p, file=sys.stderr)
    if not args.check:
        import json
        out = os.path.join(args.root, "MANIFEST.json")
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        print("wrote " + out)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
