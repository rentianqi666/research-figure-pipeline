"""Data loading with provenance.

The loader answers one question: *what exactly did we read?* Every frame carries a
provenance record (path, sha256, encoding, delimiter, header decision, sheet, table or
SQL query) which is written verbatim into result.json. Nothing is silently coerced:
a file that cannot be read raises LoadError with a remediation hint instead of
returning an empty frame that would later be mistaken for "no data".

Supported without optional packages: delimited text (comma / tab / semicolon / pipe /
whitespace), .names data dictionaries, SQLite databases, and XLSX via a built-in
OLE-free reader. XLS (BIFF8) uses a built-in compound-file reader. pandas is used when
present but is not required for the text and SQLite paths.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sqlite3

from . import common

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None

try:
    import pandas as pd
except Exception:  # pragma: no cover
    pd = None


TEXT_EXTS = {".csv", ".tsv", ".txt", ".dat", ".data", ".tab", ".psv", ".list"}
EXCEL_EXTS = {".xlsx", ".xlsm", ".xls"}
SQLITE_EXTS = {".db", ".sqlite", ".sqlite3", ".db3", ".s3db"}
JSON_EXTS = {".json", ".jsonl", ".ndjson"}
DICT_EXTS = {".names", ".md", ".readme", ".text"}


class LoadError(RuntimeError):
    """Raised when a data file cannot be read; carries a remediation hint."""

    def __init__(self, message, hint=None, path=None):
        super().__init__(message)
        self.hint = hint
        self.path = path


# --------------------------------------------------------------------- helpers


def _read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def detect_encoding(raw):
    """Return (encoding, bom_bytes) using BOM marks, then UTF-8, then GB18030, then Latin-1."""
    if raw.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig", 3
    if raw.startswith(b"\xff\xfe"):
        return "utf-16-le", 2
    if raw.startswith(b"\xfe\xff"):
        return "utf-16-be", 2
    for enc in ("utf-8", "gb18030", "big5", "latin-1"):
        try:
            raw.decode(enc)
            return enc, 0
        except UnicodeDecodeError:
            continue
    return "latin-1", 0


def sniff_delimiter(text):
    """Choose a delimiter by counting candidates on the first few non-empty lines."""
    lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    if not lines:
        return ",", "empty file"
    candidates = {
        ",": "comma",
        "\t": "tab",
        ";": "semicolon",
        "|": "pipe",
        "\u3001": "ideographic comma",
    }
    best, best_score, best_name = ",", -1.0, "comma (default)"
    for delim, name in candidates.items():
        counts = [ln.count(delim) for ln in lines]
        if not counts or max(counts) == 0:
            continue
        # score = how constant the count is across lines × how many columns it yields
        mode = max(set(counts), key=counts.count)
        const = counts.count(mode) / len(counts)
        score = const * mode
        if score > best_score:
            best, best_score, best_name = delim, score, name
    if best_score <= 0:
        # whitespace-separated fallback
        ws = [len(re.split(r"\s+", ln.strip())) for ln in lines]
        mode = max(set(ws), key=ws.count)
        if mode >= 2 and ws.count(mode) / len(ws) >= 0.6:
            return None, "whitespace"
        return ",", "comma (no delimiter detected)"
    return best, best_name


def _split_ws(line):
    return re.split(r"\s+", line.strip())


def looks_numeric(value):
    try:
        float(str(value).strip())
        return True
    except (TypeError, ValueError):
        return False


def detect_header(rows, delimiter):
    """Decide whether the first row is a header.

    A header row is one where at least two cells are non-numeric while the body is
    overwhelmingly numeric, or where the column count differs from the modal body width.
    The decision is recorded in provenance so a reader can audit it.
    """
    if not rows:
        return False, "no rows"
    first = rows[0]
    if not first:
        return False, "empty first row"
    non_numeric_first = sum(1 for c in first if c is not None and str(c).strip() != "" and not looks_numeric(c))
    body = rows[1:21]
    if not body:
        return non_numeric_first >= 1, "single row; non-numeric cells treated as header"
    # A header row usually has no numeric cell at all while every body row has at least
    # one. This is the only signal that survives a table whose columns are mostly text
    # (identifier, date, group, note) with the measurements in the minority - the case
    # where a purely "fraction numeric" test mistakes the header for a data row.
    body_numeric_rows = [sum(1 for c in row if c is not None and looks_numeric(c)) for row in body]
    first_numeric = sum(1 for c in first if c is not None and str(c).strip() != "" and looks_numeric(c))
    if first_numeric == 0 and body_numeric_rows and sorted(body_numeric_rows)[len(body_numeric_rows) // 2] >= 1:
        return True, "first row has no numeric cell while the body rows do"
    body_numeric = 0
    body_total = 0
    for row in body:
        for c in row:
            if c is None or str(c).strip() == "":
                continue
            body_total += 1
            if looks_numeric(c):
                body_numeric += 1
    frac_numeric = body_numeric / body_total if body_total else 0.0
    if non_numeric_first >= max(1, len(first) // 2) and frac_numeric >= 0.6:
        return True, "first row mostly text, body mostly numeric"
    if non_numeric_first == len([c for c in first if c not in (None, "")]) and frac_numeric >= 0.5:
        return True, "first row entirely text"
    return False, "first row is numeric like the body"


def normalise_columns(names, n_cols):
    """Make column names unique, non-empty and printable; never silently reorder."""
    out = []
    seen = {}
    for i in range(n_cols):
        raw = names[i] if i < len(names) and names[i] not in (None, "") else "col_%d" % (i + 1)
        name = str(raw).replace("\ufeff", "").strip() or "col_%d" % (i + 1)
        key = name
        if key in seen:
            seen[key] += 1
            name = "%s_%d" % (name, seen[key])
        else:
            seen[key] = 0
        out.append(name)
    return out


def parse_names_file(path):
    """Parse a UCI-style .names dictionary into ordered attribute names and hints.

    Only the indented, numbered entries under the "Attribute Information" section are
    taken. Section headers ("7. Attribute Information:") sit at column 0, attribute
    entries are indented beneath them - that is the whole discriminator, and it is what
    stops "1. Title: Iris Plants Database" from being read as an attribute.
    """
    try:
        raw = _read_bytes(path)
        enc, _ = detect_encoding(raw)
        text = raw.decode(enc, errors="replace")
    except OSError:
        return {"used": False, "reason": "dictionary unreadable", "columns": []}
    lines = text.splitlines()
    # UCI dictionaries are free prose. Rather than keying on one heading, scan for the
    # longest contiguous run of indented numbered entries (1, 2, 3, ...). A numbered
    # section heading sits at column 0 and is therefore never part of a run, which is
    # what lets one parser read both iris ("   1. sepal length in cm" under a heading)
    # and wine ("\t1) Alcohol" inside a prose block).
    entry = re.compile(r"^(?:[ \t]+)(\d{1,2})\s*[\.\)]\s*([^\s].*?)\s*$")
    candidates = []
    for lineno, line in enumerate(lines):
        m = entry.match(line)
        if not m:
            continue
        idx = int(m.group(1))
        body = m.group(2).strip().rstrip(",")
        name, detail = body, ""
        if ":" in body:
            name, detail = body.split(":", 1)
            name, detail = name.strip().rstrip(","), detail.strip()
        if not name or len(name) > 60:
            continue
        candidates.append({"index": idx, "name": name, "detail": detail, "line": lineno})
    best = []
    current = []
    for cand in candidates:
        if not current:
            if cand["index"] == 1:
                current = [cand]
            continue
        if cand["index"] == current[-1]["index"] + 1 and cand["line"] == current[-1]["line"] + 1:
            current.append(cand)
        else:
            if len(current) > len(best):
                best = current
            current = [cand] if cand["index"] == 1 else []
    if len(current) > len(best):
        best = current
    used = len(best) >= 2
    class_hint = bool(re.search(r"class\s+identifier|first\s+attribute\s+is\s+class|class\s+label",
                                text, re.IGNORECASE))
    return {
        "used": used,
        "path": path,
        "columns": [c["name"] for c in best] if used else [],
        "detail": {c["name"]: c["detail"] for c in best if c["detail"]},
        "leading_class_column": class_hint,
        "reason": ("contiguous numbered attribute run of %d entries" % len(best)) if used
        else "no contiguous numbered attribute run found",
    }


def find_dictionary(data_path):
    """Look for a sibling data dictionary (.names / .readme / .txt) next to a data file."""
    base = os.path.splitext(data_path)[0]
    dirname = os.path.dirname(os.path.abspath(data_path))
    candidates = [
        base + ".names",
        base + ".readme",
        os.path.join(dirname, "Index"),
    ]
    try:
        for name in sorted(os.listdir(dirname)):
            if name.lower().endswith(".names"):
                candidates.append(os.path.join(dirname, name))
            if name.lower().endswith("readme.txt"):
                candidates.append(os.path.join(dirname, name))
    except OSError:
        pass
    for cand in candidates:
        if os.path.isfile(cand):
            parsed = parse_names_file(cand)
            if parsed.get("used"):
                return parsed
    return {"used": False, "columns": [], "reason": "no dictionary beside the data file"}


# ------------------------------------------------------------------ text tables


def read_delimited(path, forced_delimiter=None, forced_header=None):
    raw = _read_bytes(path)
    enc, bom = detect_encoding(raw)
    text = raw[bom:].decode(enc, errors="replace")
    first_line = text.splitlines()[0] if text.splitlines() else ""
    delimiter, delim_name = sniff_delimiter(text) if forced_delimiter is None else (forced_delimiter, "forced")
    if delimiter is None:
        rows = [_split_ws(ln) for ln in text.splitlines() if ln.strip()]
        delim_name = "whitespace"
    else:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        rows = [r for r in rows if any((c or "").strip() for c in r)]
    if not rows:
        raise LoadError("no data rows in %s" % os.path.basename(path),
                        hint="check the file is not empty or truncated", path=path)
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    has_header = forced_header if forced_header is not None else detect_header(rows, delimiter)[0]
    if has_header:
        columns = normalise_columns(rows[0], width)
        body = rows[1:]
    else:
        columns = normalise_columns([], width)
        body = rows
    frame = _make_frame(columns, body)
    provenance = {
        "path": os.path.abspath(path),
        "format": "delimited text",
        "bytes": len(raw),
        "sha256": common.sha256_bytes(raw),
        "encoding": enc,
        "delimiter": ("\\t" if delimiter == "\t" else delimiter) if delimiter else "whitespace",
        "delimiter_name": delim_name,
        "header_present": bool(has_header),
        "header_rule": (forced_header is not None and "forced by caller") or detect_header(rows, delimiter)[1],
        "rows": len(body),
        "columns": len(columns),
        "first_line": first_line[:200],
    }
    return frame, provenance


def _make_frame(columns, body):
    if pd is not None:
        return pd.DataFrame(body, columns=columns)
    return _MiniFrame(columns, body)


class _MiniFrame:
    """Minimal DataFrame used only when pandas is unavailable.

    Supports the subset the pipeline needs: column access, len, rows, and numeric
    coercion per column. It exists so a bare Python install still produces a figure
    rather than an error, but pandas is the intended path.
    """

    def __init__(self, columns, rows):
        self.columns = list(columns)
        self._rows = [list(r) for r in rows]

    def __len__(self):
        return len(self._rows)

    def __getitem__(self, key):
        if isinstance(key, str):
            if key not in self.columns:
                raise KeyError(key)
            idx = self.columns.index(key)
            return [r[idx] for r in self._rows]
        raise TypeError("only column access is supported")

    def to_dicts(self):
        return [dict(zip(self.columns, r)) for r in self._rows]

    def head(self, n=5):
        return self._rows[:n]


def frame_columns(frame):
    return list(frame.columns)


def frame_values(frame, column):
    if pd is not None and hasattr(frame, "iloc"):
        return list(frame[column])
    return list(frame[column])


def frame_records(frame, limit=None):
    if pd is not None and hasattr(frame, "to_dict"):
        recs = frame.to_dict(orient="records")
    else:
        recs = frame.to_dicts()
    if limit is not None:
        recs = recs[:limit]
    return [{k: _jsonable(v) for k, v in r.items()} for r in recs]


def _jsonable(v):
    if v is None:
        return None
    if isinstance(v, (str, int, float, bool)):
        if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
            return None
        return v
    if hasattr(v, "item"):
        try:
            return _jsonable(v.item())
        except Exception:  # noqa: BLE001
            pass
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return str(v)


# ---------------------------------------------------------------------- sqlite


def read_sqlite(path, query=None, table=None):
    uri = "file:%s?mode=ro" % path.replace("\\", "/")
    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        raise LoadError("cannot open SQLite database: %s" % exc,
                        hint="the file may be locked, encrypted or not a database", path=path) from exc
    try:
        cur = conn.cursor()
        cur.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name")
        objects = [{"name": r[0], "type": r[1]} for r in cur.fetchall()]
        if not objects:
            raise LoadError("SQLite database has no tables or views",
                            hint="check the file is the database you meant to read", path=path)
        chosen = table
        if chosen is None:
            # prefer a table whose name suggests the scientific measurement, else the widest one
            scored = []
            for obj in objects:
                try:
                    cur.execute('SELECT COUNT(*) FROM "%s"' % obj["name"].replace('"', '""'))
                    n = cur.fetchone()[0]
                except sqlite3.Error:
                    n = 0
                scored.append((n, obj["name"], obj["type"]))
            scored.sort(reverse=True)
            chosen = scored[0][1]
        sql = query or 'SELECT * FROM "%s"' % chosen.replace('"', '""')
        cur.execute(sql)
        colnames = [d[0] for d in cur.description]
        rows = cur.fetchall()
        index_note = None
        try:
            cur.execute("PRAGMA index_list('%s')" % chosen.replace("'", "''"))
            index_note = [r[1] for r in cur.fetchall()]
        except sqlite3.Error:
            index_note = None
        frame = _make_frame(normalise_columns(colnames, len(colnames)), [list(r) for r in rows])
        provenance = {
            "path": os.path.abspath(path),
            "format": "sqlite",
            "bytes": os.path.getsize(path),
            "sha256": common.sha256_file(path),
            "objects": objects,
            "table": chosen,
            "sql": sql,
            "rows": len(rows),
            "columns": len(colnames),
            "indexes": index_note,
        }
        return frame, provenance
    finally:
        conn.close()


# ----------------------------------------------------------------------- excel


def read_excel(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in {".xlsx", ".xlsm"}:
        try:
            from .xlsread import read_xlsx
        except Exception:  # pragma: no cover
            read_xlsx = None
        if read_xlsx is not None:
            try:
                return read_xlsx(path)
            except Exception as exc:  # noqa: BLE001 - fall through to pandas
                builtin_error = repr(exc)
        else:
            builtin_error = "xlsread module unavailable"
        if pd is not None:
            frame = pd.read_excel(path, sheet_name=0)
            return frame, {
                "path": os.path.abspath(path),
                "format": "xlsx (pandas)",
                "sha256": common.sha256_file(path),
                "bytes": os.path.getsize(path),
                "sheet": 0,
                "rows": int(frame.shape[0]),
                "columns": int(frame.shape[1]),
                "builtin_reader_error": builtin_error,
            }
        raise LoadError("cannot read %s without pandas" % os.path.basename(path),
                        hint="install openpyxl, or export the sheet to CSV", path=path)
    # legacy BIFF .xls
    try:
        from .xlsread import read_xls
    except Exception:  # pragma: no cover
        read_xls = None
    if read_xls is not None:
        try:
            return read_xls(path)
        except Exception as exc:  # noqa: BLE001
            legacy_error = repr(exc)
    else:
        legacy_error = "xlsread module unavailable"
    if pd is not None:
        try:
            frame = pd.read_excel(path, sheet_name=0)
            return frame, {
                "path": os.path.abspath(path),
                "format": "xls (pandas)",
                "sha256": common.sha256_file(path),
                "bytes": os.path.getsize(path),
                "sheet": 0,
                "rows": int(frame.shape[0]),
                "columns": int(frame.shape[1]),
                "builtin_reader_error": legacy_error,
            }
        except Exception as exc:  # noqa: BLE001
            raise LoadError(
                "legacy .xls could not be read: %s (built-in reader: %s)" % (exc, legacy_error),
                hint="install xlrd, or convert the workbook with LibreOffice: soffice --headless --convert-to csv",
                path=path,
            ) from exc
    raise LoadError("legacy .xls needs xlrd or pandas", hint="install xlrd, or convert to CSV", path=path)


# ------------------------------------------------------------------------ json


def read_json_table(path):
    raw = _read_bytes(path)
    enc, bom = detect_encoding(raw)
    text = raw[bom:].decode(enc, errors="replace")
    if path.lower().endswith((".jsonl", ".ndjson")):
        records = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
    else:
        payload = json.loads(text)
        if isinstance(payload, list):
            records = payload
        elif isinstance(payload, dict):
            for key in ("records", "data", "rows", "items", "table"):
                if isinstance(payload.get(key), list):
                    records = payload[key]
                    break
            else:
                if all(isinstance(v, list) for v in payload.values()):
                    n = max(len(v) for v in payload.values())
                    keys = list(payload.keys())
                    records = [{k: (payload[k][i] if i < len(payload[k]) else None) for k in keys} for i in range(n)]
                else:
                    records = [payload]
        else:
            raise LoadError("JSON is neither a list of records nor an object of columns", path=path)
    if not records:
        raise LoadError("JSON contains no records", path=path)
    columns = list(records[0].keys())
    for r in records:
        for k in r.keys():
            if k not in columns:
                columns.append(k)
    body = [[r.get(c) for c in columns] for r in records]
    return _make_frame(normalise_columns(columns, len(columns)), body), {
        "path": os.path.abspath(path),
        "format": "json records",
        "sha256": common.sha256_bytes(raw),
        "bytes": len(raw),
        "rows": len(body),
        "columns": len(columns),
    }


# ---------------------------------------------------------------------- facade


def load_table(path, dictionary=None, sql_query=None, sql_table=None):
    """Load any supported table and return (frame, provenance)."""
    if not os.path.isfile(path):
        raise LoadError("input path does not exist: %s" % path,
                        hint="read case.json and use its data path verbatim", path=path)
    ext = os.path.splitext(path)[1].lower()
    if ext in SQLITE_EXTS:
        frame, prov = read_sqlite(path, query=sql_query, table=sql_table)
    elif ext in EXCEL_EXTS:
        frame, prov = read_excel(path)
    elif ext in JSON_EXTS:
        frame, prov = read_json_table(path)
    elif ext in TEXT_EXTS or ext == "":
        frame, prov = read_delimited(path)
    else:
        # unknown extension: sniff the first bytes
        head = _read_bytes(path)[:512]
        if head[:2] == b"PK":
            frame, prov = read_excel(path)
        elif head[:8] == b"SQLite f" or head[:16].startswith(b"SQLite format 3"):
            frame, prov = read_sqlite(path, query=sql_query, table=sql_table)
        elif head.lstrip()[:1] in (b"{", b"["):
            frame, prov = read_json_table(path)
        else:
            frame, prov = read_delimited(path)
    dict_info = dictionary or {}
    if not dict_info.get("used"):
        dict_info = find_dictionary(path)
    if dict_info.get("used"):
        cols = frame_columns(frame)
        wanted = dict_info["columns"]
        renamed = None
        rule = None
        if len(wanted) == len(cols):
            renamed = normalise_columns(wanted, len(cols))
            rule = "name count matches the column count: renamed positionally"
        elif len(wanted) == len(cols) - 1:
            # some UCI files carry an unlisted leading class/id column (wine: "1st
            # attribute is class identifier"). Keep that column and shift the rest.
            lead = cols[0]
            if dict_info.get("leading_class_column") and lead.startswith("col_"):
                lead = "class"
            renamed = normalise_columns([lead] + wanted, len(cols))
            rule = ("dictionary lists one fewer name than the data has columns; the leading "
                    "column is treated as an unlisted class/identifier and the listed names "
                    "are applied from the second column onwards")
        if renamed is not None:
            if pd is not None and hasattr(frame, "rename"):
                mapping = {old: new for old, new in zip(cols, renamed) if old != new}
                frame = frame.rename(columns=mapping)
            elif isinstance(frame, _MiniFrame):
                frame = _MiniFrame(renamed, frame._rows)
            prov["dictionary_applied"] = {
                "path": dict_info.get("path"),
                "n_names": len(wanted),
                "renamed": {o: n for o, n in zip(cols, renamed) if o != n},
                "rule": rule,
                "reason": dict_info.get("reason"),
            }
        else:
            prov["dictionary_applied"] = {
                "used": False,
                "reason": "dictionary lists %d attributes but the data has %d columns; the data's own names were kept"
                % (len(wanted), len(cols)),
            }
    prov["final_columns"] = frame_columns(frame)
    return frame, prov


def frame_fingerprint(frame):
    """Stable digest of the loaded table, used to prove two runs read the same bytes."""
    cols = frame_columns(frame)
    recs = frame_records(frame)
    payload = json.dumps({"columns": cols, "rows": recs}, ensure_ascii=False, sort_keys=True, default=str)
    return common.sha256_text(payload), len(recs), len(cols)
