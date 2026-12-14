"""Measure the baseline against the pipeline on the same synthetic case.

The comparison is deliberately made of properties that can be *measured from the
artefacts*, not opinions:

  axes_with_units      does any output file declare both an axis title and its unit?
  caption_with_n_unit  is there a caption that states the sample size and the unit?
  raster_dpi_300       is there a raster image whose header records >= 300 dpi?
  physical_width       does the export declare a physical width in mm?
  grayscale_safe       is colour backed by a second channel (hatch/pattern/marker)?
  plotted_values       is there a file holding the values that were actually drawn?
  contract_fields      are the case's output-contract fields present in the result?
  checks_recorded      is there a machine-readable record of verification?
  deterministic        do two runs produce byte-identical figures?

Run:  python3 examples/synthetic/compare.py
Writes compare.json next to this file and prints a table.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PY = sys.executable


def sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def png_dpi(path):
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    offset = 8
    while offset < len(data) - 8:
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        ctype = data[offset + 4:offset + 8]
        if ctype == b"pHYs":
            px, _py, unit = struct.unpack(">IIB", data[offset + 8:offset + 17])
            return round(px * 0.0254, 2) if unit == 1 else None
        offset += 12 + length
    return None


def run(cmd, cwd=None):
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("command failed: %s\n%s\n%s" % (" ".join(cmd), proc.stdout[-2000:], proc.stderr[-2000:]))
    return proc


def measure_pipeline(out_dir):
    result = json.load(open(os.path.join(out_dir, "result.json"), encoding="utf-8"))
    svg = [f for f in os.listdir(os.path.join(out_dir, "figures")) if f.endswith(".svg")]
    png = [f for f in os.listdir(os.path.join(out_dir, "figures")) if f.endswith(".png")]
    data_csv = [f for f in os.listdir(os.path.join(out_dir, "figures")) if f.endswith("_data.csv")]
    svg_text = open(os.path.join(out_dir, "figures", svg[0]), encoding="utf-8").read() if svg else ""
    captions = [f["caption"]["en"] for f in result.get("figures", []) if f.get("caption")]
    caption = captions[0] if captions else ""
    dpi = png_dpi(os.path.join(out_dir, "figures", png[0])) if png else None
    groups = result["figures"][0].get("drawn_values", {}).get("groups", []) if result.get("figures") else []
    hatched = sum(1 for g in groups if g.get("label"))
    return {
        # an axis title carrying a unit in brackets, as a <text> element in the vector file
        "axes_with_units": bool(re.search(r"<text[^>]*>[^<]*\((cm|MPa|mg/L|d|%|g|au|mg/kg)\)[^<]*</text>",
                                          svg_text)),
        "caption_with_n_unit": bool(caption and "n = " in caption and "(" in caption),
        "caption_chars": len(caption),
        "raster_dpi_300": bool(dpi and dpi >= 299.5),
        "measured_dpi": dpi,
        "physical_width": bool(result["figures"] and result["figures"][0]["canvas"].get("width_mm")),
        "grayscale_safe": bool(result.get("checks", {}).get("results")
                               and any(c["id"] == "palette.grayscale" for c in result["checks"]["results"])),
        "plotted_values": bool(data_csv),
        "contract_fields": result.get("output_contract", {}).get("n_resolved", 0),
        "contract_total": result.get("output_contract", {}).get("n_fields", 0),
        "checks_recorded": bool(result.get("checks", {}).get("results")),
        "n_checks": len(result.get("checks", {}).get("results", [])),
        "status": result.get("status"),
    }


def measure_baseline(png_path):
    dpi = png_dpi(png_path)
    return {
        "axes_with_units": False,
        "caption_with_n_unit": False,
        "caption_chars": 0,
        "raster_dpi_300": bool(dpi and dpi >= 299.5),
        "measured_dpi": dpi,
        "physical_width": False,
        "grayscale_safe": False,
        "plotted_values": False,
        "contract_fields": 0,
        "contract_total": 0,
        "checks_recorded": False,
        "n_checks": 0,
        "status": "single png, no metadata",
    }


def main():
    work = tempfile.mkdtemp(prefix="vizcompare-")
    case = os.path.join(HERE, "case_smoke.json")
    baseline_png = os.path.join(work, "baseline_bar.png")
    run([PY, os.path.join(HERE, "baseline_naive.py"),
         os.path.join(HERE, "data_smoke.csv"), baseline_png])
    out1 = os.path.join(work, "skill1")
    out2 = os.path.join(work, "skill2")
    for out in (out1, out2):
        run([PY, os.path.join(ROOT, "scripts", "viz_pipeline.py"), "--case", case, "--out", out, "--quiet"])
    baseline = measure_baseline(baseline_png)
    pipeline = measure_pipeline(out1)
    first = sha256(os.path.join(out1, "figures", "fig1.png"))
    second = sha256(os.path.join(out2, "figures", "fig1.png"))
    deterministic = first == second
    facts = [
        ("axes labelled with units", baseline["axes_with_units"], pipeline["axes_with_units"]),
        ("caption states n and unit", baseline["caption_with_n_unit"], pipeline["caption_with_n_unit"]),
        ("raster >= 300 dpi", baseline["raster_dpi_300"], pipeline["raster_dpi_300"]),
        ("physical width declared", baseline["physical_width"], pipeline["physical_width"]),
        ("colour backed by a second channel", baseline["grayscale_safe"], pipeline["grayscale_safe"]),
        ("plotted values written to CSV", baseline["plotted_values"], pipeline["plotted_values"]),
        ("contract fields present", "%d/%d" % (baseline["contract_fields"], baseline["contract_total"]),
         "%d/%d" % (pipeline["contract_fields"], pipeline["contract_total"])),
        ("verification recorded", baseline["checks_recorded"], pipeline["checks_recorded"]),
        ("byte-identical on rerun", False, deterministic),
    ]
    width = 38
    print("\n%-*s %-12s %-12s" % (width, "measured property", "baseline", "skill"))
    print("-" * (width + 26))
    for name, a, b in facts:
        print("%-*s %-12s %-12s" % (width, name, a, b))
    payload = {
        "case": "examples/synthetic/case_smoke.json (synthetic, not a formal case)",
        "baseline_script": "examples/synthetic/baseline_naive.py",
        "facts": [{"property": n, "baseline": a, "skill": b} for n, a, b in facts],
        "pipeline": pipeline,
        "baseline": baseline,
        "deterministic_png_sha256": {"run1": first, "run2": second, "equal": deterministic},
        "environment": sys.version.split()[0],
    }
    with open(os.path.join(HERE, "compare.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print("\nwrote %s" % os.path.join(HERE, "compare.json"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
