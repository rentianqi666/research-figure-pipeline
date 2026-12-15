#!/usr/bin/env python3
"""Entry point: one command turns a case input into a publication figure set.

    python3 scripts/viz_pipeline.py --case /input/case.json --out /app/output

Design rules, in order of priority:
1. Never invent a number or a file. If a step cannot be done, the result says so.
2. Every plotted value is also written to a CSV, so the figure can be checked against
   the data without rerunning anything.
3. The same input produces the same figure bytes; all randomness is seeded and all
   jitter is a deterministic function of the row index.
4. Fail soft on presentation, fail loud on data: a missing font still yields a figure,
   but an unreadable input yields status="failed" with the reason.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import os
import platform
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from scripts import (  # noqa: E402
    caption as caption_mod,
    caseio,
    charts,
    checks as checks_mod,
    common,
    loader,
    profile as prof_mod,
    report as report_mod,
    select as select_mod,
    statsx,
)

PIPELINE_VERSION = report_mod.PIPELINE_VERSION


# --------------------------------------------------------------------- helpers


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="Build a publication figure set from a case input.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Exit codes: 0 ok or partial, 2 the input could not be read at all.",
    )
    ap.add_argument("--case", default="/input/case.json", help="path to case.json (or its directory)")
    ap.add_argument("--out", default="/app/output", help="output directory")
    ap.add_argument("--data", default=None, help="override the data file the case points at")
    ap.add_argument("--question", default=None, help="override or supply the question text")
    ap.add_argument("--case-id", default=None, help="override the case id")
    ap.add_argument("--journal", default=None, help="export preset key from config/journal_specs.json")
    ap.add_argument("--width-mm", type=float, default=None, help="canvas width override")
    ap.add_argument("--height-mm", type=float, default=None, help="canvas height override")
    ap.add_argument("--dpi", type=int, default=None, help="raster dpi override")
    ap.add_argument("--no-render", action="store_true", help="plan and compute statistics only")
    ap.add_argument("--quiet", action="store_true", help="suppress progress lines on stderr")
    ap.add_argument("--json-out", default=None, help="also write the summary JSON here")
    return ap.parse_args(argv)


class Ctx:
    def __init__(self, args):
        self.args = args
        self.out = os.path.abspath(args.out)
        self.dirs = {
            "figures": os.path.join(self.out, "figures"),
            "data": os.path.join(self.out, "data"),
            "logs": os.path.join(self.out, "logs"),
        }
        for d in self.dirs.values():
            os.makedirs(d, exist_ok=True)
        self.log = common.RunLog(os.path.join(self.dirs["logs"], "run.log"))
        self.changes = []
        self.limitations = []

    def say(self, stage, message, **fields):
        line = self.log(stage, message, **fields)
        if not self.args.quiet:
            print(line, file=sys.stderr)


# --------------------------------------------------------------------- stages


def stage_environment(ctx):
    info = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "machine": platform.machine(),
        "numpy": _version("numpy"),
        "pandas": _version("pandas"),
        "pillow": _version("PIL"),
        "pipeline_version": PIPELINE_VERSION,
    }
    ctx.say("environment", "runtime detected", **info)
    return info


def _version(module):
    try:
        mod = __import__(module)
        return getattr(mod, "__version__", "unknown")
    except Exception:  # noqa: BLE001
        return None


def stage_case(ctx):
    args = ctx.args
    case = caseio.load_case(args.case, extra_roots=(os.getcwd(),))
    if args.question:
        case["question"] = args.question
        case["notes"].append("question overridden on the command line")
    if args.case_id:
        case["case_id"] = args.case_id
    if args.data:
        case["data_paths"] = [os.path.abspath(args.data)] + [p for p in case["data_paths"]
                                                             if os.path.abspath(args.data) != p]
        case["data_resolution"].insert(0, {"declared": args.data, "resolved": os.path.abspath(args.data),
                                           "from_key": "command line --data"})
    ctx.say("case", "case read", case_id=case.get("case_id"), case_path=case.get("case_path"),
            n_data_paths=len(case.get("data_paths") or []),
            has_contract=case.get("output_contract") is not None,
            notes=case.get("notes"))
    return case


def stage_load(ctx, case):
    if not case.get("data_paths"):
        raise loader.LoadError(
            "case.json declared no readable data file, and no data file was found beside it",
            hint="pass --data PATH explicitly, or check that the case input was mounted",
        )
    errors = []
    for path in case["data_paths"]:
        try:
            frame, prov = loader.load_table(path)
            if len(frame) == 0:
                errors.append("%s: zero rows" % path)
                continue
            ctx.say("load", "table loaded", path=path, rows=len(frame),
                    columns=loader.frame_columns(frame)[:12],
                    format=prov.get("format"), header=prov.get("header_present"))
            ctx.changes.append({"step": "load", "action": "read table",
                                "path": path, "rows": len(frame),
                                "format": prov.get("format"), "sha256": prov.get("sha256")})
            return frame, prov
        except loader.LoadError as exc:
            errors.append("%s: %s" % (path, exc))
            ctx.say("load", "load failed", path=path, error=str(exc), hint=exc.hint)
        except Exception as exc:  # noqa: BLE001
            errors.append("%s: %r" % (path, exc))
    raise loader.LoadError("no candidate data file could be read: " + " | ".join(errors),
                           hint="inspect the input directory and pass --data")


def stage_profile(ctx, frame, prov):
    prof = prof_mod.profile_table(frame, prov)
    ctx.say("profile", "table profiled", rows=prof["n_rows"], columns=prof["n_columns"],
            layout=(prof.get("shape") or {}).get("layout"),
            numeric=len(prof["numeric_columns"]),
            categorical=len(prof["categorical_columns"]),
            duplicates=prof["duplicate_rows"],
            missing=sum(c["n_missing"] for c in prof["columns"]))
    if prof["duplicate_rows"]:
        ctx.changes.append({"step": "profile", "action": "duplicates retained",
                            "n": prof["duplicate_rows"],
                            "rule": "exact duplicate rows are reported and kept; removal is the author's decision"})
    for col in prof["columns"]:
        if col["n_missing"]:
            ctx.changes.append({"step": "profile", "action": "missing values found",
                                "column": col["name"], "n_missing": col["n_missing"],
                                "rule": "excluded pairwise, never imputed"})
    return prof


def stage_plan(ctx, prof, frame, question):
    plan = select_mod.plan_figures(prof, frame, question, options={"journal": ctx.args.journal})
    ctx.say("plan", "figures planned", n=len(plan["figures"]),
            intent=plan.get("intent"),
            charts=[f["chart_type"] for f in plan["figures"]])
    for fig in plan["figures"]:
        if ctx.args.width_mm:
            fig["canvas"]["width_mm"] = ctx.args.width_mm
        if ctx.args.height_mm:
            fig["canvas"]["height_mm"] = ctx.args.height_mm
        if ctx.args.dpi:
            fig["canvas"]["dpi"] = ctx.args.dpi
    return plan


def stage_render(ctx, plan, prof, case, prov):
    outputs = []
    analyses = []
    for fig in plan["figures"]:
        spec_meta = select_mod.load_spec(ctx.args.journal)
        if ctx.args.dpi:
            spec_meta["dpi"] = ctx.args.dpi
        scene = charts.build_scene(fig, log=ctx.say)
        files = {"all": []}
        stem = fig["figure_id"]
        fdir = ctx.dirs["figures"]
        svg_path = os.path.join(fdir, stem + ".svg")
        common.write_text(svg_path, scene.to_svg())
        files["svg"] = svg_path
        files["all"].append(os.path.relpath(svg_path, ctx.out))
        png_path = os.path.join(fdir, stem + ".png")
        if not ctx.args.no_render:
            try:
                png_bytes = scene.to_png_bytes()
                with open(png_path, "wb") as fh:
                    fh.write(png_bytes)
                files["png"] = png_path
                files["all"].append(os.path.relpath(png_path, ctx.out))
                ctx.say("render", "png written", path=png_path, bytes=len(png_bytes))
            except Exception as exc:  # noqa: BLE001
                ctx.say("render", "png failed", path=png_path, error=repr(exc))
                ctx.limitations.append("PNG rasterisation failed (%r); the vector SVG is still valid." % (exc,))
        pdf_path = os.path.join(fdir, stem + ".pdf")
        used = canvas_pdf(svg_path, pdf_path)
        if used:
            files["pdf"] = pdf_path
            files["all"].append(os.path.relpath(pdf_path, ctx.out))
            ctx.say("render", "pdf written by converter", tool=used, path=pdf_path)
        # figure data (the plotted values) and checks
        data_path = os.path.join(fdir, stem + "_data.csv")
        _write_figure_data(data_path, fig)
        cap = caption_mod.build_caption(
            fig, _analysis_for(fig, plan), prof,
            export={"formats": ["svg"] + (["png"] if "png" in files else []) + (["pdf"] if "pdf" in files else []),
                    "dpi": fig["canvas"].get("dpi"), "width_mm": fig["canvas"].get("width_mm"),
                    "spec_label": fig["canvas"].get("spec_label"), "spec_key": fig["canvas"].get("spec_key")},
            case_id=case.get("case_id"),
            source_name=os.path.basename(prov.get("path") or ""),
        )
        cap_path = os.path.join(fdir, stem + "_caption.md")
        common.write_text(cap_path,
                          "# %s caption\n\n## English\n\n%s\n\n## 中文\n\n%s\n\n## Elements\n\n%s\n" % (
                              stem, cap["en"], cap["zh"],
                              json.dumps(cap["elements"], indent=2, ensure_ascii=False, default=str)))
        files["caption"] = cap_path
        files["caption_text"] = cap["en"]
        files["all"].append(os.path.relpath(cap_path, ctx.out))
        files["data"] = data_path
        files["data_file"] = os.path.relpath(data_path, ctx.out)
        files["all"].append(os.path.relpath(data_path, ctx.out))
        # per-figure checks
        fig_checks = []
        fig_checks += checks_mod.check_typography(scene, spec_meta)
        fig_checks += checks_mod.check_traceability(fig, _analysis_for(fig, plan))
        colours = [c.get("color") for c in (fig.get("groups") or [])]
        colours += [s.get("color") for s in (fig.get("series") or [])]
        colours += [b.get("color") for b in (fig.get("bars") or [])]
        colours += [e.get("color") for e in ((fig.get("legend") or {}).get("entries") or [])]
        redundant = [c.get("hatch") for c in (fig.get("groups") or [])]
        redundant += [b.get("hatch") for b in (fig.get("bars") or [])]
        redundant += [e.get("hatch") or e.get("marker") or e.get("linestyle")
                      for e in ((fig.get("legend") or {}).get("entries") or [])]
        colours = [c for c in colours if c]
        redundant = [r for r in redundant if r]
        palette_cfg = (select_mod.load_config("palette.json", {}) or {}).get("thresholds")
        if colours:
            fig_checks += checks_mod.check_palette_colours(list(dict.fromkeys(colours)), palette_cfg,
                                                           redundant=redundant)
        fig_checks += checks_mod.check_caption(cap["en"], fig)
        if "png" in files:
            fig_checks += checks_mod.check_png(png_path, fig["canvas"]["dpi"],
                                               fig["canvas"]["width_mm"], fig["canvas"]["height_mm"])
        fig_checks += checks_mod.check_svg(svg_path, fig["canvas"]["width_mm"], fig["canvas"]["height_mm"],
                                           spec_meta.get("min_font_pt", 6.0))
        outputs.append({
            "figure_id": fig["figure_id"],
            "panel_label": fig.get("panel_label"),
            "chart_type": fig["chart_type"],
            "canvas": {k: fig["canvas"].get(k) for k in ("width_mm", "height_mm", "dpi", "spec_label")},
            "files": files,
            "caption": cap,
            "rationale": fig.get("rationale"),
            "rejected": fig.get("rejected"),
            "data_used": fig.get("data_used"),
            "drawn": _compact_drawn(fig),
            "checks": checks_mod.summarise(fig_checks),
            # private, not serialised
            "_checks": fig_checks,
            "data_file": files["data_file"],
        })
    for a in plan.get("analyses") or []:
        analyses.append(a)
    for fig in plan["figures"]:
        if fig.get("_analysis"):
            analyses.append(fig["_analysis"])
    return outputs, analyses


def canvas_pdf(svg_path, pdf_path):
    from scripts import canvas as canvas_mod
    return canvas_mod.write_pdf_from_svg(svg_path, pdf_path)


def _analysis_for(fig, plan):
    kind = fig.get("chart_type")
    for a in plan.get("analyses") or []:
        if not a:
            continue
        if kind in ("box_strip", "horizontal_bar_sorted") and a.get("kind") == "group_comparison":
            return a
        if kind == "histogram" and a.get("kind") == "distribution":
            return a
        if kind in ("scatter_fit", "scatter_fit_faceted") and a.get("kind") == "relationship":
            return a
        if kind == "line_time" and a.get("kind") == "trend":
            return a
        if kind == "stacked_bar_100" and a.get("kind") == "composition":
            return a
    return fig.get("_analysis")


def _compact_drawn(fig):
    drawn = fig.get("_drawn") or {}
    out = {}
    for key, value in drawn.items():
        if isinstance(value, list) and value and isinstance(value[0], dict):
            out[key] = value[:40]
            if len(value) > 40:
                out[key + "_truncated"] = len(value)
        else:
            out[key] = value
    return out


def _write_figure_data(path, fig):
    chart = fig.get("chart_type")
    drawn = fig.get("_drawn") or {}
    rows = []
    header = []
    if chart == "box_strip":
        header = ["group", "value", "is_tukey_outlier"]
        for grp in fig.get("groups") or []:
            for value, is_out in grp.get("points") or []:
                rows.append([grp.get("label"), value, int(bool(is_out))])
        if not rows:
            header = ["group", "n", "median", "q1", "q3", "whisker_lo", "whisker_hi"]
            for grp in fig.get("groups") or []:
                st = grp.get("stats") or {}
                rows.append([grp.get("label"), st.get("n"), st.get("median"), st.get("q1"),
                             st.get("q3"), st.get("lo"), st.get("hi")])
    elif chart == "histogram":
        header = ["bin_lo", "bin_hi", "count"]
        for layer in fig.get("layers") or []:
            if layer.get("kind") == "hist":
                edges, counts = layer["edges"], layer["counts"]
                for i, c in enumerate(counts):
                    rows.append([edges[i], edges[i + 1], c])
    elif chart == "scatter_fit":
        header = ["x", "y"]
        for s in fig.get("series") or []:
            for xv, yv in zip(s.get("x") or [], s.get("y") or []):
                rows.append([xv, yv])
    elif chart in ("horizontal_bar_sorted", "bar_counts"):
        header = ["label", "value", "error"]
        for b in fig.get("bars") or []:
            rows.append([b.get("label"), b.get("value"), b.get("error")])
    elif chart == "heatmap":
        labels = fig.get("matrix_labels") or []
        header = ["variable"] + labels
        for lab, row in zip(labels, fig.get("matrix") or []):
            rows.append([lab] + list(row))
    elif chart == "line_time":
        header = ["segment", "x_seconds", "value", "timestamp"]
        for si, s in enumerate(fig.get("series") or []):
            for seg_i, seg in enumerate(s.get("segments") or []):
                for pt in seg:
                    rows.append([seg_i, pt.get("x"), pt.get("y"), pt.get("t")])
    elif chart == "stacked_bar_100":
        header = ["component", "share_percent", "absolute"]
        for st in fig.get("stacks") or []:
            for comp in st.get("components") or []:
                rows.append([comp.get("label"), comp.get("value"), comp.get("absolute")])
    else:
        header = ["figure_id", "drawn_keys"]
        rows.append([fig.get("figure_id"), ",".join(sorted(drawn.keys()))])
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    for r in rows:
        writer.writerow(["" if v is None else v for v in r])
    common.write_text(path, buf.getvalue())


def stage_exports(ctx, frame, prof):
    """Write the normalised analysis table and the summary statistics."""
    cols = loader.frame_columns(frame)
    records = loader.frame_records(frame)
    path = os.path.join(ctx.dirs["data"], "analysis_table.csv")
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["row_id"] + cols)
    for i, rec in enumerate(records, start=1):
        writer.writerow([i] + ["" if rec.get(c) is None else rec.get(c) for c in cols])
    common.write_text(path, buf.getvalue())
    summary_rows = select_mod.summarise_table(prof, frame)
    spath = os.path.join(ctx.dirs["data"], "summary_statistics.csv")
    buf2 = io.StringIO()
    writer2 = csv.DictWriter(buf2, fieldnames=list(summary_rows[0].keys()) if summary_rows else ["column"],
                             lineterminator="\n")
    writer2.writeheader()
    for row in summary_rows:
        writer2.writerow({k: ("" if v is None else v) for k, v in row.items()})
    common.write_text(spath, buf2.getvalue())
    ctx.say("exports", "data written", table=path, summary=spath, n_rows=len(records))
    ctx.changes.append({"step": "export", "action": "normalised analysis table written",
                        "path": os.path.relpath(path, ctx.out), "rows": len(records),
                        "rule": "types normalised, row order preserved, nothing imputed or dropped"})
    return {"analysis_table": path, "summary_statistics": spath}, summary_rows


# ----------------------------------------------------------------------- main


def main(argv=None):
    args = parse_args(argv)
    ctx = Ctx(args)
    started = dt.datetime.now(dt.timezone.utc)
    env = stage_environment(ctx)
    status = "success"
    reason = None
    case = {}
    frame = None
    prov = {}
    prof = {}
    plan = {"figures": [], "decisions": [], "analyses": []}
    figures_out = []
    analyses = []
    contract_info = {"fields": [], "values": {}, "resolutions": [], "n_fields": 0, "n_resolved": 0}
    summary_rows = []
    data_artifacts = {}
    try:
        case = stage_case(ctx)
        frame, prov = stage_load(ctx, case)
        prof = stage_profile(ctx, frame, prov)
        if ctx.args.no_render:
            plan = stage_plan(ctx, prof, frame, case.get("question"))
            ctx.limitations.append("--no-render: statistics and the figure plan were produced, no image was written.")
        else:
            plan = stage_plan(ctx, prof, frame, case.get("question"))
            figures_out, analyses = stage_render(ctx, plan, prof, case, prov)
        data_artifacts, summary_rows = stage_exports(ctx, frame, prof)
    except loader.LoadError as exc:
        status, reason = "failed", str(exc)
        ctx.say("error", "input could not be used", error=str(exc), hint=getattr(exc, "hint", None))
        ctx.limitations.append(str(exc))
    except Exception as exc:  # noqa: BLE001
        status, reason = "failed", "unhandled error: %r" % (exc,)
        ctx.say("error", "unhandled", error=repr(exc), trace=traceback.format_exc()[-2000:])
        ctx.limitations.append("Unhandled error: %r" % (exc,))

    answer_payload = report_mod.answer_text(analyses, prof) if prof else {"en": None, "zh": None}

    # global checks
    all_checks = []
    for f in figures_out:
        all_checks.extend(f.get("_checks") or [])
    if prof:
        all_checks.extend(checks_mod.check_data_integrity(prof, analyses))
    checks_payload = {"results": all_checks, "summary": checks_mod.summarise(all_checks)}

    # output contract
    if case.get("output_contract") is not None:
        fields = caseio.contract_fields(case["output_contract"])
        ctx.say("contract", "contract fields found", n=len(fields),
                fields=[f["field"] for f in fields][:20])
        values, resolutions = report_mod.resolve_contract(fields, {
            "profile": prof or {"columns": []},
            "analyses": analyses,
            "figures": figures_out,
            "summary_rows": summary_rows,
            "provenance": prov,
            "case_id": case.get("case_id"),
            "status": status,
            "answer": answer_payload,
            "frame": frame,
        })
        contract_info = {
            "source": case.get("contract_source"),
            "raw": case.get("output_contract"),
            "fields": fields,
            "values": values,
            "resolutions": resolutions,
            "n_fields": len(fields),
            "n_resolved": sum(1 for r in resolutions if r["resolved"]),
            "unresolved": [r["field"] for r in resolutions if not r["resolved"]],
        }

    # Status semantics. A warning is an advisory: the figure was produced, it passed every
    # hard check, and the warning says something true about the data that the reader should
    # know (duplicate rows kept, missing cells, a group too small to test). `partial` is
    # reserved for an output that is actually incomplete: no figure, a failed check, or a
    # contract field nothing could be computed for. Advisories are listed either way.
    advisories = []
    for f in figures_out:
        for c in f.get("_checks") or []:
            if c["status"] == checks_mod.WARN:
                advisories.append({"id": c["id"], "dimension": c["dimension"],
                                   "message": c["message"], "value": c.get("value"),
                                   "threshold": c.get("threshold"), "figure": f.get("figure_id")})
    for c in all_checks:
        if c["status"] == checks_mod.WARN and c["id"].startswith("data.") and not any(
                a["id"] == c["id"] for a in advisories):
            advisories.append({"id": c["id"], "dimension": c["dimension"],
                               "message": c["message"], "value": c.get("value"),
                               "threshold": c.get("threshold"), "figure": None})
    if status == "success":
        failing = [c for c in all_checks if c["status"] == checks_mod.FAIL]
        if not figures_out and not ctx.args.no_render:
            status, reason = "partial", "no figure could be planned from this table"
        elif failing:
            status, reason = "partial", "%d check(s) failed: %s" % (
                len(failing), ", ".join(sorted({c["id"] for c in failing})))
        elif contract_info.get("unresolved"):
            status, reason = "partial", "%d output-contract field(s) could not be resolved: %s" % (
                len(contract_info["unresolved"]), ", ".join(contract_info["unresolved"][:6]))

    generated = started.isoformat().replace("+00:00", "Z")
    run_meta = {
        "generated_at_utc": generated,
        "wall_time_s": round((dt.datetime.now(dt.timezone.utc) - started).total_seconds(), 3),
        "status": status,
        "status_reason": reason,
        "environment": env,
        "run_log": os.path.relpath(os.path.join(ctx.dirs["logs"], "run.log"), ctx.out),
        "code_files": [os.path.relpath(os.path.join(_HERE, n), os.path.dirname(_HERE))
                       for n in sorted(os.listdir(_HERE)) if n.endswith(".py")],
        "changes": ctx.changes,
        "limitations": ctx.limitations,
        "advisories": advisories,
        "answer": answer_payload,
        "uncertainty": report_mod.uncertainty_block(prof, analyses),
        "artifacts": {},
        "argv": sys.argv[1:],
    }
    result = report_mod.build_result(case, prov, prof, plan, figures_out, analyses, checks_payload,
                                     contract_info, run_meta, ctx.out)
    # flatten the resolved contract fields into the top level, as the contract asks
    for field, value in (contract_info.get("values") or {}).items():
        if field not in result:
            result[field] = value
    result["output_contract_fields"] = contract_info.get("values")
    result["output_contract_unresolved"] = contract_info.get("unresolved")

    artifacts = {
        "result_json": "result.json",
        "report_md": "REPORT.md",
        "run_log": run_meta["run_log"],
    }
    artifacts.update({k: os.path.relpath(v, ctx.out) for k, v in data_artifacts.items()})
    for f in figures_out:
        for rel in f["files"]["all"]:
            artifacts[rel] = rel
    run_meta["artifacts"] = artifacts
    result["run"] = run_meta
    result["artifacts"] = artifacts

    result_path = os.path.join(ctx.out, "result.json")
    report_mod.write_result_json(result_path, result)
    try:
        common.write_text(os.path.join(ctx.out, "REPORT.md"), report_mod.report_md(result))
    except Exception as exc:  # noqa: BLE001
        # the machine result is authoritative; a report-rendering bug must not turn a
        # completed run into a crash, but it must be visible
        ctx.limitations.append("REPORT.md could not be rendered: %r" % (exc,))
        common.write_text(os.path.join(ctx.out, "REPORT.md"),
                          "# Report unavailable\n\nresult.json is authoritative. Rendering "
                          "failed with: %r\n" % (exc,))
    ctx.say("done", "result written", path=result_path, status=status, figures=len(figures_out),
            checks=checks_payload["summary"])

    summary = {
        "status": status,
        "status_reason": reason,
        "case_id": case.get("case_id"),
        "output_dir": ctx.out,
        "result_json": result_path,
        "n_figures": len(figures_out),
        "figures": [{"id": f["figure_id"], "chart": f["chart_type"], "files": f["files"]["all"]}
                    for f in figures_out],
        "n_rows": prof.get("n_rows"),
        "n_columns": prof.get("n_columns"),
        "checks": checks_payload["summary"],
        "contract": {"n_fields": contract_info.get("n_fields"),
                     "n_resolved": contract_info.get("n_resolved"),
                     "unresolved": contract_info.get("unresolved")},
        "limitations": ctx.limitations,
    }
    if args.json_out:
        common.write_json(args.json_out, summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False, default=str))
    return 0 if status in ("success", "partial") else 2


if __name__ == "__main__":
    sys.exit(main())
