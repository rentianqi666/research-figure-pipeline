# Annotation, error bars and captions

A figure caption has to be readable on its own. That means it states what is plotted, on how
many observations, what every encoding means, what the uncertainty means, which test produced
the numbers, and how missing and outlying values were handled.

## What the generator guarantees

`scripts/caption.py` composes the caption from values that were computed, never from
template placeholders that could drift:

| element | source | appears when |
|-|-|-|
| what is plotted, and the mark meanings | the figure spec's chart type and rationale | always |
| sample size | `data_used.n_plotted`, else the table's row count | always |
| axis titles with units | the figure spec's axis labels | always |
| legend / colour-bar meaning | the figure spec's legend and colour bar | when present |
| the test, its statistic, df, p, effect size | the analysis block | when a test ran |
| multiple-comparison correction | the analysis block | when >2 groups |
| missing / duplicate / outlier handling | the profile and the analysis | when any were found |
| deviations from normality | the normality test | when a group departs |
| export format, dpi and width | the export spec | always |

Two captions are produced: English and Chinese. Both are written to
`figures/figN_caption.md` together with a JSON block listing each element, so a reviewer can
see which sentence came from which number. The English caption is also embedded in
`result.json.figures[].caption.en`.

## Error bars: say which one

The single most common caption defect is an error bar whose meaning is unstated. The rules
here:

- box plots use the 1.5 × IQR whisker and the caption says so; points are the actual
  observations, not a summary;
- the horizontal bar of a comparison uses the **half IQR** and the axis title carries
  `[error bar = half IQR]`, so the meaning survives even if the caption is cut;
- a scatter's band is a **95 % confidence band for the mean response**, from the textbook
  OLS formula, and the caption says "mean response" rather than "prediction";
- if a bar with SD or SEM is ever produced by an extension, the caption must name the
  statistic and the n it was computed on.

Never label an error bar "±" alone.

## Significance markers

Stars are computed from a real adjusted p-value (`scripts/common.py:sig_stars`) and never
drawn by hand. Holm-Bonferroni is the default correction when more than two groups are
compared pairwise; the number of comparisons is stated in the caption.

## Typography floor

- smallest text: the preset's `min_font_pt` (5 pt for Nature/Science presets, 6 pt for the
  generic report preset) — checked against every text element in the scene;
- thinnest data stroke: 0.5 pt — checked separately from grid hairlines, which are
  intentionally lighter and recorded as such;
- axis titles carry units in brackets; tick labels carry the value only.

## Caption template

`templates/caption_template.md` holds the same structure as a hand-editable skeleton, for
cases where a human wants to write the caption after the run. If you edit a caption by hand,
change `result.json.figures[].caption.en` too — the two are compared by the
`caption.names_what_is_plotted` check.
