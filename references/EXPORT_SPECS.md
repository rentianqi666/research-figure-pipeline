# Publication export

## Presets

`config/journal_specs.json` holds six presets. The default is `single_column_a4`.

| key | width | height | dpi | min font | note |
|-|-|-|-|-|-|
| `nature_single` | 89 mm | 70 mm | 300 | 5 pt | Nature-family single column |
| `nature_double` | 183 mm | 120 mm | 300 | 5 pt | Nature-family double column |
| `science_single` | 55 mm | 55 mm | 300 | 5 pt | Science single column |
| `ieee_single` | 88.9 mm | 70 mm | 300 | 6 pt | IEEE single column |
| `single_column_a4` | 89 mm | 70 mm | 300 | 6 pt | generic report (default) |
| `report_a4_double` | 183 mm | 110 mm | 300 | 6 pt | generic report, wide |

Override per run with `--journal KEY`, or directly with `--width-mm/--height-mm/--dpi`.
A figure whose content needs more room (many categories, a faceted scatter) raises its own
canvas height or width and records the reason in the figure spec — it never shrinks the font
below the preset floor to fit.

## Formats

| format | produced | why |
|-|-|-|
| SVG | always | the vector master: text stays text, so it stays editable and searchable |
| PNG | when Pillow is available | 300 dpi raster at the exact physical size |
| PDF | only when `inkscape`, `rsvg-convert` or `cairosvg` is on PATH | a real PDF from a real converter, rather than a hand-rolled one that would embed no fonts |

The task requires "a vector format **or** a raster of at least 300 dpi"; SVG + PNG satisfies
both branches. To get a font-embedded PDF:

```bash
# any one of these, in preference order
inkscape figures/fig1.svg --export-filename=figures/fig1.pdf
rsvg-convert -f pdf -o figures/fig1.pdf figures/fig1.svg
cairosvg figures/fig1.svg -o figures/fig1.pdf
```

## What is verified

The checks read the files, not the code path:

| check | how | passes when |
|-|-|-|
| `export.png_size` | parses the IHDR chunk | pixels equal mm/25.4 × dpi within 2 px |
| `export.png_dpi` | parses the pHYs chunk | recorded dpi equals the request within 1.5 |
| `export.png_min_dpi` | same | ≥ 300 |
| `export.svg_physical_size` | parses `width="…pt"` | equals the requested width within 0.6 mm |
| `export.svg_text_is_text` | searches for `<text` | labels are real text elements |
| `export.svg_font_declared` | parses `font-family` | at least one family declared with fallbacks |
| `export.svg_min_font` | parses `font-size` | smallest written size ≥ the preset floor |

A PNG `pHYs` chunk stores whole pixels per metre, so 300 dpi round-trips as 11811 px/m =
299.999 dpi. The check allows that quantisation and says so in its message rather than
pretending 300.000 was stored.

## Determinism

The same input produces the same SVG bytes and the same PNG bytes. There is no RNG in the
rendering path: strip jitter is `f(index)` using a low-discrepancy sequence, and the
statistical permutation tests use fixed seeds. Timestamps appear only in `result.json` and
`logs/run.log`, never in a figure.

This is checked by `scripts/selftest.py` and by `examples/synthetic/compare.py`, both of
which hash two runs and compare.
