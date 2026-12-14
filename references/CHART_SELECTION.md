# Chart selection

The pipeline does not "choose a chart". It detects an intent and a data shape, then looks up
a rule in `config/chart_rules.json`. The rule supplies the chart, the encodings, and — this
is the part reviewers can check — the alternatives it rejects and why.

## Intent detection

Keyword sets in `config/chart_rules.json` (English and Chinese) score the question text:
`distribution`, `comparison`, `relationship`, `trend`, `composition`. The highest-scoring
intent wins; if nothing matches, the table's own shape decides. The detected intent, the
keywords that fired and the score are written to `result.json.decisions`.

## The rules

| id | shape | intent | chart | why this and not the obvious alternative |
|-|-|-|-|-|
| R01 | 1 measure, no group | distribution | histogram, with median and mean marked | A pie would encode a continuous variable as angles of arbitrary bins; a mean bar would discard the spread that is the question |
| R02 | 1 measure × 1 group, 2–8 levels | comparison | box + jittered strip | A bar with error bars hides the distribution behind two numbers and can show a difference the spread does not support |
| R03 | 1 measure × 1 group, 9–12 levels | comparison | horizontal sorted bar, half-IQR error | Long category labels collide at single-column width; boxes with points become unreadable |
| R04 | 2 measures | relationship | scatter + OLS line + 95 % confidence band | A dual-axis line chart invents a shared independent variable; a heatmap of two continuous variables discards pairwise structure |
| R05 | time + measure | trend | line with markers, gaps unconnected | Grouped bars imply independent categories and hide the ordering; a second y axis invites a false comparison |
| R06 | parts of a whole, ≤6 categories | composition | 100 % stacked bar | Angle judgements are less accurate than length judgements, and a pie cannot show the absolute total |
| R07 | counts of a category | — | sorted bar with percentages | Same pie objection as above |
| R08 | ≥3 numeric variables | correlation | heatmap, diverging scale fixed at −1..1, r in every cell | A scatter matrix at 89 mm pushes every panel below the 5 pt font floor |
| R09 | 2 measures × 2–6 groups | relationship | faceted scatter, shared axis limits | Overplotting past a few groups hides the within-group trend |

## Guards that override a rule

| id | condition | action |
|-|-|-|
| G01 | more levels than the panel can hold | facet or ask; never silently merge categories into "Other" |
| G02 | zero-variance column | drop from the analysis with a note; never divide by its SD |
| G03 | n < 3 in a group | refuse the test, do not draw a box, mark the group insufficient |
| G04 | >30 % missing in an analysed column | still plot, mark completeness, add a missingness note |
| G05 | a bar axis would start above zero | refuse to truncate; use a point or box chart instead |
| G06 | log scale requested | only for strictly positive data, and the axis is labelled log10 with real tick values |

## Two guards that exist because real data punishes you

**Class codes.** Wine's first column is `class` = 1/2/3. A numeric column with few tight
levels *and* a class-like name is treated as a category code. Without this, the pipeline fits
a regression through three categories and reports a slope — which is what a naive run
produces, and it looks convincing, which is what makes it dangerous.

**Ordered level columns.** Concrete's `Age` takes 14 values (1, 3, 7, 14, 28, … 365 days).
It is recorded as a number but analysed as a level. A low-cardinality numeric column with at
least four observations per level is offered as an *ordered grouping*, so the figure is a box
per age rather than a line through a handful of chosen doses. Colour is dropped to a single
hue in that case: with 14 levels a categorical palette either repeats or becomes a rainbow,
and neither carries information the ordered axis does not already carry.

## Extending the table

Add an entry to `config/chart_rules.json` with `id`, `when` (intent, `n_continuous`,
`n_categorical`, `n_levels`, `has_datetime` as ranges), `chart`, `encodings`, `also_plot`,
`reject`. Then implement the corresponding drawer in `scripts/charts.py` and register it in
the `drawer` dict inside `build_scene`. Rules are tried in order; the first match wins. Keep
the `reject` list honest — it is what makes the choice auditable.
