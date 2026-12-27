"""
Reusable custom PyQt6 widgets for the F.R.I.D.A.Y. Indian Spider-Man Command Centre.
All visuals are vector-rendered or composited from standalone artwork assets —
zero screenshots or fake static controls.
"""

from __future__ import annotations

import math
from pathlib import Path

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QPointF, QPropertyAnimation, QRectF, Qt, QTimer,
)
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen,
    QPixmap, QPolygonF, QRadialGradient,
)
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ui_theme import (
    ASSETS_DIR, Theme, chamfer_path, draw_angular_panel, draw_corner_web,
    draw_diamond_marker, draw_dimisi_logo, draw_spider_emblem,
    heading_font, logo_font, mono_font, qcol, ui_font,
)


def _load_pixmap(name: str) -> QPixmap | None:
    path = ASSETS_DIR / name
    if path.is_file():
        pm = QPixmap(str(path))
        if not pm.isNull():
            return pm
    return None


# ── Custom Vector Hardware & Status Icons ────────────────────────────────────

def draw_vector_icon(p: QPainter, kind: str, rect: QRectF, color: QColor) -> None:
    """Crisp thin-stroke technical icons for System Monitor & status chips."""
    p.save()
    cx, cy = rect.center().x(), rect.center().y()
    s = min(rect.width(), rect.height()) * 0.44
    pen = QPen(color, max(1.15, s * 0.14), Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "cpu":
        core = QRectF(cx - s * 0.56, cy - s * 0.56, s * 1.12, s * 1.12)
        p.drawRoundedRect(core, 2.0, 2.0)
        inner = QRectF(cx - s * 0.28, cy - s * 0.28, s * 0.56, s * 0.56)
        p.setBrush(QBrush(qcol(color.name(), 65)))
        p.drawRect(inner)
        for off in (-0.32, 0.0, 0.32):
            p.drawLine(QPointF(cx + s * off, cy - s * 0.56), QPointF(cx + s * off, cy - s * 0.90))
            p.drawLine(QPointF(cx + s * off, cy + s * 0.56), QPointF(cx + s * off, cy + s * 0.90))
            p.drawLine(QPointF(cx - s * 0.56, cy + s * off), QPointF(cx - s * 0.90, cy + s * off))
            p.drawLine(QPointF(cx + s * 0.56, cy + s * off), QPointF(cx + s * 0.90, cy + s * off))

    elif kind == "mem":
        body = QRectF(cx - s * 0.86, cy - s * 0.46, s * 1.72, s * 0.82)
        p.drawRoundedRect(body, 1.8, 1.8)
        for off in (-0.45, 0.0, 0.45):
            p.drawRect(QRectF(cx + s * (off - 0.14), cy - s * 0.22, s * 0.28, s * 0.34))
        for off in (-0.60, -0.30, 0.0, 0.30, 0.60):
            p.drawLine(QPointF(cx + s * off, cy + s * 0.38), QPointF(cx + s * off, cy + s * 0.62))

    elif kind == "net":
        for rad in (0.36, 0.68, 1.00):
            box = QRectF(cx - s * rad, cy - s * rad + s * 0.34, s * rad * 2, s * rad * 2)
            p.drawArc(box, 38 * 16, 104 * 16)
        p.setBrush(QBrush(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy + s * 0.44), max(1.4, s * 0.16), max(1.4, s * 0.16))

    elif kind == "gpu":
        card = QRectF(cx - s * 0.88, cy - s * 0.50, s * 1.76, s * 0.92)
        p.drawRoundedRect(card, 1.8, 1.8)
        p.drawEllipse(QPointF(cx - s * 0.26, cy - s * 0.04), s * 0.28, s * 0.28)
        p.drawEllipse(QPointF(cx + s * 0.36, cy - s * 0.04), s * 0.22, s * 0.22)
        p.drawLine(QPointF(cx - s * 0.45, cy + s * 0.60), QPointF(cx + s * 0.45, cy + s * 0.60))

    elif kind == "temp":
        bulb_y = cy + s * 0.44
        p.drawLine(QPointF(cx - s * 0.22, cy - s * 0.72), QPointF(cx - s * 0.22, bulb_y - s * 0.14))
        p.drawLine(QPointF(cx + s * 0.22, cy - s * 0.72), QPointF(cx + s * 0.22, bulb_y - s * 0.14))
        p.drawArc(QRectF(cx - s * 0.22, cy - s * 0.92, s * 0.44, s * 0.40), 0, 180 * 16)
        p.drawEllipse(QPointF(cx, bulb_y), s * 0.36, s * 0.36)
        p.setBrush(QBrush(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, bulb_y), s * 0.19, s * 0.19)
        p.drawLine(QPointF(cx, bulb_y), QPointF(cx, cy - s * 0.20))

    elif kind == "clock":
        p.drawEllipse(QPointF(cx, cy), s * 0.78, s * 0.78)
        p.drawLine(QPointF(cx, cy), QPointF(cx, cy - s * 0.45))
        p.drawLine(QPointF(cx, cy), QPointF(cx + s * 0.36, cy + s * 0.16))

    elif kind == "os":
        g = s * 0.12
        hw = s * 0.68
        p.setBrush(QBrush(qcol(color.name(), 170)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(cx - hw, cy - hw, hw - g, hw - g))
        p.drawRect(QRectF(cx + g, cy - hw, hw - g, hw - g))
        p.drawRect(QRectF(cx - hw, cy + g, hw - g, hw - g))
        p.drawRect(QRectF(cx + g, cy + g, hw - g, hw - g))

    elif kind == "core":
        # Stylized hexagonal AI core emblem
        hex_p = QPolygonF([
            QPointF(cx + s * 0.85 * math.cos(math.radians(60 * i - 30)),
                    cy + s * 0.85 * math.sin(math.radians(60 * i - 30)))
            for i in range(6)
        ])
        p.drawPolygon(hex_p)
        p.setBrush(QBrush(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), s * 0.24, s * 0.24)

    elif kind == "shield":
        sh = QPainterPath()
        sh.moveTo(cx, cy - s * 0.86)
        sh.lineTo(cx + s * 0.70, cy - s * 0.56)
        sh.lineTo(cx + s * 0.60, cy + s * 0.14)
        sh.quadTo(cx + s * 0.34, cy + s * 0.68, cx, cy + s * 0.90)
        sh.quadTo(cx - s * 0.34, cy + s * 0.68, cx - s * 0.60, cy + s * 0.14)
        sh.lineTo(cx - s * 0.70, cy - s * 0.56)
        sh.closeSubpath()
        p.drawPath(sh)
        p.drawLine(QPointF(cx - s * 0.24, cy + s * 0.02), QPointF(cx - s * 0.04, cy + s * 0.26))
        p.drawLine(QPointF(cx - s * 0.04, cy + s * 0.26), QPointF(cx + s * 0.30, cy - s * 0.18))

    elif kind == "layers":
        for dy in (-0.34, 0.0, 0.34):
            poly = QPolygonF([
                QPointF(cx, cy + s * (dy - 0.24)),
                QPointF(cx + s * 0.82, cy + s * dy),
                QPointF(cx, cy + s * (dy + 0.24)),
                QPointF(cx - s * 0.82, cy + s * dy),
            ])
            p.drawPolygon(poly)

    elif kind == "pulse":
        pts = [
            QPointF(cx - s * 0.90, cy + s * 0.05),
            QPointF(cx - s * 0.45, cy + s * 0.05),
            QPointF(cx - s * 0.22, cy - s * 0.58),
            QPointF(cx + s * 0.06, cy + s * 0.62),
            QPointF(cx + s * 0.32, cy - s * 0.28),
            QPointF(cx + s * 0.52, cy + s * 0.05),
            QPointF(cx + s * 0.90, cy + s * 0.05),
        ]
        p.drawPolyline(QPolygonF(pts))

    p.restore()


# ── Section Header (Glowing Crimson Diamond + Orbitron Title) ────────────────

class SectionHeader(QWidget):
    def __init__(self, title: str, right_widget: QWidget | None = None,
                 accent_color: str = Theme.ELECTRIC_RED, parent=None):
        super().__init__(parent)
        self._title = title.upper()
        self._accent = accent_color
        self.setFixedHeight(24)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 0, 2, 0)
        lay.setSpacing(6)

        self._lbl = QLabel(self._title)
        self._lbl.setFont(heading_font(9, bold=True, letter_spacing=1.2))
        self._lbl.setStyleSheet(f"color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;")
        lay.addWidget(self._lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addStretch()
        if right_widget is not None:
            lay.addWidget(right_widget, 0, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_diamond_marker(p, 7.5, self.height() / 2.0, 5.2, qcol(self._accent))
        p.end()


# ── Angular Translucent Glass Panel Container ────────────────────────────────

class AngularCard(QWidget):
    """Dark translucent navy container with chamfered crimson illuminated border,
    optional subtle corner spiderwebs, and optional bottom architectural silhouette."""

    def __init__(self, parent=None, cut: float = 11.0,
                 bg_alpha: int = 212,
                 webs: bool = False,
                 skyline_asset: str | None = None,
                 border_color: str = Theme.CRIMSON,
                 reduced_effects: bool = False):
        super().__init__(parent)
        self._cut = cut
        self._bg_alpha = bg_alpha
        self._webs = webs
        self._border_color = border_color
        self._reduced = reduced_effects
        self._skyline_pm = _load_pixmap(skyline_asset) if skyline_asset else None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def set_reduced_effects(self, enabled: bool) -> None:
        self._reduced = bool(enabled)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())

        draw_angular_panel(
            p, r, cut=self._cut,
            bg_top=qcol(Theme.PANEL_GLASS, self._bg_alpha),
            bg_bot=qcol(Theme.OBSIDIAN, min(242, self._bg_alpha + 16)),
            border_color=qcol(self._border_color, 195),
            glow_color=qcol(Theme.ELECTRIC_RED, 60),
            accent_corners=True,
            reduced_effects=self._reduced,
        )

        # Clip subtle background artwork strictly inside the chamfered border
        inner_clip = chamfer_path(r.adjusted(2.5, 2.5, -2.5, -2.5), cut=max(2.0, self._cut - 1.5))
        p.save()
        p.setClipPath(inner_clip)

        if self._skyline_pm is not None and not self._skyline_pm.isNull():
            # Keep top 55% clear dark glass; blend silhouette neatly along bottom
            band_h = min(r.height() * 0.44, 155.0)
            target_y = r.bottom() - band_h
            scaled = self._skyline_pm.scaled(
                int(r.width()), int(band_h),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = (scaled.width() - int(r.width())) // 2
            p.setOpacity(0.58)
            p.drawPixmap(int(r.left()), int(target_y), scaled, max(0, sx), 0, int(r.width()), int(band_h))
            p.setOpacity(1.0)
            # Soft dark fade above silhouette so text stays ultra-readable
            fade = QLinearGradient(0, target_y, 0, target_y + band_h * 0.42)
            fade.setColorAt(0.0, qcol(Theme.PANEL_GLASS, 210))
            fade.setColorAt(1.0, qcol(Theme.PANEL_GLASS, 0))
            p.fillRect(QRectF(r.left(), target_y, r.width(), band_h * 0.42), fade)

        if self._webs:
            web_col = qcol("#A5B8D8", 38)
            rad = min(r.width(), r.height()) * 0.42
            draw_corner_web(p, QPointF(r.right(), r.top()), rad, 95, 82, web_col, spokes=6, rings=5)
            draw_corner_web(p, QPointF(r.left(), r.bottom()), rad * 0.62, -85, 80,
                            qcol("#A5B8D8", 24), spokes=5, rings=4)

        p.restore()
        p.end()


# ── Cinematic Top Header Banner ──────────────────────────────────────────────

class HeaderBanner(QWidget):
    """Full-width Indian twilight fort skyline header with DIMISI logo,
    glowing Spider emblem + bold italic F.R.I.D.A.Y. wordmark, and live clock."""

    def __init__(self, owner_name: str, assistant_name: str,
                 settings_btn: QPushButton, clock_lbl: QLabel,
                 date_lbl: QLabel, parent=None):
        super().__init__(parent)
        self.setObjectName("HeaderBanner")
        self.setFixedHeight(74)
        self._owner_name = owner_name
        self._assistant_name = assistant_name.upper()
        self._skyline_pm = _load_pixmap("header_skyline.png")
        self._reduced = False

        # Left controls (logo painted in paintEvent; owner label + settings btn live)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 4, 18, 8)
        lay.setSpacing(0)

        left_wrap = QWidget()
        left_wrap.setStyleSheet("background: transparent;")
        left_lay = QHBoxLayout(left_wrap)
        left_lay.setContentsMargins(46, 0, 0, 0)  # room for painted DIMISI logo
        left_lay.setSpacing(10)

        self._owner_lbl = QLabel(self._owner_name)
        self._owner_lbl.setFont(heading_font(8, bold=True, letter_spacing=1.0))
        self._owner_lbl.setStyleSheet(
            f"color: {Theme.TEXT_PRIMARY}; background: transparent; border: none;"
        )
        left_lay.addWidget(self._owner_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        left_lay.addWidget(settings_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        left_lay.addStretch()
        lay.addWidget(left_wrap, stretch=1)

        # Center spacer — spider crest, F.R.I.D.A.Y. wordmark, and subtitle painted
        # directly for crisp neon outline + zero clipping at any DPI scale.
        mid_spacer = QWidget()
        mid_spacer.setMinimumWidth(340)
        mid_spacer.setStyleSheet("background: transparent;")
        lay.addWidget(mid_spacer, stretch=0)

        # Right digital clock column
        right_wrap = QWidget()
        right_wrap.setStyleSheet("background: transparent;")
        right_lay = QHBoxLayout(right_wrap)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.addStretch()
        rcol = QVBoxLayout()
        rcol.setContentsMargins(0, 2, 0, 0)
        rcol.setSpacing(0)
        rcol.addWidget(clock_lbl)
        rcol.addWidget(date_lbl)
        right_lay.addLayout(rcol)
        lay.addWidget(right_wrap, stretch=1)

    def set_assistant_name(self, name: str) -> None:
        self._assistant_name = (name or "F.R.I.D.A.Y.").strip().upper()
        self.update()

    def set_reduced_effects(self, enabled: bool) -> None:
        self._reduced = bool(enabled)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        cx = W * 0.50

        # Base deep obsidian-navy sky
        sky = QLinearGradient(0, 0, 0, H)
        sky.setColorAt(0.0, qcol(Theme.OBSIDIAN))
        sky.setColorAt(0.65, qcol("#0B1024"))
        sky.setColorAt(1.0, qcol("#1A0816"))
        p.fillRect(self.rect(), sky)

        # Indian red sandstone fort silhouette panorama
        if self._skyline_pm is not None and not self._skyline_pm.isNull():
            scaled = self._skyline_pm.scaled(
                int(W), int(H),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - int(W)) // 2)
            sy = max(0, scaled.height() - int(H))
            p.setOpacity(0.86)
            p.drawPixmap(0, 0, scaled, sx, sy, int(W), int(H))
            p.setOpacity(1.0)

        # Left & right dark obsidian readability vignettes
        v_left = QLinearGradient(0, 0, W * 0.28, 0)
        v_left.setColorAt(0.0, qcol(Theme.OBSIDIAN, 232))
        v_left.setColorAt(0.65, qcol(Theme.NAVY_DEEP, 145))
        v_left.setColorAt(1.0, qcol(Theme.NAVY_DEEP, 0))
        p.fillRect(QRectF(0, 0, W * 0.28, H), v_left)

        v_right = QLinearGradient(W, 0, W * 0.74, 0)
        v_right.setColorAt(0.0, qcol(Theme.OBSIDIAN, 232))
        v_right.setColorAt(0.65, qcol(Theme.NAVY_DEEP, 140))
        v_right.setColorAt(1.0, qcol(Theme.NAVY_DEEP, 0))
        p.fillRect(QRectF(W * 0.74, 0, W * 0.26, H), v_right)

        # Center trapezoidal dark obsidian command crest frame
        crest_w = min(520.0, max(360.0, W * 0.36))
        crest = QPolygonF([
            QPointF(cx - crest_w * 0.56, 0),
            QPointF(cx + crest_w * 0.56, 0),
            QPointF(cx + crest_w * 0.48, H - 5),
            QPointF(cx - crest_w * 0.48, H - 5),
        ])
        cg = QLinearGradient(cx, 0, cx, H)
        cg.setColorAt(0.0, qcol("#050916", 242))
        cg.setColorAt(0.75, qcol("#0E0714", 225))
        cg.setColorAt(1.0, qcol("#260612", 215))
        p.setBrush(QBrush(cg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(crest)

        # Faint web texture inside the center crest
        p.save()
        cp = QPainterPath()
        cp.addPolygon(crest)
        p.setClipPath(cp)
        draw_corner_web(p, QPointF(cx - crest_w * 0.52, 0), 84, 5, 78,
                        qcol(Theme.CRIMSON, 42), spokes=5, rings=4)
        draw_corner_web(p, QPointF(cx + crest_w * 0.52, 0), 84, 97, 78,
                        qcol(Theme.CRIMSON, 42), spokes=5, rings=4)
        # Warm crimson aura behind spider emblem
        sp_glow = QRadialGradient(cx - 118, H * 0.46, 54)
        sp_glow.setColorAt(0.0, qcol(Theme.CRIMSON, 125))
        sp_glow.setColorAt(1.0, qcol(Theme.CRIMSON, 0))
        p.setBrush(QBrush(sp_glow))
        p.drawEllipse(QPointF(cx - 118, H * 0.46), 54, 54)
        p.restore()

        # Angular crimson crest edge bevels
        p.setPen(QPen(qcol(Theme.CRIMSON, 195), 1.6))
        p.drawLine(QPointF(cx - crest_w * 0.56, 0), QPointF(cx - crest_w * 0.48, H - 5))
        p.drawLine(QPointF(cx + crest_w * 0.56, 0), QPointF(cx + crest_w * 0.48, H - 5))

        # Original DIMISI geometric gold-saffron emblem on far left
        draw_dimisi_logo(p, QRectF(14, (H - 42) / 2.0 - 2, 42, 42))

        # Custom red Spider emblem flanking the wordmark
        draw_spider_emblem(
            p, cx - 122, H * 0.47, 46.0,
            fill=qcol(Theme.CRIMSON),
            outline=qcol("#240208"),
            glow=qcol(Theme.ELECTRIC_RED, 130 if not self._reduced else 0),
            sharp_header_style=True,
        )

        # Bold italic futuristic F.R.I.D.A.Y. wordmark with glowing crimson outline
        text_cx = cx + 24
        word_f = logo_font(29)
        p.setFont(word_f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(self._assistant_name)
        tx = text_cx - tw / 2.0
        ty = H * 0.56

        word_path = QPainterPath()
        word_path.addText(QPointF(tx, ty), word_f, self._assistant_name)

        if not self._reduced:
            for lw, a in ((9.0, 42), (5.5, 95), (3.0, 175)):
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(qcol(Theme.ELECTRIC_RED, a), lw,
                              Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                              Qt.PenJoinStyle.RoundJoin))
                p.drawPath(word_path)
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qcol(Theme.CRIMSON, 180), 3.0))
            p.drawPath(word_path)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol(Theme.TEXT_PRIMARY)))
        p.drawPath(word_path)

        # Subtle subtitle under F.R.I.D.A.Y.
        sub_f = ui_font(9, bold=True)
        sub_f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.9)
        p.setFont(sub_f)
        p.setPen(QPen(qcol(Theme.TEXT_MED, 235), 1))
        p.drawText(QRectF(text_cx - 140, H * 0.62, 280, 20),
                   Qt.AlignmentFlag.AlignCenter, "Your Personal AI Assistant")

        # Glowing thin crimson bottom divider across full width
        if not self._reduced:
            p.setPen(QPen(qcol(Theme.ELECTRIC_RED, 75), 5.0))
            p.drawLine(QPointF(0, H - 2.5), QPointF(W, H - 2.5))
        div = QLinearGradient(0, 0, W, 0)
        div.setColorAt(0.00, qcol(Theme.CRIMSON, 110))
        div.setColorAt(0.18, qcol(Theme.ELECTRIC_RED, 235))
        div.setColorAt(0.50, qcol("#FF6878", 255))
        div.setColorAt(0.82, qcol(Theme.ELECTRIC_RED, 235))
        div.setColorAt(1.00, qcol(Theme.CRIMSON, 110))
        p.setPen(QPen(QBrush(div), 2.0))
        p.drawLine(QPointF(0, H - 2.0), QPointF(W, H - 2.0))

        p.end()


# ── Left Sidebar Rooftop Hero Artwork Card ───────────────────────────────────

class SidebarHeroWidget(QWidget):
    """Cinematic Indian Spider-Man rooftop illustration blended seamlessly into
    the lower-left System Monitor column."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pm = _load_pixmap("sidebar_hero.png")
        self.setMinimumHeight(110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        clip = chamfer_path(r, cut=9.0)

        p.save()
        p.setClipPath(clip)
        p.fillRect(r, qcol(Theme.NAVY_DEEP))

        if self._pm is not None and not self._pm.isNull():
            scaled = self._pm.scaled(
                int(r.width()), int(r.height()),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - int(r.width())) // 2)
            sy = max(0, (scaled.height() - int(r.height())) // 3)
            p.drawPixmap(int(r.left()), int(r.top()), scaled, sx, sy, int(r.width()), int(r.height()))

        # Subtle atmospheric fades at top/bottom for seamless integration
        top_fade = QLinearGradient(0, r.top(), 0, r.top() + 26)
        top_fade.setColorAt(0.0, qcol(Theme.OBSIDIAN, 200))
        top_fade.setColorAt(1.0, qcol(Theme.OBSIDIAN, 0))
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 26), top_fade)

        bot_fade = QLinearGradient(0, r.bottom() - 28, 0, r.bottom())
        bot_fade.setColorAt(0.0, qcol(Theme.OBSIDIAN, 0))
        bot_fade.setColorAt(1.0, qcol(Theme.OBSIDIAN, 215))
        p.fillRect(QRectF(r.left(), r.bottom() - 28, r.width(), 28), bot_fade)
        p.restore()

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(qcol(Theme.CRIMSON, 175), 1.15))
        p.drawPath(clip)
        p.end()


# ── Slim Glowing Footer Strip ────────────────────────────────────────────────

class FooterBanner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(28)
        self.setObjectName("FooterBanner")

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        W, H = float(self.width()), float(self.height())
        p.fillRect(self.rect(), qcol(Theme.OBSIDIAN, 248))
        grad = QLinearGradient(0, 0, W, 0)
        grad.setColorAt(0.0, qcol(Theme.CRIMSON, 95))
        grad.setColorAt(0.25, qcol(Theme.ELECTRIC_RED, 220))
        grad.setColorAt(0.50, qcol(Theme.CRIMSON, 255))
        grad.setColorAt(0.75, qcol(Theme.ELECTRIC_RED, 220))
        grad.setColorAt(1.0, qcol(Theme.CRIMSON, 95))
        p.setPen(QPen(QBrush(grad), 1.6))
        p.drawLine(QPointF(0, 0.8), QPointF(W, 0.8))
        p.end()


# ── Cinematic Startup Emblem Sequence ────────────────────────────────────────

class StartupSplash(QWidget):
    """Short non-blocking cinematic emblem fade overlay when F.R.I.D.A.Y. launches."""

    def __init__(self, assistant_name: str, owner_name: str, parent: QWidget):
        super().__init__(parent)
        self._name = (assistant_name or "F.R.I.D.A.Y.").upper()
        self._owner = owner_name
        self._logo_pm = _load_pixmap("dimisi_logo.png")
        self._progress = 0.0
        self._alpha = 1.0
        self._done = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setGeometry(parent.rect())

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._tick)
        self._tmr.start(16)
        self.show()
        self.raise_()

    def _tick(self):
        self._progress += 0.022
        if self._progress < 0.72:
            self._alpha = 1.0
        else:
            t = (self._progress - 0.72) / 0.28
            self._alpha = max(0.0, 1.0 - t * t)
        self.update()
        if self._progress >= 1.0:
            self._tmr.stop()
            self._done = True
            self.hide()
            self.deleteLater()

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = float(self.width()), float(self.height())
        cx, cy = W / 2.0, H / 2.0
        p.setOpacity(self._alpha)

        bg = QRadialGradient(cx, cy, max(W, H) * 0.65)
        bg.setColorAt(0.0, qcol("#110718"))
        bg.setColorAt(0.55, qcol(Theme.NAVY_DEEP))
        bg.setColorAt(1.0, qcol(Theme.OBSIDIAN))
        p.fillRect(self.rect(), bg)

        # Animated concentric HUD launch rings
        prog = min(1.0, self._progress / 0.65)
        for rr, spd, col in ((145, 110, Theme.CRIMSON), (118, -145, Theme.CYAN), (90, 90, Theme.GOLD)):
            rad = rr * (0.75 + 0.25 * prog)
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qcol(col, int(190 * prog)), 2.0))
            base = self._progress * spd
            for k in range(3):
                p.drawArc(box, int((base + k * 120) * 16), int(62 * 16))

        # Spider emblem reveal (clean gap above F.R.I.D.A.Y. wordmark)
        draw_spider_emblem(
            p, cx, cy - 38, 78 * (0.86 + 0.14 * prog),
            fill=qcol(Theme.CRIMSON),
            outline=qcol(Theme.GOLD, 180),
            glow=qcol(Theme.ELECTRIC_RED, 140),
            sharp_header_style=True,
        )

        # Wordmark
        wf = logo_font(34)
        p.setFont(wf)
        tw = p.fontMetrics().horizontalAdvance(self._name)
        wp = QPainterPath()
        wp.addText(QPointF(cx - tw / 2.0, cy + 72), wf, self._name)
        p.setPen(QPen(qcol(Theme.ELECTRIC_RED, 210), 4.0))
        p.drawPath(wp)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(qcol(Theme.TEXT_PRIMARY)))
        p.drawPath(wp)

        if self._logo_pm is not None and not self._logo_pm.isNull():
            scaled = self._logo_pm.scaled(
                220, 56,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            p.drawPixmap(QPointF(cx - scaled.width() / 2.0, cy + 92), scaled)
            sf = heading_font(7, bold=False, letter_spacing=2.2)
            p.setFont(sf)
            p.setPen(QPen(qcol(Theme.TEXT_MED, 210), 1))
            p.drawText(QRectF(0, cy + 96 + scaled.height(), W, 20),
                       Qt.AlignmentFlag.AlignCenter, self._owner)
        else:
            sf = heading_font(9, bold=False, letter_spacing=2.6)
            p.setFont(sf)
            p.setPen(QPen(qcol(Theme.GOLD, 220), 1))
            p.drawText(QRectF(0, cy + 88, W, 22), Qt.AlignmentFlag.AlignCenter, self._owner)
        p.end()
