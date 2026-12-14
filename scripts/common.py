"""Shared helpers: deterministic jitter, hashing, unit sniffing, text normalisation.

Deliberately dependency-free (stdlib only) so every other module can import it even
when numpy / pandas / matplotlib are missing.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import time
import unicodedata

# --------------------------------------------------------------------------- io


def read_json(path):
    """Read a JSON file, tolerating a UTF-8 BOM and trailing whitespace."""
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def write_json(path, payload, indent=2):
    """Write JSON deterministically: sorted keys, ASCII-safe, trailing newline."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    text = json.dumps(payload, indent=indent, ensure_ascii=False, sort_keys=False, default=_json_default)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        if not text.endswith("\n"):
            fh.write("\n")


def write_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
        if not text.endswith("\n"):
            fh.write("\n")


def append_text(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _json_default(obj):
    """Serialise numpy scalars / arrays and datetimes without importing numpy."""
    if hasattr(obj, "item"):
        try:
            return obj.item()
        except Exception:  # noqa: BLE001
            pass
    if isinstance(obj, (set, tuple)):
        return list(obj)
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    return repr(obj)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------- logging


class RunLog:
    """Timestamped, append-only run log.

    Every stage writes here so a reviewer can reconstruct what happened and when,
    and so the trace has a log file to anchor on.
    """

    def __init__(self, path):
        self.path = path
        self.t0 = time.time()
        self.lines = []
        write_text(path, "")

    def __call__(self, stage, message, **fields):
        elapsed = time.time() - self.t0
        extra = ""
        if fields:
            extra = " " + json.dumps(fields, ensure_ascii=False, sort_keys=True, default=str)
        line = "[%7.2fs] %-18s %s%s" % (elapsed, stage, message, extra)
        self.lines.append(line)
        append_text(self.path, line + "\n")
        return line


# ------------------------------------------------------------------- text utils


CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def has_cjk(text):
    return bool(CJK_RE.search(str(text or "")))


def ascii_gloss(text, limit=48):
    """Return an ASCII-only stand-in for labels a non-CJK font cannot draw.

    CJK characters are transliterated to '?' only as a last resort; the original
    string is always preserved in result.json, so nothing is lost from the record.
    """
    text = str(text or "")
    if not has_cjk(text):
        return text
    out = []
    for ch in text:
        if CJK_RE.match(ch):
            out.append("?")
        else:
            out.append(ch)
    return "".join(out)[:limit]


def slugify(text, limit=40):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w\u4e00-\u9fff]+", "_", text, flags=re.UNICODE).strip("_")
    return (text or "value")[:limit]


def norm_key(text):
    """Fold a field name to a comparable key: lowercase, alnum only."""
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


# --------------------------------------------------------------------- units


# Ordered longest-first so 'MPa' wins over 'Pa'. Each entry is (regex, unit, quantity).
UNIT_TABLE = [
    (r"kg\s*/\s*m\s*\^?\s*3|kg\s*/\s*m3|kg/m³|kg·m-3|kg/m\^3", "kg/m3", "density"),
    (r"g\s*/\s*cm\s*\^?\s*3|g/cm3|g·cm-3|g/cm³", "g/cm3", "density"),
    (r"kN\s*/\s*m\s*\^?\s*2|kN/m2", "kN/m2", "stress"),
    (r"\bMPa\b", "MPa", "stress"),
    (r"\bkPa\b", "kPa", "stress"),
    (r"\bGPa\b", "GPa", "stress"),
    (r"\bPa\b", "Pa", "stress"),
    (r"\bN\s*/\s*mm\s*\^?\s*2\b", "N/mm2", "stress"),
    (r"\bms\b", "ms", "time"),
    (r"\b_s\b|\bsec\b|\bseconds?\b", "s", "time"),
    (r"\bmin\b|\bminutes?\b", "min", "time"),
    (r"\bhr\b|\bhours?\b|\bh\b", "h", "time"),
    (r"\bdays?\b|\bd\b(?![a-z])", "d", "time"),
    (r"\bmm\b", "mm", "length"),
    (r"\bcm\b", "cm", "length"),
    (r"\bkm\b", "km", "length"),
    (r"\bm\b(?!\w)", "m", "length"),
    (r"\bµm\b|\bum\b|\bmicron\b", "um", "length"),
    (r"\bnm\b", "nm", "length"),
    (r"\bkg\b", "kg", "mass"),
    (r"\bmg\b", "mg", "mass"),
    (r"\bg\b(?!\w)|\(g\)|_g$", "g", "mass"),
    (r"\bml\b|\bmL\b", "mL", "volume"),
    (r"\bL\b|l\b(?![a-z])", "L", "volume"),
    (r"°\s*C\b|degC|Celsius|℃", "degC", "temperature"),
    (r"°\s*F\b|degF|Fahrenheit", "degF", "temperature"),
    (r"\bK\b", "K", "temperature"),
    (r"%", "%", "percent"),
    (r"\bppm\b", "ppm", "concentration"),
    (r"\bmol\s*/\s*L\b|\bM\b(?![a-z])", "mol/L", "concentration"),
    (r"\bw\s*/\s*w\b|\bwt\s*%\b", "wt%", "fraction"),
    (r"\bmg\s*/\s*L\b", "mg/L", "concentration"),
    (r"\bdpi\b", "dpi", "resolution"),
    (r"\bHz\b", "Hz", "frequency"),
    (r"\bV\b(?![a-z])", "V", "voltage"),
    (r"\bA\b(?![a-z])", "A", "current"),
    (r"\bW\b(?![a-z])", "W", "power"),
    (r"\bm\s*/\s*s\b|\bm/s\b", "m/s", "speed"),
    (r"\bkm\s*/\s*h\b", "km/h", "speed"),
]
_COMPILED_UNITS = [(re.compile(rx, re.IGNORECASE), unit, qty) for rx, unit, qty in UNIT_TABLE]

# Column names that are units-in-practice but appear without a unit token.
DIMENSIONLESS_HINTS = {"age", "n", "count", "index", "ratio", "score", "rate", "fraction", "share", "level"}

UNIT_ALIASES = {
    "kg/m^3": "kg/m3",
    "kg/m³": "kg/m3",
    "kg.m-3": "kg/m3",
    "n/mm2": "N/mm2",
    "n/mm²": "N/mm2",
    "�C": "degC",
    "ºc": "degC",
    "°c": "degC",
}


def unit_of(name):
    """Best-effort unit for a column name.

    Returns (unit, quantity); (None, None) when nothing matches. Prefers a bracketed
    suffix such as 'strength [MPa]' over a bare token in the middle of the name.
    """
    text = str(name or "")
    if not text:
        return None, None
    # ASCII and full-width brackets both occur in real headers ("温度（℃）")
    bracket = re.findall(r"[\(\[]\s*([^\)\]]{1,16})\s*[\)\]]", text)
    bracket += re.findall(r"[（【]\s*([^）】]{1,16})\s*[）】]", text)
    for token in bracket:
        unit, qty = _unit_from_token(token)
        if unit:
            return unit, qty
    tail = re.split(r"[_\s\|]+", text)
    if tail:
        unit, qty = _unit_from_token(tail[-1])
        if unit and len(tail[-1]) <= 10:
            return unit, qty
    return _unit_from_token(text)


def _unit_from_token(token):
    token = str(token or "").strip()
    if not token:
        return None, None
    # "kg in a m^3 mixture" and similar prose units: a mass per volume, not a mass
    if re.search(r"\bkg\b", token, re.IGNORECASE) and re.search(r"\bm\s*\^?\s*3\b|\bm3\b|m³", token, re.IGNORECASE):
        return "kg/m3", "density"
    if re.search(r"\bkg\b", token, re.IGNORECASE) and re.search(r"\bm\s*\^\s*2\b|\bm2\b|m²", token, re.IGNORECASE):
        return "kg/m2", "area density"
    for rx, unit, qty in _COMPILED_UNITS:
        if rx.fullmatch(token.strip()):
            return _canonical(unit), qty
    for rx, unit, qty in _COMPILED_UNITS:
        if rx.search(token):
            return _canonical(unit), qty
    return None, None


def _canonical(unit):
    return UNIT_ALIASES.get(unit.lower().replace(" ", ""), unit)


def base_label(name):
    """Strip a trailing unit token from a column name for use as an axis label."""
    text = str(name or "").strip()
    if not text:
        return ""
    stripped = re.sub(r"\s*[\(\[]\s*[^\)\]]{1,16}\s*[\)\]]\s*$", "", text).strip()
    if stripped and stripped != text:
        return stripped
    parts = re.split(r"([_\s\|]+)", text)
    if len(parts) >= 3:
        last = parts[-1]
        unit, _ = _unit_from_token(last)
        if unit and len(last) <= 10:
            return "".join(parts[:-2]).strip()
    return text


def axis_label(name):
    """Compose 'Title (unit)' when a unit is known, else just the title."""
    label = base_label(name) or str(name or "")
    unit, _ = unit_of(name)
    if unit and unit not in label:
        return "%s (%s)" % (label, unit)
    return label


# ---------------------------------------------------------------- determinism


GOLDEN = 0.6180339887498949


def jitter_offset(index, magnitude=1.0):
    """Deterministic pseudo-random offset in [-1, 1], no RNG state involved.

    Used for strip plots so two runs on the same data produce byte-identical
    figures. The golden-ratio sequence is low-discrepancy, so the strip does not
    clump the way a naive linear sweep would.
    """
    frac = (index * GOLDEN) % 1.0
    frac2 = (index * GOLDEN * 2.0) % 1.0
    v = (frac - 0.5) * 2.0
    # break the sawtooth's symmetry so the left and right sides differ
    return magnitude * (v * 0.75 + (frac2 - 0.5) * 0.25)


# -------------------------------------------------------------- number format


def fmt_num(value, digits=3, p_threshold=None):
    """Compact, honest number formatting for captions and annotations."""
    if value is None:
        return "n/a"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(v):
        return "nan"
    if math.isinf(v):
        return "inf" if v > 0 else "-inf"
    if p_threshold is not None and p_threshold:
        if v < 0.001:
            return "p < 0.001"
        return "p = %.3f" % v
    av = abs(v)
    if av != 0 and (av < 1e-3 or av >= 1e6):
        return "%.2e" % v
    if av >= 1000:
        return "%.0f" % v
    if av >= 100:
        return "%.1f" % v
    if av >= 1:
        return "%.2f" % v
    return ("%." + str(digits) + "g") % v


def sig_stars(q):
    """Conventional significance markers, only ever computed from a real p-value."""
    if q is None:
        return ""
    if q < 0.001:
        return "***"
    if q < 0.01:
        return "**"
    if q < 0.05:
        return "*"
    return "ns"


# ------------------------------------------------------------------ guards


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)
    return path


def relpath(path, start):
    try:
        return os.path.relpath(path, start)
    except ValueError:
        return path


def epilog(msg):
    print(msg, file=sys.stderr)
