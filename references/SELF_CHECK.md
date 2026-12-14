# Self-check

`scripts/checks.py` produces 21–42 checks per run depending on the chart. They are listed
here so a reviewer knows what was and was not verified. Each entry names what is measured,
the threshold, and what a warning means.

## Correctness

| id | measures | pass when | a warn/fail means |
|-|-|-|-|
| `data.marks_match_source` | the summary values drawn versus the statistics recomputed from the analysed values | equal to 1e-9 | a plotting bug: the mark does not represent the number it claims |
| `data.histogram_counts` | the sum of bin counts versus the analysed n | equal | bins dropped or double-counted values |
| `data.scatter_points` | complete pairs drawn | equal to the analysis | rows silently dropped |

## Completeness

| id | measures | pass when |
|-|-|-|
| `data.all_points_drawn` | individual observations drawn vs observations in the groups | equal, or the group exceeds 160 points and the strip was suppressed on purpose |
| `data.empty_columns` | columns with no usable value | none |

## Readability

| id | measures | threshold |
|-|-|-|
| `type.min_font` | smallest text size in the scene | ≥ the preset floor (5 pt or 6 pt) |
| `type.min_line_width` | thinnest data-bearing stroke (grid hairlines exempt and reported separately) | ≥ 0.5 pt |
| `type.inside_canvas` | text anchors outside the canvas | 0 |
| `palette.grayscale` | minimum pairwise relative-luminance gap | ≥ 0.06, or pass with distinct hatches |
| `palette.deuteranopia` | minimum CIELAB ΔE under deuteranopia | ≥ 12 |
| `palette.protanopia` | minimum CIELAB ΔE under protanopia | ≥ 12 |
| `palette.tritanopia` | minimum CIELAB ΔE under tritanopia | ≥ 12 |
| `palette.single_colour` | one series colour | always passes, nothing to confuse |

## Honesty

| id | measures | pass when |
|-|-|-|
| `data.missingness` | missing cells across all columns | 0 missing, otherwise warn — the warning is the point |
| `data.duplicates` | exact duplicate rows | 0, otherwise warn: duplicates are counted and kept, not removed |

## Exports

| id | measures | threshold |
|-|-|-|
| `export.png_size` | IHDR pixel dimensions vs mm/25.4 × dpi | ±2 px |
| `export.png_dpi` | pHYs dpi vs the request | ±1.5 dpi |
| `export.png_min_dpi` | pHYs dpi | ≥ 299.5 (pHYs quantisation) |
| `export.svg_physical_size` | `width="…pt"` vs the request | ±0.6 mm |
| `export.svg_text_is_text` | presence of `<text>` | at least one |
| `export.svg_font_declared` | `font-family` attribute | at least one |
| `export.svg_min_font` | smallest `font-size` | ≥ the preset floor |

## Documentation

| id | measures |
|-|-|
| `caption.nonempty` | caption length ≥ 80 characters |
| `caption.names_what_is_plotted` | the caption names the plotted variable |
| `caption.n` | the caption states `n = …` |
| `caption.encoding` | the caption explains at least one encoding channel |
| `caption.export` | the caption states format and resolution |
| `caption.unit_repeated` | when the y axis declares a unit, the caption repeats it |

## What the checks do *not* prove

Stated here so nobody over-reads a clean run:

- They do not prove scientific correctness. They prove that the drawing matches the numbers
  the pipeline computed, and that the numbers were computed by a named method.
- They cannot tell whether the chosen statistical test is appropriate for the design — only
  that the stated assumptions were checked and reported.
- Font *rendering* is verified only indirectly: the PNG is checked for size and dpi, not for
  missing glyphs. A missing CJK font is caught at font resolution time and recorded in the
  run log instead.
- The SVG is checked for declared font families, not for whether the consuming application
  has them.

## Running the suite yourself

```bash
python3 scripts/selftest.py            # asserts the claimed properties on synthetic cases
python3 scripts/selftest.py --verbose  # per-case output
```

The self-test asserts: two runs give identical figure hashes; every plotted value appears in
the figure-data CSV; the canonical smoke case passes with zero failures; the awkward case
(missing values, duplicate row, a two-observation group) still produces a figure and reports
the anomalies; and a malformed input exits with status `failed` and a reason rather than a
traceback.
