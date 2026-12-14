"""Column typing and table profiling.

Everything downstream (chart choice, statistics, caption) depends on this module being
honest about what a column is. The rule here is: decide from the values, not from the
column name; use the name only to break ties and to recover units. Every decision is
recorded with the evidence that produced it, so a reader can disagree with the call.
"""

from __future__ import annotations

import datetime as _dt
import math
import re

from . import common, loader

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None


DATETIME_FORMATS = (
    "%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y/%m/%d", "%d/%m/%Y",
    "%m/%d/%Y", "%Y-%m", "%Y%m%d", "%d-%m-%Y", "%Y-%m-%d %H:%M",
)

# Name hints that identify the outcome of a table. Used only to pick a default
# primary variable when the case question does not name one.
OUTCOME_HINTS = (
    "strength", "target", "label", "class", "outcome", "response", "yield", "quality",
    "score", "result", "species", "type", "grade", "concentration", "rate", "price",
    "survival", "risk", "energy", "efficiency", "accuracy",
    "强度", "目标", "类别", "标签", "产率", "品质", "得分", "结果", "物种", "类型",
    "等级", "浓度", "速率", "价格", "存活", "风险", "能量", "效率", "精度",
)
ID_HINTS = ("id", "index", "no", "code", "uid", "key", "编号", "序号")
# names that mark a numeric column as a category *code* rather than a measurement
CLASS_LIKE_HINTS = ("class", "label", "category", "categories", "group", "species",
                    "type", "grade", "cluster", "target", "outcome", "类别", "分组", "类型", "标签")
TIME_HINTS = ("date", "time", "year", "month", "day", "timestamp", "日期", "时间", "年", "月", "日")


def _to_float(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return float(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    text = re.sub(r"^[<>=~]+", "", text)
    try:
        return float(text)
    except ValueError:
        return None


def _to_datetime(value):
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value
    text = str(value or "").strip()
    if not text or len(text) < 4:
        return None
    for fmt in DATETIME_FORMATS:
        try:
            return _dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    if re.fullmatch(r"\d{4}", text):
        try:
            return _dt.datetime(int(text), 1, 1)
        except ValueError:
            return None
    return None


def _is_missing(value):
    if value is None:
        return True
    if isinstance(value, float) and not math.isfinite(value):
        return True
    if isinstance(value, str) and value.strip().lower() in {
        "", "na", "n/a", "nan", "null", "none", "-", "--", "?", "missing", "null",
    }:
        return True
    return False


def classify_column(values, name, n_rows):
    """Return a per-column profile dict with the evidence for the chosen kind."""
    raw = list(values)
    n = len(raw)
    non_missing = [v for v in raw if not _is_missing(v)]
    n_missing = n - len(non_missing)
    numeric_values = [fv for fv in (_to_float(v) for v in non_missing) if fv is not None]
    numeric_frac = len(numeric_values) / len(non_missing) if non_missing else 0.0
    dt_values = [dv for dv in (_to_datetime(v) for v in non_missing[:2000]) if dv is not None]
    dt_frac = len(dt_values) / len(non_missing[:2000]) if non_missing else 0.0
    uniques = []
    seen = set()
    for v in non_missing:
        key = v if isinstance(v, (int, float, str, bool)) else str(v)
        if key not in seen:
            seen.add(key)
            uniques.append(v)
        if len(uniques) > 60:
            break
    n_unique = len(uniques)
    if n_unique <= 60:
        exact_unique = len({str(v) for v in non_missing})
        n_unique = exact_unique
    else:
        exact_unique = None
    unit, quantity = common.unit_of(name)
    label = common.base_label(name)
    lowname = str(name).lower()

    kind = "categorical"
    evidence = ""
    if not non_missing:
        kind, evidence = "empty", "column has no non-missing values"
    elif (numeric_frac >= 0.98 and n_unique <= 12
          and any(h in lowname for h in CLASS_LIKE_HINTS)):
        # codes 1/2/3 under a column literally named "class" or "group" are labels, not
        # measurements: treating them as numbers invites a regression through categories
        kind = "categorical"
        evidence = ("numeric values but only %d distinct levels and a class-like name; "
                    "treated as a category code" % n_unique)
    elif numeric_frac >= 0.98 and n_unique > 12:
        kind = "numeric"
        evidence = "%.1f%% of values parse as finite numbers, %s distinct" % (numeric_frac * 100, n_unique)
    elif numeric_frac >= 0.98 and n_unique <= 12:
        # low-cardinality numeric: could be an ordinal code or a real measurement
        if any(h in lowname for h in OUTCOME_HINTS) or unit:
            kind = "numeric"
            evidence = "numeric with %d distinct levels and %s" % (
                n_unique, "a unit in the name" if unit else "an outcome-like name")
        else:
            kind = "categorical"
            evidence = "numeric but only %d distinct levels and no unit; treated as a group code" % n_unique
    elif dt_frac >= 0.9 and numeric_frac < 0.5:
        kind = "datetime"
        evidence = "%.1f%% of sampled values parse with a known date format" % (dt_frac * 100)
    elif n_unique <= max(2, min(20, int(n_rows * 0.05) or 2)):
        kind = "categorical"
        evidence = "%d distinct values over %d rows" % (n_unique, n_rows)
    elif numeric_frac >= 0.5:
        kind = "numeric"
        evidence = "mixed column; %.1f%% parse as numbers, the rest become missing" % (numeric_frac * 100)
    else:
        kind = "text"
        evidence = "%.1f%% numeric, %s distinct values" % (numeric_frac * 100, n_unique)

    is_id = False
    if kind in ("numeric", "text") and (n_non_missing := len(non_missing)):
        if n_non_missing >= max(10, 0.95 * n_rows) and (exact_unique or 0) == n_non_missing:
            if any(h == lowname or h in lowname for h in ID_HINTS):
                is_id = True
            elif kind == "numeric" and len(non_missing) > 100 and _looks_sequential(numeric_values):
                is_id = True
    stats = {}
    if kind == "numeric" and numeric_values:
        from . import statsx
        stats = statsx.describe(numeric_values)
    return {
        "name": name,
        "label": label,
        "unit": unit,
        "quantity": quantity,
        "kind": kind,
        "evidence": evidence,
        "n_rows": n,
        "n_missing": n_missing,
        "missing_rate": (n_missing / n) if n else 0.0,
        "n_unique": n_unique if exact_unique is None else exact_unique,
        "unique_sample": [common.ascii_gloss(u) if common.has_cjk(u) else u for u in uniques[:12]],
        "numeric_fraction": numeric_frac,
        "datetime_fraction": dt_frac,
        "looks_like_id": is_id,
        "is_outcome_like": any(h in lowname for h in OUTCOME_HINTS),
        "is_time_like": any(h in lowname for h in TIME_HINTS) or kind == "datetime",
        "stats": stats,
        "levels": [str(u) for u in uniques] if kind == "categorical" and n_unique <= 60 else None,
    }


def _looks_sequential(values):
    if len(values) < 10:
        return False
    diffs = [values[i + 1] - values[i] for i in range(min(len(values) - 1, 50))]
    return all(abs(d - 1.0) < 1e-9 for d in diffs)


def profile_table(frame, provenance=None):
    """Profile every column and the table as a whole."""
    columns = loader.frame_columns(frame)
    n_rows = len(frame)
    profiles = []
    for col in columns:
        values = loader.frame_values(frame, col)
        profiles.append(classify_column(values, col, n_rows))
    numeric = [p["name"] for p in profiles if p["kind"] == "numeric" and not p["looks_like_id"]]
    categorical = [p["name"] for p in profiles if p["kind"] == "categorical" and not p["looks_like_id"]]
    datetime_cols = [p["name"] for p in profiles if p["kind"] == "datetime"]
    id_cols = [p["name"] for p in profiles if p["looks_like_id"]]
    empty = [p["name"] for p in profiles if p["kind"] == "empty"]
    duplicates = count_duplicate_rows(frame, columns)
    shape = detect_shape(profiles, n_rows, numeric, categorical, datetime_cols)
    return {
        "n_rows": n_rows,
        "n_columns": len(columns),
        "columns": profiles,
        "numeric_columns": numeric,
        "categorical_columns": categorical,
        "datetime_columns": datetime_cols,
        "id_columns": id_cols,
        "empty_columns": empty,
        "duplicate_rows": duplicates,
        "shape": shape,
        "provenance": provenance or {},
    }


def count_duplicate_rows(frame, columns):
    records = loader.frame_records(frame)
    seen = set()
    dups = 0
    for rec in records:
        key = tuple(str(rec.get(c)) for c in columns)
        if key in seen:
            dups += 1
        else:
            seen.add(key)
    return dups


def detect_shape(profiles, n_rows, numeric, categorical, datetime_cols):
    """Classify the table layout: wide, long, matrix, or single-series."""
    if datetime_cols and numeric:
        base = "time_series"
    elif len(categorical) == 0 and len(numeric) >= 3:
        base = "wide_matrix"
    elif len(categorical) >= 2 and len(numeric) >= 1 and n_rows >= 30:
        base = "long_or_grouped"
    elif len(categorical) == 1 and len(numeric) == 1:
        base = "grouped_single_measure"
    elif len(categorical) == 1 and len(numeric) >= 1:
        base = "grouped_measures"
    elif len(numeric) == 1 and not categorical:
        base = "single_measure"
    else:
        base = "mixed"
    return {
        "layout": base,
        "n_rows": n_rows,
        "n_numeric": len(numeric),
        "n_categorical": len(categorical),
        "n_datetime": len(datetime_cols),
        "note": {
            "wide_matrix": "many numeric columns and no grouping column: correlations and distributions are available",
            "long_or_grouped": "at least two categorical columns with measures: a grouped comparison is available",
            "grouped_single_measure": "one grouping column and one measure: the canonical comparison layout",
            "single_measure": "one numeric column: only a distribution can be shown",
            "time_series": "a datetime column is present: trends over time are available",
            "mixed": "column roles are mixed; the figure plan below states which columns were used and why",
        }.get(base, ""),
    }


def pick_primary_numeric(profile, question=""):
    """Choose the measure the case is actually about.

    Order: an outcome-like column name first (a question asking how strength varies
    should be answered *about* strength, not about the predictor it also mentions),
    then a column named in the question, then the largest spread. Word matches must be
    whole words of at least four characters, so "age" cannot hitch a ride on "curing age".
    """
    numeric = [p for p in profile["columns"] if p["kind"] == "numeric" and not p["looks_like_id"]]
    if not numeric:
        return None
    q = (question or "").lower()
    for p in numeric:
        if p["is_outcome_like"]:
            return p
    for p in numeric:
        if p["name"].lower() in q:
            return p
        label = (p["label"] or "").lower()
        if len(label) >= 4 and re.search(r"\b%s\b" % re.escape(label), q):
            return p
    def spread(p):
        st = p.get("stats") or {}
        return abs((st.get("max") or 0) - (st.get("min") or 0))
    return max(numeric, key=spread)


def pick_ordered_grouping(profile, exclude=()):
    """A numeric column with few distinct values is an ordered grouping in disguise.

    Curing age (1, 3, 7, 28, 90 ... days) and dose levels are recorded as numbers but
    analysed as levels. Treating them as a continuous predictor would fit a line through
    a handful of values and report a slope that is an artefact of where the levels were
    chosen, so they are offered as a grouping axis instead.
    """
    cands = []
    for p in profile.get("columns", []):
        if p["kind"] != "numeric" or p["looks_like_id"] or p["name"] in exclude:
            continue
        n_unique = p.get("n_unique") or 0
        if 2 <= n_unique <= 15 and (p.get("stats") or {}).get("n", 0) >= 4 * n_unique:
            cands.append(p)
    if not cands:
        return None
    return min(cands, key=lambda p: p.get("n_unique") or 99)


def pick_grouping(profile, exclude=()):
    """Choose the categorical column with the most usable, balanced levels."""
    cands = [p for p in profile["columns"]
             if p["kind"] == "categorical" and p["name"] not in exclude and not p["looks_like_id"]]
    if not cands:
        return None
    def score(p):
        levels = p.get("levels") or []
        n = len(levels)
        if n < 2:
            return -1
        balance = 1.0
        return (1.0 if 2 <= n <= 8 else (0.6 if n <= 12 else 0.1)) * balance
    best = max(cands, key=score)
    return best if score(best) > 0 else None


def numeric_frame(frame, columns):
    """Coerce the given columns to floats, dropping rows incomplete in any of them."""
    if np is None:
        return None
    cols = []
    for c in columns:
        cols.append([_to_float(v) for v in loader.frame_values(frame, c)])
    if not cols:
        return None
    rows = len(cols[0])
    keep = [i for i in range(rows) if all(cols[j][i] is not None for j in range(len(cols)))]
    arr = np.asarray([[cols[j][i] for i in range(keep)] for j in range(len(cols))], dtype=float)
    return {"columns": columns, "matrix": arr, "n": len(keep), "n_dropped": rows - len(keep)}
