# Workflow — what happens between the input file and the figure

The pipeline is nine stages. Each writes to `logs/run.log` with a timestamp, so a reviewer
can see the order of events and where a run stopped.

## 0. Environment

Records Python, platform, numpy/pandas/Pillow versions. These go into
`result.json.run.environment`. If a later run produces a different figure, this block is
the first thing to compare.

## 1. Case

`scripts/caseio.py` reads `case.json` and finds, by published key names and then by walking
the structure:

- `case_id` — the identifier the result must echo;
- `question` — drives intent detection; may be absent;
- data path(s) — resolved against the case directory, then `/input`, then the scan of the
  input directory (largest data-looking file wins, and that decision is recorded);
- `output_contract` — the field list the result must carry;
- export hints — journal, width, dpi.

Every resolved path is recorded with the key it came from, so nothing is "somewhere under
/input" without a trace.

## 2. Load

`scripts/loader.py` picks a reader by extension first, then by sniffing the first bytes
(ZIP → XLSX, `SQLite format 3` → SQLite, `{`/`[` → JSON, otherwise delimited text). For
delimited text it decides encoding (BOM → UTF-8 → GB18030 → Big5 → Latin-1), delimiter
(comma/tab/semicolon/pipe/whitespace, scored by how constant the count is across lines) and
whether the first row is a header (mostly-text row over a mostly-numeric body).

A sibling `.names`/`.readme` data dictionary is parsed for column names; the parser looks
for the longest contiguous numbered run of indented entries, which works for both iris
("1. sepal length in cm") and wine ("\t1) Alcohol"). When the dictionary lists one fewer
name than the table has columns, the leading column is treated as an unlisted
class/identifier and the names are applied from the second column — recorded explicitly in
`inputs.dictionary`.

## 3. Profile

`scripts/profile.py` types every column **from its values**, using the name only to break
ties and to recover units:

| kind | test |
|-|-|
| `numeric` | ≥98 % parse as finite numbers and >12 distinct values |
| `categorical` | ≤12 distinct values (or a class-like name with few numeric levels) |
| `datetime` | ≥90 % of a sample parse with a known date format |
| `text` | free text |
| `empty` | no non-missing value |

Each decision carries an `evidence` string. Units are recovered from ASCII or full-width
brackets ("MPa", "℃", "(kg in a m^3 mixture)" → kg/m3) and from a trailing token.

## 4. Plan

`scripts/select.py` detects the question's intent from bilingual keyword sets, picks the
primary measure (outcome-like name first, then a column named in the question, then the
largest spread), picks a grouping column (a categorical column, or a low-cardinality
numeric column treated as an ordered grouping), then looks the combination up in
`config/chart_rules.json`. The plan carries the rule's rationale and the rejected
alternatives.

## 5. Statistics

Computed once, in `scripts/statsx.py`, during planning — the same numbers are written to
`result.json` and used to build the caption, so the two can never disagree. Tests pick
themselves: Welch t for two groups, one-way ANOVA plus Holm-corrected pairwise comparisons
for more, permutation tests when a group has fewer than three observations or zero
variance, and a recorded "insufficient" verdict when a test cannot honestly be run.

## 6. Render

`scripts/charts.py` builds a scene in points: margins are computed from measured text, ticks
come from a 1/2/5×10^k generator, marks are drawn into a `canvas.Scene`. `canvas.py` writes
that scene twice — as SVG (text stays text) and as a 300 dpi PNG through Pillow. A PDF is
produced only if a converter is installed.

## 7. Verify

`scripts/checks.py` inspects the artefacts rather than trusting the code path: the drawn
values against recomputed statistics, series colours for grayscale and colour-vision
separation, every text element for the minimum font size, the PNG header for pixel size and
dpi, the SVG for physical size and real text elements, and the caption for the elements it
must contain. Failures are recorded, never suppressed.

## 8. Contract

`scripts/report.py` resolves each output-contract field against computed values — exact
name match, then a distinctive-word match against column headers plus a statistic alias,
and finally the summary table. Anything unresolved is left `null` and listed. The resolved
values are flattened onto the top level of `result.json` **and** kept under
`output_contract`, so either shape a verifier expects will find them.

## 9. Result

`result.json` and `REPORT.md` are written from one in-memory document, so the human report
cannot drift from the machine result.
