"""
Dynamic Interface Animation Helpers for F.R.I.D.A.Y. (PyQt6).

Provides reusable, GPU-friendly fade-in / slide-in / pulse animations for
overlays and HUD cards while strictly respecting reduced_effects mode.
"""

from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QParallelAnimationGroup
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QWidget


def animate_overlay_in(
    widget: QWidget,
    *,
    duration_ms: int = 190,
    offset_y: int = 14,
    reduced_effects: bool = False,
) -> None:
    """Show and smoothly fade/slide an overlay widget into place."""
    if widget is None:
        return
    widget.show()
    widget.raise_()
    if reduced_effects or duration_ms <= 0:
        return

    try:
        target_pos = widget.pos()
        start_pos = QPoint(target_pos.x(), target_pos.y() + int(offset_y))

        effect = widget.graphicsEffect()
        if not isinstance(effect, QGraphicsOpacityEffect):
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
        effect.setOpacity(0.0)

        fade = QPropertyAnimation(effect, b"opacity", widget)
        fade.setDuration(duration_ms)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)

        slide = QPropertyAnimation(widget, b"pos", widget)
        slide.setDuration(duration_ms)
        slide.setStartValue(start_pos)
        slide.setEndValue(target_pos)
        slide.setEasingCurve(QEasingCurve.Type.OutCubic)

        group = QParallelAnimationGroup(widget)
        group.addAnimation(fade)
        group.addAnimation(slide)

        def _cleanup():
            try:
                widget.move(target_pos)
                widget.setGraphicsEffect(None)
            except RuntimeError:
                pass

        group.finished.connect(_cleanup)
        widget._anim_group = group  # prevent GC mid-animation
        group.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    except Exception:
        try:
            widget.setGraphicsEffect(None)
        except Exception:
            pass


def animate_panel_fade(
    widget: QWidget,
    *,
    duration_ms: int = 160,
    reduced_effects: bool = False,
) -> None:
    """Show and smoothly fade in a dropdown, drawer, or banner."""
    animate_overlay_in(
        widget,
        duration_ms=duration_ms,
        offset_y=6,
        reduced_effects=reduced_effects,
    )
