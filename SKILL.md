---
name: research-figure-pipeline
description: Turn a research data table into a publication-ready figure set with code, captions and verification. Use when a case gives you data plus a question and expects figures (research data visualisation, chart selection, visual encoding, annotation, caption, journal export, 300 dpi, colour-blind safe). Trigger phrases include "make a figure from this data", "plot this dataset", "科研数据可视化", "出图", "画图", "publication figure", "compare groups and plot", "correlate and plot". Reads /input/case.json, writes /app/output/result.json plus figures, captions, plotted-value CSVs and a check report.
---

# Research figure pipeline

One command turns a data table into a figure set that a reviewer can check element by
element. The pipeline decides the chart from a published rule table, renders it without
matplotlib, records every plotted value to a CSV, verifies its own output, and writes a
structured result that carries the case's own output-contract fields.

Read this file, run the command, then resolve whatever the run could not resolve. Do not
re-plan the analysis by hand: the rule table is the plan.

## When to use

Use this skill whenever the input is a table plus a question whose answer is a figure:
group comparison, distribution, relationship, trend over time, composition, or a
correlation matrix. Typical inputs are CSV/TSV, `.xls`/`.xlsx`, JSON records or a SQLite
database. The units of work are "cases": each case has a data file, a question, and an
output contract that names the fields the result must carry.

Do **not** use it for: image processing, network figures, geographic maps (not supported
by this version), or anything that needs an interactive dashboard.

## What it produces

```
/app/output/
  result.json                     machine-readable result (contract fields + evidence)
  REPORT.md                       human-readable run report
  figures/fig1.svg                vector master (text stays selectable)
  figures/fig1.png                300 dpi raster at the requested physical width
  figures/fig1_caption.md         English + Chinese caption, and the caption's elements
  figures/fig1_data.csv           the exact values that were drawn
  data/analysis_table.csv         normalised table (nothing imputed, nothing dropped)
  data/summary_statistics.csv     per-column n, missing, mean, SD, median, quartiles
  logs/run.log                    timestamped stage log
```

Every figure appears in `result.json` with its chart type, canvas, files, caption, the
rationale for the choice, the alternatives that were rejected and why, and the checks.
`result.json` also carries `answer` (the one-sentence result in English and Chinese, built
from the computed statistics), `uncertainty` (n, missing cells, missingness, flagged
outliers, the 95 % CI, assumption checks, refused tests and caveats) and `advisories`
(every warning check, so a reader sees what was noticed without it changing the status).

## Run it

```bash
# from the skill root (where this file lives)
python3 scripts/viz_pipeline.py --case /input/case.json --out /app/output
# or, from anywhere, with the installed path - run.py resolves the package itself
python3 /skills/weekly-skill/run.py --case /input/case.json --out /app/output
```

That is the whole call. Useful flags:

| flag | meaning |
|-|-|
| `--data PATH` | override the data file the case points at |
| `--question TEXT` | supply/override the question when `case.json` has none |
| `--journal KEY` | export preset: `nature_single`, `nature_double`, `science_single`, `ieee_single`, `single_column_a4`, `report_a4_double` |
| `--width-mm`, `--height-mm`, `--dpi` | override the canvas |
| `--no-render` | plan and compute statistics, write no image |
| `--json-out PATH` | also write the run summary JSON |

Both entry points fix `sys.path` themselves, so the working directory does not matter.
If the skill is installed somewhere other than `/skills/weekly-skill`, replace that prefix
with wherever `SKILL.md` is. Exit code 0 means success or partial, 2 means the input
could not be read at all.

## If the case input is not where you expect

The runner reads `/input/case.json` by default and finds, by key name or by scanning, the
case id, the question, the data path and the output contract. When the layout differs:

1. Look at what is actually mounted: `ls -R /input` (or the directory the prompt names).
2. Pass the data explicitly: `--data /input/<file>`.
3. Pass the question if the case has no question field: `--question "..."`.

Never invent a data path, a column, or a number. If a file is unreadable, the run says so
in `result.json.status_reason` and `result.json.limitations`; relay that honestly.

## After the run: what the agent still has to do

The pipeline is deliberately not allowed to guess. Check these three things and fix them
with small, recorded steps:

1. **`result.json.output_contract_unresolved`** - fields the case asked for that no
   computed value matched. For each one, decide from the question and the data what it
   means, compute it with a short script, and add it to `result.json` under the same key.
   Record what you did in `result.json.changes` (append an entry with `step`, `action`,
   `field`, `method`). If a field genuinely cannot be computed from the given data, leave
   it `null` and say why in `result.json.limitations`; a wrong number is worse than an
   honest null.
   Before doing that by hand, check whether the resolver already handled it: a field that
   names a statistic *and* a group level (`median_strength_28_day`) resolves to that
   subset's statistic, and `answer`/`result`/`conclusion` resolve to the one-sentence
   answer. `result.json.output_contract.resolutions[].method` says how each field was
   filled, including the filter and n used for a subset.
2. **`result.json.checks.summary.fail`** - a failed check means the figure does not meet
   its own stated contract. Read `checks.results` for the failing id, then fix the cause
   (usually a canvas too small for the labels, or a caption missing the unit) and rerun.
   Never delete a check to make the run look clean.
3. **`result.json.status`** - warnings are listed under `result.json.advisories` and do not
   make a run `partial`: `partial` means an output is actually incomplete (no figure, a
   failed check, or an output-contract field that could not be resolved). Do not relabel a
   `partial` run `success`; do not hide advisories either.

Then read `figures/fig1_caption.md`. The caption is generated from computed values, so if
you changed an analysis, the caption must be regenerated by rerunning rather than edited
by hand.

## The rules the pipeline follows (why you can trust the output)

- **Chart choice is a lookup, not a preference.** `config/chart_rules.json` maps
  (data shape x question intent) to a chart, names the encodings, and states why the
  obvious alternatives were rejected. The chosen rule id is written into the figure's
  rationale.
- **Colour is never the only channel.** Every series also carries a hatch (fills) or a
  marker shape and dash pattern (lines), so the figure survives grayscale printing. The
  palette is Okabe-Ito; `checks.results` records the minimum luminance gap and the minimum
  colour-vision-deficiency delta-E that were actually measured.
- **Every mark is traceable.** `figures/figN_data.csv` holds exactly the values that were
  drawn, and `data.marks_match_source` compares the drawn summaries with the recomputed
  statistics.
- **Statistics report their own method.** The test name, statistic, degrees of freedom,
  p-value, effect size and any multiple-comparison correction are computed once and copied
  into both `result.json` and the caption. Nothing is labelled "ANOVA" unless an ANOVA ran.
- **Missing, duplicate and outlier values are reported, never silently fixed.** Missing
  values are excluded pairwise and never imputed; duplicate rows are counted and kept;
  Tukey outliers are flagged and kept.
- **The export is checked, not asserted.** The PNG header is parsed for its pixel size and
  its dpi, and the SVG is parsed for its physical size, its font sizes and whether its
  text is real text.
- **Deterministic.** No unseeded randomness: strip jitter is a function of the row index
  and permutation tests use fixed seeds. Two runs on the same input produce identical
  figure bytes.

## Failure handling

| situation | the run does | what you do |
|-|-|-|
| data file unreadable | `status: failed`, reason and hint in `limitations`, exit 2 | fix the path with `--data`; do not fabricate a table |
| no numeric column | `status: partial`, no figure, decision recorded | report that the table has no measurable variable |
| a group has n < 3 | the test is refused and a permutation or "insufficient" note is recorded | keep the note; do not report a t-test |
| Pillow missing | SVG is written, `limitations` says the raster failed | deliver the SVG and say the raster is missing |
| no CJK font | CJK text is drawn with the ASCII gloss and the font problem is recorded | say so rather than shipping tofu boxes |
| contract field unresolved | left `null`, listed in `output_contract_unresolved` | resolve it explicitly or declare it unresolvable |

## Verification you can run yourself

```bash
python3 scripts/selftest.py                 # synthetic cases: wide, long, missing, CJK, determinism
python3 scripts/viz_pipeline.py --case examples/synthetic/case_smoke.json --out /tmp/smoke
```

`selftest.py` asserts the properties this skill claims: identical bytes across two runs,
every plotted value present in the figure-data CSV, checks passing on the canonical cases,
and graceful failure on a malformed input.

## Files

| path | what it is |
|-|-|
| `SKILL.md` | this file |
| `README.md` | one-page quick start and file map |
| `SUBMISSION.md` | problem, solution and evidence for the challenge submission |
| `config/chart_rules.json` | the chart-selection rule table (edit here to change behaviour) |
| `config/palette.json` | colour-vision-deficiency safe palette and thresholds |
| `config/journal_specs.json` | export presets (column widths, dpi, font floors) |
| `scripts/viz_pipeline.py` | entry point |
| `scripts/charts.py` | layout and marks |
| `scripts/canvas.py` | vector/raster back ends |
| `scripts/select.py` | rule lookup and figure planning |
| `scripts/profile.py` | column typing and role detection |
| `scripts/statsx.py` | statistics without SciPy |
| `scripts/checks.py` | the verification suite |
| `scripts/caption.py` | caption generation |
| `scripts/report.py` | result assembly and output-contract resolution |
| `scripts/loader.py`, `scripts/xlsread.py`, `scripts/caseio.py` | input handling |
| `scripts/manifest.py` | package inventory, and the check that the file-count and size limits hold |
| `references/` | method notes: workflow, chart selection, encoding, captions, export, schema, troubleshooting, fonts, self-check, limits |
| `examples/synthetic/` | runnable examples plus a naive baseline for comparison |
| `templates/` | blank case skeleton and caption template |
