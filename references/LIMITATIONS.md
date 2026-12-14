# Limits and non-goals

Written down so the skill is not credited with more than it does.

## Not supported in version 1.0

| area | status |
|-|-|
| geographic maps, choropleths | not supported |
| network / node-link diagrams | not supported |
| interactive or animated output | not supported (static SVG/PNG only) |
| dual-axis charts | deliberately not produced; see ENCODING_AND_PALETTE.md |
| 3-D charts | deliberately not produced |
| pie and donut charts | not produced; the rule table records the rejection reason |
| scatter-matrix at single-column width | not produced; below the font floor |
| survival curves, mixed models, repeated-measures ANOVA, meta-analysis | statistics not implemented |
| Bayesian inference, bootstrapped model comparison | not implemented |
| multi-panel layouts with shared legends beyond the faceted scatter | only the faceted scatter and the automatic supporting figure |
| Excel-4 workbooks, encrypted workbooks, `.numbers` | not readable |
| `parquet` | only if pandas + pyarrow are installed |
| PDF writing | delegated to an external converter |

## Statistical scope

Implemented: descriptive statistics with quantiles, 95 % CI of the mean, Tukey outlier
counts, Welch two-sample t, one-way ANOVA with η² and ω², Holm-Bonferroni correction,
Pearson and Spearman correlation, OLS with slope CI and a mean-response confidence band,
D'Agostino-Pearson normality (n ≥ 8), Brown-Forsythe homogeneity, deterministic permutation
tests, percentile bootstrap.

Not implemented: anything that needs a model beyond OLS. In particular there is no
adjustment for confounders, no repeated-measures handling and no non-independent-error
model. If a case needs those, the honest answer is that this skill cannot produce the
inferential claim — it can still produce the descriptive figure, and the limitation must be
stated in the result.

## Data-handling policy (deliberately conservative)

- **No imputation, ever.** Missing values are excluded pairwise and counted.
- **No silent de-duplication.** Duplicate rows are counted, reported and retained.
- **No automatic outlier removal.** Tukey outliers are flagged and plotted; removal is the
  author's decision and must be recorded as a `changes` entry if done.
- **No silent category merging.** Above the panel limit the pipeline facets or refuses;
  it never folds levels into "Other".
- **No axis truncation for bars.** A bar that does not start at zero is refused.
- **No invented values.** An output-contract field with no matching computation is `null`
  and listed, not filled with a plausible number.

## Environment assumptions

- Python 3.9+ and numpy. pandas optional. Pillow optional (SVG only without it).
- A writable output directory. The pipeline writes only under `--out`.
- No network access at run time. The pipeline never downloads anything, including fonts and
  data.
- The evaluator's working directory may differ from the skill root; the entry point fixes
  `sys.path` itself and every other module is imported relative to the package.

## What would make this better (honest backlog)

1. Faceted support for more than one grouping variable, so a two-factor design can be shown
   without collapsing a factor.
2. A real PDF writer with TrueType subsetting, removing the external-converter dependency.
3. Effect-size confidence intervals on the ANOVA paths (currently only on the two-group and
   regression paths).
4. A rendered-pixel check that detects missing glyphs (tofu) rather than only recording the
   font resolution.
5. Geographic rendering, which is the most common follow-up request and the largest gap.
