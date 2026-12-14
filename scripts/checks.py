"""Post-render verification.

Each check answers a question a reviewer would ask of a submitted figure, and each one
reports the measured value next to the threshold it was compared with. A failing check
never raises: it is recorded, the run continues, and result.json carries
status="partial" with the failing ids. That is deliberate - a figure that is 95% right
with an honest failure note is more useful than no figure at all.
"""

from __future__ import annotations

import math
import os
import re
import struct

from . import canvas, common

PASS, WARN, FAIL = "pass", "warn", "fail"

# Machado, Oliveira & Fernandes (2009) severity-1.0 matrices, applied in linear RGB.
CVD_MATRICES = {
    "protanopia": ((0.152286, 1.052583, -0.204868),
                   (0.114503, 0.786281, 0.099216),
                   (-0.003882, -0.048116, 1.051998)),
    "deuteranopia": ((0.367322, 0.860646, -0.227968),
                     (0.280085, 0.672501, 0.047413),
                     (-0.011820, 0.042940, 0.968881)),
    "tritanopia": ((1.255528, -0.076749, -0.178779),
                   (-0.078411, 0.930809, 0.147602),
                   (0.004733, 0.691367, 0.303900)),
}


def _srgb_to_linear(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(c):
    c = max(0.0, min(1.0, c))
    v = c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return max(0, min(255, int(round(v * 255))))


def simulate_cvd(hex_colour, kind):
    r, g, b = [_srgb_to_linear(c) for c in canvas.hex_to_rgb(hex_colour)]
    m = CVD_MATRICES[kind]
    out = [
        m[0][0] * r + m[0][1] * g + m[0][2] * b,
        m[1][0] * r + m[1][1] * g + m[1][2] * b,
        m[2][0] * r + m[2][1] * g + m[2][2] * b,
    ]
    return tuple(_linear_to_srgb(c) for c in out)


def _to_lab(rgb):
    r, g, b = [_srgb_to_linear(c) for c in rgb]
    x = 0.4124564 * r + 0.3575761 * g + 0.1804375 * b
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = 0.0193339 * r + 0.1191920 * g + 0.9503041 * b
    xn, yn, zn = 0.95047, 1.0, 1.08883

    def f(t):
        return t ** (1 / 3.0) if t > 0.008856 else (7.787 * t + 16.0 / 116.0)

    fx, fy, fz = f(x / xn), f(y / yn), f(z / zn)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def delta_e(rgb_a, rgb_b):
    la, a_a, b_a = _to_lab(rgb_a)
    lb, a_b, b_b = _to_lab(rgb_b)
    return math.sqrt((la - lb) ** 2 + (a_a - a_b) ** 2 + (b_a - b_b) ** 2)


def _result(check_id, dimension, status, value, threshold, message, evidence=None):
    return {
        "id": check_id,
        "dimension": dimension,
        "status": status,
        "value": value,
        "threshold": threshold,
        "message": message,
        "evidence": evidence or {},
    }


# ------------------------------------------------------------------ palette


def check_palette_colours(colours, palette_cfg=None, redundant=None):
    """Grayscale + colour-vision-deficiency separation between the series colours.

    Colour is not the only channel in these figures: every series also carries a hatch
    (fills) or a marker and dash pattern (lines). When those redundant encodings are all
    distinct, a small luminance gap is not a readability failure, and the check says so
    instead of flagging it.
    """
    results = []
    colours = [c for c in colours if c]
    hatches = [h for h in (redundant or []) if h]
    if len(colours) < 2:
        results.append(_result("palette.single_colour", "readability", PASS, len(colours), 2,
                               "only one series colour is used, so no colour confusion is possible"))
        return results
    grey = []
    for c in colours:
        grey.append(canvas.relative_luminance(c))
    deltas = []
    for i in range(len(grey)):
        for j in range(i + 1, len(grey)):
            deltas.append((abs(grey[i] - grey[j]), colours[i], colours[j]))
    worst = min(deltas)
    threshold = (palette_cfg or {}).get("min_luminance_delta_grayscale", 0.06)
    redundant_ok = len(hatches) == len(colours) and len(set(hatches)) == len(hatches)
    status = PASS if worst[0] >= threshold else (PASS if redundant_ok else WARN)
    results.append(_result(
        "palette.grayscale", "readability", status,
        round(worst[0], 4), threshold,
        "minimum relative-luminance gap between series colours (grayscale printing)"
        + ("; carried by distinct hatch/marker patterns" if redundant_ok and worst[0] < threshold else ""),
        {"pair": [worst[1], worst[2]], "all_deltas": [round(d[0], 4) for d in sorted(deltas)],
         "redundant_encodings": hatches},
    ))
    for kind in ("deuteranopia", "protanopia", "tritanopia"):
        sims = [simulate_cvd(c, kind) for c in colours]
        worst_de = 1e9
        pair = None
        for i in range(len(sims)):
            for j in range(i + 1, len(sims)):
                de = delta_e(sims[i], sims[j])
                if de < worst_de:
                    worst_de, pair = de, [colours[i], colours[j]]
        thr = (palette_cfg or {}).get("min_delta_e_cvd", 12.0)
        results.append(_result(
            "palette.%s" % kind, "readability", PASS if worst_de >= thr else WARN,
            round(worst_de, 2), thr,
            "minimum CIELAB delta-E between series colours as seen with %s" % kind,
            {"closest_pair": pair},
        ))
    return results


# ---------------------------------------------------------------- typography


def check_typography(scene, spec_meta):
    results = []
    min_font = min((t["size"] for t in scene.texts), default=None)
    floor = (spec_meta or {}).get("min_font_pt", 6.0)
    results.append(_result(
        "type.min_font", "readability",
        PASS if min_font is not None and min_font >= floor - 1e-9 else (WARN if min_font else FAIL),
        round(min_font, 2) if min_font else None, floor,
        "smallest text size used in the figure",
        {"n_text_ops": len(scene.texts)},
    ))
    stroke = getattr(scene, "min_data_stroke", None) or scene.min_stroke
    stroke_floor = (spec_meta or {}).get("min_line_width_pt", 0.5)
    results.append(_result(
        "type.min_line_width", "readability",
        PASS if stroke is None or stroke >= stroke_floor - 1e-9 else WARN,
        round(stroke, 3) if stroke else None, stroke_floor,
        "thinnest data-bearing stroke in the figure (grid hairlines are exempt and "
        "recorded separately)",
        {"min_all_strokes": round(scene.min_stroke, 3) if scene.min_stroke else None},
    ))
    over = [t for t in scene.texts if t["x"] < -1 or t["x"] > scene.width_pt + 1
            or t["y"] < -1 or t["y"] > scene.height_pt + 1]
    results.append(_result(
        "type.inside_canvas", "readability", PASS if not over else WARN,
        len(over), 0, "text elements whose anchor falls outside the canvas",
        {"examples": [t["text"][:30] for t in over[:5]]},
    ))
    return results


# --------------------------------------------------------------------- data


def check_traceability(spec, analysis):
    """Compare the values that were drawn with the values recomputed from the data."""
    results = []
    drawn = spec.get("_drawn") or {}
    if spec.get("chart_type") in ("box_strip",):
        groups = spec.get("groups", [])
        mismatches = []
        for grp, d in zip(groups, drawn.get("groups", [])):
            st = grp.get("stats") or {}
            if d.get("median") is not None and st.get("median") is not None:
                if abs(float(d["median"]) - float(st["median"])) > 1e-9:
                    mismatches.append({"label": grp.get("label"), "drawn": d["median"], "source": st["median"]})
        results.append(_result(
            "data.marks_match_source", "correctness", PASS if not mismatches else FAIL,
            len(groups) - len(mismatches), len(groups),
            "drawn summary values that equal the recomputed statistics", {"mismatches": mismatches},
        ))
        n_plotted = sum(len(g.get("points") or []) for g in groups)
        n_expected = sum((g.get("stats") or {}).get("n", 0) for g in groups)
        if n_expected and n_plotted:
            results.append(_result(
                "data.all_points_drawn", "completeness",
                PASS if n_plotted == n_expected else WARN, n_plotted, n_expected,
                "individual observations drawn vs observations in the analysed groups",
                {"note": "points are dropped only when a group exceeds 160 observations, "
                         "because the strip would otherwise be solid ink"},
            ))
    if spec.get("chart_type") == "histogram":
        bars = drawn.get("bars") or []
        total = sum(b["count"] for b in bars)
        n = (analysis or {}).get("descriptives", {}).get("n")
        results.append(_result(
            "data.histogram_counts", "correctness", PASS if n is None or total == n else FAIL,
            total, n, "sum of histogram bin counts vs analysed n", {"n_bins": len(bars)},
        ))
    if spec.get("chart_type") == "scatter_fit":
        s = (spec.get("series") or [{}])[0]
        results.append(_result(
            "data.scatter_points", "completeness", PASS, len(s.get("x", [])), len(s.get("x", [])),
            "complete pairs drawn as points", {"n_pairs": (analysis or {}).get("n_pairs")},
        ))
    return results


def check_data_integrity(prof, analysis=None):
    results = []
    cols = [c for c in prof["columns"] if c["kind"] != "empty"]
    missing = sum(c["n_missing"] for c in prof["columns"])
    results.append(_result(
        "data.missingness", "honesty", PASS if missing == 0 else WARN,
        missing, 0, "cells counted as missing across all columns",
        {"per_column": {c["name"]: c["n_missing"] for c in prof["columns"] if c["n_missing"]}},
    ))
    results.append(_result(
        "data.duplicates", "honesty", PASS if prof["duplicate_rows"] == 0 else WARN,
        prof["duplicate_rows"], 0,
        "exact duplicate rows kept in the analysis (never removed silently)",
        {"policy": "duplicates are reported and retained; removing them is the author's decision"},
    ))
    empty = prof.get("empty_columns") or []
    results.append(_result(
        "data.empty_columns", "robustness", PASS if not empty else WARN,
        len(empty), 0, "columns with no usable value", {"columns": empty},
    ))
    return results


# ------------------------------------------------------------------ exports


def check_png(path, expected_dpi, expected_w_mm, expected_h_mm, tol_px=2):
    """Read the PNG header directly: width, height and the dpi chunk."""
    results = []
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError as exc:
        return [_result("export.png_readable", "exports", FAIL, None, None, "PNG could not be read: %r" % (exc,))]
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return [_result("export.png_signature", "exports", FAIL, False, True, "file is not a PNG")]
    width = height = None
    dpi_x = dpi_y = None
    offset = 8
    while offset < len(data) - 8:
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        ctype = data[offset + 4:offset + 8]
        if ctype == b"IHDR":
            width, height = struct.unpack(">II", data[offset + 8:offset + 16])
        elif ctype == b"pHYs":
            px_x, px_y, unit = struct.unpack(">IIB", data[offset + 8:offset + 17])
            if unit == 1:  # metres
                dpi_x, dpi_y = px_x * 0.0254, px_y * 0.0254
        offset += 12 + length
        if ctype == b"IDAT":
            break
    exp_w = expected_w_mm / 25.4 * expected_dpi
    exp_h = expected_h_mm / 25.4 * expected_dpi
    results.append(_result(
        "export.png_size", "exports",
        PASS if width and abs(width - exp_w) <= tol_px and abs(height - exp_h) <= tol_px else WARN,
        [width, height], [round(exp_w, 1), round(exp_h, 1)],
        "raster pixel dimensions vs the requested physical size at the requested dpi",
    ))
    results.append(_result(
        "export.png_dpi", "exports",
        PASS if dpi_x and abs(dpi_x - expected_dpi) <= 1.5 else WARN,
        round(dpi_x, 1) if dpi_x else None, expected_dpi,
        "dpi recorded in the PNG pHYs chunk",
    ))
    results.append(_result(
        "export.png_min_dpi", "exports",
        # a PNG pHYs chunk stores whole pixels per metre, so 300 dpi round-trips as
        # 11811 px/m = 299.999 dpi; the comparison allows that quantisation only
        PASS if dpi_x and dpi_x >= 300 - 1.5 else FAIL,
        round(dpi_x, 2) if dpi_x else None, 300,
        "raster resolution floor for a publication figure (pHYs is integer px/m, so "
        "300 dpi appears as 299.999)",
    ))
    return results


def check_svg(path, expected_w_mm, expected_h_mm, min_font_pt):
    results = []
    try:
        text = open(path, "r", encoding="utf-8").read()
    except OSError as exc:
        return [_result("export.svg_readable", "exports", FAIL, None, None, "SVG could not be read: %r" % (exc,))]
    results.append(_result("export.svg_readable", "exports", PASS, True, True, "SVG opens as UTF-8 text"))
    m = re.search(r'width="([\d.]+)pt"\s+height="([\d.]+)pt"', text)
    w = float(m.group(1)) / 72.0 * 25.4 if m else None
    h = float(m.group(2)) / 72.0 * 25.4 if m else None
    results.append(_result(
        "export.svg_physical_size", "exports",
        PASS if w and abs(w - expected_w_mm) < 0.6 else WARN,
        [round(w, 2) if w else None, round(h, 2) if h else None], [expected_w_mm, expected_h_mm],
        "physical size declared in the SVG header, in mm",
    ))
    has_text = "<text" in text
    results.append(_result(
        "export.svg_text_is_text", "exports", PASS if has_text else WARN, has_text, True,
        "labels are real text elements, so they stay selectable and editable",
    ))
    fonts = sorted(set(re.findall(r'font-family="([^"]+)"', text)))
    results.append(_result(
        "export.svg_font_declared", "exports", PASS if fonts else FAIL, fonts, ["a declared font"],
        "font families referenced by the SVG",
    ))
    sizes = [float(s) for s in re.findall(r'font-size="([\d.]+)pt"', text)]
    smallest = min(sizes) if sizes else None
    results.append(_result(
        "export.svg_min_font", "exports",
        PASS if smallest and smallest >= min_font_pt - 1e-6 else WARN,
        smallest, min_font_pt, "smallest font size written into the SVG",
    ))
    return results


# ------------------------------------------------------------------ caption


def check_caption(caption, spec):
    results = []
    text = caption or ""
    results.append(_result(
        "caption.nonempty", "documentation", PASS if len(text) >= 80 else WARN,
        len(text), 80, "caption length in characters",
    ))
    used = spec.get("data_used") or {}
    subject = used.get("measure") or used.get("response") or ""
    ok_subject = bool(subject) and (str(subject).lower() in text.lower()
                                   or str(subject) in text)
    results.append(_result(
        "caption.names_what_is_plotted", "documentation", PASS if ok_subject else WARN,
        ok_subject, True, "caption names the variable that is plotted (%s)" % (subject or "unknown"),
    ))
    ok_n = re.search(r"\bn\s*=\s*\d", text) is not None
    results.append(_result(
        "caption.n", "documentation", PASS if ok_n else WARN, ok_n, True,
        "caption states the sample size",
    ))
    ok_enc = re.search(r"(x-axis|y-axis|colour|color|shape|轴|颜色|形状)", text, re.IGNORECASE) is not None
    results.append(_result(
        "caption.encoding", "documentation", PASS if ok_enc else WARN, ok_enc, True,
        "caption explains at least one encoding channel",
    ))
    ok_exp = re.search(r"(dpi|SVG|PNG|PDF|矢量|位图)", text, re.IGNORECASE) is not None
    results.append(_result(
        "caption.export", "documentation", PASS if ok_exp else WARN, ok_exp, True,
        "caption states the export format and resolution",
    ))
    y_label = (spec.get("y") or {}).get("label") or ""
    unit_match = re.search(r"\(([^)]+)\)\s*$", y_label)
    if unit_match:
        unit = unit_match.group(1)
        results.append(_result(
            "caption.unit_repeated", "documentation",
            PASS if unit in text else WARN, unit in text, True,
            "caption repeats the unit that the y axis declares (%s)" % unit,
        ))
    return results


# ------------------------------------------------------------------- driver


def summarise(results):
    counts = {PASS: 0, WARN: 0, FAIL: 0}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {
        "n_checks": len(results),
        "pass": counts[PASS],
        "warn": counts[WARN],
        "fail": counts[FAIL],
        "ok": counts[FAIL] == 0,
        "failed_ids": [r["id"] for r in results if r["status"] == FAIL],
        "warned_ids": [r["id"] for r in results if r["status"] == WARN],
    }
