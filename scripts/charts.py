"""Chart layout and marks: turns a figure spec into a Scene (vector ops in points).

The layout is computed from measured text, not from fixed margins, so a long y-axis
label or a four-digit tick never collides with the frame. Every mark function writes
the values it drew back into spec["_drawn"] so checks.py can compare the drawing with
the source table element by element.
"""

from __future__ import annotations

import math

from . import canvas, common

PT_PER_MM = 72.0 / 25.4

INK = "#1A1A1A"
GRID = "#D9D9D9"
FAINT = "#6B6B6B"


# ------------------------------------------------------------------- ticks


def nice_ticks(lo, hi, target=5):
    """Return (ticks, labels, step) on 1/2/5 x 10^k spacing."""
    if lo is None or hi is None or not math.isfinite(lo) or not math.isfinite(hi):
        return [], [], None
    if hi < lo:
        lo, hi = hi, lo
    if math.isclose(lo, hi):
        pad = abs(lo) * 0.1 or 1.0
        lo, hi = lo - pad, hi + pad
    span = hi - lo
    raw = span / max(1, target)
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    for mult in (1, 2, 2.5, 5, 10):
        step = mult * mag
        if span / step <= max(2, target + 1):
            break
    start = math.floor(lo / step) * step
    end = math.ceil(hi / step) * step
    ticks = []
    v = start
    guard = 0
    while v <= end + step * 1e-9 and guard < 500:
        ticks.append(round(v, 12))
        v += step
        guard += 1
    labels = [_fmt_tick(t, step) for t in ticks]
    return ticks, labels, step


def _fmt_tick(value, step):
    if value == 0:
        return "0"
    if step is not None and step > 0:
        decimals = max(0, -int(math.floor(math.log10(step))))
        if decimals <= 6:
            text = "%.*f" % (decimals, value)
            if text.startswith("-0") and float(text) == 0:
                text = text[1:]
            return text
    return common.fmt_num(value)


def decade_ticks(lo, hi):
    if lo is None or hi is None or lo <= 0 or hi <= 0:
        return [], []
    e0 = int(math.floor(math.log10(lo)))
    e1 = int(math.ceil(math.log10(hi)))
    ticks, labels = [], []
    for e in range(e0, e1 + 1):
        v = 10.0 ** e
        if lo * 0.999 <= v <= hi * 1.001:
            ticks.append(v)
            labels.append("1e%d" % e if abs(e) >= 3 else ("%g" % v))
    return ticks, labels


# ------------------------------------------------------------------ scale


class Scale:
    def __init__(self, lo, hi, kind="linear"):
        self.kind = kind
        self.lo = lo
        self.hi = hi
        if lo is None or hi is None or not math.isfinite(lo) or not math.isfinite(hi) or lo == hi:
            self.lo, self.hi = 0.0, 1.0
        if kind == "log":
            if self.lo <= 0:
                self.lo = max(1e-12, min(
                    [v for v in (self.lo, self.hi) if v and math.isfinite(v)] or [1e-12]))
            if self.hi <= 0:
                self.hi = self.lo * 10

    def norm(self, value):
        try:
            v = float(value)
        except (TypeError, ValueError):
            return 0.0
        if self.kind == "log":
            if v <= 0:
                return 0.0
            a, b, x = math.log10(self.lo), math.log10(self.hi), math.log10(v)
        else:
            a, b, x = self.lo, self.hi, v
        if b == a:
            return 0.0
        return (x - a) / (b - a)


class Axes:
    def __init__(self, x0, y0, x1, y1, xscale, yscale):
        self.x0, self.y0, self.x1, self.y1 = x0, y0, x1, y1
        self.xscale, self.yscale = xscale, yscale

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0

    def px(self, v):
        return self.x0 + self.xscale.norm(v) * self.w

    def py(self, v):
        return self.y1 - self.yscale.norm(v) * self.h

    def cx(self, index, n, span=0.8):
        """Centre of the index-th categorical slot, as a fraction of the axis."""
        if n <= 1:
            return self.x0 + self.w / 2.0
        return self.x0 + self.w * ((index + 0.5) / n)


# --------------------------------------------------------------- scene build


def build_scene(spec, log=None):
    """Compose the full figure: canvas, axes, marks, labels, legend, annotations."""
    cvs = spec["canvas"]
    width_pt = cvs.get("width_mm", 89.0) * PT_PER_MM
    height_pt = cvs.get("height_mm", 70.0) * PT_PER_MM
    dpi = cvs.get("dpi", 300)
    scene = canvas.Scene(width_pt, height_pt, dpi=dpi)
    style = spec.get("style", {})
    body = style.get("body_font_pt", 7.0)
    label_pt = style.get("label_font_pt", 7.0)
    title_pt = style.get("title_font_pt", 8.0)

    pad = style.get("margin_pt", 4.0)
    xt = spec.get("x", {})
    yt = spec.get("y", {})
    x_label = xt.get("label", "")
    y_label = yt.get("label", "")

    xscale = Scale(xt.get("limits", [None, None])[0], xt.get("limits", [None, None])[1], xt.get("scale", "linear"))
    yscale = Scale(yt.get("limits", [None, None])[0], yt.get("limits", [None, None])[1], yt.get("scale", "linear"))
    _autoscale(spec, xscale, yscale)

    x_tick_labels = xt.get("tick_labels") or []
    y_ticks = yt.get("ticks")
    y_tick_labels = yt.get("tick_labels")
    if yt.get("kind") == "categorical":
        # a categorical y axis has no numeric ticks; the labels are drawn with the marks
        y_ticks, y_tick_labels = [], []
        yt["ticks"], yt["tick_labels"] = [], []
    elif y_ticks is None:
        if yt.get("scale") == "log":
            y_ticks, y_tick_labels = decade_ticks(yscale.lo, yscale.hi)
        else:
            y_ticks, y_tick_labels, _ = nice_ticks(yscale.lo, yscale.hi, target=5 if height_pt > 150 else 4)
        yt["ticks"], yt["tick_labels"] = y_ticks, y_tick_labels

    tick_pt = style.get("tick_font_pt", body * 0.95)
    max_tick_w = max([scene.fonts.measure(t, tick_pt) for t in (y_tick_labels or [""])] or [0.0])
    # categorical row labels sit at the left edge of the axes, so they need margin too
    left_labels = list(spec.get("matrix_labels") or [])
    if (yt.get("kind") == "categorical") and (yt.get("tick_labels") or []):
        left_labels = left_labels or list(yt["tick_labels"])
    if left_labels:
        cat_w = max(scene.fonts.measure(str(t), tick_pt * 0.95) for t in left_labels)
        max_tick_w = max(max_tick_w, cat_w)
    # from the axis line to the bottom of the tick text: stem + cap height + descender
    tick_band = 3.0 + tick_pt * 0.85 + tick_pt * 0.30
    label_band = (label_pt * 1.25 + 1.5) if x_label else 0.0

    # a rotated y title occupies its own band: the glyph height plus a gap, then the
    # tick labels, then the axis. Reserving it here is what stops the title being clipped.
    title_band = (label_pt * 1.25 + 3.0) if y_label else 0.0
    left = pad + title_band + max_tick_w + 3.0
    top = pad + (title_pt + 3.0 if spec.get("title") else 0.0) + (
        title_pt + 1.0 if spec.get("panel_label") else 0.0)
    right = pad
    legend = spec.get("legend", {}) or {}
    legend_entries = legend.get("entries") or []
    if legend.get("show") and legend_entries:
        widest = max(scene.fonts.measure(e.get("label", ""), body) for e in legend_entries)
        if str(legend.get("location", "upper right")).startswith("outside"):
            right += widest + 20.0
    colourbar = spec.get("colorbar", {}) or {}
    if colourbar.get("show"):
        cb_ticks = colourbar.get("ticks") or [colourbar.get("limits", [0, 1])[0],
                                              colourbar.get("limits", [0, 1])[-1]]
        cb_tick_w = max(scene.fonts.measure(common.fmt_num(t, digits=2), body * 0.85) for t in cb_ticks)
        # bar + its tick labels + the rotated axis title, each with a little air
        right += 4.0 + 7.0 + 3.0 + cb_tick_w + 4.0 + body * 1.35
    plot_w = max(40.0, width_pt - left - right)

    # the x tick band depends on how wide each label is relative to its slot, so it is
    # decided after the plot width is known and before anything is drawn
    cats = xt.get("tick_labels") or []
    rotate_x = False
    rot_height = 0.0
    if cats and xt.get("kind") == "time":
        # a date axis draws its labels horizontally under their real positions
        rot_height = 0.0
    elif cats:
        slot = plot_w / max(1, len(cats))
        widest = max(scene.fonts.measure(str(t), tick_pt) for t in cats)
        rotate_x = widest > slot * 1.02
        if xt.get("force_vertical"):
            # vertical labels need only one line height of horizontal room, so many
            # categories can coexist without their labels colliding
            rotate_x = True
            rot_height = widest + tick_pt * 1.2
        else:
            rot_height = (widest * 0.574 + tick_pt * 0.95) if rotate_x else 0.0
        if not rotate_x:
            # a label centred on the last slot overhangs the axes by half its width
            overhang = widest / 2.0 - slot / 2.0 + 1.5
            if overhang > 0:
                right += overhang
                plot_w = max(40.0, width_pt - left - right)
    bottom = pad + tick_band + label_band + rot_height
    xt["_rotate"] = rotate_x

    ax = Axes(left, top, width_pt - right, height_pt - bottom, xscale, yscale)


    _draw_frame(scene, ax, spec, style, tick_pt, label_pt)
    drawer = {
        "histogram": _draw_histogram,
        "box_strip": _draw_box_strip,
        "bar": _draw_bar,
        "horizontal_bar_sorted": _draw_hbar,
        "scatter_fit": _draw_scatter,
        "scatter_fit_faceted": _draw_scatter_faceted,
        "line_time": _draw_line,
        "heatmap": _draw_heatmap,
        "stacked_bar_100": _draw_stacked,
        "bar_counts": _draw_bar_counts,
    }.get(spec.get("chart_type"))
    if drawer is None:
        raise ValueError("unknown chart_type %r" % spec.get("chart_type"))
    drawer(scene, ax, spec, style, body)

    _draw_colorbar(scene, ax, spec, style, body)
    _draw_legend(scene, ax, spec, style, body)
    _draw_annotations(scene, ax, spec, style, tick_pt)
    if spec.get("panel_label"):
        scene.text(pad, pad + title_pt * 0.85, spec["panel_label"], size=title_pt, bold=True, color=INK)
    if spec.get("title"):
        scene.text(width_pt / 2.0, pad + title_pt * 0.85, spec["title"], size=title_pt,
                   anchor="middle", bold=True, color=INK)
    if log is not None:
        log("render", "scene built", chart=spec.get("chart_type"),
            size_pt=[round(width_pt, 2), round(height_pt, 2)], ops=len(scene.ops))
    return scene


def _autoscale(spec, xscale, yscale):
    """Expand each linear axis to the actual data range; keep bar baselines at zero."""
    xv, yv = [], []
    for layer in spec.get("layers", []):
        if layer.get("kind") == "hist_edges":
            xv.extend([v for v in layer.get("edges", []) if _isnum(v)])
            continue
        for key in ("x", "y", "edges"):
            arr = layer.get(key)
            if isinstance(arr, list):
                vals = [v for v in arr if _isnum(v)]
                if layer.get("kind") == "hist":
                    (yv if key in ("y", "counts") else xv).extend(vals)
                else:
                    xv.extend(vals) if key == "x" else yv.extend(vals)
        if layer.get("kind") == "hist":
            yv.extend([v for v in layer.get("counts", []) if _isnum(v)])
    for grp in spec.get("groups", []) or []:
        st = grp.get("stats") or {}
        for key in ("lo", "hi", "q1", "q3", "median"):
            if _isnum(st.get(key)):
                yv.append(st[key])
        for point in grp.get("points") or []:
            if point and _isnum(point[0]):
                yv.append(point[0])
    for bar in spec.get("bars", []) or []:
        if _isnum(bar.get("value")):
            yv.append(bar["value"])
        if _isnum(bar.get("error")):
            yv.extend([bar["value"] - bar["error"], bar["value"] + bar["error"]])
    for s in spec.get("series", []) or []:
        for key in ("x", "y"):
            for v in s.get(key) or []:
                if _isnum(v):
                    (xv if key == "x" else yv).append(v)
        for seg in s.get("segments") or []:
            for pt in seg:
                if _isnum(pt.get("x")):
                    xv.append(pt["x"])
                if _isnum(pt.get("y")):
                    yv.append(pt["y"])
    for st in spec.get("stacks", []) or []:
        total = sum(c.get("value", 0) for c in st.get("components") or [])
        yv.extend([0.0, total])
    if spec.get("chart_type") in ("bar", "bar_counts", "histogram"):
        yv.append(0.0)
    if xscale.kind == "linear" and not xv and not yv:
        return
    if xscale.kind == "linear" and xt_needs_scale(spec) and xv:
        lo, hi = min(xv), max(xv)
        if hi > lo:
            span = hi - lo
            xscale.lo, xscale.hi = lo - span * 0.03, hi + span * 0.03
    if yscale.kind == "linear" and yv:
        lo, hi = min(yv), max(yv)
        if hi > lo:
            span = hi - lo
            base_zero = spec.get("chart_type") in ("bar", "bar_counts", "stacked_bar_100", "histogram")
            yscale.lo = 0.0 if base_zero else lo - span * 0.08
            yscale.hi = hi + span * 0.10 if base_zero else hi + span * 0.08
        elif hi == lo:
            yscale.lo, yscale.hi = lo - 0.5, hi + 0.5


def _isnum(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def xt_needs_scale(spec):
    return (spec.get("x") or {}).get("kind") != "categorical"


def _draw_frame(scene, ax, spec, style, tick_pt, label_pt):
    axis_w = style.get("axis_line_width_pt", 0.6)
    ticks = spec.get("y", {}).get("ticks") or []
    labels = spec.get("y", {}).get("tick_labels") or []
    for tv, tl in zip(ticks, labels):
        y = ax.py(tv)
        if y < ax.y0 - 0.5 or y > ax.y1 + 0.5:
            continue
        if style.get("grid", True):
            scene.line(ax.x0, y, ax.x1, y, color=GRID, width=0.35, dash=[1.2, 1.6], decorative=True)
        scene.line(ax.x0 - 2.0, y, ax.x0, y, color=INK, width=axis_w)
        scene.text(ax.x0 - 3.0, y + tick_pt * 0.32, tl, size=tick_pt, anchor="end", color=INK)
    # frame
    scene.line(ax.x0, ax.y0, ax.x0, ax.y1, color=INK, width=axis_w)
    scene.line(ax.x0, ax.y1, ax.x1, ax.y1, color=INK, width=axis_w)
    if style.get("top_right_box", False):
        scene.line(ax.x1, ax.y0, ax.x1, ax.y1, color=INK, width=axis_w)
        scene.line(ax.x0, ax.y0, ax.x1, ax.y0, color=INK, width=axis_w)
    # categorical x ticks
    cats = spec.get("x", {}).get("tick_labels") or []
    if spec.get("chart_type") == "heatmap":
        # the heatmap draws its own row and column labels with the cells, so the generic
        # categorical tick loop must stay out of the way
        pass
    elif cats and spec.get("x", {}).get("kind") == "time":
        anchors = spec["x"].get("tick_anchors") or []
        for i, (tv, tl) in enumerate(zip(spec["x"].get("ticks") or [], cats)):
            x = ax.px(tv)
            scene.line(x, ax.y1, x, ax.y1 + 2.0, color=INK, width=axis_w)
            anchor = anchors[i] if i < len(anchors) else "middle"
            scene.text(x, ax.y1 + 3.0 + tick_pt * 0.85, tl, size=tick_pt, anchor=anchor, color=INK)
    elif cats:
        positions = spec.get("x", {}).get("tick_positions")
        n = len(cats)
        rotate = bool(spec.get("x", {}).get("_rotate"))
        for i, cl in enumerate(cats):
            # slot centre: the exact formula every mark function uses, so a tick
            # always sits under the middle of its box or bar
            x = ax.px(positions[i]) if positions else ax.x0 + ax.w * ((i + 0.5) / n)
            scene.line(x, ax.y1, x, ax.y1 + 2.0, color=INK, width=axis_w)
            if rotate:
                # centre placement: the run reads up towards its tick, the conventional
                # 45-degree label, and the same rule is used by the SVG and PNG writers
                w = scene.fonts.measure(cl, tick_pt)
                rad = math.radians(45.0)
                cx = x - (w / 2.0) * math.cos(rad)
                cy = ax.y1 + 3.5 + (w / 2.0) * math.sin(rad)
                scene.text(cx, cy, cl, size=tick_pt, anchor="middle", rotation=-45.0, color=INK)
            else:
                scene.text(x, ax.y1 + 3.0 + tick_pt * 0.85, cl, size=tick_pt, anchor="middle", color=INK)
    if spec.get("x", {}).get("label"):
        # baseline-anchored just above the bottom edge, so the descenders stay on canvas
        scene.text(ax.x0 + ax.w / 2.0, scene.height_pt - max(1.5, style.get("margin_pt", 4.0) * 0.4),
                   spec["x"]["label"], size=label_pt, anchor="middle", color=INK)
    if spec.get("y", {}).get("label"):
        scene.text(style.get("margin_pt", 4.0) * 0.5 + label_pt * 0.62, ax.y0 + ax.h / 2.0,
                   spec["y"]["label"], size=label_pt, anchor="middle",
                   color=INK, rotation=-90.0)


def _series_style(spec, index):
    palette = spec.get("style", {}).get("palette") or []
    if not palette:
        palette = [{"hex": "#0072B2", "hatch": "//", "marker": "o", "linestyle": "-"}]
    return palette[index % len(palette)]


def _draw_histogram(scene, ax, spec, style, body):
    layer = next((l for l in spec["layers"] if l["kind"] == "hist"), None)
    if not layer:
        return
    edges, counts = layer["edges"], layer["counts"]
    colour = layer.get("color", "#0072B2")
    for i in range(len(counts)):
        x0, x1 = ax.px(edges[i]), ax.px(edges[i + 1])
        y0 = ax.py(0)
        y1 = ax.py(counts[i])
        if y1 < y0:
            y0, y1 = y1, y0
        scene.rect(x0, y1, max(0.6, x1 - x0 - 0.4), max(0.6, y0 - y1), fill=colour,
                   stroke=common_lighten(colour), stroke_width=0.5)
    for mark in spec.get("hist_marks", []):
        x = ax.px(mark["value"])
        scene.line(x, ax.y0, x, ax.y1, color=mark["color"], width=0.9, dash=mark.get("dash", [3, 2]))
    spec.setdefault("_drawn", {})["bars"] = [
        {"bin": [edges[i], edges[i + 1]], "count": counts[i]} for i in range(len(counts))
    ]


def common_lighten(colour):
    return canvas.darken(colour, 0.15)


def _draw_box_strip(scene, ax, spec, style, body):
    groups = spec.get("groups", [])
    n = len(groups)
    slot = ax.w / max(1, n)
    box_w = min(slot * 0.45, 22.0)
    drawn = []
    for i, grp in enumerate(groups):
        centre = ax.x0 + slot * (i + 0.5)
        st = grp.get("stats") or {}
        colour = grp.get("color", "#0072B2")
        hatch = grp.get("hatch", "//")
        marker = grp.get("marker", "o")
        if st.get("n", 0) >= 2 and st.get("q1") is not None:
            top, bot = ax.py(st["q3"]), ax.py(st["q1"])
            scene.rect(centre - box_w / 2, top, box_w, max(1.0, bot - top), fill=_tint(colour, 0.72),
                       stroke=colour, stroke_width=0.7, hatch=hatch, hatch_color=colour)
            med = ax.py(st["median"])
            scene.line(centre - box_w / 2, med, centre + box_w / 2, med, color=colour, width=1.1)
            lo, hi = ax.py(st.get("lo", st["q1"])), ax.py(st.get("hi", st["q3"]))
            scene.line(centre, top, centre, hi, color=colour, width=0.7)
            scene.line(centre, bot, centre, lo, color=colour, width=0.7)
            cap = box_w * 0.32
            scene.line(centre - cap, hi, centre + cap, hi, color=colour, width=0.7)
            scene.line(centre - cap, lo, centre + cap, lo, color=colour, width=0.7)
        pts = grp.get("points") or []
        if pts:
            width_pt = max(2.4, min(1.0, 240.0 / max(1, len(pts)) * 2.0))
            jitter = slot * 0.28
            for j, (val, out) in enumerate(pts):
                x = centre + common.jitter_offset(j + i * 999) * jitter
                y = ax.py(val)
                if y < ax.y0 - 2 or y > ax.y1 + 2:
                    continue
                scene.circle(x, y, width_pt / 2.0, fill=colour if out else _tint(colour, 0.35),
                             stroke=colour if not out else "#B00020", stroke_width=0.5)
        drawn.append({
            "label": grp.get("label"),
            "n": st.get("n"),
            "median": st.get("median"),
            "q1": st.get("q1"),
            "q3": st.get("q3"),
            "whisker_lo": st.get("lo"),
            "whisker_hi": st.get("hi"),
            "n_outliers": st.get("n_outliers", 0),
            "centre_pt": centre,
        })
    spec.setdefault("_drawn", {})["groups"] = drawn


def _tint(colour, amount):
    return canvas.mix(colour, "#FFFFFF", 1.0 - amount)


def _draw_bar(scene, ax, spec, style, body):
    bars = spec.get("bars", [])
    n = len(bars)
    if not n:
        return
    slot = ax.w / n
    width = min(slot * 0.62, 26.0)
    drawn = []
    baseline = ax.py(0)
    for i, bar in enumerate(bars):
        centre = ax.x0 + slot * (i + 0.5)
        colour = bar.get("color", "#0072B2")
        top = ax.py(bar["value"])
        y0, y1 = min(top, baseline), max(top, baseline)
        scene.rect(centre - width / 2, y0, width, max(1.0, y1 - y0), fill=_tint(colour, 0.75),
                   stroke=colour, stroke_width=0.6, hatch=bar.get("hatch", "//"), hatch_color=colour)
        if bar.get("error") is not None and bar["error"] > 0:
            lo = ax.py(bar["value"] - bar["error"])
            hi = ax.py(bar["value"] + bar["error"])
            scene.line(centre, lo, centre, hi, color=colour, width=0.7)
            cap = width * 0.28
            scene.line(centre - cap, hi, centre + cap, hi, color=colour, width=0.7)
            scene.line(centre - cap, lo, centre + cap, lo, color=colour, width=0.7)
        drawn.append({"label": bar.get("label"), "value": bar["value"],
                      "error": bar.get("error"), "centre_pt": centre})
    spec.setdefault("_drawn", {})["bars"] = drawn


def _draw_hbar(scene, ax, spec, style, body):
    bars = spec.get("bars", [])
    n = len(bars)
    if not n:
        return
    slot = ax.h / n
    height = min(slot * 0.66, 18.0)
    baseline = ax.px(0)
    drawn = []
    for i, bar in enumerate(bars):
        centre = ax.y0 + slot * (i + 0.5)
        colour = bar.get("color", "#0072B2")
        right = ax.px(bar["value"])
        scene.rect(min(baseline, right), centre - height / 2, max(1.0, abs(right - baseline)), height,
                   fill=_tint(colour, 0.75), stroke=colour, stroke_width=0.6,
                   hatch=bar.get("hatch", "//"), hatch_color=colour)
        if bar.get("error") is not None and bar["error"] > 0:
            lo, hi = ax.px(bar["value"] - bar["error"]), ax.px(bar["value"] + bar["error"])
            scene.line(lo, centre, hi, centre, color=colour, width=0.7)
            cap = height * 0.3
            scene.line(lo, centre - cap, lo, centre + cap, color=colour, width=0.7)
            scene.line(hi, centre - cap, hi, centre + cap, color=colour, width=0.7)
        drawn.append({"label": bar.get("label"), "value": bar["value"], "error": bar.get("error"),
                      "centre_pt": centre})
    spec.setdefault("_drawn", {})["bars"] = drawn


def _draw_scatter(scene, ax, spec, style, body):
    series = spec.get("series", [])
    drawn = []
    for si, s in enumerate(series):
        st = _series_style(spec, si)
        colour = s.get("color", st.get("hex", "#0072B2"))
        marker = s.get("marker", st.get("marker", "o"))
        xs, ys = s.get("x", []), s.get("y", [])
        size = s.get("marker_size", 2.2)
        for xv, yv in zip(xs, ys):
            if xv is None or yv is None:
                continue
            scene.circle(ax.px(xv), ax.py(yv), size / 2.0,
                         fill=_tint(colour, 0.55), stroke=colour, stroke_width=0.5)
        if s.get("band"):
            band = s["band"]
            upper = [(ax.px(x), ax.py(hi)) for x, hi in zip(band["x"], band["hi"])]
            lower = [(ax.px(x), ax.py(lo)) for x, lo in zip(band["x"], band["lo"])][::-1]
            scene.polygon(upper + lower, fill=_tint(colour, 0.85), stroke=None)
        if s.get("fit"):
            fit = s["fit"]
            scene.line(ax.px(fit["x"][0]), ax.py(fit["y"][0]), ax.px(fit["x"][1]), ax.py(fit["y"][1]),
                       color=colour, width=1.1, dash=st.get("linestyle") if st.get("linestyle") != "-" else None)
        drawn.append({"label": s.get("label"), "n": len(xs), "color": colour, "marker": marker})
    spec.setdefault("_drawn", {})["series"] = drawn


def _draw_scatter_faceted(scene, ax, spec, style, body):
    panels = spec.get("panels", [])
    if not panels:
        return
    cols = min(len(panels), 2)
    rows = int(math.ceil(len(panels) / cols))
    gap = 6.0
    sub_w = ax.w / cols
    sub_h = ax.h / rows
    drawn = []
    for pi, panel in enumerate(panels):
        r, c = divmod(pi, cols)
        x0 = ax.x0 + c * sub_w
        y0 = ax.y0 + r * sub_h
        sub = Axes(x0, y0, x0 + sub_w - gap, y0 + sub_h - gap, ax.xscale, ax.yscale)
        st = _series_style(spec, pi)
        colour = panel.get("color", st.get("hex", "#0072B2"))
        scene.line(sub.x0, sub.y0, sub.x0, sub.y1, color=INK, width=0.5)
        scene.line(sub.x0, sub.y1, sub.x1, sub.y1, color=INK, width=0.5)
        for tick in panel.get("y_ticks", []):
            scene.line(sub.x0 - 1.2, sub.py(tick), sub.x0, sub.py(tick), color=INK, width=0.5)
            scene.text(sub.x0 - 2.0, sub.py(tick) + 0.9, common.fmt_num(tick), size=body * 0.8, anchor="end")
        for xv, yv in zip(panel.get("x", []), panel.get("y", [])):
            if xv is None or yv is None:
                continue
            scene.circle(sub.px(xv), sub.py(yv), 1.0, fill=_tint(colour, 0.5), stroke=colour, stroke_width=0.5)
        fit = panel.get("fit")
        if fit:
            scene.line(sub.px(fit["x"][0]), sub.py(fit["y"][0]), sub.px(fit["x"][1]), sub.py(fit["y"][1]),
                       color=colour, width=1.0)
        scene.text(sub.x0 + 1.5, sub.y0 + body * 1.2, panel.get("label", ""), size=body * 0.85, bold=True)
        if panel.get("subtitle"):
            scene.text(sub.x1 - 1.5, sub.y0 + body * 1.2, panel["subtitle"], size=body * 0.8,
                       anchor="end", color=FAINT)
        drawn.append({"label": panel.get("label"), "n": len(panel.get("x", []))})
    spec.setdefault("_drawn", {})["panels"] = drawn


def _draw_line(scene, ax, spec, style, body):
    series = spec.get("series", [])
    drawn = []
    for si, s in enumerate(series):
        st = _series_style(spec, si)
        colour = s.get("color", st.get("hex", "#0072B2"))
        dash = None if st.get("linestyle", "-") == "-" else _dash_of(st.get("linestyle", "-"))
        segments = s.get("segments") or []
        for seg in segments:
            pts = [(ax.px(p["x"]), ax.py(p["y"])) for p in seg if p.get("y") is not None]
            if len(pts) >= 2:
                scene.polyline(pts, color=colour, width=1.0, dash=dash)
            if s.get("show_markers", True):
                for (x, y) in pts:
                    scene.circle(x, y, s.get("marker_size", 2.0) / 2.0, fill=colour, stroke=None)
        drawn.append({"label": s.get("label"), "n_points": sum(len(seg) for seg in segments),
                      "gaps": s.get("n_gaps", 0)})
    spec.setdefault("_drawn", {})["series"] = drawn


def _dash_of(style_name):
    return {"--": [3.2, 2.0], "-.": [3.2, 1.4, 0.8, 1.4], ":": [0.9, 1.6]}.get(style_name, None)


def _draw_heatmap(scene, ax, spec, style, body):
    matrix = spec.get("matrix") or []
    if not matrix:
        return
    labels = spec.get("matrix_labels") or []
    n = len(matrix)
    cmap = spec.get("colorbar", {}).get("colors") or ["#2166AC", "#F7F7F7", "#B2182B"]
    vmin = spec.get("colorbar", {}).get("limits", [-1, 1])[0]
    vmax = spec.get("colorbar", {}).get("limits", [-1, 1])[1]
    cell_w = ax.w / n
    cell_h = ax.h / n
    for i in range(n):
        for j in range(n):
            val = matrix[i][j]
            fill = _cmap_colour(cmap, vmin, vmax, val)
            y = ax.y0 + i * cell_h
            scene.rect(ax.x0 + j * cell_w, y, cell_w, cell_h, fill=fill, stroke="#FFFFFF", stroke_width=0.5)
            if val is not None and spec.get("annotate_cells", True):
                txt_colour = "#FFFFFF" if abs(float(val)) > (vmax - vmin) * 0.55 else INK
                scene.text(ax.x0 + (j + 0.5) * cell_w, y + cell_h * 0.62, "%.2f" % float(val),
                           size=body * 0.78, anchor="middle", color=txt_colour)
    for i, lab in enumerate(labels):
        scene.text(ax.x0 - 2.0, ax.y0 + (i + 0.5) * cell_h + body * 0.3, str(lab), size=body * 0.8,
                   anchor="end", color=INK)
        w = scene.fonts.measure(str(lab), body * 0.8)
        if spec.get("x", {}).get("force_vertical"):
            # reads bottom-to-top, growing downward from the axis: no horizontal footprint
            scene.text(ax.x0 + (i + 0.5) * cell_w, ax.y1 + 3.0 + w / 2.0, str(lab),
                       size=body * 0.8, anchor="middle", rotation=-90.0, color=INK)
        else:
            rad = math.radians(45.0)
            cx = ax.x0 + (i + 0.5) * cell_w - (w / 2.0) * math.cos(rad)
            cy = ax.y1 + 3.0 + (w / 2.0) * math.sin(rad)
            scene.text(cx, cy, str(lab), size=body * 0.8, anchor="middle", rotation=-45.0, color=INK)
    spec.setdefault("_drawn", {})["cells"] = n * n


def _cmap_colour(stops, vmin, vmax, value):
    if value is None:
        return "#EEEEEE"
    if vmax == vmin:
        t = 0.5
    else:
        t = max(0.0, min(1.0, (float(value) - vmin) / (vmax - vmin)))
    if len(stops) == 1:
        return stops[0]
    pos = t * (len(stops) - 1)
    i = min(int(pos), len(stops) - 2)
    return canvas.mix(stops[i], stops[i + 1], pos - i)


def _draw_stacked(scene, ax, spec, style, body):
    stacks = spec.get("stacks", [])
    if not stacks:
        return
    n = len(stacks)
    slot = ax.w / n
    width = min(slot * 0.55, 26.0)
    drawn = []
    for i, stack in enumerate(stacks):
        centre = ax.x0 + slot * (i + 0.5)
        bottom = 0.0
        for k, comp in enumerate(stack.get("components", [])):
            st = _series_style(spec, k)
            colour = comp.get("color", st.get("hex", "#0072B2"))
            top = bottom + float(comp["value"])
            y0 = ax.py(bottom)
            y1 = ax.py(top)
            scene.rect(centre - width / 2, min(y0, y1), width, max(0.6, abs(y1 - y0)),
                       fill=_tint(colour, 0.55), stroke="#FFFFFF", stroke_width=0.5,
                       hatch=st.get("hatch"), hatch_color=canvas.darken(colour, 0.25))
            bottom = top
        drawn.append({"label": stack.get("label"), "total": bottom, "centre_pt": centre})
    spec.setdefault("_drawn", {})["stacks"] = drawn


def _draw_bar_counts(scene, ax, spec, style, body):
    _draw_bar(scene, ax, spec, style, body)


# ------------------------------------------------------------- decorations


def _draw_legend(scene, ax, spec, style, body):
    legend = spec.get("legend", {}) or {}
    entries = legend.get("entries") or []
    if not legend.get("show") or not entries:
        return
    row_h = body * 1.45
    if legend.get("location", "upper right").startswith("outside"):
        x = ax.x1 + 14.0
        y = ax.y0 + body
        if legend.get("title"):
            scene.text(x, y, legend["title"], size=body, bold=True)
            y += row_h
        for e in entries:
            scene.line(x, y - body * 0.3, x + 8.0, y - body * 0.3, color=e.get("color", INK), width=1.0,
                       dash=_dash_of(e.get("linestyle", "-")))
            scene.circle(x + 4.0, y - body * 0.3, 1.4, fill=e.get("color", INK))
            scene.text(x + 10.0, y, e.get("label", ""), size=body * 0.95)
            y += row_h
        return
    widest = max(scene.fonts.measure(e.get("label", ""), body * 0.95) for e in entries)
    box_w = widest + 18.0
    box_h = row_h * len(entries) + (row_h if legend.get("title") else 0.0) + 3.0
    loc = legend.get("location", "upper right")
    x = ax.x1 - box_w - 2.0 if "right" in loc else ax.x0 + 2.0
    y = ax.y0 + 2.0 if "upper" in loc else ax.y1 - box_h - 2.0
    scene.rect(x, y, box_w, box_h, fill="#FFFFFF", stroke=GRID, stroke_width=0.5)
    cursor = y + row_h * 0.8
    if legend.get("title"):
        scene.text(x + 2.0, cursor, legend["title"], size=body * 0.95, bold=True)
        cursor += row_h
    for e in entries:
        colour = e.get("color", INK)
        scene.line(x + 2.0, cursor - body * 0.28, x + 10.0, cursor - body * 0.28, color=colour, width=1.0,
                   dash=_dash_of(e.get("linestyle", "-")))
        if e.get("marker"):
            marker = e["marker"]
            pts = [(x + 6.0, cursor - body * 0.28)]
            for (mx, my) in pts:
                scene.circle(mx, my, 1.5, fill=colour)
        if e.get("hatch"):
            scene.rect(x + 2.0, cursor - body * 0.28 - 2.0, 8.0, 4.0, fill=_tint(colour, 0.7),
                       stroke=colour, stroke_width=0.5, hatch=e["hatch"], hatch_color=colour)
        scene.text(x + 12.5, cursor, e.get("label", ""), size=body * 0.95)
        cursor += row_h


def _draw_colorbar(scene, ax, spec, style, body):
    cb = spec.get("colorbar", {}) or {}
    if not cb.get("show"):
        return
    stops = cb.get("colors") or ["#2166AC", "#F7F7F7", "#B2182B"]
    vmin, vmax = cb.get("limits", [0, 1])
    x = ax.x1 + 8.0
    w = 7.0
    steps = 40
    for i in range(steps):
        t = i / (steps - 1.0)
        colour = _cmap_colour(stops, 0.0, 1.0, t)
        y = ax.y1 - t * ax.h
        scene.rect(x, y - ax.h / steps - 0.2, w, ax.h / steps + 0.4, fill=colour, stroke=None)
    scene.rect(x, ax.y0, w, ax.h, fill=None, stroke=INK, stroke_width=0.5)
    ticks = cb.get("ticks") or [vmin, (vmin + vmax) / 2.0, vmax]
    widest = max(scene.fonts.measure(common.fmt_num(t, digits=2), body * 0.85) for t in ticks)
    for tv in ticks:
        t = (tv - vmin) / (vmax - vmin) if vmax != vmin else 0.5
        y = ax.y1 - t * ax.h
        scene.line(x + w, y, x + w + 2.0, y, color=INK, width=0.5)
        scene.text(x + w + 3.0, y + body * 0.3, common.fmt_num(tv, digits=2), size=body * 0.85)
    if cb.get("label"):
        scene.text(x + w + 3.0 + widest + 3.0 + body * 0.5, ax.y0 + ax.h / 2.0, cb["label"],
                   size=body * 0.9, anchor="middle",
                   rotation=-90.0)


def _draw_annotations(scene, ax, spec, style, tick_pt):
    for ann in spec.get("annotations", []) or []:
        coords = ann.get("coords", "axes")
        if coords == "axes":
            # axes coordinates: x and y both grow away from the lower-left corner
            x = ax.x0 + ax.w * ann.get("x", 0.02)
            y = ax.y1 - ax.h * ann.get("y", 0.02)
        elif coords == "data":
            x, y = ax.px(ann["x"]), ax.py(ann["y"])
        else:
            x, y = ann.get("x", 0.0), ann.get("y", 0.0)
        scene.text(x, y, ann.get("text", ""), size=ann.get("size", tick_pt),
                   anchor=ann.get("ha", "start"), color=ann.get("color", INK),
                   bold=ann.get("bold", False))
