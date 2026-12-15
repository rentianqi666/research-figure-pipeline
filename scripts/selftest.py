#!/usr/bin/env python3
"""Self-verification. Asserts the properties this skill claims, on synthetic inputs.

Run:  python3 scripts/selftest.py [--verbose]

Exit code 0 means every assertion held. Nothing here touches the network or the evaluator's
data; every input is generated in a temporary directory.

The assertions are deliberately behavioural rather than structural: they run the real entry
point and inspect the real artefacts, because a unit test that imports a function cannot
catch the class of bug that produces a plausible-looking wrong figure.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from scripts import common, loader, statsx  # noqa: E402

PY = sys.executable
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append({"name": name, "ok": bool(condition), "detail": detail})
    if not condition:
        print("FAIL %-52s %s" % (name, detail), file=sys.stderr)
    return bool(condition)


def run_pipeline(case, out, extra=None):
    cmd = [PY, os.path.join(HERE, "viz_pipeline.py"), "--case", case, "--out", out, "--quiet"]
    if extra:
        cmd.extend(extra)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc


def png_dpi(path):
    with open(path, "rb") as fh:
        data = fh.read()
    offset = 8
    while offset < len(data) - 8:
        length = struct.unpack(">I", data[offset:offset + 4])[0]
        ctype = data[offset + 4:offset + 8]
        if ctype == b"pHYs":
            px, _py, unit = struct.unpack(">IIB", data[offset + 8:offset + 17])
            return round(px * 0.0254, 3) if unit == 1 else None
        offset += 12 + length
    return None


# --------------------------------------------------------------------- tests


def test_statistics():
    """Closed-form checks against values that can be verified by hand."""
    d = statsx.describe([1, 2, 3, 4, 5])
    check("stats.describe mean", abs(d["mean"] - 3.0) < 1e-12, d["mean"])
    check("stats.describe sd", abs(d["sd"] - 1.5811388300841898) < 1e-9, d["sd"])
    check("stats.describe median", abs(d["median"] - 3.0) < 1e-12, d["median"])
    check("stats.describe missing counted", statsx.describe([1, None, "", 3])["n_missing"] == 2)

    r = statsx.pearson([1, 2, 3, 4, 5], [2, 4, 6, 8, 10])
    check("stats.pearson perfect", abs(r["r"] - 1.0) < 1e-12, r["r"])
    check("stats.pearson p tiny", r["p_value"] < 1e-6, r["p_value"])

    t = statsx.two_group([10, 11, 12, 13, 14], [20, 21, 22, 23, 24])
    check("stats.welch runs", "Welch" in (t.get("test") or ""), t.get("test"))
    check("stats.welch p small", t["p_value"] < 0.001, t["p_value"])
    check("stats.welch effect size", t.get("hedges_g") is not None and t["hedges_g"] > 2, t.get("hedges_g"))

    a = statsx.anova({"a": [1, 2, 3, 4], "b": [5, 6, 7, 8], "c": [9, 10, 11, 12]})
    # SS_between = 128, SS_within = 15 => eta^2 = 128/143
    check("stats.anova eta", abs(a["eta_squared"] - 128.0 / 143.0) < 1e-9, a["eta_squared"])
    check("stats.anova p small", a["p_value"] < 0.01, a["p_value"])

    holm = statsx.holm([0.01, 0.04, 0.03, None])
    check("stats.holm monotone", holm[0] == 0.03 and holm[2] == 0.06, holm)
    check("stats.holm preserves null", holm[3] is None)

    small = statsx.two_group([1, 2], [5, 6, 7])
    check("stats.refuses t on n<3", "permutation" in (small.get("test") or ""), small.get("test"))

    ols = statsx.ols([1, 2, 3, 4], [2.1, 3.9, 6.2, 7.8])
    check("stats.ols slope", abs(ols["slope"] - 1.91) < 0.05, ols["slope"])
    check("stats.ols r2", 0.99 < ols["r_squared"] <= 1.0, ols["r_squared"])


def test_dictionary_parsing(tmp):
    iris_like = os.path.join(tmp, "sample.names")
    common.write_text(iris_like, (
        "1. Title: something\n"
        "7. Attribute Information:\n"
        "   1. sepal length in cm\n"
        "   2. sepal width in cm\n"
        "   3. class:\n"
        "        -- Iris Setosa\n"
        "8. Missing Values: None\n"
    ))
    parsed = loader.parse_names_file(iris_like)
    check("loader.dict.iris style", parsed["columns"] == ["sepal length in cm", "sepal width in cm", "class"],
          parsed["columns"])

    wine_like = os.path.join(tmp, "wineish.names")
    common.write_text(wine_like, (
        "1. Title: wine\n"
        "4. Relevant Information:\n"
        "\t-- The attributes are:\n"
        "\t1) Alcohol\n"
        "\t2) Malic acid\n"
        "\t3) Ash\n"
        "8. Missing Attribute Values:\n"
        "\tNone\n"
        "NOTE: 1st attribute is class identifier (1-3)\n"
    ))
    parsed = loader.parse_names_file(wine_like)
    check("loader.dict.wine style", parsed["columns"] == ["Alcohol", "Malic acid", "Ash"], parsed["columns"])
    check("loader.dict.class hint", parsed.get("leading_class_column") is True)


def test_encoding_detection(tmp):
    cases = [
        ("utf8.csv", "a,b\n1,2\n", "utf-8"),
        ("semi.csv", "a;b\n1;2\n3;4\n", "utf-8"),
    ]
    for name, body, expect in cases:
        path = os.path.join(tmp, name)
        common.write_text(path, body)
        frame, prov = loader.load_table(path)
        check("loader.delimiter %s" % name,
              prov["delimiter"] in (",", ";"), prov["delimiter"])
        check("loader.rows %s" % name, prov["rows"] == (1 if name == "utf8.csv" else 2), prov["rows"])


def test_smoke(tmp):
    case = os.path.join(ROOT, "examples", "synthetic", "case_smoke.json")
    data = os.path.join(ROOT, "examples", "synthetic", "data_smoke.csv")
    if not os.path.isfile(data):
        subprocess.run([PY, os.path.join(ROOT, "examples", "synthetic", "make_data.py")],
                       capture_output=True, text=True)
    out1 = os.path.join(tmp, "smoke1")
    out2 = os.path.join(tmp, "smoke2")
    proc = run_pipeline(case, out1)
    check("smoke.exit0", proc.returncode == 0, proc.stderr[-400:])
    result_path = os.path.join(out1, "result.json")
    if not check("smoke.result exists", os.path.isfile(result_path)):
        return
    result = json.load(open(result_path, encoding="utf-8"))
    check("smoke.status", result["status"] in ("success", "partial"), result["status"])
    check("smoke.no failed checks", result["checks"]["summary"]["fail"] == 0,
          result["checks"]["summary"]["failed_ids"])
    check("smoke.contract resolved", result["output_contract"]["n_resolved"] == result["output_contract"]["n_fields"],
          result["output_contract_unresolved"])
    check("smoke.figure count", len(result["figures"]) >= 1, len(result["figures"]))
    fig = result["figures"][0]
    png = os.path.join(out1, fig["files"]["png"]) if fig["files"].get("png") else None
    check("smoke.png exists", png and os.path.isfile(png))
    if png and os.path.isfile(png):
        dpi = png_dpi(png)
        check("smoke.png dpi>=299.5", dpi is not None and dpi >= 299.5, dpi)
    svg = os.path.join(out1, fig["files"]["svg"])
    check("smoke.svg is text", os.path.isfile(svg) and "<text" in open(svg, encoding="utf-8").read())
    data_csv = os.path.join(out1, fig["files"]["data"])
    check("smoke.figure data csv", os.path.isfile(data_csv))
    if os.path.isfile(data_csv):
        with open(data_csv, newline="", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        n_plotted = (fig.get("data_used") or {}).get("n_plotted")
        check("smoke.plotted rows match n", n_plotted is None or len(rows) - 1 == n_plotted,
              "%s vs %s" % (len(rows) - 1, n_plotted))
    caption = (fig.get("caption") or {}).get("en") or ""
    check("smoke.caption has n", "n = " in caption, caption[:80])
    check("smoke.caption has unit", "(mg/L)" in caption, caption[:80])
    # determinism
    run_pipeline(case, out2)
    same = True
    for key in ("svg", "png"):
        rel = fig["files"].get(key)
        if not rel:
            continue
        a = common.sha256_file(os.path.join(out1, rel))
        b = common.sha256_file(os.path.join(out2, rel))
        same = same and (a == b)
    check("smoke.deterministic bytes", same)


def test_awkward(tmp):
    case = os.path.join(ROOT, "examples", "synthetic", "case_long.json")
    out = os.path.join(tmp, "long")
    proc = run_pipeline(case, out)
    check("long.exit0", proc.returncode == 0, proc.stderr[-400:])
    path = os.path.join(out, "result.json")
    if not check("long.result exists", os.path.isfile(path)):
        return
    result = json.load(open(path, encoding="utf-8"))
    check("long.figure produced", len(result["figures"]) >= 1)
    ids = [c["id"] for c in result["checks"]["results"] if c["status"] == "warn"]
    check("long.missingness reported", "data.missingness" in ids, ids)
    check("long.duplicates reported", "data.duplicates" in ids, ids)
    check("long.status partial", result["status"] in ("success", "partial"), result["status"])
    check("long.columns keep CJK", any("\u6d53\u5ea6" in c["name"] for c in result["table"]["columns"]),
          [c["name"] for c in result["table"]["columns"]][:4])


def test_failure_path(tmp):
    bad = os.path.join(tmp, "empty.csv")
    common.write_text(bad, "")
    case = os.path.join(tmp, "bad_case.json")
    common.write_json(case, {"case_id": "bad", "question": "anything", "data": "empty.csv"})
    out = os.path.join(tmp, "bad_out")
    proc = run_pipeline(case, out)
    check("failure.exit2", proc.returncode == 2, proc.returncode)
    path = os.path.join(out, "result.json")
    check("failure.result still written", os.path.isfile(path))
    if os.path.isfile(path):
        result = json.load(open(path, encoding="utf-8"))
        check("failure.status failed", result["status"] == "failed", result["status"])
        check("failure.reason present", bool(result.get("status_reason")), result.get("status_reason"))


def test_contract_resolution(tmp):
    """A contract field that names a subset must resolve to the subset's own statistic."""
    data = os.path.join(ROOT, "examples", "synthetic", "data_smoke.csv")
    if not os.path.isfile(data):
        subprocess.run([PY, os.path.join(ROOT, "examples", "synthetic", "make_data.py")],
                       capture_output=True, text=True)
    case = os.path.join(tmp, "contract_case.json")
    common.write_json(case, {
        "case_id": "contract-subset",
        "question": "Compare the response between the three treatments.",
        "data": data,
        "output_contract": ["case_id", "answer", "median_response_low_dose", "p_value", "figure"],
    })
    out = os.path.join(tmp, "contract_out")
    proc = run_pipeline(case, out)
    check("contract.exit0", proc.returncode == 0, proc.stderr[-300:])
    path = os.path.join(out, "result.json")
    if not check("contract.result exists", os.path.isfile(path)):
        return
    result = json.load(open(path, encoding="utf-8"))
    unresolved = result.get("output_contract_unresolved") or []
    check("contract.all resolved", not unresolved, unresolved)
    # the subset statistic must equal the median computed directly from the rows
    values = []
    with open(data, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["treatment"] == "low-dose":
                values.append(float(row["response (mg/L)"]))
    values.sort()
    n = len(values)
    mid = n // 2
    expected = values[mid] if n % 2 else (values[mid - 1] + values[mid]) / 2.0
    got = (result.get("output_contract_fields") or {}).get("median_response_low_dose")
    check("contract.subset statistic matches",
          got is not None and abs(float(got) - expected) < 1e-9, "%s vs %s" % (got, expected))
    answer = (result.get("answer") or {}).get("en") or ""
    check("contract.answer sentence", "n =" in answer and "response" in answer, answer[:80])
    check("contract.uncertainty present", isinstance(result.get("uncertainty"), dict))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="vizselftest-")
    try:
        test_statistics()
        test_dictionary_parsing(tmp)
        test_encoding_detection(tmp)
        test_smoke(tmp)
        test_awkward(tmp)
        test_contract_resolution(tmp)
        test_failure_path(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    passed = sum(1 for r in RESULTS if r["ok"])
    total = len(RESULTS)
    print("\n%d/%d assertions passed" % (passed, total))
    if args.verbose:
        for r in RESULTS:
            print("  %s %s %s" % ("ok  " if r["ok"] else "FAIL", r["name"], r["detail"] if not r["ok"] else ""))
    failed = [r for r in RESULTS if not r["ok"]]
    if failed:
        print("\nfailed:", ", ".join(r["name"] for r in failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
