# Research figure pipeline — quick start

Turns a research data table plus a question into a publication figure set with code,
captions, plotted-value CSVs and a verification report. No matplotlib, no SciPy, no
network.

## 30-second version

```bash
python3 scripts/viz_pipeline.py --case /input/case.json --out /app/output   # from the skill root
python3 /skills/weekly-skill/run.py --case /input/case.json --out /app/output  # from anywhere
cat /app/output/result.json | head -40
ls /app/output/figures/
```

Then resolve anything the run could not resolve:

```bash
python3 - <<'PY'
import json
r = json.load(open('/app/output/result.json'))
print('status:', r['status'], r['status_reason'])
print('unresolved contract fields:', r['output_contract_unresolved'])
print('failed checks:', r['checks']['summary']['failed_ids'])
PY
```

## What lands in the output directory

```
result.json                  contract fields + full evidence tree
REPORT.md                    readable run report (input, profile, decisions, stats, checks)
figures/fig1.svg             vector master
figures/fig1.png             300 dpi raster at the declared physical width
figures/fig1_caption.md      English caption, Chinese caption, caption elements
figures/fig1_data.csv        the exact values that were drawn
data/analysis_table.csv      normalised table (nothing imputed, nothing dropped)
data/summary_statistics.csv  per-column n, missing, mean, SD, median, quartiles
logs/run.log                 timestamped stage log
```

## Try it without any case input

```bash
python3 examples/synthetic/make_data.py
python3 scripts/viz_pipeline.py --case examples/synthetic/case_smoke.json --out /tmp/smoke
python3 scripts/viz_pipeline.py --case examples/synthetic/case_long.json  --out /tmp/long   # Chinese headers, missing values, n=2 group
python3 examples/synthetic/compare.py                                                      # baseline vs skill, measured
python3 scripts/selftest.py                                                                # asserts the claimed properties
```

## File map

| path | contents |
|-|-|
| `SKILL.md` | the operating instructions an agent follows |
| `SUBMISSION.md` | problem, solution, measured evidence, limits |
| `config/chart_rules.json` | chart selection rules with the rejection reasons |
| `config/palette.json` | Okabe-Ito palette, hatches, thresholds |
| `config/journal_specs.json` | export presets (width, dpi, font floors) |
| `scripts/viz_pipeline.py` | entry point and orchestration |
| `scripts/caseio.py` | case.json discovery (id, question, data, output contract) |
| `scripts/loader.py` | CSV/TSV/JSON/SQLite loading, delimiter and header detection, `.names` dictionaries |
| `scripts/xlsread.py` | built-in XLSX and BIFF8 `.xls` readers |
| `scripts/profile.py` | column typing, roles, primary measure and grouping selection |
| `scripts/select.py` | rule lookup, figure planning, statistics for each plan |
| `scripts/charts.py` | layout, axes, marks, legend, colour bar |
| `scripts/canvas.py` | scene graph with SVG and Pillow back ends |
| `scripts/statsx.py` | statistics and tests without SciPy |
| `scripts/checks.py` | traceability, palette, typography, export and caption checks |
| `scripts/caption.py` | bilingual caption generation |
| `scripts/report.py` | output-contract resolution and result assembly |
| `scripts/selftest.py` | self-verification suite |
| `scripts/manifest.py` | package inventory (sha256 per file) and the 50-file / 2 MB limit check |
| `references/` | method notes (workflow, chart selection, encoding, captions, export, schema, troubleshooting, fonts, limits) |
| `examples/synthetic/` | runnable examples, a naive baseline, the measured comparison |
| `templates/` | blank case skeleton and caption template |

## Requirements

Python 3.9+ and numpy. `pandas` is used when present but is not required. Pillow is
needed for PNG output; without it the pipeline still writes the vector SVG and says so in
`result.json.limitations`.
