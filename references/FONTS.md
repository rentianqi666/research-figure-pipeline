# Fonts

## Why this matters

Font handling is where figures silently break: Latin labels render, Chinese labels become
boxes, and the exported figure looks fine to the person who made it and unusable to the
person who receives it. The pipeline therefore resolves fonts explicitly, records what it
used, and refuses to pretend.

## Resolution order

`scripts/canvas.py` looks for, in order:

**Latin (sans-serif)**
`Arial` (Windows) → `Segoe UI` → `Calibri` → `DejaVuSans` (Debian/Ubuntu) →
`LiberationSans` → `/System/Library/Fonts/Supplemental/Arial.ttf` (macOS) → a directory scan
for `dejavusans`, `arial`, `liberationsans`.

**CJK**
`msyh.ttc` (Microsoft YaHei) → `simhei.ttf` → `simsun.ttc` →
`NotoSansCJK-Regular.ttc` → `wqy-zenhei.ttc` → `uming.ttc` → `PingFang.ttc` (macOS) →
`Hiragino Sans GB.ttc` → a directory scan for `notosanscjk`, `msyh`, `simhei`, `wqy`.

The chosen paths and whether a CJK font was found are written to the run log
(`fonts resolved {latin, cjk, bold, cjk_available}`).

## What happens without a CJK font

CJK labels are drawn with an ASCII gloss (`?` per CJK character) rather than tofu boxes, and
the run records that the CJK font was unavailable. The original string always survives in
`result.json`; only the drawn label is degraded. On a Linux image, install
`fonts-noto-cjk` once:

```bash
apt-get install -y fonts-noto-cjk     # Debian/Ubuntu
dnf install -y google-noto-sans-cjk-fonts  # Fedora/RHEL
```

## Font embedding

- The **SVG** keeps text as text with an explicit `font-family` declaration and a fallback
  list (`Helvetica, Arial, Liberation Sans, DejaVu Sans, sans-serif`). It stays editable and
  searchable; the consuming application substitutes if the first family is absent.
- The **PNG** has the glyphs rasterised, so it is inherently self-contained.
- A **PDF** is produced only through an external converter (inkscape / rsvg-convert /
  cairosvg), which embeds the fonts it used. The pipeline does not ship a PDF writer,
  because a hand-rolled one would either embed nothing or re-implement TrueType subsetting
  badly.

## Metric consistency

Layout margins are computed from measured advance widths at 4× the target size and divided
down, so measurement and drawing use the same face. If the font that measures differs from
the font that draws, labels can overrun — which is why the resolved paths are logged.

## Changing fonts

There is no config switch on purpose: a font name in a config file is another way for a
figure to render differently on another machine. To use a different face, edit the candidate
lists at the top of `scripts/canvas.py` and rerun; the change is then visible in the file and
in the log.
