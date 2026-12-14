# Troubleshooting

Every entry below is a failure mode that was actually hit while building this skill, with
the cause and the fix. The run log (`logs/run.log`) names the stage that failed.

## Input problems

**`status: failed`, reason "case.json declared no readable data file"**
The case has no `data` key, or the path does not resolve from the case directory or
`/input`. Fix: `--data /input/<file>`. The run already scanned the input directory; the
candidate list it considered is in `inputs.data.candidates`.

**The table loads but every column is `text`**
Wrong delimiter or wrong header decision. Check `inputs.data.delimiter_name` and
`header_present` in `result.json`. A file that is actually semicolon-separated but reported
as comma will look like one wide text column.

**Column names are `col_1 … col_n`**
The file has no header and no adjacent `.names` dictionary. Either is fine — the pipeline
will still type the columns from their values — but the figure labels will be uninformative.
Supply a dictionary or rename by a preprocessing step and record what you did.

**`.xls` fails to read**
The built-in BIFF8 reader handles the common single-workbook case. Encrypted workbooks,
password-protected sheets and Excel-4 workbooks are not supported. Convert once with
`soffice --headless --convert-to csv` and record the conversion.

**SQLite: wrong table chosen**
The loader picks the table with the most rows. Pass the table explicitly by pre-processing,
or add a `sql` key to the case if the case format supports it.

## Figure problems

**Labels run off the canvas or collide**
The layout measures text, so this usually means the font used for measurement is not the
font used to draw (a fallback). Check `fonts.resolved` in the log: if `cjk` is `null` and the
labels contain CJK, the ASCII gloss is being drawn and the widths differ.

**A tick label is missing at the origin**
Ticks outside the axis limits are skipped by design. If the axis starts at 1.0 there is no
tick at 0, and drawing one would be a lie.

**The box for a group is a flat line**
That group has (almost) zero interquartile range — usually n = 2 or 3. The `data.all_points_drawn`
and group `n` labels show this; the test for that group is refused rather than approximated.

**Colours look repetitive with many groups**
Above eight levels the pipeline switches to a single hue on purpose: the ordered axis carries
the identity, and a repeated categorical palette would imply a grouping that is not there.

**The scatter is a set of vertical stripes**
The predictor takes few distinct values. That is a level variable, not a continuous one;
the ordered-grouping guard should have caught it. If it did not, the column has more than 15
distinct values or fewer than four observations per level.

## Export problems

**`export.png_min_dpi` fails**
Pillow writes `pHYs` in whole pixels per metre, so 300 dpi becomes 11811 px/m = 299.999 dpi.
The check allows that. A genuine failure means the dpi passed to the writer was not 300 —
look at `canvas.dpi` in the figure record.

**No PNG at all**
Pillow is missing. `result.json.limitations` says so and the SVG is still written.

**No PDF**
No converter on PATH. Install inkscape, librsvg or cairosvg, or convert later; the SVG is the
master.

## Contract problems

**A field is unresolved**
The resolver matches exact names, then distinctive words of the column headers plus a
statistic alias, then the summary table. A field like `mean_compressive_strength_at_28_days`
will not resolve, because that is a filtered statistic and the pipeline refuses to guess
which rows to keep. Compute it explicitly, add it to `result.json`, and append a `changes`
entry describing the filter.

**The contract fields are present but null**
Null means "could not be computed from this table", and the reason is in
`output_contract.resolutions[].method`. Never replace a null with a plausible number.

## Reproducibility problems

**Two runs differ**
Compare `run.environment` first (numpy/Pillow versions), then the input `sha256`. The figure
bytes are deterministic given the same input and the same font files; a different font
changes glyph metrics and therefore layout.

**Statistics differ between the caption and the report**
They cannot, within one run: both are generated from the same analysis object. If they
differ, the caption was edited by hand — rerun instead.
