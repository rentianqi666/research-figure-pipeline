# result.json schema

One document, written from one in-memory object, so the human report and the machine result
cannot disagree. Fields are listed in the order they appear.

## Top level

| field | type | meaning |
|-|-|-|
| `case_id` | string | echoed from the case, or the input directory name when the case has none |
| `pipeline_version` | string | version of the scripts that produced this |
| `generated_at_utc` | ISO string | when the run started |
| `status` | `success` \| `partial` \| `failed` | `partial` when an output is actually incomplete: no figure, a failed check, or an output-contract field nothing could be computed for. Advisory warnings do not make a run `partial` |
| `status_reason` | string \| null | why a run is not `success` — always a concrete cause |
| `answer` | `{en, zh}` | one-sentence result derived from the computed statistics; `null` when no analysis supports a sentence |
| `uncertainty` | object | n, missing cells, duplicates, flagged outliers, 95 % CI, assumption checks, refused tests, caveats |
| `advisories` | array | every warning check, with its id, value and threshold; informational, not a failure |
| `question` | string \| null | the question as it was read |
| `<contract field>` | any | each resolved output-contract field, flattened to the top level |
| `output_contract_fields` | object | the same resolved values, as a map |
| `output_contract_unresolved` | array | names that no computed value matched |

## `inputs`

| field | meaning |
|-|-|
| `case_path` | absolute path of the case file |
| `data` | the loader's provenance record (see below) |
| `dictionary` | how a `.names` dictionary was applied, including any rename map |

Provenance record: `path`, `format`, `bytes`, `sha256`, `encoding`, `delimiter`,
`header_present`, `header_rule`, `rows`, `columns`, `first_line`; for SQLite also `objects`,
`table`, `sql`, `indexes`; for Excel also `sheet`, `sheets`, `reader`.

## `table`

`n_rows`, `n_columns`, `shape` (layout + counts + a one-line note), `columns` (the full
profile of every column), `numeric_columns`, `categorical_columns`, `datetime_columns`,
`duplicate_rows`.

Each column profile carries `name`, `label`, `unit`, `quantity`, `kind`, `evidence`,
`n_missing`, `missing_rate`, `n_unique`, `unique_sample`, `looks_like_id`,
`is_outcome_like`, `stats` (n, mean, sd, se, ci95_mean, median, q1, q3, iqr, min, max,
skewness, excess_kurtosis), and `levels` for categorical columns.

## `decisions`

One entry per choice with `topic`, `decision`, `why` and `evidence`. This is where a reviewer
finds out why a column became the measure and why another became the grouping.

## `figures[]`

| field | meaning |
|-|-|
| `figure_id`, `panel_label` | `fig1`, `A` |
| `chart_type` | the rule's chart |
| `files` | `all`, `svg`, `png`, `pdf`, `caption`, `data` |
| `canvas` | width_mm, height_mm, dpi, preset label |
| `caption` | `en`, `zh`, and `elements` (which sentence came from which value) |
| `rationale` | why this chart |
| `rejected_alternatives` | `[{chart, why}]` |
| `data_used` | the columns used and how many points were plotted |
| `drawn_values` | the values that were actually drawn (truncated at 40 entries with a `_truncated` count) |
| `checks` | per-figure summary: pass/warn/fail, failed ids |

The full drawn values are in `figures/figN_data.csv`; `drawn_values` is a bounded copy so
`result.json` stays readable.

## `analyses[]`

Per figure, keyed by `kind`:

| kind | contents |
|-|-|
| `group_comparison` | descriptives per group, `tests` (pairwise / omnibus / normality / variance), `correction` |
| `distribution` | descriptives, `outliers` (Tukey fences and indices), `normality`, `bins` |
| `relationship` | `pearson`, `spearman`, `ols` (slope, CI, R², 95 % band), `n_pairs`, `n_dropped_missing` |
| `trend` | `n_points`, `n_gaps`, descriptives, `ols_vs_time` |
| `composition` | `shares`, `total` |
| `correlation_matrix` | `columns`, `r`, `n` |

## `checks`

| field | meaning |
|-|-|
| `results[]` | each with `id`, `dimension`, `status`, `value`, `threshold`, `message`, `evidence` |
| `summary` | `n_checks`, `pass`, `warn`, `fail`, `ok`, `failed_ids`, `warned_ids` |

Dimensions: `correctness`, `completeness`, `readability`, `honesty`, `exports`,
`documentation`, `robustness`.

## `output_contract`

`source` (the key path the contract was found at), `raw`, `fields[]`, `values` (resolved),
`resolutions[]` (per field: `resolved`, `method`, `description`), `n_fields`, `n_resolved`,
`unresolved`.

Resolution order for one field: an exact column key, then the distinctive words of a column
header plus a statistic alias, then a **subset-qualified statistic** when the field names a
level of a real grouping column (`median_strength_28_day` -> median of strength over the
rows with `Age (day) = 28.0`), then the summary table. The `method` string of every resolved
field names the filter and the n it used, so any value can be recomputed from the table.
`answer` / `result` / `conclusion` / `summary` / `finding` resolve to the one-sentence
`answer`; `figure` resolves to the file list; `p_value`, `correlation`, `slope`, `r_squared`,
`n`, `missing`, `duplicates` map to the corresponding computed quantity. Anything that no
computed value matches stays `null` and is listed in `unresolved`.

## `run`

`generated_at_utc`, `wall_time_s`, `status`, `status_reason`, `environment`, `run_log`,
`code_files`, `changes[]`, `limitations[]`, `artifacts`, `argv`.

`changes[]` is the change log the runtime contract asks for: one entry per action that
altered the data treatment or the result, with the rule that justified it (for example
"duplicates retained", "missing values excluded pairwise, never imputed").

## `artifacts`

Map of a short name to the relative path of every file the run wrote.

## Minimal examples

A complete run of the synthetic smoke case is in
`examples/synthetic/expected/result_excerpt.json`. It is an example, not a formal case
result.
