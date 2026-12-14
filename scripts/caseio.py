"""Case input discovery.

`/input/case.json` is the contract the evaluator hands us, but its exact key names are
not published. This module finds the parts that matter - the case id, the question, the
data file(s), the output contract and any export constraints - by trying a published set
of key names and, failing that, by walking the structure and scoring candidates. It never
invents a path: every resolved path is reported with how it was found.
"""

from __future__ import annotations

import glob
import os
import re

from . import common

CASE_ID_KEYS = ("case_id", "caseId", "id", "case", "challenge_case_id", "name")
QUESTION_KEYS = ("question", "prompt", "task", "instruction", "instructions", "question_text",
                 "user_request", "request", "title", "goal", "analysis_goal", "objective")
DATA_KEYS = ("data", "data_path", "dataPath", "input", "inputs", "file", "files", "dataset",
             "datasets", "data_file", "source", "path", "csv", "table", "database", "db")
CONTRACT_KEYS = ("output_contract", "outputContract", "contract", "expected_outputs",
                 "expected_outputs_names", "required_fields", "outputs", "result_schema",
                 "output_schema", "deliverables")
EXPORT_KEYS = ("journal", "export", "export_spec", "figure_spec", "format", "formats",
               "width_mm", "dpi", "target_journal", "style")

DATA_EXTS = (".csv", ".tsv", ".txt", ".dat", ".data", ".xlsx", ".xlsm", ".xls", ".json",
             ".jsonl", ".db", ".sqlite", ".sqlite3", ".parquet")


def _walk(obj, path=""):
    """Yield (path, key, value) for every node, depth-first."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            here = "%s.%s" % (path, k) if path else str(k)
            yield here, k, v
            yield from _walk(v, here)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            here = "%s[%d]" % (path, i)
            yield here, None, v
            yield from _walk(v, here)


def _find_key(payload, keys):
    """Find the first value whose key matches, preferring shallow matches."""
    best = None
    for path, key, value in _walk(payload):
        if key is None:
            continue
        if str(key).lower() in keys:
            depth = path.count(".")
            if best is None or depth < best[0]:
                best = (depth, path, str(key), value)
    return best


def resolve_path(candidate, case_dir, extra_roots=()):
    """Resolve a path from case.json against the case directory, then known roots."""
    if not isinstance(candidate, str):
        return None
    raw = candidate.strip()
    if not raw:
        return None
    if os.path.isabs(raw):
        return raw if os.path.exists(raw) else None
    roots = [case_dir, "/input", "/app/input", os.getcwd(), os.path.dirname(case_dir)] + list(extra_roots)
    for root in roots:
        if not root:
            continue
        cand = os.path.normpath(os.path.join(root, raw))
        if os.path.exists(cand):
            return cand
    # the basename might live somewhere under the input root
    base = os.path.basename(raw)
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        hits = glob.glob(os.path.join(root, "**", base), recursive=True)
        if hits:
            return hits[0]
    return None


def _data_candidates(value, depth=0):
    """Flatten a data field, which may be a string, a list, or a list of objects."""
    out = []
    if value is None or depth > 4:
        return out
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, list):
        for v in value:
            out.extend(_data_candidates(v, depth + 1))
    elif isinstance(value, dict):
        for key in ("path", "file", "uri", "url", "name", "value", "data"):
            if key in value:
                out.extend(_data_candidates(value[key], depth + 1))
        if not out:
            for v in value.values():
                out.extend(_data_candidates(v, depth + 1))
    return out


def scan_input_dir(root):
    """Fallback: every data-looking file under the input root, largest first."""
    found = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            ext = os.path.splitext(name)[1].lower()
            if ext in DATA_EXTS:
                full = os.path.join(dirpath, name)
                try:
                    size = os.path.getsize(full)
                except OSError:
                    size = 0
                found.append({"path": full, "size": size, "ext": ext})
    found.sort(key=lambda f: -f["size"])
    return found


def load_case(case_path, extra_roots=()):
    """Read case.json (or a directory) and return a normalised case description."""
    info = {
        "case_path": None,
        "case_dir": None,
        "case_id": None,
        "question": None,
        "data_paths": [],
        "data_resolution": [],
        "output_contract": None,
        "contract_source": None,
        "export": {},
        "raw": {},
        "notes": [],
    }
    if case_path and os.path.isdir(case_path):
        candidate = os.path.join(case_path, "case.json")
        case_path = candidate if os.path.exists(candidate) else None
    if case_path and os.path.isfile(case_path):
        info["case_path"] = os.path.abspath(case_path)
        info["case_dir"] = os.path.dirname(os.path.abspath(case_path))
        try:
            payload = common.read_json(case_path)
        except Exception as exc:  # noqa: BLE001
            info["notes"].append("case.json could not be parsed: %r" % (exc,))
            payload = {}
        info["raw"] = payload
        hit = _find_key(payload, CASE_ID_KEYS)
        if hit:
            info["case_id"] = str(hit[3])
            info["notes"].append("case_id from %s" % hit[1])
        hit = _find_key(payload, QUESTION_KEYS)
        if hit and isinstance(hit[3], str):
            info["question"] = hit[3]
            info["notes"].append("question from %s" % hit[1])
        hit = _find_key(payload, CONTRACT_KEYS)
        if hit:
            info["output_contract"] = hit[3]
            info["contract_source"] = hit[1]
            info["notes"].append("output_contract from %s" % hit[1])
        hit = _find_key(payload, EXPORT_KEYS)
        if hit and isinstance(hit[3], (dict, str)):
            info["export"] = hit[3] if isinstance(hit[3], dict) else {"target": hit[3]}
        # data paths: every string that looks like a file
        for path, key, value in _walk(payload):
            if key is None:
                continue
            if str(key).lower() in DATA_KEYS:
                for cand in _data_candidates(value):
                    if not isinstance(cand, str):
                        continue
                    if os.path.splitext(cand)[1].lower() in DATA_EXTS or os.path.exists(cand):
                        resolved = resolve_path(cand, info["case_dir"], extra_roots)
                        if resolved and resolved not in info["data_paths"]:
                            info["data_paths"].append(resolved)
                            info["data_resolution"].append({"declared": cand,
                                                            "resolved": resolved,
                                                            "from_key": path})
    root = info["case_dir"] or (extra_roots[0] if extra_roots else None)
    if not info["data_paths"] and root and os.path.isdir(root):
        found = scan_input_dir(root)
        if found:
            biggest = found[0]
            info["data_paths"].append(biggest["path"])
            info["data_resolution"].append({"declared": None, "resolved": biggest["path"],
                                            "from_key": "(scanned input directory)",
                                            "candidates": [f["path"] for f in found[:6]]})
            info["notes"].append("case.json declared no usable data path; scanned %s" % root)
    if info["case_id"] is None and info["case_path"]:
        base = os.path.basename(os.path.dirname(info["case_path"])) or "case"
        info["case_id"] = base
        info["notes"].append("case_id fell back to the directory name")
    return info


def contract_fields(contract):
    """Normalise an output contract into an ordered list of field descriptors.

    Accepts: a list of names, a dict of name->description, a dict with a nested list, or
    a string. Returns [{'field', 'description', 'type', 'unit', 'source'}].
    """
    fields = []
    if contract is None:
        return fields

    def add(name, desc=None, extra=None):
        name = str(name).strip()
        if not name:
            return
        if any(f["field"] == name for f in fields):
            return
        entry = {"field": name, "description": desc if isinstance(desc, str) else None,
                 "source": extra}
        if isinstance(desc, dict):
            entry["description"] = desc.get("description") or desc.get("desc") or desc.get("why")
            for key in ("type", "unit", "format", "required", "example"):
                if key in desc:
                    entry[key] = desc[key]
            entry["source"] = desc.get("source") or extra
        fields.append(entry)

    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                add(item, None, "list item")
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                if name:
                    add(name, item, "list item")
    elif isinstance(contract, dict):
        for key in ("fields", "properties", "required", "items", "outputs", "expected_outputs"):
            if isinstance(contract.get(key), (list, dict)):
                nested = contract_fields(contract[key])
                for f in nested:
                    add(f["field"], f.get("description"), key)
                if fields:
                    return fields
        for name, desc in contract.items():
            if name in ("$comment", "version", "$schema"):
                continue
            if isinstance(desc, (str, dict, list)) or desc is None:
                add(name, desc, "object key")
    elif isinstance(contract, str):
        # a free-text contract: pull identifier-like tokens out of it
        for token in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", contract):
            if token.lower() in {"the", "and", "for", "with", "must", "should", "each", "from",
                                 "json", "field", "fields", "case", "result", "output", "include"}:
                continue
            add(token, "extracted from a free-text contract", "free text")
    return fields
