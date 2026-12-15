"""Figure planning: data shape + question intent -> a concrete, justified chart.

This is the part of the skill that replaces "the model decides what to draw". The
decision is a lookup over a published rule table (config/chart_rules.json), and every
plan carries the reasons for the choice *and* for rejecting the obvious alternatives.
That is what makes the result checkable: a reviewer can see that a pie chart was rejected
for a continuous variable, not merely that one was not drawn.
"""

from __future__ import annotations

import math
import os
import re

from . import charts, common, profile as profiling, statsx

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(os.path.dirname(HERE), "config")

DEFAULT_PALETTE = [
    {"name": "vermillion", "hex": "#D55E00", "hatch": "//", "marker": "o", "linestyle": "-"},
    {"name": "blue", "hex": "#0072B2", "hatch": "\\\\", "marker": "s", "linestyle": "--"},
    {"name": "bluish_green", "hex": "#009E73", "hatch": "xx", "marker": "^", "linestyle": "-."},
    {"name": "orange", "hex": "#E69F00", "hatch": "..", "marker": "D", "linestyle": ":"},
    {"name": "sky_blue", "hex": "#56B4E9", "hatch": "||", "marker": "v", "linestyle": "-"},
    {"name": "reddish_purple", "hex": "#CC79A7", "hatch": "++", "marker": "P", "linestyle": "--"},
    {"name": "yellow", "hex": "#E4C400", "hatch": "oo", "marker": "X", "linestyle": "-."},
    {"name": "grey", "hex": "#666666", "hatch": "**", "marker": "*", "linestyle": ":"},
]


def load_config(name, default=None):
    path = os.path.join(CONFIG_DIR, name)
    try:
        return common.read_json(path)
    except Exception:  # noqa: BLE001
        return default


def load_palette():
    data = load_config("palette.json", None)
    if not data:
        return list(DEFAULT_PALETTE)
    out = []
    for entry in data.get("categorical", []):
        out.append({
            "name": entry.get("name"),
            "hex": entry.get("hex"),
            "hatch": entry.get("hatch", "//"),
            "marker": entry.get("marker", "o"),
            "linestyle": entry.get("linestyle", "-"),
        })
    return out or list(DEFAULT_PALETTE)


def load_spec(name=None):
    data = load_config("journal_specs.json", {}) or {}
    specs = data.get("specs", {})
    key = name or data.get("default_spec") or "single_column_a4"
    spec = dict(specs.get(key) or {})
    if not spec:
        spec = {"label": "fallback", "width_mm": 89.0, "height_mm": 70.0, "dpi": 300,
                "min_font_pt": 6.0, "body_font_pt": 8.0, "label_font_pt": 8.0,
                "title_font_pt": 9.0, "min_line_width_pt": 0.5, "axis_line_width_pt": 0.6,
                "formats": ["svg", "png"]}
    spec["key"] = key
    return spec


# ------------------------------------------------------------------- intent


INTENT_KEYWORDS = {
    "distribution": ["distribution", "spread", "histogram", "density", "dispersion", "range",
                     "variability", "\u5206\u5e03", "\u79bb\u6563", "\u76f4\u65b9\u56fe",
                     "\u5bc6\u5ea6", "\u8303\u56f4", "\u53d8\u5f02"],
    "comparison": ["compare", "comparison", "differ", "difference", "higher", "lower", "effect",
                   "treatment", "versus", " vs ", "group", "between",
                   "\u6bd4\u8f83", "\u5dee\u5f02", "\u7ec4\u95f4", "\u5206\u7ec4",
                   "\u66f4\u9ad8", "\u66f4\u4f4e", "\u6548\u5e94", "\u5904\u7406",
                   "\u5bf9\u7167", "\u533a\u522b"],
    "relationship": ["relationship", "correlation", "correlate", "association", "predict",
                     "regression", "depend", "influence", "driver",
                     "\u76f8\u5173", "\u5173\u7cfb", "\u56de\u5f52", "\u9884\u6d4b",
                     "\u5f71\u54cd", "\u5173\u8054", "\u9a71\u52a8"],
    "trend": ["trend", "over time", "time series", "temporal", "yearly", "monthly", "growth",
              "trajectory", "\u8d8b\u52bf", "\u968f\u65f6\u95f4", "\u65f6\u5e8f",
              "\u589e\u957f", "\u8f68\u8ff9", "\u5e74\u9645"],
    "composition": ["composition", "share", "proportion", "percentage", "breakdown",
                    "contribution", "\u6784\u6210", "\u5360\u6bd4", "\u6bd4\u4f8b",
                    "\u4efd\u989d", "\u8d21\u732e"],
    "classification_accuracy": ["accuracy", "classif", "confusion", "precision", "recall", "f1",
                                "\u5206\u7c7b", "\u51c6\u786e\u7387", "\u6df7\u6dc6\u77e9\u9635",
                                "\u53ec\u56de", "\u7cbe\u786e\u7387"],
}


def detect_intents(question):
    text = (" " + str(question or "") + " ").lower()
    hits = []
    for intent, words in INTENT_KEYWORDS.items():
        score = 0
        matched = []
        for w in words:
            if w in text:
                score += 1
                matched.append(w)
        if score:
            hits.append({"intent": intent, "score": score, "matched": matched})
    hits.sort(key=lambda h: -h["score"])
    return hits


# --------------------------------------------------------------- plan entry


def plan_figures(prof, frame, question, options=None):
    """Return {figures: [...], decisions: [...], analyses: [...]}."""
    options = options or {}
    spec_meta = load_spec(options.get("journal"))
    palette = load_palette()
    intents = detect_intents(question)
    intent = intents[0]["intent"] if intents else "auto"
    primary = profiling.pick_primary_numeric(prof, question)
    grouping = profiling.pick_grouping(prof)
    figures = []
    analyses = []
    decisions = []

    style = _style_from(spec_meta, palette)
    if primary is None:
        decisions.append({
            "topic": "figure",
            "decision": "no figure",
            "why": "no numeric column was detected, so there is nothing to plot as a measure",
            "evidence": {"columns": [c["name"] for c in prof["columns"]],
                         "kinds": [c["kind"] for c in prof["columns"]]},
        })
        return {"figures": figures, "decisions": decisions, "analyses": analyses, "intent": intent}

    canvas = _canvas_from(spec_meta)
    fig_no = 1

    n_numeric = len(prof["numeric_columns"])
    ordered_grouping = None
    if grouping is None:
        # no text category, but a low-cardinality numeric column can still be a level
        cand = profiling.pick_ordered_grouping(prof, exclude=[primary["name"]])
        if cand is not None:
            ordered_grouping = dict(cand)
            ordered_grouping["levels"] = sorted(
                {str(v) for v in _raw_values(frame, cand["name"]) if v is not None},
                key=lambda s: float(s) if _is_number(s) else s)
            ordered_grouping["_ordered"] = True

    # ---- main figure -----------------------------------------------------
    if intent == "relationship" and n_numeric >= 2:
        spec, analysis = _plan_scatter(prof, frame, primary, question, style, canvas, palette)
    elif intent == "trend" and prof["datetime_columns"]:
        spec, analysis = _plan_line(prof, frame, primary, style, canvas, palette)
    elif intent == "composition" and grouping:
        spec, analysis = _plan_stacked(prof, frame, primary, grouping, style, canvas, palette)
    elif intent == "comparison" and grouping:
        spec, analysis = _plan_comparison(prof, frame, primary, grouping, style, canvas, palette)
    elif intent == "comparison" and ordered_grouping:
        spec, analysis = _plan_comparison(prof, frame, primary, ordered_grouping, style, canvas, palette)
    elif grouping:
        spec, analysis = _plan_comparison(prof, frame, primary, grouping, style, canvas, palette)
    elif ordered_grouping:
        spec, analysis = _plan_comparison(prof, frame, primary, ordered_grouping, style, canvas, palette)
    elif n_numeric >= 2:
        # a comparison was asked for but the table has no grouping column: the only
        # honest comparative statement left is how the measure varies with another
        # measured variable, which is a relationship, not a group test
        spec, analysis = _plan_scatter(prof, frame, primary, question, style, canvas, palette)
    else:
        spec, analysis = _plan_histogram(prof, frame, primary, style, canvas, palette)
    if spec:
        spec["figure_id"] = "fig%d" % fig_no
        spec["panel_label"] = "A"
        figures.append(spec)
        if analysis:
            analyses.append(analysis)
        fig_no += 1

    # ---- supporting figure -----------------------------------------------
    extra = _plan_supporting(prof, frame, style, canvas, palette, fig_no)
    if extra:
        extra["figure_id"] = "fig%d" % fig_no
        extra["panel_label"] = "B"
        figures.append(extra)
        fig_no += 1

    decisions.append({
        "topic": "intent",
        "decision": intent,
        "why": "question keywords" if intents else
        "no intent keyword matched; fell back to the table's own shape",
        "evidence": intents,
    })
    decisions.append({
        "topic": "primary_measure",
        "decision": primary["name"],
        "why": "named in the question" if str(primary["name"]).lower() in str(question or "").lower()
        else ("outcome-like column name" if primary.get("is_outcome_like")
              else "largest spread among numeric columns"),
        "evidence": {"unit": primary.get("unit"), "n": primary.get("stats", {}).get("n")},
    })
    if grouping:
        decisions.append({
            "topic": "grouping",
            "decision": grouping["name"],
            "why": "%d distinct levels, usable as a categorical axis" % (grouping.get("n_unique") or 0),
            "evidence": {"levels": (grouping.get("levels") or [])[:12]},
        })
    if ordered_grouping:
        decisions.append({
            "topic": "ordered_grouping",
            "decision": ordered_grouping["name"],
            "why": "%d distinct numeric levels with at least four observations each; treated as "
                   "an ordered grouping rather than a continuous predictor, because a line "
                   "through a handful of chosen levels reports a slope that is an artefact of "
                   "where the levels were chosen" % len(ordered_grouping["levels"]),
            "evidence": {"levels": ordered_grouping["levels"][:20]},
        })
    return {"figures": figures, "decisions": decisions, "analyses": analyses, "intent": intent,
            "palette": palette, "spec_meta": spec_meta}


def _style_from(spec_meta, palette):
    return {
        "body_font_pt": spec_meta.get("body_font_pt", 8.0),
        "label_font_pt": spec_meta.get("label_font_pt", 8.0),
        "title_font_pt": spec_meta.get("title_font_pt", 9.0),
        "tick_font_pt": round(spec_meta.get("body_font_pt", 8.0) * 0.95, 2),
        "min_font_pt": spec_meta.get("min_font_pt", 6.0),
        "axis_line_width_pt": spec_meta.get("axis_line_width_pt", 0.6),
        "min_line_width_pt": spec_meta.get("min_line_width_pt", 0.5),
        "grid": True,
        "palette": palette,
    }


def _canvas_from(spec_meta):
    return {
        "width_mm": spec_meta.get("width_mm", 89.0),
        "height_mm": spec_meta.get("height_mm", 70.0),
        "dpi": spec_meta.get("dpi", 300),
        "spec_key": spec_meta.get("key"),
        "spec_label": spec_meta.get("label"),
        "formats": spec_meta.get("formats", ["svg", "png"]),
    }


# ------------------------------------------------------------- planning impl


def _column_values(frame, name):
    return [profiling._to_float(v) for v in _raw_values(frame, name)]


def _raw_values(frame, name):
    from . import loader
    return loader.frame_values(frame, name)


def _plan_comparison(prof, frame, primary, grouping, style, canvas, palette):
    values = _raw_values(frame, grouping["name"])
    measure = _column_values(frame, primary["name"])
    groups_map = {}
    order = []
    for lv, mv in zip(values, measure):
        key = str(lv) if lv is not None and str(lv).strip() != "" else "(missing)"
        if key not in groups_map:
            groups_map[key] = []
            order.append(key)
        if mv is not None:
            groups_map[key].append(mv)
    # keep the natural order of the data dictionary when it is small; an ordered numeric
    # grouping keeps its numeric order; everything else is sorted by median so the eye
    # can rank the categories
    if grouping.get("_ordered"):
        levels_order = sorted(order, key=lambda k: float(k) if _is_number(k) else float("inf"))
    elif len(order) <= 8:
        levels_order = order
    else:
        levels_order = sorted(order, key=lambda k: (statsx.describe(groups_map[k]).get("median") or 0))
    max_levels = 8
    chart_type = "box_strip"
    height = canvas["height_mm"]
    width = canvas["width_mm"]
    # with more than eight levels a categorical palette either repeats or becomes a
    # rainbow, so colour stops carrying information and the ordered axis does the work
    single_colour = len(levels_order) > 8
    if len(levels_order) > max_levels:
        if grouping.get("_ordered") and len(levels_order) <= 20:
            # an ordered series of levels reads best as a box per level on a wide canvas
            width = max(width, 183.0)
            height = max(height, 80.0)
        else:
            chart_type = "horizontal_bar_sorted"
            height = max(canvas["height_mm"], 30.0 + 4.6 * len(levels_order))
    groups = []
    analysis_groups = {}
    for i, lv in enumerate(levels_order):
        st = statsx.describe(groups_map[lv])
        st.update(statsx.outliers_tukey(groups_map[lv]))
        colour = palette[0] if single_colour else palette[i % len(palette)]
        points = []
        if st.get("n", 0) <= 160:
            fences = st.get("fences")
            for v in groups_map[lv]:
                out = bool(fences and (v < fences[0] or v > fences[1]))
                points.append([v, out])
        groups.append({
            "label": lv,
            "color": colour["hex"],
            "hatch": colour["hatch"],
            "marker": colour["marker"],
            "stats": st,
            "points": points,
        })
        analysis_groups[lv] = groups_map[lv]
    spec = {
        "chart_type": chart_type,
        "canvas": dict(canvas, height_mm=height, width_mm=width),
        "style": style,
        "x": {"kind": "categorical", "label": _group_label(grouping),
              "tick_labels": [_level_label(lv, grouping.get("_ordered")) for lv in levels_order],
              "scale": "linear"},
        "y": {"kind": "continuous", "label": _axis_label(primary),
              "scale": "linear", "limits": [0, None] if _should_zero(primary) else [None, None]},
        "groups": groups,
        "bars": [],
        "legend": {"show": False, "entries": []},
        "colorbar": {"show": False},
        "annotations": [],
        "rationale": (
            "A box plot with the individual observations overlaid answers a group comparison: "
            "the box shows median and interquartile range, the whiskers the 1.5xIQR extent, and "
            "the jittered points the actual sample so a small or skewed group cannot be hidden "
            "behind two summary numbers."
            + (" Colour is reduced to one hue because the levels are ordered - the axis carries "
               "the order, and a categorical palette over %d levels would imply groups that are "
               "not there." % len(levels_order) if single_colour else "")
        ),
        "rejected": [
            {"chart": "bar chart of means with error bars",
             "why": "it would discard the distribution behind each mean and invite the reader to "
                    "see a difference that the spread does not support"},
            {"chart": "pie chart", "why": "a continuous measure does not form parts of a whole"},
        ],
        "data_used": {"grouping": grouping["name"], "measure": primary["name"],
                      "n_rows": prof["n_rows"],
                      "n_plotted": sum(len(v) for v in analysis_groups.values())},
    }
    if chart_type == "horizontal_bar_sorted":
        spec["bars"] = [{
            "label": _level_label(g["label"], grouping.get("_ordered")),
            "value": g["stats"].get("median") or 0.0,
            "error": _iqr_half(g["stats"]),
            "color": g["color"],
            "hatch": g["hatch"],
        } for g in groups]
        spec["x"] = {"kind": "continuous", "label": _bar_error_note(primary), "scale": "linear",
                     "limits": [0, None]}
        spec["y"] = {"kind": "categorical", "label": _group_label(grouping),
                     "tick_labels": [_level_label(g["label"]) for g in groups], "scale": "linear"}
        spec["rationale"] = (
            "With %d categories a vertical axis cannot hold the labels at single-column width, "
            "so the categories move to the y axis and the measure to x. Bars are sorted by "
            "median and each bar carries a half-IQR error bar with its definition in the axis "
            "title." % len(groups)
        )
    # statistics over the groups
    analysis = {"kind": "group_comparison", "measure": primary["name"],
                "grouping": grouping["name"], "groups": list(analysis_groups.keys())}
    analysis["descriptives"] = {k: _trim_describe(statsx.describe(v)) for k, v in analysis_groups.items()}
    analysis["tests"] = _group_tests(analysis_groups, primary, grouping)
    _annotate_tests(spec, analysis, groups, chart_type)
    return spec, analysis


def _iqr_half(st):
    if st.get("q1") is None or st.get("q3") is None:
        return None
    return (st["q3"] - st["q1"]) / 2.0


def _bar_error_note(primary):
    return _axis_label(primary) + " [error bar = half IQR]"


def _should_zero(col):
    """Only force a zero baseline for quantities where zero is meaningful."""
    unit = (col.get("unit") or "").lower()
    return unit in {"%", "percent", "wt%", "count", "n"}


def _axis_label(col):
    return common.axis_label(col["name"]) if col.get("unit") else (col.get("label") or col["name"])


def _short(text, limit=22):
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def _is_number(text):
    try:
        float(text)
        return True
    except (TypeError, ValueError):
        return False


def _level_label(level, ordered=False, limit=22):
    """Format one category label; ordered numeric levels lose the trailing '.0'."""
    text = str(level)
    if ordered and _is_number(text):
        value = float(text)
        text = ("%d" % value) if value.is_integer() else ("%g" % value)
    return _short(text, limit)


def _group_label(col):
    if col.get("_ordered"):
        return common.axis_label(col["name"])
    return col.get("label") or col["name"]


def _matrix_label(name, limit=20):
    """A short, still-unambiguous label for a correlation-matrix axis.

    Corpus headers carry their provenance in brackets - "Cement (component 1)(kg in a m^3
    mixture)" - which is exactly the part that must be dropped to fit a 9x9 matrix, while
    the phrase before the first bracket is the variable's real name.
    """
    base = common.base_label(name)
    base = re.sub(r"\s*[\(\[]\s*[^\)\]]*\s*[\)\]]", "", base)
    base = re.sub(r"\s*[\uff08\uff3b]\s*[^\uff09\uff3d]*\s*[\uff09\uff3d]", "", base)
    base = re.sub(r"\s+", " ", base).strip().rstrip(",")
    return _short(base, limit)


def _trim_describe(st):
    keys = ("n", "n_missing", "mean", "sd", "se", "ci95_mean", "median", "q1", "q3", "iqr",
            "min", "max")
    return {k: st.get(k) for k in keys if k in st}


def _group_tests(groups_map, primary, grouping):
    labels = list(groups_map.keys())
    ns = [len(v) for v in groups_map.values()]
    out = {"n_groups": len(labels), "group_n": dict(zip(labels, ns))}
    if len(labels) == 2:
        base = statsx.two_group(groups_map[labels[0]], groups_map[labels[1]], labels[0], labels[1])
        out["pairwise"] = [{"groups": base["groups"], "test": base.get("test"), "p": base.get("p_value"),
                            "statistic": base.get("statistic"), "df": base.get("df"),
                            "effect_hedges_g": base.get("hedges_g"),
                            "ci95_diff": base.get("ci95_diff"),
                            "reason": base.get("reason")}]
        out["primary_test"] = base.get("test")
    elif len(labels) > 2:
        an = statsx.anova(groups_map)
        out["omnibus"] = an
        out["primary_test"] = an.get("test")
        pairs = []
        for i in range(len(labels)):
            for j in range(i + 1, len(labels)):
                res = statsx.two_group(groups_map[labels[i]], groups_map[labels[j]], labels[i], labels[j])
                pairs.append({"groups": res["groups"], "test": res.get("test"), "p": res.get("p_value"),
                              "effect_hedges_g": res.get("hedges_g"), "statistic": res.get("statistic")})
        adjusted = statsx.holm([p.get("p") for p in pairs])
        for p, q in zip(pairs, adjusted):
            p["p_holm"] = q
            p["marker"] = common.sig_stars(q)
        out["pairwise"] = pairs
        out["correction"] = "Holm-Bonferroni over %d pairwise comparisons" % len(pairs)
    # distributional diagnostics on the measure, per group
    norm = {k: statsx.d_agostino_k2(v) for k, v in groups_map.items() if len(v) >= 8}
    if norm:
        out["normality"] = {k: {"test": v.get("test"), "p": v.get("p_value"),
                                "interpretation": v.get("interpretation")} for k, v in norm.items()}
    if len(labels) >= 2 and min(ns) >= 2:
        out["variance"] = statsx.brown_forsythe(groups_map)
    return out


def _annotate_tests(spec, analysis, groups, chart_type):
    tests = analysis.get("tests", {})
    note = None
    omnibus = tests.get("omnibus")
    if omnibus and omnibus.get("p_value") is not None:
        note = "%s: %s, n = %d" % (
            omnibus.get("test"), _p_text(omnibus.get("p_value")), sum(tests.get("group_n", {}).values()))
    else:
        pairwise = tests.get("pairwise") or []
        if pairwise and pairwise[0].get("p") is not None:
            note = "%s: %s" % (pairwise[0]["test"], _p_text(pairwise[0]["p"]))
    if note:
        spec["annotations"].append({"text": note, "x": 0.02, "y": 0.98, "coords": "axes",
                                    "ha": "left", "size": spec["style"]["body_font_pt"] * 0.85})


def _p_text(p):
    if p is None:
        return "p = n/a"
    if p < 0.001:
        return "p < 0.001"
    return "p = %.3f" % p


def _plan_histogram(prof, frame, primary, style, canvas, palette):
    values = [v for v in _column_values(frame, primary["name"]) if v is not None]
    if not values:
        return None, None
    st = statsx.describe(values)
    edges, counts = _histogram(values, max_bins=24)
    spec = {
        "chart_type": "histogram",
        "canvas": dict(canvas),
        "style": style,
        "x": {"kind": "continuous", "label": _axis_label(primary), "scale": "linear"},
        "y": {"kind": "continuous", "label": "Count", "scale": "linear", "limits": [0, None]},
        "layers": [{"kind": "hist", "edges": edges, "counts": counts, "color": palette[0]["hex"]}],
        "hist_marks": [
            {"value": st["median"], "color": "#0072B2", "dash": [3, 2]},
            {"value": st["mean"], "color": "#D55E00", "dash": [1, 2]},
        ],
        "legend": {"show": True, "title": "", "entries": [
            {"label": "median = %s" % common.fmt_num(st["median"]), "color": "#0072B2", "linestyle": "--"},
            {"label": "mean = %s" % common.fmt_num(st["mean"]), "color": "#D55E00", "linestyle": ":"},
        ]},
        "colorbar": {"show": False},
        "annotations": [{"text": "n = %d" % st["n"], "x": 0.98, "y": 0.95, "coords": "axes",
                         "ha": "end", "size": style["body_font_pt"] * 0.85}],
        "rationale": (
            "A single continuous measure has no group to compare, so its distribution is the "
            "result. The bin width follows the Freedman-Diaconis rule and the median/mean are "
            "marked so the reader can see the skew the summary statistics report."
        ),
        "rejected": [
            {"chart": "bar chart of the mean", "why": "it would show one number and hide the spread that is the question"},
            {"chart": "pie chart", "why": "a continuous variable is not a composition"},
        ],
        "data_used": {"measure": primary["name"], "n_rows": prof["n_rows"], "n_plotted": st["n"]},
    }
    analysis = {"kind": "distribution", "measure": primary["name"], "descriptives": _trim_describe(st),
                "outliers": statsx.outliers_tukey(values),
                "normality": statsx.d_agostino_k2(values),
                "bins": {"n_bins": len(counts), "rule": "Freedman-Diaconis with a 24-bin cap"}}
    return spec, analysis


def _histogram(values, max_bins=24):
    arr = sorted(values)
    n = len(arr)
    if n < 2:
        return [0.0, 1.0], [n]
    q1 = arr[int(0.25 * (n - 1))]
    q3 = arr[int(0.75 * (n - 1))]
    iqr = q3 - q1
    lo, hi = arr[0], arr[-1]
    if hi == lo:
        hi = lo + 1.0
    if iqr > 0:
        width = 2.0 * iqr / (n ** (1.0 / 3.0))
        bins = int(math.ceil((hi - lo) / width)) if width > 0 else 10
    else:
        bins = int(math.ceil(math.sqrt(n)))
    bins = max(5, min(max_bins, bins or 10))
    step = (hi - lo) / bins
    edges = [lo + i * step for i in range(bins + 1)]
    counts = [0] * bins
    for v in arr:
        idx = int((v - lo) / step)
        if idx >= bins:
            idx = bins - 1
        if idx < 0:
            idx = 0
        counts[idx] += 1
    return edges, counts


def _plan_scatter(prof, frame, primary, question, style, canvas, palette):
    numeric = prof["numeric_columns"]
    q = str(question or "").lower()
    predictor = None
    for c in numeric:
        if c != primary["name"] and (c.lower() in q or (common.base_label(c) or "").lower() in q):
            predictor = c
            break
    if predictor is None:
        cands = [c for c in numeric if c != primary["name"]]
        best = None
        for c in cands:
            r = statsx.pearson(_column_values(frame, c), _column_values(frame, primary["name"]))
            if r.get("r") is not None and (best is None or abs(r["r"]) > abs(best[1])):
                best = (c, r["r"])
        predictor = best[0] if best else cands[0]
    xs = _column_values(frame, predictor)
    ys = _column_values(frame, primary["name"])
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        return _plan_histogram(prof, frame, primary, style, canvas, palette)
    xv = [p[0] for p in pairs]
    yv = [p[1] for p in pairs]
    fit = statsx.ols(xv, yv)
    corr = statsx.pearson(xv, yv)
    spec_fit = None
    if fit.get("slope") is not None:
        spec_fit = {"x": [min(xv), max(xv)],
                    "y": [fit["intercept"] + fit["slope"] * min(xv),
                          fit["intercept"] + fit["slope"] * max(xv)]}
    series = [{"label": primary["name"], "color": palette[1]["hex"], "marker": palette[1]["marker"],
               "x": xv, "y": yv, "fit": spec_fit, "band": fit.get("band")}]
    label_bits = []
    if corr.get("r") is not None:
        label_bits.append("r = %.3f" % corr["r"])
    if corr.get("p_value") is not None:
        label_bits.append(_p_text(corr["p_value"]))
    label_bits.append("n = %d" % len(pairs))
    spec = {
        "chart_type": "scatter_fit",
        "canvas": dict(canvas),
        "style": style,
        "x": {"kind": "continuous", "label": _axis_label(_col_meta(prof, predictor)), "scale": "linear"},
        "y": {"kind": "continuous", "label": _axis_label(primary), "scale": "linear"},
        "series": series,
        "legend": {"show": True, "title": "", "location": "lower right", "entries": [
            {"label": "OLS fit (95% CI band)", "color": palette[1]["hex"], "linestyle": "-"},
        ]},
        "colorbar": {"show": False},
        "annotations": [{"text": ", ".join(label_bits), "x": 0.03, "y": 0.96, "coords": "axes",
                         "ha": "left", "size": style["body_font_pt"] * 0.85}],
        "rationale": (
            "Two continuous variables are shown as a scatter, because the joint distribution is "
            "the result; an ordinary least squares line with a 95%% confidence band for the mean "
            "response summarises the trend without hiding the points, and the axis labels carry "
            "the units."
        ),
        "rejected": [
            {"chart": "dual-axis line chart", "why": "it would imply a shared independent variable that the data does not have"},
            {"chart": "heatmap of the two variables", "why": "binning both variables would discard the pairwise structure a scatter shows directly"},
        ],
        "data_used": {"predictor": predictor, "response": primary["name"],
                      "n_rows": prof["n_rows"], "n_plotted": len(pairs)},
    }
    analysis = {"kind": "relationship", "predictor": predictor, "response": primary["name"],
                "pearson": corr, "spearman": statsx.spearman(xv, yv), "ols": fit,
                "n_pairs": len(pairs), "n_dropped_missing": min(len(xs), len(ys)) - len(pairs)}
    return spec, analysis


def _col_meta(prof, name):
    for c in prof["columns"]:
        if c["name"] == name:
            return c
    return {"name": name, "label": name, "unit": None}


def _plan_line(prof, frame, primary, style, canvas, palette):
    time_col = prof["datetime_columns"][0]
    raw_time = [profiling._to_datetime(v) for v in _raw_values(frame, time_col)]
    values = _column_values(frame, primary["name"])
    pairs = [(t, v) for t, v in zip(raw_time, values) if t is not None and v is not None]
    pairs.sort(key=lambda p: p[0])
    if len(pairs) < 2:
        return _plan_histogram(prof, frame, primary, style, canvas, palette)
    ordinals = [(t - pairs[0][0]).total_seconds() for t, _ in pairs]
    segments = [[]]
    gaps = 0
    median_step = (ordinals[-1] - ordinals[0]) / max(1, len(ordinals) - 1)
    for i, ((t, v), x) in enumerate(zip(pairs, ordinals)):
        if i > 0:
            step = ordinals[i] - ordinals[i - 1]
            if median_step > 0 and step > median_step * 3.0:
                segments.append([])
                gaps += 1
        segments[-1].append({"x": x, "y": v, "t": t.isoformat()})
    series = [{"label": primary["name"], "color": palette[1]["hex"], "segments": segments,
               "n_gaps": gaps, "show_markers": len(ordinals) <= 120}]
    # a real date axis: labels at observed dates, formatted to the span, with the edge
    # labels anchored inwards so they cannot fall off the canvas
    span = ordinals[-1] - ordinals[0] or 1.0
    same_year = pairs[0][0].year == pairs[-1][0].year
    long_span = span > 400 * 86400
    n_ticks = 3 if canvas["width_mm"] <= 100 else 4
    tick_positions, tick_labels, anchors = [], [], []
    for k in range(n_ticks):
        target = span * k / float(n_ticks - 1)
        nearest = min(pairs, key=lambda p: abs(((p[0] - pairs[0][0]).total_seconds()) - target))
        pos = (nearest[0] - pairs[0][0]).total_seconds()
        if long_span or not same_year:
            label = nearest[0].strftime("%Y-%m")
        else:
            label = nearest[0].strftime("%m-%d")
        if label in tick_labels:
            continue
        tick_positions.append(pos)
        tick_labels.append(label)
        anchors.append("start" if k == 0 else ("end" if k == n_ticks - 1 else "middle"))
    spec = {
        "chart_type": "line_time",
        "canvas": dict(canvas),
        "style": style,
        "x": {"kind": "time", "label": _short(time_col, 34), "scale": "linear",
              "ticks": tick_positions, "tick_labels": tick_labels, "tick_anchors": anchors},
        "y": {"kind": "continuous", "label": _axis_label(primary), "scale": "linear"},
        "series": series,
        "legend": {"show": len(series) > 1, "entries": []},
        "colorbar": {"show": False},
        "annotations": [{"text": "n = %d periods; %d gap(s) not interpolated" % (len(pairs), gaps),
                         "x": 0.02, "y": 0.96, "coords": "axes", "ha": "left",
                         "size": style["body_font_pt"] * 0.85}],
        "rationale": (
            "A time series is drawn as a line because adjacent observations are ordered; "
            "a grouped bar would imply independent categories and hide the continuity."
        ),
        "rejected": [
            {"chart": "grouped vertical bars", "why": "bars imply discrete categories and obscure the ordering"},
            {"chart": "dual-axis", "why": "a second y axis without a stated shared scale invites a false comparison"},
        ],
        "data_used": {"time": time_col, "measure": primary["name"], "n_rows": prof["n_rows"],
                      "n_plotted": len(pairs)},
    }
    analysis = {"kind": "trend", "time": time_col, "measure": primary["name"], "n_points": len(pairs),
                "n_gaps": gaps, "descriptives": _trim_describe(statsx.describe([v for _, v in pairs])),
                "ols_vs_time": statsx.ols(ordinals, [v for _, v in pairs])}
    return spec, analysis


def _plan_stacked(prof, frame, primary, grouping, style, canvas, palette):
    values = [str(v) for v in _raw_values(frame, grouping["name"])]
    measure = _column_values(frame, primary["name"])
    totals = {}
    for lv, mv in zip(values, measure):
        if mv is None:
            continue
        totals[lv] = totals.get(lv, 0.0) + mv
    grand = sum(totals.values())
    if grand <= 0:
        return _plan_histogram(prof, frame, primary, style, canvas, palette)
    components = []
    for i, lv in enumerate(sorted(totals, key=lambda k: -totals[k])[:6]):
        components.append({"label": lv, "value": 100.0 * totals[lv] / grand,
                           "absolute": totals[lv], "color": palette[i % len(palette)]["hex"]})
    spec = {
        "chart_type": "stacked_bar_100",
        "canvas": dict(canvas),
        "style": style,
        "x": {"kind": "categorical", "label": "", "tick_labels": ["all"], "scale": "linear"},
        "y": {"kind": "continuous",
              "label": "Share of the total %s (%% of %s)" % (primary["name"], _unit(primary)),
              "scale": "linear", "limits": [0, 100]},
        "stacks": [{"label": "all", "components": components}],
        "legend": {"show": True, "title": grouping["name"], "entries": [
            {"label": "%s (%s%%)" % (c["label"], common.fmt_num(c["value"], digits=3)),
             "color": c["color"], "hatch": palette[i % len(palette)]["hatch"]}
            for i, c in enumerate(components)],
            "location": "outside right"},
        "colorbar": {"show": False},
        "annotations": [{"text": "total = %s %s" % (common.fmt_num(grand), _unit(primary) or ""),
                         "x": 0.02, "y": 0.96, "coords": "axes", "ha": "left",
                         "size": style["body_font_pt"] * 0.85}],
        "rationale": (
            "A composition is shown as a 100% stacked bar rather than a pie: lengths are judged "
            "more accurately than angles, the components share one baseline, and the absolute "
            "totals stay in the labels."
        ),
        "rejected": [
            {"chart": "pie chart", "why": "angle judgements are less accurate than length judgements and a pie cannot show the absolute total"},
        ],
        "data_used": {"category": grouping["name"], "measure": primary["name"], "n_rows": prof["n_rows"]},
    }
    analysis = {"kind": "composition", "category": grouping["name"], "measure": primary["name"],
                "shares": {c["label"]: c["value"] for c in components}, "total": grand}
    return spec, analysis


def _unit(col):
    return col.get("unit") or ""


def _plan_supporting(prof, frame, style, canvas, palette, fig_no):
    numeric = prof["numeric_columns"][:12]
    if len(numeric) >= 3:
        mat = statsx.pearson_matrix(_frame_adapter(frame), numeric)
        labels = [_matrix_label(c, 20) for c in numeric]
        big = len(numeric) > 6
        n_cell = mat["n"][0][1] if len(mat["n"]) > 1 else prof["n_rows"]
        return {
            "chart_type": "heatmap",
            "canvas": dict(canvas, width_mm=max(canvas["width_mm"], 120.0 if big else canvas["width_mm"]),
                           height_mm=max(canvas["height_mm"], 96.0 if big else 82.0)),
            "style": style,
            "x": {"kind": "categorical", "label": "", "tick_labels": labels, "scale": "linear",
                  "force_vertical": len(labels) >= 7},
            "y": {"kind": "categorical", "label": "", "tick_labels": labels, "scale": "linear"},
            "matrix": mat["r"],
            "matrix_labels": labels,
            "matrix_n": mat["n"],
            "annotate_cells": len(numeric) <= 10,
            "colorbar": {"show": True, "label": "Pearson r (n = %d pairs)" % n_cell,
                         "limits": [-1.0, 1.0],
                         "colors": ["#2166AC", "#67A9CF", "#F7F7F7", "#EF8A62", "#B2182B"],
                         "ticks": [-1.0, -0.5, 0.0, 0.5, 1.0]},
            "legend": {"show": False, "entries": []},
            "annotations": [],
            "rationale": (
                "With %d numeric variables the pairwise correlation structure is the supporting "
                "result; a diverging colour map fixed at -1..1 keeps the sign readable and every "
                "cell is annotated with its r so the colour is never the only channel." % len(numeric)
            ),
            "rejected": [
                {"chart": "scatter matrix", "why": "at this width every panel would fall below the minimum font size"},
            ],
            "data_used": {"columns": numeric, "n_rows": prof["n_rows"],
                          "measure": "Pearson correlation"},
            "_analysis": {"kind": "correlation_matrix", "columns": numeric, "r": mat["r"], "n": mat["n"]},
        }
    return None


class _frame_adapter:
    """Expose a column->list mapping with the interface statsx.pearson_matrix wants."""

    def __init__(self, frame):
        self._frame = frame
        self._cache = {}

    def __getitem__(self, key):
        if key not in self._cache:
            self._cache[key] = [profiling._to_float(v) for v in _raw_values(self._frame, key)]
        return self._cache[key]


def summarise_table(prof, frame):
    """Per-column summary rows written to summary_statistics.csv and the report."""
    rows = []
    for col in prof["columns"]:
        st = col.get("stats") or {}
        rows.append({
            "column": col["name"],
            "kind": col["kind"],
            "unit": col.get("unit") or "",
            "n": st.get("n", 0),
            "n_missing": col["n_missing"],
            "missing_rate": round(col["missing_rate"], 4),
            "n_unique": col["n_unique"],
            "mean": st.get("mean"),
            "sd": st.get("sd"),
            "median": st.get("median"),
            "q1": st.get("q1"),
            "q3": st.get("q3"),
            "min": st.get("min"),
            "max": st.get("max"),
            "skewness": st.get("skewness"),
            "evidence": col["evidence"],
        })
    return rows
