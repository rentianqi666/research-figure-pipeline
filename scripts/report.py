"""Result assembly: output-contract resolution, result.json, and the human reports.

Two audiences: the evaluator, which looks for the fields its output contract names, and
a human reviewer, who needs to see what was done and how to check it. `result.json`
serves both - it carries the resolved contract fields at the top level *and* the full
evidence tree beside them, plus a note for every field that could not be resolved.
"""

from __future__ import annotations

import os
import re

from . import common

PIPELINE_VERSION = "1.0.0"

STAT_ALIASES = {
    "mean": ("mean", "average", "avg", "算术平均"),
    "median": ("median", "p50", "中位数"),
    "sd": ("sd", "std", "stdev", "stddev", "sigma", "标准差"),
    "se": ("se", "sem", "standard_error", "标准误"),
    "min": ("min", "minimum", "最小值"),
    "max": ("max", "maximum", "最大值"),
    "q1": ("q1", "p25", "lower_quartile", "下四分位"),
    "q3": ("q3", "p75", "upper_quartile", "上四分位"),
    "iqr": ("iqr", "四分位距"),
    "range": ("range", "极差"),
    "skewness": ("skew", "skewness", "偏度"),
    "count": ("n", "count", "size", "sample_size", "observations", "样本量", "数量"),
    "missing": ("missing", "nan", "null_count", "缺失"),
    "sd_ci": ("ci", "confidence", "置信"),
}

_STOPWORDS = {
    "component", "mixture", "value", "values", "total", "column", "table", "data",
    "mean", "median", "mode", "average", "standard", "deviation", "error", "sample",
    "count", "number", "rows", "row", "each", "with", "from", "that", "this", "into",
}


def _key(text):
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _tokenise(text):
    return [t for t in re.split(r"[^a-z0-9\u4e00-\u9fff]+", str(text or "").lower()) if t]


def _all_column_keys(prof):
    out = {}
    for col in prof.get("columns", []):
        out[_key(col["name"])] = col
        if col.get("label"):
            out[_key(col["label"])] = col
    return out


def resolve_contract(fields, ctx):
    """Fill each contract field from computed values; never guess a number.

    Returns (dict of field -> value, list of resolutions with the method used).
    """
    resolved = {}
    reports = []
    col_index = _all_column_keys(ctx["profile"])
    analyses = ctx.get("analyses") or []
    figures = ctx.get("figures") or []
    summary = ctx.get("summary_rows") or []
    prov = ctx.get("provenance") or {}
    case_id = ctx.get("case_id")
    for spec in fields:
        name = spec["field"]
        value, how = _resolve_one(name, spec, ctx, col_index, analyses, figures, summary, prov, case_id)
        resolved[name] = value
        reports.append({"field": name, "resolved": value is not None, "method": how,
                        "description": spec.get("description")})
    return resolved, reports


def _resolve_one(name, spec, ctx, col_index, analyses, figures, summary, prov, case_id):
    k = _key(name)
    tokens = _tokenise(name)
    desc = (spec.get("description") or "").lower()
    joined = (k + " " + _key(desc)).lower()

    if k in ("caseid", "case", "id") or "caseid" in k:
        return case_id, "case identifier from case.json"
    if any(t in ("status", "outcome", "state") for t in tokens) and "stat" not in k:
        return ctx.get("status"), "run status"
    if "caption" in k or "legend" in k and "legendtext" in k:
        caps = [f.get("caption", {}).get("en") for f in figures if f.get("caption")]
        return ("\n\n".join(c for c in caps if c) or None, "generated caption text")
    if any(t in ("figure", "fig", "plot", "chart", "image", "file", "artifact") for t in tokens):
        if figures:
            return [f["files"] for f in figures], "rendered figure files per figure"
        return None, "no figure was rendered"
    if "claim" in k or "finding" in k or "conclusion" in k:
        return _claims(analyses), "one-line findings derived from the computed tests"
    if any(t in ("input", "source", "dataset", "datafile", "path") for t in tokens) and "data" in joined:
        return prov.get("path"), "resolved input path from the provenance record"
    if "sha256" in k or "checksum" in k or "hash" in k:
        return prov.get("sha256"), "sha256 of the input bytes"
    if "row" in k and "count" in joined or k in ("nrows", "rowcount", "rows"):
        return ctx["profile"].get("n_rows"), "rows read from the table"
    if k in ("ncolumns", "columncount", "cols", "ncols"):
        return ctx["profile"].get("n_columns"), "columns read from the table"
    if "missing" in k or "nan" in k:
        total = sum(c.get("n_missing", 0) for c in ctx["profile"].get("columns", []))
        return total, "sum of missing cells across columns"
    if "duplicate" in k:
        return ctx["profile"].get("duplicate_rows"), "exact duplicate rows counted"
    if any(t in ("correlation", "corr", "pearson", "spearman") for t in tokens) or "rvalue" in k:
        for a in analyses:
            if a.get("kind") == "relationship":
                if "spearman" in k and a.get("spearman"):
                    return a["spearman"].get("rho"), "Spearman rho from the relationship analysis"
                corr = a.get("pearson") or {}
                if corr.get("r") is not None:
                    return corr["r"], "Pearson r from the relationship analysis"
            if a.get("kind") == "correlation_matrix":
                return a.get("r"), "full Pearson correlation matrix"
        return None, "no relationship analysis was run for this table"
    if any(t in ("pvalue", "pval", "significance") for t in tokens) or k in ("p", "pvalue"):
        for a in analyses:
            tests = a.get("tests") or {}
            om = tests.get("omnibus")
            if om and om.get("p_value") is not None:
                return om["p_value"], "omnibus test p-value"
            pw = (tests.get("pairwise") or [{}])[0]
            if pw.get("p") is not None:
                return pw["p"], "first pairwise comparison p-value"
            if a.get("kind") == "relationship" and (a.get("pearson") or {}).get("p_value") is not None:
                return a["pearson"]["p_value"], "Pearson r p-value"
            if a.get("kind") == "distribution" and (a.get("normality") or {}).get("p_value") is not None:
                return a["normality"]["p_value"], "normality test p-value"
            trend_ols = a.get("ols_vs_time") or {}
            if a.get("kind") == "trend" and trend_ols.get("slope_p") is not None:
                return trend_ols["slope_p"], "p-value of the regression slope against time"
        return None, "no test was run"
    if any(t in ("slope", "intercept", "rsquared", "r2") for t in tokens):
        for a in analyses:
            ols = a.get("ols") or a.get("ols_vs_time") or {}
            if ols.get("slope") is not None:
                if "intercept" in k:
                    return ols.get("intercept"), "OLS intercept"
                if "rsquared" in k or k.endswith("r2"):
                    return ols.get("r_squared"), "OLS R-squared"
                return ols.get("slope"), "OLS slope"
        return None, "no regression was run"
    if any(t in ("n", "count", "samplesize") for t in tokens) and len(tokens) <= 2:
        for a in analyses:
            d = a.get("descriptives") or {}
            if d.get("n"):
                return d["n"], "analysed n of the primary measure"
        return ctx["profile"].get("n_rows"), "row count of the table"

    # column + statistic, e.g. "median_compressive_strength" or "cement_mean"
    col = None
    for key, meta in col_index.items():
        if key and key in k:
            if col is None or len(key) > len(_key(col["name"])):
                col = meta
    if col is None:
        # a contract field rarely repeats a whole column header. Match on the
        # distinctive words of the header instead ("correlation_cement_strength"
        # against "Cement (component 1)(kg in a m^3 mixture)").
        best_score = 0
        for meta in ctx["profile"].get("columns", []):
            words = [w for w in re.split(r"[^a-z0-9]+", str(meta["name"]).lower())
                     if len(w) >= 4 and w not in _STOPWORDS]
            score = sum(1 for w in words if w in k)
            if score > best_score:
                best_score, col = score, meta
    stat = None
    for canonical, aliases in STAT_ALIASES.items():
        for alias in aliases:
            if alias in k:
                stat = canonical
                break
        if stat:
            break
    if stat is None and col is not None and "stat" in joined:
        stat = "mean"
    if col is not None and stat is not None:
        st = col.get("stats") or {}
        if stat == "count":
            return st.get("n"), "analysed n of column %s" % col["name"]
        if stat == "missing":
            return col.get("n_missing"), "missing count of column %s" % col["name"]
        if stat == "sd_ci":
            return st.get("ci95_mean"), "95%% CI of the mean of column %s" % col["name"]
        if st.get(stat) is not None:
            return st.get(stat), "%s of column %s" % (stat, col["name"])
        return None, "column %s has no %s (it may not be numeric)" % (col["name"], stat)
    if stat is not None and len(analyses) == 1:
        a = analyses[0]
        d = a.get("descriptives") or {}
        if stat == "count":
            return d.get("n"), "analysed n"
        if d.get(stat) is not None:
            return d.get(stat), "%s of the single analysis" % stat
    # summary-style fields: {"column": ..., "statistic": ...}
    for row in summary:
        if _key(row["column"]) in k:
            for stat_name in ("mean", "median", "sd", "n", "min", "max"):
                if stat_name in k and row.get(stat_name) is not None:
                    return row[stat_name], "%s of %s from the summary table" % (stat_name, row["column"])
    return None, "no computed value matched this field name; left null rather than guessed"


def _claims(analyses):
    out = []
    for a in analyses:
        kind = a.get("kind")
        if kind == "group_comparison":
            tests = a.get("tests") or {}
            om = tests.get("omnibus")
            if om and om.get("p_value") is not None:
                out.append("%s across %d groups: %s, %s" % (
                    a.get("measure"), om.get("n_groups", 0), om.get("test"),
                    "p < 0.001" if om["p_value"] < 0.001 else "p = %.3f" % om["p_value"]))
            else:
                pw = (tests.get("pairwise") or [{}])[0]
                if pw.get("p") is not None:
                    out.append("%s vs %s: %s, p = %.3f" % (pw["groups"][1], pw["groups"][0],
                                                           pw.get("test"), pw["p"]))
        elif kind == "relationship":
            corr = a.get("pearson") or {}
            if corr.get("r") is not None:
                out.append("%s vs %s: r = %.3f, n = %d" % (a.get("predictor"), a.get("response"),
                                                           corr["r"], corr.get("n", 0)))
        elif kind == "distribution":
            d = a.get("descriptives") or {}
            if d.get("median") is not None:
                out.append("%s: median = %s, n = %s" % (a.get("measure"),
                                                        common.fmt_num(d["median"]), d.get("n")))
        elif kind == "trend":
            out.append("%s over %s: %d observed points, %d gap(s)" % (
                a.get("measure"), a.get("time"), a.get("n_points", 0), a.get("n_gaps", 0)))
        elif kind == "composition":
            shares = a.get("shares") or {}
            top = max(shares.items(), key=lambda kv: kv[1]) if shares else None
            if top:
                out.append("largest share: %s = %.1f%%" % (top[0], top[1]))
    return out


# ------------------------------------------------------------------ result.json


def build_result(case, data_info, prof, plan, figures_out, analyses, checks, contract_info,
                 run_meta, out_dir):
    """Assemble the full result document."""
    figures = []
    for f in figures_out:
        figures.append({
            "figure_id": f["figure_id"],
            "panel_label": f.get("panel_label"),
            "chart_type": f["chart_type"],
            "files": f["files"],
            "canvas": f["canvas"],
            "caption": f.get("caption"),
            "rationale": f.get("rationale"),
            "rejected_alternatives": f.get("rejected"),
            "data_used": f.get("data_used"),
            "drawn_values": f.get("drawn"),
            "checks": f.get("checks"),
        })
    result = {
        "case_id": case.get("case_id"),
        "pipeline_version": PIPELINE_VERSION,
        "generated_at_utc": run_meta.get("generated_at_utc"),
        "status": run_meta.get("status"),
        "status_reason": run_meta.get("status_reason"),
        "question": case.get("question"),
        "inputs": {
            "case_path": case.get("case_path"),
            "data": data_info,
            "dictionary": (data_info or {}).get("dictionary_applied"),
        },
        "table": {
            "n_rows": prof.get("n_rows"),
            "n_columns": prof.get("n_columns"),
            "shape": prof.get("shape"),
            "columns": prof.get("columns"),
            "numeric_columns": prof.get("numeric_columns"),
            "categorical_columns": prof.get("categorical_columns"),
            "datetime_columns": prof.get("datetime_columns"),
            "duplicate_rows": prof.get("duplicate_rows"),
        },
        "decisions": plan.get("decisions"),
        "figures": figures,
        "analyses": analyses,
        "checks": checks,
        "output_contract": contract_info,
        "run": run_meta,
        "changes": run_meta.get("changes"),
        "limitations": run_meta.get("limitations"),
        "artifacts": run_meta.get("artifacts"),
        "evidence": {
            "figure_data_files": [f.get("data_file") for f in figures_out if f.get("data_file")],
            "run_log": run_meta.get("run_log"),
            "code": run_meta.get("code_files"),
            "environment": run_meta.get("environment"),
        },
    }
    return result


def write_result_json(path, result):
    common.write_json(path, result)


# -------------------------------------------------------------------- reports


def report_md(result):
    """Human-readable run report, generated from result.json (never a second source)."""
    prof = {
        "n_rows": (result.get("table") or {}).get("n_rows"),
        "n_columns": (result.get("table") or {}).get("n_columns"),
        "shape": (result.get("table") or {}).get("shape") or {},
        "columns": (result.get("table") or {}).get("columns") or [],
        "numeric_columns": (result.get("table") or {}).get("numeric_columns") or [],
        "categorical_columns": (result.get("table") or {}).get("categorical_columns") or [],
        "datetime_columns": (result.get("table") or {}).get("datetime_columns") or [],
        "duplicate_rows": (result.get("table") or {}).get("duplicate_rows"),
    }
    lines = []
    lines.append("# Analysis report - %s" % (result.get("case_id") or "case"))
    lines.append("")
    lines.append("Status: **%s**%s" % (result.get("status"),
                                       (" - " + result["status_reason"]) if result.get("status_reason") else ""))
    if result.get("generated_at_utc"):
        lines.append("Generated (UTC): %s  ·  pipeline %s" % (result["generated_at_utc"],
                                                              result.get("pipeline_version")))
    lines.append("")
    after = result.get("question")
    if after:
        lines.append("## Question as given")
        lines.append("")
        lines.append("> " + str(after).replace("\n", "\n> "))
        lines.append("")
    lines.append("## Input")
    lines.append("")
    data = result["inputs"]["data"] or {}
    lines.append("| property | value |")
    lines.append("|-|-|")
    for key in ("path", "format", "rows", "columns", "sha256", "encoding", "delimiter",
                "header_present", "table", "sql", "sheet"):
        if data.get(key) not in (None, ""):
            lines.append("| %s | `%s` |" % (key, data[key]))
    lines.append("")
    if result["inputs"].get("dictionary"):
        d = result["inputs"]["dictionary"]
        if isinstance(d, dict) and d.get("renamed"):
            lines.append("Data dictionary applied: %d column(s) renamed from the accompanying `.names` file."
                         % len(d.get("renamed") or {}))
            lines.append("")
    lines.append("## Table profile")
    lines.append("")
    lines.append("%s rows x %s columns; layout `%s`; %d numeric, %d categorical, %d datetime column(s); "
                 "%s exact duplicate row(s)." % (
                     prof["n_rows"], prof["n_columns"], (prof.get("shape") or {}).get("layout"),
                     len(prof["numeric_columns"]), len(prof["categorical_columns"]),
                     len(prof["datetime_columns"]), prof["duplicate_rows"]))
    lines.append("")
    lines.append("| column | kind | unit | n | missing | unique | median | notes |")
    lines.append("|-|-|-|-|-|-|-|-|")
    for col in prof["columns"]:
        st = col.get("stats") or {}
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            col["name"], col["kind"], col.get("unit") or "-", st.get("n", 0), col["n_missing"],
            col["n_unique"], common.fmt_num(st.get("median")), col.get("evidence", "")))
    lines.append("")
    lines.append("## Figure decisions")
    lines.append("")
    for dec in result.get("decisions") or []:
        lines.append("- **%s -> %s**: %s" % (dec.get("topic"), dec.get("decision"), dec.get("why")))
    lines.append("")
    for fig in result.get("figures") or []:
        lines.append("### %s (%s)" % (fig["figure_id"], fig["chart_type"]))
        lines.append("")
        if fig.get("rationale"):
            lines.append(fig["rationale"])
            lines.append("")
        if fig.get("rejected_alternatives"):
            lines.append("Not used, and why:")
            lines.append("")
            for rej in fig["rejected_alternatives"]:
                lines.append("- %s: %s" % (rej.get("chart"), rej.get("why")))
            lines.append("")
        lines.append("Files: " + ", ".join("`%s`" % f for f in fig.get("files", {}).get("all", [])))
        lines.append("")
        cap = (fig.get("caption") or {}).get("en")
        if cap:
            lines.append("**Caption (en).** " + cap)
            lines.append("")
        cap_zh = (fig.get("caption") or {}).get("zh")
        if cap_zh:
            lines.append("**图注（中文）。** " + cap_zh)
            lines.append("")
        ck = fig.get("checks") or {}
        if ck:
            lines.append("Checks for this figure: %d pass, %d warn, %d fail." % (
                ck.get("pass", 0), ck.get("warn", 0), ck.get("fail", 0)))
            lines.append("")
    lines.append("## Statistics")
    lines.append("")
    for a in result.get("analyses") or []:
        lines.append("### %s" % a.get("kind"))
        lines.append("")
        lines.append("```json")
        lines.append(common.json.dumps(_trim_analysis(a), indent=2, ensure_ascii=False, default=str))
        lines.append("```")
        lines.append("")
    lines.append("## Checks")
    lines.append("")
    ck = result.get("checks") or {}
    summary = ck.get("summary") or {}
    lines.append("%d checks: %d pass, %d warn, %d fail." % (
        summary.get("n_checks", 0), summary.get("pass", 0), summary.get("warn", 0), summary.get("fail", 0)))
    lines.append("")
    lines.append("| id | dimension | status | value | threshold |")
    lines.append("|-|-|-|-|-|")
    for c in ck.get("results") or []:
        lines.append("| `%s` | %s | %s | %s | %s |" % (
            c["id"], c["dimension"], c["status"], _short_json(c.get("value")), _short_json(c.get("threshold"))))
    lines.append("")
    contract = result.get("output_contract") or {}
    if contract.get("fields"):
        lines.append("## Output contract")
        lines.append("")
        lines.append("Resolved %d of %d field(s) from the case's own contract." % (
            contract.get("n_resolved", 0), contract.get("n_fields", 0)))
        lines.append("")
        lines.append("| field | resolved | method |")
        lines.append("|-|-|-|")
        for r in contract.get("resolutions") or []:
            lines.append("| `%s` | %s | %s |" % (r["field"], "yes" if r["resolved"] else "no", r.get("method", "")))
        lines.append("")
    if result.get("limitations"):
        lines.append("## Limitations")
        lines.append("")
        for item in result["limitations"]:
            lines.append("- " + item)
        lines.append("")
    lines.append("## Artifacts")
    lines.append("")
    for name, path in sorted((result.get("artifacts") or {}).items()):
        lines.append("- `%s` - %s" % (path, name))
    lines.append("")
    return "\n".join(lines) + "\n"


def _short_json(value, limit=60):
    if value is None:
        return "-"
    text = common.json.dumps(value, ensure_ascii=False, default=str) if not isinstance(value, str) else value
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def _trim_analysis(a):
    out = {}
    for key, value in a.items():
        if key in ("pearson",) and isinstance(value, dict):
            out[key] = {k: v for k, v in value.items() if k != "band"}
        elif key in ("ols", "ols_vs_time") and isinstance(value, dict):
            out[key] = {k: v for k, v in value.items() if k not in ("band",)}
        else:
            out[key] = value
    return out
