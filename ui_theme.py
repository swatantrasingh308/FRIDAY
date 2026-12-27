"""
Centralized visual theme, typography, and vector drawing primitives for the
F.R.I.D.A.Y. — Indian Spider-Man Command Centre desktop interface.

Keeping every colour token, font family, and angular frame geometry here ensures
the entire application (header, sidebars, HUD, overlays, splash screen) shares
one cohesive visual language while remaining easy to retint live via the
existing accent colour picker.
"""

from __future__ import annotations

import colorsys
import math
import platform
from pathlib import Path

from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QFontDatabase, QLinearGradient, QPainter,
    QPainterPath, QPen, QPolygonF, QRadialGradient,
)

_OS = platform.system()
ASSETS_DIR = Path(__file__).resolve().parent / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"


class Theme:
    """Exact Indian Spider-Man Command Centre colour palette."""
    # Core surfaces
    NAVY_DEEP    = "#030B1B"   # Deep midnight navy
    OBSIDIAN     = "#02050D"   # Obsidian black
    PANEL_GLASS  = "#071124"   # Translucent card base
    PANEL_INNER  = "#0A172F"   # Nested metric / input surface
    PANEL_HDR    = "#080D1C"   # Header / footer base

    # Signature Spider-Man India accents
    CRIMSON      = "#E50924"   # Spider crimson red
    ELECTRIC_RED = "#FF3040"   # Electric red glow
    CRIMSON_DARK = "#5C0614"   # Deep border / shadow crimson
    CRIMSON_MUTE = "#8B0D20"   # Subtle crimson outline

    # Holographic cyan & blue
    CYAN         = "#00D9FF"   # Holographic cyan
    CYAN_DIM     = "#007FA3"
    CYAN_GHOST   = "#052338"
    ROYAL_BLUE   = "#005B96"

    # Indian heritage warm accents
    SAFFRON      = "#FF8C00"   # Saffron orange
    GOLD         = "#FFB547"   # Metallic gold
    GOLD_BRIGHT  = "#FFE099"   # Specular gold highlight

    # Status / semantic
    GREEN        = "#00F5A0"   # Active green
    GREEN_DIM    = "#00A36C"
    PURPLE       = "#A855F7"   # GPU bar accent
    AMBER        = "#FFB547"   # Warning
    ERROR_RED    = "#FF3040"   # Error

    # Typography
    TEXT_PRIMARY = "#F2F5FF"   # Primary text
    TEXT_MED     = "#B8C7E0"   # Secondary readable text
    TEXT_DIM     = "#6E82A3"   # Muted labels / timestamps
    BORDER_SOFT  = "#1E2D47"   # Subtle divider
    BAR_BG       = "#06142A"   # Progress bar track


# ── Font Loading ─────────────────────────────────────────────────────────────

_FONTS_LOADED = False
_HEADING_FAMILY = "Bahnschrift" if _OS == "Windows" else "Orbitron"
_UI_FAMILY      = "Segoe UI" if _OS == "Windows" else ("SF Pro Text" if _OS == "Darwin" else "Inter")
_MONO_FAMILY    = "Consolas" if _OS == "Windows" else ("Menlo" if _OS == "Darwin" else "DejaVu Sans Mono")
_LOGO_FAMILY    = "Bahnschrift" if _OS == "Windows" else "Orbitron"


def load_bundled_fonts() -> None:
    """Register any bundled TTF/OTF fonts in `assets/fonts/` and pick the best
    available futuristic families without failing on offline or minimal hosts."""
    global _FONTS_LOADED, _HEADING_FAMILY, _UI_FAMILY, _MONO_FAMILY, _LOGO_FAMILY
    if _FONTS_LOADED:
        return
    _FONTS_LOADED = True

    if FONTS_DIR.is_dir():
        for ext in ("*.ttf", "*.otf"):
            for fp in sorted(FONTS_DIR.glob(ext)):
                try:
                    QFontDatabase.addApplicationFont(str(fp))
                except Exception:
                    pass

    available = set(QFontDatabase.families())

    def _pick(candidates: list[str], fallback: str) -> str:
        for name in candidates:
            if name in available:
                return name
        return fallback

    _HEADING_FAMILY = _pick(
        ["Orbitron", "Oxanium", "Bahnschrift SemiBold", "Bahnschrift", "Eurostile", "Trebuchet MS"],
        _HEADING_FAMILY,
    )
    _LOGO_FAMILY = _pick(
        ["Orbitron", "Oxanium", "Bahnschrift", "Agency FB", "Impact"],
        _LOGO_FAMILY,
    )
    _UI_FAMILY = _pick(
        ["Rajdhani", "Inter", "Segoe UI", "SF Pro Text", "Bahnschrift"],
        _UI_FAMILY,
    )
    _MONO_FAMILY = _pick(
        ["JetBrains Mono", "Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono"],
        _MONO_FAMILY,
    )


def heading_font(size: int, bold: bool = True, letter_spacing: float = 1.2) -> QFont:
    load_bundled_fonts()
    f = QFont(_HEADING_FAMILY, size)
    f.setWeight(QFont.Weight.Bold if bold else QFont.Weight.DemiBold)
    if letter_spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, letter_spacing)
    return f


def logo_font(size: int) -> QFont:
    load_bundled_fonts()
    f = QFont(_LOGO_FAMILY, size)
    f.setWeight(QFont.Weight.Black)
    f.setItalic(True)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3.0)
    return f


def ui_font(size: int, bold: bool = False) -> QFont:
    load_bundled_fonts()
    f = QFont(_UI_FAMILY, size)
    if bold:
        f.setWeight(QFont.Weight.Bold if _UI_FAMILY == "Rajdhani" else QFont.Weight.DemiBold)
    elif _UI_FAMILY == "Rajdhani":
        f.setWeight(QFont.Weight.Medium)
    return f


def mono_font(size: int, bold: bool = False) -> QFont:
    load_bundled_fonts()
    f = QFont(_MONO_FAMILY, size)
    if bold:
        f.setWeight(QFont.Weight.Bold)
    return f


def qcol(hex_str: str, alpha: int = 255) -> QColor:
    c = QColor(hex_str)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def mix_color(c1: QColor, c2: QColor, t: float) -> QColor:
    """Linearly interpolate between two QColors."""
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c1.red()   + (c2.red()   - c1.red())   * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue()  + (c2.blue()  - c1.blue())  * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


def shift_hue(hex_str: str, delta_h: float) -> str:
    c = QColor(hex_str)
    h, s, v = colorsys.rgb_to_hsv(c.redF(), c.greenF(), c.blueF())
    r, g, b = colorsys.hsv_to_rgb((h + delta_h) % 1.0, s, v)
    return "#{:02x}{:02x}{:02x}".format(
        int(r * 255 + 0.5), int(g * 255 + 0.5), int(b * 255 + 0.5)
    )


# ── Angular Cut-Corner Geometry ──────────────────────────────────────────────

def chamfer_path(rect: QRectF, cut: float = 10.0,
                 tl: bool = True, tr: bool = True,
                 br: bool = True, bl: bool = True) -> QPainterPath:
    """Return a clean angular chamfered rectangle QPainterPath."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    c = max(0.0, min(cut, min(w, h) * 0.4))
    path = QPainterPath()
    path.moveTo(x + (c if tl else 0), y)
    path.lineTo(x + w - (c if tr else 0), y)
    if tr:
        path.lineTo(x + w, y + c)
    path.lineTo(x + w, y + h - (c if br else 0))
    if br:
        path.lineTo(x + w - c, y + h)
    path.lineTo(x + (c if bl else 0), y + h)
    if bl:
        path.lineTo(x, y + h - c)
    path.lineTo(x, y + (c if tl else 0))
    path.closeSubpath()
    return path


def draw_angular_panel(p: QPainter, rect: QRectF, cut: float = 11.0,
                       bg_top: QColor | None = None,
                       bg_bot: QColor | None = None,
                       border_color: QColor | None = None,
                       glow_color: QColor | None = None,
                       accent_corners: bool = True,
                       reduced_effects: bool = False) -> None:
    """Paint a translucent dark navy panel with glowing crimson chamfered frame."""
    if bg_top is None:
        bg_top = qcol(Theme.PANEL_GLASS, 212)
    if bg_bot is None:
        bg_bot = qcol(Theme.OBSIDIAN, 224)
    if border_color is None:
        border_color = qcol(Theme.CRIMSON, 185)
    if glow_color is None:
        glow_color = qcol(Theme.ELECTRIC_RED, 55)

    path = chamfer_path(rect.adjusted(1.5, 1.5, -1.5, -1.5), cut=cut)

    # Outer soft crimson glow
    if not reduced_effects and glow_color.alpha() > 0:
        p.setBrush(Qt.BrushStyle.NoBrush)
        for gw, ga in ((5.0, 0.28), (3.0, 0.55)):
            gc = QColor(glow_color)
            gc.setAlpha(int(glow_color.alpha() * ga))
            p.setPen(QPen(gc, gw))
            p.drawPath(path)

    # Glass fill gradient
    grad = QLinearGradient(rect.left(), rect.top(), rect.left(), rect.bottom())
    grad.setColorAt(0.0, bg_top)
    grad.setColorAt(1.0, bg_bot)
    p.setBrush(QBrush(grad))
    p.setPen(QPen(border_color, 1.25))
    p.drawPath(path)

    # Inner crisp highlight line along top edge
    if not reduced_effects:
        p.setPen(QPen(qcol(Theme.ELECTRIC_RED, 95), 0.9))
        p.drawLine(QPointF(rect.left() + cut + 4, rect.top() + 2.8),
                   QPointF(rect.right() - cut - 4, rect.top() + 2.8))

    # Bright angular bevel accents on corners
    if accent_corners:
        c = cut
        arm = min(20.0, min(rect.width(), rect.height()) * 0.14)
        p.setPen(QPen(qcol(Theme.ELECTRIC_RED, 220), 1.8))
        # Top-left accent
        p.drawLine(QPointF(rect.left() + 1.5, rect.top() + c + arm * 0.6),
                   QPointF(rect.left() + 1.5, rect.top() + c))
        p.drawLine(QPointF(rect.left() + 1.5, rect.top() + c),
                   QPointF(rect.left() + c, rect.top() + 1.5))
        p.drawLine(QPointF(rect.left() + c, rect.top() + 1.5),
                   QPointF(rect.left() + c + arm, rect.top() + 1.5))
        # Bottom-right accent
        p.drawLine(QPointF(rect.right() - 1.5, rect.bottom() - c - arm * 0.6),
                   QPointF(rect.right() - 1.5, rect.bottom() - c))
        p.drawLine(QPointF(rect.right() - 1.5, rect.bottom() - c),
                   QPointF(rect.right() - c, rect.bottom() - 1.5))
        p.drawLine(QPointF(rect.right() - c, rect.bottom() - 1.5),
                   QPointF(rect.right() - c - arm, rect.bottom() - 1.5))


# ── Spiderweb Corner Decorations ─────────────────────────────────────────────

def draw_corner_web(p: QPainter, origin: QPointF, radius: float,
                    start_deg: float, span_deg: float,
                    color: QColor, spokes: int = 6, rings: int = 5,
                    line_width: float = 0.8) -> None:
    """Draw a delicate radial spiderweb tucked into a panel or viewport corner."""
    if radius < 12 or spokes < 2 or rings < 1:
        return
    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, line_width))

    ox, oy = origin.x(), origin.y()
    angles = [math.radians(start_deg + span_deg * i / (spokes - 1)) for i in range(spokes)]

    # Radial spokes
    spoke_lines = []
    for a in angles:
        spoke_lines.append(QLineF(ox, oy, ox + math.cos(a) * radius, oy + math.sin(a) * radius))
    p.drawLines(spoke_lines)

    # Scalloped concentric web strands
    ring_col = QColor(color)
    ring_col.setAlpha(max(12, int(color.alpha() * 0.82)))
    p.setPen(QPen(ring_col, max(0.55, line_width * 0.8)))
    for r_i in range(1, rings + 1):
        rr = radius * (r_i / (rings + 0.35))
        path = QPainterPath()
        for s_i in range(spokes - 1):
            a0, a1 = angles[s_i], angles[s_i + 1]
            p0 = QPointF(ox + math.cos(a0) * rr, oy + math.sin(a0) * rr)
            p1 = QPointF(ox + math.cos(a1) * rr, oy + math.sin(a1) * rr)
            am = 0.5 * (a0 + a1)
            sag = rr * 0.86
            ctrl = QPointF(ox + math.cos(am) * sag, oy + math.sin(am) * sag)
            if s_i == 0:
                path.moveTo(p0)
            path.quadTo(ctrl, p1)
        p.drawPath(path)
    p.restore()


# ── Custom Vector Emblems (Spider, DIMISI Logo, Diamond Bullet) ──────────────

def draw_spider_emblem(p: QPainter, cx: float, cy: float, size: float,
                       fill: QColor, outline: QColor | None = None,
                       glow: QColor | None = None,
                       sharp_header_style: bool = False) -> None:
    """Crisp symmetrical vector spider emblem.
    `sharp_header_style=True` renders the tall angular Spider-Man India header
    crest; False renders the sleek metallic chest emblem."""
    s = size
    p.save()
    p.translate(cx, cy)

    def _build_half(side: float) -> QPainterPath:
        path = QPainterPath()
        if sharp_header_style:
            # Sleek pointed head/thorax/abdomen half
            path.moveTo(0, -0.34 * s)
            path.lineTo(0.08 * s * side, -0.22 * s)
            path.lineTo(0.11 * s * side, -0.05 * s)
            path.lineTo(0.06 * s * side, 0.08 * s)
            path.lineTo(0.12 * s * side, 0.24 * s)
            path.lineTo(0, 0.52 * s)
            path.closeSubpath()
        else:
            path.moveTo(0, -0.26 * s)
            path.lineTo(0.08 * s * side, -0.15 * s)
            path.lineTo(0.07 * s * side, -0.02 * s)
            path.lineTo(0.11 * s * side, 0.14 * s)
            path.lineTo(0, 0.34 * s)
            path.closeSubpath()
        return path

    def _legs_for_side(side: float) -> list[QPainterPath]:
        if sharp_header_style:
            specs = [
                # (start, elbow1, elbow2, tip)
                ((0.08, -0.14), (0.34, -0.36), (0.44, -0.78), (0.38, -0.98)),
                ((0.10, -0.05), (0.48, -0.20), (0.62, -0.58), (0.58, -0.78)),
                ((0.09,  0.04), (0.48,  0.06), (0.62,  0.38), (0.54,  0.64)),
                ((0.07,  0.14), (0.36,  0.28), (0.44,  0.64), (0.34,  0.88)),
            ]
        else:
            specs = [
                ((0.07, -0.12), (0.36, -0.30), (0.52, -0.60), (0.46, -0.76)),
                ((0.08, -0.04), (0.44, -0.14), (0.66, -0.34), (0.72, -0.50)),
                ((0.08,  0.04), (0.44,  0.10), (0.62,  0.36), (0.58,  0.54)),
                ((0.07,  0.12), (0.34,  0.28), (0.40,  0.58), (0.30,  0.76)),
            ]
        out = []
        for a, b, c, d in specs:
            lp = QPainterPath()
            lp.moveTo(a[0] * s * side, a[1] * s)
            lp.lineTo(b[0] * s * side, b[1] * s)
            lp.lineTo(c[0] * s * side, c[1] * s)
            lp.lineTo(d[0] * s * side, d[1] * s)
            out.append(lp)
        return out

    # Optional ambient glow pass
    if glow is not None and glow.alpha() > 0:
        g_pen = QPen(glow, max(2.2, s * 0.13), Qt.PenStyle.SolidLine,
                     Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin)
        p.setPen(g_pen)
        p.setBrush(QBrush(glow))
        for side in (-1.0, 1.0):
            p.drawPath(_build_half(side))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for side in (-1.0, 1.0):
            for lp in _legs_for_side(side):
                p.drawPath(lp)

    # Legs
    leg_w = max(1.4, s * (0.062 if sharp_header_style else 0.048))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(outline or fill, leg_w, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin))
    for side in (-1.0, 1.0):
        for lp in _legs_for_side(side):
            p.drawPath(lp)

    # Crisp inner leg highlight
    if outline is not None:
        p.setPen(QPen(fill, max(0.8, leg_w * 0.52), Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.MiterJoin))
        for side in (-1.0, 1.0):
            for lp in _legs_for_side(side):
                p.drawPath(lp)

    # Body
    p.setBrush(QBrush(fill))
    p.setPen(QPen(outline, max(0.7, s * 0.02)) if outline is not None else Qt.PenStyle.NoPen)
    for side in (-1.0, 1.0):
        p.drawPath(_build_half(side))

    p.restore()


_DIMISI_MARK_PM = None


def _get_dimisi_mark():
    global _DIMISI_MARK_PM
    if _DIMISI_MARK_PM is None:
        from PyQt6.QtGui import QPixmap
        p = ASSETS_DIR / "dimisi_mark.png"
        if p.is_file():
            pm = QPixmap(str(p))
            if not pm.isNull():
                _DIMISI_MARK_PM = pm
    return _DIMISI_MARK_PM


def draw_dimisi_logo(p: QPainter, rect: QRectF) -> None:
    """Official DIMISI chrome monogram mark (falls back to geometric mark if missing)."""
    p.save()
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.50

    pm = _get_dimisi_mark()
    if pm is not None:
        # Soft luminous backdrop so the dark metallic edges stay crisp on midnight navy
        glow = QRadialGradient(cx, cy, r * 1.25)
        glow.setColorAt(0.0, qcol("#E6F4FF", 78))
        glow.setColorAt(0.55, qcol("#00D9FF", 32))
        glow.setColorAt(1.0, qcol("#000000", 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), r * 1.22, r * 1.22)

        scaled = pm.scaled(
            max(1, int(rect.width())),
            max(1, int(rect.height())),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        dx = rect.left() + (rect.width() - scaled.width()) / 2.0
        dy = rect.top() + (rect.height() - scaled.height()) / 2.0
        p.drawPixmap(QPointF(dx, dy), scaled)
        p.restore()
        return

    # Fallback geometric mark if asset missing
    s = min(rect.width(), rect.height())
    r = s * 0.44
    glow = QRadialGradient(cx, cy, r * 1.4)
    glow.setColorAt(0.0, qcol(Theme.SAFFRON, 90))
    glow.setColorAt(1.0, qcol(Theme.SAFFRON, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(glow))
    p.drawEllipse(QPointF(cx, cy), r * 1.35, r * 1.35)
    grad = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
    grad.setColorAt(0.0, qcol(Theme.GOLD_BRIGHT))
    grad.setColorAt(0.45, qcol(Theme.GOLD))
    grad.setColorAt(1.0, qcol(Theme.SAFFRON))
    outer = QPainterPath()
    outer.moveTo(cx - r * 0.52, cy - r * 0.84)
    outer.lineTo(cx + r * 0.18, cy - r * 0.84)
    outer.lineTo(cx + r * 0.88, cy - r * 0.26)
    outer.lineTo(cx + r * 0.88, cy + r * 0.26)
    outer.lineTo(cx + r * 0.18, cy + r * 0.84)
    outer.lineTo(cx - r * 0.52, cy + r * 0.84)
    outer.lineTo(cx - r * 0.18, cy + r * 0.44)
    outer.lineTo(cx + r * 0.14, cy + r * 0.44)
    outer.lineTo(cx + r * 0.42, cy + r * 0.18)
    outer.lineTo(cx + r * 0.42, cy - r * 0.18)
    outer.lineTo(cx + r * 0.14, cy - r * 0.44)
    outer.lineTo(cx - r * 0.18, cy - r * 0.44)
    outer.closeSubpath()
    p.setBrush(QBrush(grad))
    p.setPen(QPen(qcol(Theme.GOLD_BRIGHT, 140), 0.7))
    p.drawPath(outer)
    p.restore()


def draw_diamond_marker(p: QPainter, cx: float, cy: float, r: float,
                        color: QColor | None = None) -> None:
    """Small glowing crimson diamond header marker matching the reference UI."""
    col = color or qcol(Theme.ELECTRIC_RED)
    p.save()
    p.setBrush(QBrush(col))
    p.setPen(Qt.PenStyle.NoPen)
    poly = QPolygonF([
        QPointF(cx, cy - r),
        QPointF(cx + r * 0.85, cy),
        QPointF(cx, cy + r),
        QPointF(cx - r * 0.85, cy),
    ])
    p.drawPolygon(poly)
    # Inner bright core
    p.setBrush(QBrush(qcol("#FFD0D6", 200)))
    r2 = r * 0.42
    p.drawPolygon(QPolygonF([
        QPointF(cx, cy - r2),
        QPointF(cx + r2 * 0.85, cy),
        QPointF(cx, cy + r2),
        QPointF(cx - r2 * 0.85, cy),
    ]))
    p.restore()


def draw_indian_mandala_arc(p: QPainter, cx: float, cy: float, radius: float,
                            start_deg: float, span_deg: float,
                            color: QColor, petals: int = 12) -> None:
    """Subtle Indian lotus/mandala geometric flourish for side borders of upload zone."""
    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, 1.0))
    box = QRectF(cx - radius, cy - radius, radius * 2, radius * 2)
    p.drawArc(box, int(start_deg * 16), int(span_deg * 16))
    r2 = radius * 0.78
    p.drawArc(QRectF(cx - r2, cy - r2, r2 * 2, r2 * 2), int(start_deg * 16), int(span_deg * 16))

    for i in range(petals):
        a = math.radians(start_deg + span_deg * (i + 0.5) / petals)
        ca, sa = math.cos(a), math.sin(a)
        tip = QPointF(cx + ca * radius * 0.96, cy - sa * radius * 0.96)
        base = QPointF(cx + ca * radius * 0.52, cy - sa * radius * 0.52)
        side = QPointF(-sa * radius * 0.12, -ca * radius * 0.12)
        mid = QPointF(0.5 * (tip.x() + base.x()), 0.5 * (tip.y() + base.y()))
        petal = QPainterPath()
        petal.moveTo(base)
        petal.quadTo(mid + side, tip)
        petal.quadTo(mid - side, base)
        p.drawPath(petal)
    p.restore()
