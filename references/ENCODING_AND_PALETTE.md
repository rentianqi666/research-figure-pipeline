# Encoding and palette

The rule table says *which* channel encodes what; this note says how each channel is
implemented so the figure survives printing, projection and colour-vision deficiency.

## Channel assignment

| channel | used for | constraint |
|-|-|-|
| position (x, y) | the primary and secondary quantities | the only channel allowed to carry a precise value |
| length | bar magnitudes | bars always start at zero; a truncated bar axis is refused |
| area | never used for a value | area exaggerates; the one exception is a fixed-size marker |
| colour hue | category identity, always with a second channel | never the sole differentiator |
| hatch pattern | category identity on fills | the grayscale fallback |
| marker shape | category identity on points | the grayscale fallback |
| line dash | category identity on lines | the grayscale fallback |
| facets | category identity when levels exceed what one panel holds | shared axis limits across panels |

## The palette

Okabe-Ito, in `config/palette.json`, ordered so the first four entries have the largest
minimum luminance separation:

| name | hex | relative luminance | hatch | marker |
|-|-|-|-|-|
| vermillion | `#D55E00` | 0.199 | `//` | o |
| blue | `#0072B2` | 0.135 | `\\\\` | s |
| bluish green | `#009E73` | 0.269 | `xx` | ^ |
| orange | `#E69F00` | 0.432 | `..` | D |
| sky blue | `#56B4E9` | 0.417 | `\|\|` | v |
| reddish purple | `#CC79A7` | 0.292 | `++` | P |
| yellow | `#E4C400` | 0.783 | oo | X |
| grey | `#666666` | 0.137 | `**` | * |

Yellow has the highest luminance and is therefore never used for a thin line on white.

## What is measured, and the thresholds

`scripts/checks.py` computes, for the colours actually used in the figure:

- **grayscale separation** — the minimum pairwise relative-luminance gap. Threshold 0.06.
  If the gap is below the threshold but every series carries a distinct hatch (or marker),
  the check passes and says so, because the redundant channel is doing the work.
- **colour-vision-deficiency separation** — the minimum CIELAB ΔE between pairs after
  simulating protanopia, deuteranopia and tritanopia with the Machado 2009 severity-1
  matrices. Threshold 12.
- **ordered data** — when the grouping is ordered (age, dose), colour is reduced to one hue
  and position carries the order, so there is nothing to confuse.

All three numbers, the closest pair and the redundant encodings are written to
`result.json.checks.results`.

## Colour maps

| use | map | why |
|-|-|-|
| correlation / signed value | diverging, fixed limits −1..1 | a fixed symmetric scale makes the sign readable without a legend lookup |
| magnitude | sequential single hue | avoids the rainbow's false boundaries |

Never encode a value with a rainbow map, and never auto-scale a diverging map around the
data's own midpoint: the zero then moves and the reader cannot compare two panels.

## Log axes

Allowed only when every plotted value is strictly positive. The axis is labelled `log10`
and the tick labels are the actual values (`1`, `10`, `100`), not the exponents — a reader
who has not noticed the transform must still be able to read a value off the axis.

## Two axes, one figure

A dual-axis chart is not produced by any rule. If a case needs two quantities with
different units, the honest options are (a) two stacked panels sharing the x axis, or (b) a
single panel with both series standardised, and the figure must say which. This is a
deliberate omission, recorded in `references/LIMITATIONS.md`.
