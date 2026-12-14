"""Caption generation.

A caption is part of the result, not decoration: it has to state what is plotted, the
sample size, what every encoding means, what the error bars are, which test produced the
statistics, how missing and outlying values were handled, and what the export is. This
module assembles those sentences from values the pipeline actually computed - no phrase
is emitted for something that was not measured.
"""

from __future__ import annotations

from . import common


def _n_text(n):
    return "n = %d" % n if isinstance(n, int) else "n unknown"


def _unit_suffix(label):
    if not label:
        return ""
    return label


def _p_text(p):
    if p is None:
        return None
    if p < 0.001:
        return "p < 0.001"
    return "p = %.3f" % p


def build_caption(spec, analysis, prof, export, case_id=None, source_name=None):
    """Return {'en': ..., 'zh': ..., 'elements': {...}} for one figure."""
    chart = spec.get("chart_type")
    style = spec.get("style", {})
    body = style.get("body_font_pt", 8.0)
    n_plotted = (spec.get("data_used") or {}).get("n_plotted")
    n_rows = prof.get("n_rows")
    xlab = (spec.get("x") or {}).get("label") or ""
    ylab = (spec.get("y") or {}).get("label") or ""
    panel = spec.get("panel_label")
    fig_id = spec.get("figure_id", "figure")

    what_en, what_zh = _what_text(chart, spec, analysis)
    stats_en, stats_zh = _statistics_text(chart, analysis)
    enc_en, enc_zh = _encoding_text(chart, spec)
    data_en, data_zh = _data_text(prof, spec, analysis)
    export_en, export_zh = _export_text(export)

    en_parts = []
    lead = ("(%s) " % panel) if panel else ""
    en_parts.append("%s%s" % (lead, what_en))
    en_parts.append("%s." % _n_text(n_plotted if n_plotted is not None else n_rows))
    if enc_en:
        en_parts.append(enc_en + ".")
    if stats_en:
        en_parts.append(stats_en + ".")
    if data_en:
        en_parts.append(data_en + ".")
    if export_en:
        en_parts.append(export_en + ".")
    if source_name:
        en_parts.append("Source: %s." % source_name)
    en_parts.append("Figure id: %s." % fig_id)
    caption_en = " ".join(p for p in en_parts if p).replace("..", ".")

    zh_parts = []
    zh_parts.append("%s%s" % (("（%s）" % panel) if panel else "", what_zh))
    zh_parts.append("%s。" % _n_text(n_plotted if n_plotted is not None else n_rows))
    if enc_zh:
        zh_parts.append(enc_zh + "。")
    if stats_zh:
        zh_parts.append(stats_zh + "。")
    if data_zh:
        zh_parts.append(data_zh + "。")
    if export_zh:
        zh_parts.append(export_zh + "。")
    if source_name:
        zh_parts.append("数据来源：%s。" % source_name)
    zh_parts.append("图 %s。" % fig_id)
    caption_zh = "".join(zh_parts)

    return {
        "en": caption_en,
        "zh": caption_zh,
        "elements": {
            "panel": panel,
            "n": n_plotted,
            "x_axis": xlab,
            "y_axis": ylab,
            "encodings": enc_en,
            "statistics": stats_en,
            "data_handling": data_en,
            "export": export_en,
            "font_pt": body,
        },
    }


def _what_text(chart, spec, analysis):
    used = spec.get("data_used") or {}
    measure = used.get("measure") or used.get("response") or (spec.get("y") or {}).get("label")
    grouping = used.get("grouping") or used.get("category")
    if chart == "box_strip":
        return ("Distribution of %s across %d groups (box: median and interquartile range; whiskers: "
                "1.5 x IQR; points: individual observations; horizontal bar in each box: median)"
                % (measure, len(spec.get("groups") or [])),
                "按 %d 个分组展示 %s 的分布（箱体为四分位距，须线为 1.5 倍 IQR，散点为个体观测值，箱内横线为中位数）"
                % (len(spec.get("groups") or []), measure))
    if chart == "horizontal_bar_sorted":
        return ("%s by %s, sorted by median, with a half-IQR error bar"
                % (measure, grouping),
                "按 %s 分组的 %s（按中位数排序，误差线为半个四分位距）" % (grouping, measure))
    if chart == "histogram":
        return ("Distribution of %s (histogram; bin width from the Freedman-Diaconis rule). "
                "Dashed and dotted vertical lines mark the median and the mean respectively"
                % measure,
                "%s 的分布（直方图，组距由 Freedman-Diaconis 规则确定；虚线与点线分别标记中位数与均值）" % measure)
    if chart == "scatter_fit":
        pred = used.get("predictor")
        return ("Relationship between %s and %s (points: complete observations; line: ordinary least "
                "squares fit; band: 95%% confidence band for the mean response)" % (pred, measure),
                "%s 与 %s 的关系（散点为完整观测，实线为最小二乘拟合，阴影带为均值响应的 95%% 置信带）"
                % (pred, measure))
    if chart == "line_time":
        return ("%s over time; segments are broken where the sampling interval exceeds three times the "
                "median interval, so missing periods are not interpolated" % measure,
                "%s 随时间的变化；当采样间隔超过中位间隔三倍时断开连线，缺失时段不做插值" % measure)
    if chart == "stacked_bar_100":
        return ("Composition of the total %s by %s, as share of 100%%" % (measure, grouping),
                "按 %s 分组的 %s 总量构成（百分比堆叠）" % (grouping, measure))
    if chart == "heatmap":
        cols = used.get("columns") or []
        return ("Pairwise Pearson correlation among %d numeric variables (colour: r on a diverging scale "
                "fixed at -1 to 1; numbers: r in each cell)" % len(cols),
                "%d 个数值变量之间的 Pearson 相关系数（颜色为固定 -1 至 1 的双向色标，单元格内标注 r 值）" % len(cols))
    return ("A figure of type %s for %s" % (chart, measure),
            "类型为 %s 的图表，展示 %s" % (chart, measure))


def _statistics_text(chart, analysis):
    if not analysis:
        return None, None
    kind = analysis.get("kind")
    tests = (analysis.get("tests") or {})
    if kind == "group_comparison":
        bits_en, bits_zh = [], []
        omnibus = tests.get("omnibus")
        if omnibus and omnibus.get("p_value") is not None:
            eff = omnibus.get("eta_squared")
            bits_en.append("%s, F(%d, %d) = %.3f, %s%s" % (
                omnibus.get("test"), omnibus.get("df_between", 0), omnibus.get("df_within", 0),
                omnibus.get("statistic") or 0.0, _p_text(omnibus.get("p_value")),
                (", eta-squared = %.3f" % eff) if eff is not None else ""))
            bits_zh.append("%s，F(%d, %d) = %.3f，%s%s" % (
                omnibus.get("test"), omnibus.get("df_between", 0), omnibus.get("df_within", 0),
                omnibus.get("statistic") or 0.0, _p_text(omnibus.get("p_value")),
                ("，η² = %.3f" % eff) if eff is not None else ""))
        pairwise = tests.get("pairwise") or []
        if pairwise:
            first = pairwise[0]
            if first.get("p") is not None:
                bits_en.append("first pairwise comparison (%s vs %s): %s, %s%s" % (
                    first["groups"][0], first["groups"][1], first.get("test"),
                    _p_text(first.get("p")),
                    (", Hedges g = %.2f" % first["effect_hedges_g"]) if first.get("effect_hedges_g") is not None else ""))
                bits_zh.append("首对比较（%s vs %s）：%s，%s%s" % (
                    first["groups"][0], first["groups"][1], first.get("test"),
                    _p_text(first.get("p")),
                    ("，Hedges g = %.2f" % first["effect_hedges_g"]) if first.get("effect_hedges_g") is not None else ""))
            if tests.get("correction"):
                bits_en.append("multiple comparisons adjusted with " + tests["correction"])
                bits_zh.append("多重比较校正：" + tests["correction"])
        variance = tests.get("variance")
        if variance and variance.get("p_value") is not None:
            bits_en.append("%s, %s" % (variance.get("test"), _p_text(variance["p_value"])))
            bits_zh.append("%s，%s" % (variance.get("test"), _p_text(variance["p_value"])))
        return "; ".join(bits_en), "；".join(bits_zh)
    if kind == "distribution":
        st = analysis.get("descriptives") or {}
        bits_en = ["median = %s, mean = %s, SD = %s, IQR = %s to %s" % (
            common.fmt_num(st.get("median")), common.fmt_num(st.get("mean")),
            common.fmt_num(st.get("sd")), common.fmt_num(st.get("q1")), common.fmt_num(st.get("q3")))]
        bits_zh = ["中位数 = %s，均值 = %s，标准差 = %s，四分位距 = %s 至 %s" % (
            common.fmt_num(st.get("median")), common.fmt_num(st.get("mean")),
            common.fmt_num(st.get("sd")), common.fmt_num(st.get("q1")), common.fmt_num(st.get("q3")))]
        norm = analysis.get("normality") or {}
        if norm.get("p_value") is not None:
            bits_en.append("%s, %s" % (norm.get("test"), _p_text(norm["p_value"])))
            bits_zh.append("%s，%s" % (norm.get("test"), _p_text(norm["p_value"])))
        return "; ".join(bits_en), "；".join(bits_zh)
    if kind == "relationship":
        corr = analysis.get("pearson") or {}
        ols = analysis.get("ols") or {}
        bits_en, bits_zh = [], []
        if corr.get("r") is not None:
            bits_en.append("Pearson r = %.3f, %s" % (corr["r"], _p_text(corr.get("p_value"))))
            bits_zh.append("Pearson r = %.3f，%s" % (corr["r"], _p_text(corr.get("p_value"))))
        if ols.get("slope") is not None:
            bits_en.append("slope = %s per unit" % common.fmt_num(ols["slope"]))
            bits_zh.append("斜率 = %s / 单位" % common.fmt_num(ols["slope"]))
            if ols.get("slope_ci95"):
                bits_en.append("95%% CI %s to %s" % (common.fmt_num(ols["slope_ci95"][0]),
                                                     common.fmt_num(ols["slope_ci95"][1])))
                bits_zh.append("95%% 置信区间 %s 至 %s" % (common.fmt_num(ols["slope_ci95"][0]),
                                                         common.fmt_num(ols["slope_ci95"][1])))
            if ols.get("r_squared") is not None:
                bits_en.append("R-squared = %.3f" % ols["r_squared"])
                bits_zh.append("R² = %.3f" % ols["r_squared"])
        return "; ".join(bits_en), "；".join(bits_zh)
    if kind == "trend":
        ols = analysis.get("ols_vs_time") or {}
        bits_en = ["%d observed periods, %d gap(s) left unconnected" % (
            analysis.get("n_points", 0), analysis.get("n_gaps", 0))]
        bits_zh = ["%d 个观测时段，%d 处缺失间隔不作连接" % (analysis.get("n_points", 0), analysis.get("n_gaps", 0))]
        if ols.get("slope") is not None:
            bits_en.append("OLS slope = %s per second, R-squared = %s" % (
                common.fmt_num(ols["slope"]), common.fmt_num(ols.get("r_squared"))))
            bits_zh.append("时间回归斜率 = %s / 秒，R² = %s" % (
                common.fmt_num(ols["slope"]), common.fmt_num(ols.get("r_squared"))))
        return "; ".join(bits_en), "；".join(bits_zh)
    if kind == "composition":
        shares = analysis.get("shares") or {}
        top = sorted(shares.items(), key=lambda kv: -kv[1])[:3]
        return ("largest shares: " + ", ".join("%s = %.1f%%" % (k, v) for k, v in top),
                "占比最大的分组：" + "，".join("%s = %.1f%%" % (k, v) for k, v in top))
    if kind == "correlation_matrix":
        cols = analysis.get("columns") or []
        return ("Pearson correlations computed on %d complete pairs per cell" % (
            (analysis.get("n") or [[0]])[0][1] if analysis.get("n") else 0),
            "每格基于完整配对计算的 Pearson 相关系数，变量数 %d" % len(cols))
    return None, None


def _encoding_text(chart, spec):
    x = (spec.get("x") or {}).get("label")
    y = (spec.get("y") or {}).get("label")
    legend = spec.get("legend") or {}
    entries = legend.get("entries") or []
    bits_en, bits_zh = [], []
    if x:
        bits_en.append("x-axis: %s" % x)
        bits_zh.append("横轴：%s" % x)
    if y:
        bits_en.append("y-axis: %s" % y)
        bits_zh.append("纵轴：%s" % y)
    if entries and legend.get("show"):
        bits_en.append("legend/colour and shape encode %s" % (
            legend.get("title") or "the series"))
        bits_zh.append("图例（颜色与形状）编码 %s" % (legend.get("title") or "各系列"))
    cb = spec.get("colorbar") or {}
    if cb.get("show"):
        bits_en.append("colour bar: %s from %s to %s" % (cb.get("label"), cb.get("limits", [None])[0],
                                                         cb.get("limits", [None, None])[-1]))
        bits_zh.append("色标：%s，范围 %s 至 %s" % (cb.get("label"), cb.get("limits", [None])[0],
                                                 cb.get("limits", [None, None])[-1]))
    return ("; ".join(bits_en), "；".join(bits_zh))


def _data_text(prof, spec, analysis):
    bits_en, bits_zh = [], []
    dup = prof.get("duplicate_rows") or 0
    if dup:
        bits_en.append("%d exact duplicate row(s) were retained and are not hidden" % dup)
        bits_zh.append("保留 %d 行完全重复记录且未作隐藏" % dup)
    missing_total = sum(c.get("n_missing", 0) for c in prof.get("columns", []))
    if missing_total:
        bits_en.append("%d missing cell(s) were excluded per analysis and never imputed" % missing_total)
        bits_zh.append("%d 个缺失单元在分析中剔除，未作插补" % missing_total)
    dropped = (analysis or {}).get("n_dropped_missing")
    if dropped:
        bits_en.append("%d row(s) lacked a value in an analysed column and were excluded pairwise" % dropped)
        bits_zh.append("%d 行因分析列缺失被成对剔除" % dropped)
    outliers = (analysis or {}).get("outliers") or {}
    if outliers.get("n_outliers"):
        bits_en.append("%d Tukey outlier(s) were flagged, not removed" % outliers["n_outliers"])
        bits_zh.append("标记 %d 个 Tukey 离群值，未作剔除" % outliers["n_outliers"])
    tests = (analysis or {}).get("tests") or {}
    norm = tests.get("normality") or {}
    if norm:
        departures = [k for k, v in norm.items() if v.get("p") is not None and v["p"] < 0.05]
        if departures:
            bits_en.append("the normality test departs from normal in %d group(s): %s" % (
                len(departures), ", ".join(departures[:4])))
            bits_zh.append("%d 个分组未通过正态性检验：%s" % (len(departures), "、".join(departures[:4])))
    return ("; ".join(bits_en), "；".join(bits_zh))


def _export_text(export):
    if not export:
        return None, None
    fmt = export.get("formats") or []
    dpi = export.get("dpi")
    width = export.get("width_mm")
    label = export.get("spec_label") or export.get("spec_key")
    en = "Export: %s at %d dpi, %.0f mm canvas (%s)" % (
        " + ".join(str(f).upper() for f in fmt) or "files", dpi or 0, width or 0, label or "custom")
    zh = "导出：%s，%d dpi，画布宽 %.0f mm（%s）" % (
        " + ".join(str(f).upper() for f in fmt) or "文件", dpi or 0, width or 0, label or "自定义")
    return en, zh
