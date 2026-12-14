"""A deliberately naive baseline, for comparison only.

This is the script a base agent writes when asked "make a bar chart of the response by
treatment": group means, symmetric error bars, a title, and nothing else. It is included
so the comparison in examples/synthetic/compare.py measures a real artefact rather than a
straw man in prose. It is not part of the pipeline and is never used for a case.
"""

from __future__ import annotations

import csv
import math
import os
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception as exc:  # pragma: no cover
    print("baseline needs Pillow: %r" % (exc,), file=sys.stderr)
    raise SystemExit(2)


def load(path, group_col="treatment", value_col="response (mg/L)"):
    groups = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            key = row[group_col]
            try:
                value = float(row[value_col])
            except (TypeError, ValueError):
                continue
            groups.setdefault(key, []).append(value)
    return groups


def main(csv_path, out_path):
    groups = load(csv_path)
    names = sorted(groups)
    stats = {}
    for name in names:
        values = groups[name]
        mean = sum(values) / len(values)
        sd = math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1)) if len(values) > 1 else 0.0
        stats[name] = (mean, sd, len(values))

    width, height = 800, 500
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("arial.ttf", 16)
    except Exception:
        font = ImageFont.load_default()
    draw.text((20, 10), "Response by treatment", fill="black", font=font)

    top, bottom = 60, height - 40
    plot_h = bottom - top
    peak = max(m + s for m, s, _n in stats.values()) or 1.0
    slot = (width - 80) / len(names)
    for i, name in enumerate(names):
        mean, sd, _n = stats[name]
        x0 = 40 + i * slot + slot * 0.2
        x1 = 40 + i * slot + slot * 0.8
        y0 = bottom - (mean / peak) * plot_h
        y1 = bottom - ((mean + sd) / peak) * plot_h
        draw.rectangle([x0, y0, x1, bottom], fill="#4C72B0")
        cx = (x0 + x1) / 2
        draw.line([cx, y1, cx, y0], fill="black", width=1)
        draw.line([cx - 6, y1, cx + 6, y1], fill="black", width=1)
        draw.text((cx - 12, bottom + 8), str(name), fill="black", font=font)
    img.save(out_path, format="PNG")
    print("baseline wrote %s (%dx%d px, no dpi, no axes labels, no units)" % (out_path, width, height))


if __name__ == "__main__":
    csv_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "data_smoke.csv")
    out_path = sys.argv[2] if len(sys.argv) > 2 else "baseline_bar.png"
    main(csv_path, out_path)
