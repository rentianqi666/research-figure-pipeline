"""A tiny deterministic drawing layer with two back ends: SVG and PNG.

Why not matplotlib: the deliverable has to run on a machine we do not control. A pure
Python scene graph plus an SVG writer and a Pillow raster writer needs no compiled
extension, produces byte-identical output for identical input (no RNG, no font
substitution, no back-end version drift), and degrades to vector-only when Pillow is
missing instead of failing outright.

Units are typographic points (1 pt = 1/72 in). The origin is the top-left of the page
and y grows downward, which matches SVG. All public helpers take points.
"""

from __future__ import annotations

import math
import os
import shutil

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:  # pragma: no cover
    Image = ImageDraw = ImageFont = None


# ------------------------------------------------------------------ font lookup


# Ordered by preference for Latin text, then for CJK. The Windows, Debian/Ubuntu and
# macOS paths are all present so the same code works on the evaluator image and on a
# laptop. A font that exists but cannot be opened is skipped, never assumed.
LATIN_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
]

LATIN_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]

CJK_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyh.ttf",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
]

GENERIC_FAMILIES = "Helvetica, Arial, Liberation Sans, DejaVu Sans, sans-serif"
CJK_GENERIC = "Noto Sans CJK SC, Source Han Sans SC, Microsoft YaHei, SimHei, PingFang SC, sans-serif"


def _first_existing(paths):
    for p in paths:
        if p and os.path.isfile(p):
            return p
    return None


def _scan_font_dirs(names):
    """Fallback: look for a known file name anywhere in the usual font directories."""
    dirs = [
        "/usr/share/fonts",
        "/usr/local/share/fonts",
        os.path.expanduser("~/.fonts"),
        os.path.expanduser("~/.local/share/fonts"),
        r"C:\Windows\Fonts",
        "/Library/Fonts",
        "/System/Library/Fonts",
    ]
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root, _dirs, files in os.walk(d):
            for f in files:
                low = f.lower()
                for want in names:
                    if want in low:
                        return os.path.join(root, f)
    return None


class FontSet:
    """Resolved font files and the family names the SVG declaration will use.

    `cjk_available` is reported into result.json: when it is False and the figure has
    CJK text, the run says so instead of shipping tofu boxes.
    """

    def __init__(self, log=None):
        self.latin_path = _first_existing(LATIN_FONT_CANDIDATES) or _scan_font_dirs(["dejavusans", "arial", "liberationsans"])
        self.bold_path = _first_existing(LATIN_BOLD_CANDIDATES) or self.latin_path
        self.cjk_path = _first_existing(CJK_FONT_CANDIDATES) or _scan_font_dirs(["notosanscjk", "msyh", "simhei", "wqy"])
        self.latin_family = "Helvetica"
        self.cjk_family = "Noto Sans CJK SC"
        self._cache = {}
        self._names = {}
        if ImageFont is not None:
            for path in (self.latin_path, self.bold_path, self.cjk_path):
                if not path:
                    continue
                try:
                    fnt = ImageFont.truetype(path, 12)
                    fam = fnt.getname()
                    if fam and fam[0] and path == self.latin_path:
                        self.latin_family = fam[0]
                    if fam and fam[0] and path == self.cjk_path:
                        self.cjk_family = fam[0]
                    self._names[path] = fam[0] if fam else None
                except Exception:  # noqa: BLE001
                    continue
        if log is not None:
            log("fonts", "resolved",
                latin=self.latin_path, cjk=self.cjk_path, bold=self.bold_path,
                cjk_available=bool(self.cjk_path))

    @property
    def cjk_available(self):
        return bool(self.cjk_path) and ImageFont is not None

    def family_for(self, text):
        from .common import has_cjk
        if has_cjk(text) and self.cjk_available:
            return self.cjk_family
        return self.latin_family

    def font(self, size_pt, bold=False, cjk=False, dpi_scale=1.0):
        """Return a Pillow font at the requested point size, or None if PIL is absent."""
        if ImageFont is None:
            return None
        px = max(1, int(round(size_pt * dpi_scale)))
        path = None
        if cjk and self.cjk_available:
            path = self.cjk_path
        elif bold and self.bold_path:
            path = self.bold_path
        else:
            path = self.latin_path
        if path is None:
            return None
        key = (path, px)
        if key in self._cache:
            return self._cache[key]
        try:
            fnt = ImageFont.truetype(path, px)
        except Exception:  # noqa: BLE001
            try:
                fnt = ImageFont.load_default()
            except Exception:  # noqa: BLE001
                fnt = None
        self._cache[key] = fnt
        return fnt

    def measure(self, text, size_pt, bold=False):
        """Approximate advance width in points.

        Uses Pillow metrics when available (measured at 4x for sub-point accuracy),
        otherwise the usual 0.52 em average for sans-serif Latin and 1.0 em for CJK.
        Erring on the wide side is deliberate: it keeps labels inside the canvas.
        """
        text = str(text or "")
        if not text:
            return 0.0
        if ImageFont is not None:
            fnt = self.font(size_pt * 4.0, bold=bold, cjk=True, dpi_scale=1.0)
            if fnt is not None:
                try:
                    box = fnt.getbbox(text)
                    return (box[2] - box[0]) / 4.0
                except Exception:  # noqa: BLE001
                    pass
        width = 0.0
        for ch in text:
            width += 1.0 if ord(ch) > 0x2E80 else 0.52
        return width * size_pt


# ------------------------------------------------------------------- geometry


def hex_to_rgb(value):
    value = (value or "#000000").lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def relative_luminance(hex_color):
    r, g, b = [c / 255.0 for c in hex_to_rgb(hex_color)]
    def lin(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def mix(hex_a, hex_b, t):
    a, b = hex_to_rgb(hex_a), hex_to_rgb(hex_b)
    return "#%02X%02X%02X" % tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def lighten(hex_color, t):
    return mix(hex_color, "#FFFFFF", t)


def darken(hex_color, t):
    return mix(hex_color, "#000000", t)


# ---------------------------------------------------------------------- scene


class Scene:
    """A page of drawing operations in points, plus the metadata a check needs."""

    def __init__(self, width_pt, height_pt, dpi=300, background="#FFFFFF"):
        self.width_pt = float(width_pt)
        self.height_pt = float(height_pt)
        self.dpi = float(dpi)
        self.background = background
        self.ops = []
        self.fonts = FontSet()
        self.texts = []      # bookkeeping for the check module
        self.min_stroke = None
        self.min_data_stroke = None
        self.hatch_legend = []

    # -- primitives -------------------------------------------------------

    def rect(self, x, y, w, h, fill=None, stroke=None, stroke_width=0.0, hatch=None, hatch_color=None):
        # normalise a rectangle given with negative extents; both back ends then agree
        if w < 0:
            x, w = x + w, -w
        if h < 0:
            y, h = y + h, -h
        self.ops.append({
            "op": "rect", "x": x, "y": y, "w": w, "h": h, "fill": fill, "stroke": stroke,
            "stroke_width": stroke_width, "hatch": hatch, "hatch_color": hatch_color or (stroke or "#333333"),
        })
        self._note_stroke(stroke_width)

    def line(self, x1, y1, x2, y2, color="#333333", width=0.6, dash=None, cap="butt",
             decorative=False):
        """A straight rule. `decorative=True` marks grid lines and hairlines, which are
        conventionally lighter than the minimum data stroke the export check enforces."""
        self.ops.append({
            "op": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "stroke": color,
            "stroke_width": width, "dash": dash, "cap": cap,
        })
        self._note_stroke(width, decorative=decorative)

    def polyline(self, points, color="#333333", width=1.0, dash=None, fill=None, closed=False, marker=None,
                 marker_size=2.0, marker_fill=None):
        self.ops.append({
            "op": "polyline", "points": [tuple(p) for p in points], "stroke": color, "stroke_width": width,
            "dash": dash, "fill": fill, "closed": closed, "marker": marker, "marker_size": marker_size,
            "marker_fill": marker_fill,
        })
        self._note_stroke(width)

    def polygon(self, points, fill=None, stroke=None, stroke_width=0.5, hatch=None, hatch_color=None):
        self.ops.append({
            "op": "polygon", "points": [tuple(p) for p in points], "fill": fill, "stroke": stroke,
            "stroke_width": stroke_width, "hatch": hatch, "hatch_color": hatch_color or (stroke or "#333333"),
        })
        self._note_stroke(stroke_width)

    def circle(self, cx, cy, r, fill=None, stroke=None, stroke_width=0.5):
        self.ops.append({
            "op": "circle", "cx": cx, "cy": cy, "r": r, "fill": fill, "stroke": stroke,
            "stroke_width": stroke_width,
        })
        self._note_stroke(stroke_width)

    def text(self, x, y, s, size=8.0, anchor="start", color="#222222", bold=False, rotation=0.0,
             baseline=True, tracking=0.0):
        """Place a text run.

        Without rotation, (x, y) is the baseline start/middle/end of the run when
        `baseline` is True, and the top edge otherwise. With rotation, (x, y) is the
        centre of the text block in both back ends - that is the only convention that
        keeps a rotated axis title and its SVG `translate/rotate` form in agreement.
        """
        self.ops.append({
            "op": "text", "x": x, "y": y, "s": str(s), "size": size, "anchor": anchor, "color": color,
            "bold": bold, "rotation": rotation, "baseline": baseline, "tracking": tracking,
        })
        self.texts.append({"text": str(s), "size": size, "anchor": anchor, "x": x, "y": y})

    # -- bookkeeping ------------------------------------------------------

    def _note_stroke(self, width, decorative=False):
        if width and width > 0:
            self.min_stroke = width if self.min_stroke is None else min(self.min_stroke, width)
            if not decorative:
                self.min_data_stroke = (width if self.min_data_stroke is None
                                        else min(self.min_data_stroke, width))

    def text_width(self, s, size, bold=False):
        return self.fonts.measure(s, size, bold=bold)

    # -- SVG ---------------------------------------------------------------

    def to_svg(self):
        parts = []
        w, h = self.width_pt, self.height_pt
        parts.append(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
            'width="%.3fpt" height="%.3fpt" viewBox="0 0 %.3f %.3f" '
            'data-dpi="%g" data-units="pt">\n'
            % (w, h, w, h, self.dpi)
        )
        parts.append(
            "<title>%s</title>\n" % _xml_escape(self.meta_title() if hasattr(self, "meta_title") else "scientific figure")
        )
        parts.append("<defs>\n")
        for i, hatch in enumerate(self._used_hatches()):
            parts.append(self._hatch_pattern_def(hatch, i))
        parts.append("</defs>\n")
        parts.append(
            '<rect x="0" y="0" width="%.3f" height="%.3f" fill="%s"/>\n' % (w, h, self.background)
        )
        for op in self.ops:
            parts.append(self._svg_op(op))
        parts.append("</svg>\n")
        return "".join(parts)

    def _used_hatches(self):
        seen = []
        for op in self.ops:
            hatch = op.get("hatch")
            if hatch and hatch not in seen:
                seen.append(hatch)
        return seen

    @staticmethod
    def _hatch_pattern_def(hatch, index):
        pid = "hatch_%d" % index
        stroke = "#444444"
        width = 0.5
        size = 4.0
        if hatch in ("//", "xx", "\\\\", "++", "**"):
            body = '<path d="M0,0 l4,4 M-1,3 l4,4 M3,-1 l4,4" stroke="%s" stroke-width="%.2f" fill="none"/>' % (stroke, width)
            if hatch == "xx":
                body += '<path d="M0,4 l4,-4 M-1,3 l4,-4 M3,5 l4,-4" stroke="%s" stroke-width="%.2f" fill="none"/>' % (stroke, width)
        elif hatch == "\\\\":
            body = '<path d="M0,4 l4,-4 M-1,3 l4,-4 M3,5 l4,-4" stroke="%s" stroke-width="%.2f" fill="none"/>' % (stroke, width)
        elif hatch == "..":
            body = '<circle cx="2" cy="2" r="0.5" fill="%s"/>' % stroke
            size = 4.0
        elif hatch == "||":
            body = '<path d="M2,0 l0,4" stroke="%s" stroke-width="%.2f" fill="none"/>' % (stroke, width)
        elif hatch == "++":
            body = '<path d="M2,0 l0,4 M0,2 l4,0" stroke="%s" stroke-width="%.2f" fill="none"/>' % (stroke, width)
        elif hatch == "oo":
            body = '<circle cx="2" cy="2" r="1.2" fill="none" stroke="%s" stroke-width="%.2f"/>' % (stroke, width)
        elif hatch == "**":
            body = '<path d="M2,0 l0,4 M0,2 l4,0 M0,0 l4,4 M0,4 l4,-4" stroke="%s" stroke-width="0.35" fill="none"/>' % stroke
        else:
            body = ""
        return (
            '<pattern id="%s" width="%.2f" height="%.2f" patternUnits="userSpaceOnUse" '
            'patternTransform="rotate(0)">%s</pattern>\n' % (pid, size, size, body)
        )

    def _hatch_id(self, hatch):
        for i, h in enumerate(self._used_hatches()):
            if h == hatch:
                return "hatch_%d" % i
        return None

    def _svg_op(self, op):
        kind = op["op"]
        if kind == "rect":
            attrs = self._fill_stroke(op)
            if op.get("hatch"):
                hid = self._hatch_id(op["hatch"])
                if hid:
                    attrs += ' fill="url(#%s)"' % hid
            return '<rect x="%.3f" y="%.3f" width="%.3f" height="%.3f"%s/>\n' % (
                op["x"], op["y"], op["w"], op["h"], attrs)
        if kind == "line":
            dash = ' stroke-dasharray="%s"' % _dash_str(op["dash"]) if op.get("dash") else ""
            cap = ' stroke-linecap="%s"' % op.get("cap", "butt")
            return '<line x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="%s" stroke-width="%.3f"%s%s/>\n' % (
                op["x1"], op["y1"], op["x2"], op["y2"], op["stroke"], op["stroke_width"], dash, cap)
        if kind == "polyline":
            pts = " ".join("%.3f,%.3f" % p for p in op["points"])
            dash = ' stroke-dasharray="%s"' % _dash_str(op["dash"]) if op.get("dash") else ""
            fill = op.get("fill") or "none"
            tag = "polygon" if op.get("closed") else "polyline"
            body = '<%s points="%s" fill="%s" stroke="%s" stroke-width="%.3f"%s stroke-linejoin="round"/>\n' % (
                tag, pts, fill, op["stroke"], op["stroke_width"], dash)
            if op.get("marker"):
                body += self._svg_markers(op)
            return body
        if kind == "polygon":
            pts = " ".join("%.3f,%.3f" % p for p in op["points"])
            attrs = self._fill_stroke(op)
            if op.get("hatch"):
                hid = self._hatch_id(op["hatch"])
                if hid:
                    attrs += ' fill="url(#%s)"' % hid
            return '<polygon points="%s"%s/>\n' % (pts, attrs)
        if kind == "circle":
            attrs = self._fill_stroke(op)
            return '<circle cx="%.3f" cy="%.3f" r="%.3f"%s/>\n' % (op["cx"], op["cy"], op["r"], attrs)
        if kind == "text":
            fam = self.fonts.family_for(op["s"])
            weight = ' font-weight="bold"' if op.get("bold") else ""
            anchor = {"start": "start", "middle": "middle", "end": "end"}.get(op["anchor"], "start")
            if op.get("rotation"):
                return ('<g transform="translate(%.3f %.3f) rotate(%.2f)">'
                        '<text x="0" y="0" font-family="%s" font-size="%.2fpt" fill="%s" text-anchor="middle" '
                        'dominant-baseline="central"%s>%s</text></g>\n') % (
                    op["x"], op["y"], op["rotation"], _xml_escape(fam), op["size"], op["color"], weight,
                    _xml_escape(op["s"]))
            return '<text x="%.3f" y="%.3f" font-family="%s" font-size="%.2fpt" fill="%s" text-anchor="%s"%s>%s</text>\n' % (
                op["x"], op["y"], _xml_escape(fam), op["size"], op["color"], anchor, weight,
                _xml_escape(op["s"]))
        return ""

    def _svg_markers(self, op):
        out = []
        marker = op.get("marker")
        size = op.get("marker_size", 2.0)
        for (x, y) in op["points"]:
            out.append(_svg_marker(marker, x, y, size, op.get("marker_fill") or op["stroke"]))
        return "".join(out)

    def _fill_stroke(self, op):
        fill = ' fill="%s"' % op["fill"] if op.get("fill") else ' fill="none"'
        if op.get("stroke"):
            fill += ' stroke="%s" stroke-width="%.3f"' % (op["stroke"], op.get("stroke_width", 0.5))
        return fill

    # -- PNG ---------------------------------------------------------------

    def to_png_bytes(self, scale=None):
        if Image is None:
            raise RuntimeError("Pillow is not installed; PNG output unavailable")
        scale = scale or (self.dpi / 72.0)
        w_px = max(1, int(round(self.width_pt * scale)))
        h_px = max(1, int(round(self.height_pt * scale)))
        base = Image.new("RGB", (w_px, h_px), hex_to_rgb(self.background))
        draw = ImageDraw.Draw(base)
        for op in self.ops:
            self._png_op(base, draw, op, scale)
        from io import BytesIO
        buf = BytesIO()
        base.save(buf, format="PNG", dpi=(self.dpi, self.dpi), optimize=False)
        return buf.getvalue()

    def _px(self, v, scale):
        return v * scale

    def _png_op(self, base, draw, op, scale):
        kind = op["op"]
        s = scale
        if kind == "rect":
            box = [self._px(op["x"], s), self._px(op["y"], s),
                   self._px(op["x"] + op["w"], s), self._px(op["y"] + op["h"], s)]
            if op.get("fill"):
                draw.rectangle(box, fill=hex_to_rgb(op["fill"]))
            if op.get("hatch"):
                self._png_hatch(base, box, op["hatch"], op.get("hatch_color", "#444444"), s)
            if op.get("stroke"):
                draw.rectangle(box, outline=hex_to_rgb(op["stroke"]),
                               width=max(1, int(round(op.get("stroke_width", 0.5) * s))))
        elif kind == "line":
            draw.line([self._px(op["x1"], s), self._px(op["y1"], s),
                       self._px(op["x2"], s), self._px(op["y2"], s)],
                      fill=hex_to_rgb(op["stroke"]),
                      width=max(1, int(round(op["stroke_width"] * s))))
        elif kind == "polyline":
            pts = [(self._px(x, s), self._px(y, s)) for x, y in op["points"]]
            if op.get("fill") and op.get("closed") and len(pts) >= 3:
                draw.polygon(pts, fill=hex_to_rgb(op["fill"]))
            if len(pts) >= 2:
                draw.line(pts, fill=hex_to_rgb(op["stroke"]),
                          width=max(1, int(round(op["stroke_width"] * s))), joint="curve")
            if op.get("marker"):
                for (x, y) in pts:
                    _png_marker(draw, op["marker"], x, y, op.get("marker_size", 2.0) * s,
                                 op.get("marker_fill") or op["stroke"])
        elif kind == "polygon":
            pts = [(self._px(x, s), self._px(y, s)) for x, y in op["points"]]
            if len(pts) >= 3:
                if op.get("fill"):
                    draw.polygon(pts, fill=hex_to_rgb(op["fill"]))
                if op.get("hatch"):
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    self._png_hatch(base, [min(xs), min(ys), max(xs), max(ys)],
                                    op["hatch"], op.get("hatch_color", "#444444"), s, mask=pts)
                if op.get("stroke"):
                    draw.line(pts + [pts[0]], fill=hex_to_rgb(op["stroke"]),
                              width=max(1, int(round(op.get("stroke_width", 0.5) * s))))
        elif kind == "circle":
            box = [self._px(op["cx"] - op["r"], s), self._px(op["cy"] - op["r"], s),
                   self._px(op["cx"] + op["r"], s), self._px(op["cy"] + op["r"], s)]
            draw.ellipse(box,
                         fill=hex_to_rgb(op["fill"]) if op.get("fill") else None,
                         outline=hex_to_rgb(op["stroke"]) if op.get("stroke") else None,
                         width=max(1, int(round(op.get("stroke_width", 0.5) * s))) if op.get("stroke") else 1)
        elif kind == "text":
            res = self._png_text(base, op, s)
            if res is not None:
                base.paste(res[0], res[1], res[2] if res[2] is not None else None)

    def _png_text(self, base, op, s):
        """Render text on a transparent layer so rotation does not clip neighbours.

        The layer is exactly the glyph bounding box, with the Pillow anchor point at
        (margin, margin); pasting that point at the requested position reproduces the
        SVG anchor semantics exactly. Rotation is applied about that same point.
        """
        from .common import has_cjk
        size = op["size"]
        bold = op.get("bold", False)
        cjk = has_cjk(op["s"])
        fnt = self.fonts.font(size, bold=bold, cjk=cjk, dpi_scale=s)
        if fnt is None:
            return None
        text = op["s"]
        h_anchor = {"start": "l", "middle": "m", "end": "r"}.get(op.get("anchor"), "l")
        v_anchor = "s" if op.get("baseline", True) else "a"
        anchor_str = h_anchor + v_anchor
        try:
            box = fnt.getbbox(text, anchor=anchor_str)
        except Exception:  # noqa: BLE001
            try:
                box = fnt.getbbox(text)
                anchor_str = "la"
            except Exception:  # noqa: BLE001
                return None
        m = max(3, int(round(size * s * 0.8)))
        w = max(1, int(math.ceil(box[2] - box[0])))
        h = max(1, int(math.ceil(box[3] - box[1])))
        if op.get("rotation"):
            # rotated text is positioned by the centre of its block, in both back ends
            rot_anchor = h_anchor + "m"
            try:
                rbox = fnt.getbbox(text, anchor=rot_anchor)
            except Exception:  # noqa: BLE001
                rbox = box
                rot_anchor = anchor_str
            rw = max(1, int(math.ceil(rbox[2] - rbox[0])))
            rh = max(1, int(math.ceil(rbox[3] - rbox[1])))
            layer = Image.new("RGBA", (rw + 2 * m, rh + 2 * m), (0, 0, 0, 0))
            d = ImageDraw.Draw(layer)
            colour = hex_to_rgb(op["color"]) + (255,)
            # the drawing position IS the anchor position, so the anchor lands at
            # (m - rbox[0], m - rbox[1]) inside the layer
            ax_l = m - rbox[0]
            ay_l = m - rbox[1]
            try:
                d.text((ax_l, ay_l), text, font=fnt, fill=colour, anchor=rot_anchor)
            except Exception:  # noqa: BLE001
                return None
            # rotating about the anchor keeps that point at the centre of the expanded
            # image, which the paste below aligns with (x, y)
            layer = layer.rotate(-op["rotation"], center=(ax_l, ay_l), expand=True,
                                 resample=Image.BICUBIC)
            cw, ch = layer.size
            return layer, (int(round(self._px(op["x"], s) - cw / 2.0)),
                           int(round(self._px(op["y"], s) - ch / 2.0))), layer
        layer = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        colour = hex_to_rgb(op["color"]) + (255,)
        try:
            d.text((m - box[0], m - box[1]), text, font=fnt, fill=colour, anchor=anchor_str)
        except Exception:  # noqa: BLE001
            return None
        # the anchor sits at (m - box[0], m - box[1]) inside the layer
        return layer, (int(round(self._px(op["x"], s) - (m - box[0]))),
                       int(round(self._px(op["y"], s) - (m - box[1])))), layer

    def _png_hatch(self, base, box, hatch, color, scale, mask=None):
        from PIL import ImageDraw as _D
        x0, y0, x1, y1 = [int(round(v)) for v in box]
        if x1 <= x0 or y1 <= y0:
            return
        layer = Image.new("RGBA", (x1 - x0 + 2, y1 - y0 + 2), (0, 0, 0, 0))
        d = _D.Draw(layer)
        step = max(3, int(round(3.2 * scale)))
        w = max(1, int(round(0.6 * scale)))
        rgb = hex_to_rgb(color) + (255,)
        width, height = layer.size
        if hatch in ("//",):
            for i in range(-height, width, step):
                d.line([(i, height), (i + height, 0)], fill=rgb, width=w)
        elif hatch == "\\\\":
            for i in range(0, width + height, step):
                d.line([(i, 0), (i - height, height)], fill=rgb, width=w)
        elif hatch == "xx":
            for i in range(-height, width, step):
                d.line([(i, height), (i + height, 0)], fill=rgb, width=w)
            for i in range(0, width + height, step):
                d.line([(i, 0), (i - height, height)], fill=rgb, width=w)
        elif hatch == "..":
            r = max(1, int(round(0.5 * scale)))
            for yy in range(step // 2, height, step):
                for xx in range(step // 2, width, step):
                    d.ellipse([xx - r, yy - r, xx + r, yy + r], fill=rgb)
        elif hatch == "||":
            for i in range(step // 2, width, step):
                d.line([(i, 0), (i, height)], fill=rgb, width=w)
        elif hatch == "++":
            for i in range(step // 2, width, step):
                d.line([(i, 0), (i, height)], fill=rgb, width=w)
            for j in range(step // 2, height, step):
                d.line([(0, j), (width, j)], fill=rgb, width=w)
        elif hatch == "oo":
            r = max(1, int(round(1.2 * scale)))
            for yy in range(step // 2, height, step):
                for xx in range(step // 2, width, step):
                    d.ellipse([xx - r, yy - r, xx + r, yy + r], outline=rgb, width=w)
        elif hatch == "**":
            for i in range(-height, width, step):
                d.line([(i, height), (i + height, 0)], fill=rgb, width=w)
            for i in range(0, width + height, step):
                d.line([(i, 0), (i - height, height)], fill=rgb, width=w)
            for i in range(step // 2, width, step):
                d.line([(i, 0), (i, height)], fill=rgb, width=w)
        if mask is not None:
            m = Image.new("L", layer.size, 0)
            md = _D.Draw(m)
            md.polygon([(px - x0, py - y0) for px, py in mask], fill=255)
            layer.putalpha(Image.composite(layer.getchannel("A"), Image.new("L", layer.size, 0), m))
        base.paste(layer, (x0 - 1, y0 - 1), layer)


def _svg_marker(kind, x, y, size, fill):
    r = size / 2.0
    if kind in ("o", "circle"):
        return '<circle cx="%.3f" cy="%.3f" r="%.2f" fill="%s"/>\n' % (x, y, r, fill)
    if kind == "s":
        return '<rect x="%.3f" y="%.3f" width="%.2f" height="%.2f" fill="%s"/>\n' % (x - r, y - r, size, size, fill)
    if kind == "^":
        pts = "%.3f,%.3f %.3f,%.3f %.3f,%.3f" % (x, y - r, x - r, y + r, x + r, y + r)
        return '<polygon points="%s" fill="%s"/>\n' % (pts, fill)
    if kind == "v":
        pts = "%.3f,%.3f %.3f,%.3f %.3f,%.3f" % (x, y + r, x - r, y - r, x + r, y - r)
        return '<polygon points="%s" fill="%s"/>\n' % (pts, fill)
    if kind == "D":
        pts = "%.3f,%.3f %.3f,%.3f %.3f,%.3f %.3f,%.3f" % (x, y - r, x + r, y, x, y + r, x - r, y)
        return '<polygon points="%s" fill="%s"/>\n' % (pts, fill)
    if kind == "P":
        return '<rect x="%.3f" y="%.3f" width="%.2f" height="%.2f" fill="none" stroke="%s" stroke-width="0.8"/>\n' % (
            x - r, y - r, size, size, fill)
    if kind in ("X", "*"):
        return ('<path d="M%.3f,%.3f L%.3f,%.3f M%.3f,%.3f L%.3f,%.3f" stroke="%s" stroke-width="0.8" fill="none"/>\n'
                % (x - r, y - r, x + r, y + r, x - r, y + r, x + r, y - r, fill))
    return '<circle cx="%.3f" cy="%.3f" r="%.2f" fill="%s"/>\n' % (x, y, r, fill)


def _png_marker(draw, kind, x, y, size, fill):
    r = size / 2.0
    rgb = hex_to_rgb(fill)
    if kind in ("o", "circle", None):
        draw.ellipse([x - r, y - r, x + r, y + r], fill=rgb)
    elif kind == "s":
        draw.rectangle([x - r, y - r, x + r, y + r], fill=rgb)
    elif kind == "^":
        draw.polygon([(x, y - r), (x - r, y + r), (x + r, y + r)], fill=rgb)
    elif kind == "v":
        draw.polygon([(x, y + r), (x - r, y - r), (x + r, y - r)], fill=rgb)
    elif kind == "D":
        draw.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)], fill=rgb)
    elif kind == "P":
        draw.rectangle([x - r, y - r, x + r, y + r], outline=rgb, width=1)
    elif kind in ("X", "*"):
        draw.line([(x - r, y - r), (x + r, y + r)], fill=rgb, width=1)
        draw.line([(x - r, y + r), (x + r, y - r)], fill=rgb, width=1)
    else:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=rgb)


def _dash_str(dash):
    if isinstance(dash, str):
        return dash
    try:
        return " ".join("%.2f" % d for d in dash)
    except TypeError:
        return "3 2"


def _xml_escape(text):
    return (str(text)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;"))


# ------------------------------------------------------------------- helpers


def write_pdf_from_svg(svg_path, pdf_path):
    """Convert SVG to PDF if a converter is present; return the tool used or None.

    We do not ship a PDF writer, because a hand-written one would either embed no
    fonts or re-implement TrueType subsetting. Calling an existing converter keeps the
    claim honest: the output is a real PDF with the fonts embedded by that tool.
    """
    for tool, cmd in (
        ("inkscape", ["inkscape", svg_path, "--export-filename=%s" % pdf_path]),
        ("rsvg-convert", ["rsvg-convert", "-f", "pdf", "-o", pdf_path, svg_path]),
        ("cairosvg", ["cairosvg", svg_path, "-o", pdf_path]),
    ):
        exe = shutil.which(tool)
        if not exe:
            continue
        try:
            import subprocess
            proc = subprocess.run([exe] + cmd[1:], capture_output=True, timeout=120)
            if proc.returncode == 0 and os.path.isfile(pdf_path):
                return tool
        except Exception:  # noqa: BLE001
            continue
    return None
