"""
Holographic AI head for the HUD centre — enhanced with the Indian Spider-Man
crimson embroidered hood, golden-orange glowing eyes, metallic-cyan low-poly
facet shading, golden chest spider emblem, layered HUD rings, and holographic
projection platform.

Design notes
------------
* **The face is real human geometry.** `core.avatar_mesh` builds the head around
  MediaPipe's canonical face model (`core/face_model.obj`), so eyelids,
  nostrils, lips and cheekbones are measured anatomy.
* **Software rendered, zero new deps.** Everything is QPainter + numpy so it
  runs reliably at smooth FPS on every Windows/macOS/Linux host.
* **The hood is true 3D-tracked geometry.** Built in head-local coordinates so
  yaw, pitch, listening lean, breathing bob, and conversational gestures carry
  the crimson fabric, golden zari embroidery, spiderweb stitching, and neck
  mantle together seamlessly with the face.
* **Lip-sync stays exact.** Driven by the existing audio/viseme schedule from
  `main.py` — zero change to backend audio sync.
"""

from __future__ import annotations

import math
import random

import numpy as np
from PyQt6.QtCore import QLineF, QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QPen,
    QPolygonF, QRadialGradient,
)

from core.avatar_mesh import JAW_MAX, JAW_PIVOT, get_head_mesh
from ui_theme import Theme, draw_spider_emblem

# Perspective camera distance in head-half-heights.
_CAM_D = 4.6

# Wireframe opacity buckets.
_BUCKETS = 4
_MIN_ALPHA = 0.05

# Resolution of the metallic-cyan surface shading ramp.
_LUT_N = 192

# Brow lift in head-half-heights.
_BROW_LIFT = 0.14

# Frame-rate-independent mouth timing constants (seconds).
_TAU_OPEN = 0.022
_TAU_SHUT = 0.012
_TAU_REST = 0.055
_TAU_SHAPE = 0.018

_MIC_FLOOR = 0.14
_CLOSE_FRAC = 0.10


def _rate(dt: float, tau: float) -> float:
    return 1.0 - math.exp(-dt / tau)


def _c(col: QColor, a: float) -> QColor:
    q = QColor(col)
    q.setAlpha(int(max(0.0, min(255.0, a))))
    return q


def _blend(bg: QColor, col: QColor, a: float) -> QColor:
    f = max(0.0, min(1.0, a / 255.0))
    return QColor(int(bg.red() + (col.red() - bg.red()) * f),
                  int(bg.green() + (col.green() - bg.green()) * f),
                  int(bg.blue() + (col.blue() - bg.blue()) * f))


def _lerp_rgb(c0: tuple[int, int, int], c1: tuple[int, int, int], t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(
        int(c0[0] + (c1[0] - c0[0]) * t),
        int(c0[1] + (c1[1] - c0[1]) * t),
        int(c0[2] + (c1[2] - c0[2]) * t),
    )


class HoloAvatar:
    """Animated Indian Spider-Man hooded holographic head."""

    shaded = True

    def __init__(self) -> None:
        mesh = get_head_mesh()
        self._v0 = mesh["verts"]
        self._n0 = mesh["normals"]
        self._jaw = mesh["jaw"]
        self._brow_w = mesh["brow"]
        self._lips_w = mesh["lips"]
        self._lip_c = mesh["lip_centre"]
        self._fade = mesh["fade"]
        self._f = mesh["faces"]
        self._fgroup = mesh["face_group"]
        self._fa, self._fb, self._fc = (self._f[:, i] for i in range(3))
        self._e0 = mesh["edges"][:, 0]
        self._e1 = mesh["edges"][:, 1]
        self._lm = mesh["landmarks"]
        lips_in = mesh["landmarks"]["lips_in"]
        self._lip_up = np.concatenate([lips_in[10:], lips_in[:1]])

        # Crown (+1.0) to base of neck. Keep SPAN generous enough that the hood
        # crown fits cleanly inside the HUD band without clipping.
        self.SPAN = mesh["span"][0] - mesh["span"][1]

        self._lut_cache: list = []
        self._lut_key = None

        n = self._v0.shape[0]
        self._v = np.empty((n, 3), dtype=np.float32)

        self._t = 0.0
        self._sway = 0.0
        self._ring_phase = 0.0
        self._yaw = 0.0
        self._pitch = 0.0
        self._breath = 0.0
        self._lean = 0.0           # 0..1 forward zoom when listening
        self._mouth = 0.0
        self._glow = 0.0
        self._scan = -1.6
        self._blink = 0.0
        self._blink_at = 3.0

        # State tracking for visual differentiation
        self._state = "ONLINE"
        self._speaking = False
        self._muted = False

        # Expression
        self._amp_slow = 0.0
        self._expr = 0.0
        self._expr_tgt = 0.0
        self._expr_at = 0.0
        self._brow = 0.0
        self._emph = 0.0
        self._gaze = [0.0, 0.0]
        self._gaze_tgt = [0.0, 0.0]
        self._gaze_at = 0.0

        self._gaze_bias = [0.0, 0.0]
        self._bias_tgt = [0.0, 0.0]
        self._bias_at = 0.0
        self._lids = 1.0
        self._brow_bias = 0.0
        self._glance = None
        self._emotion = "calm"
        self._emo_tilt = 0.0

        # Visemes
        self._v_open = 1.0
        self._v_wide = 0.0
        self._wide = 0.0
        self._v_peak = 0.18

        # Optional reduced effects flag set by HudCanvas
        self.reduced_effects = False

        # Precompute hood silhouette curves in head-local 3D space.
        # These move strictly with the head rotation matrix so the hood wraps
        # naturally around F.R.I.D.A.Y.'s low-poly face.
        self._hood_pts_n = 36
        self._init_hood_geometry()

    def _init_hood_geometry(self) -> None:
        """Build snug, sculpted 3D anchor curves for the crimson cowl hood so it
        hugs F.R.I.D.A.Y.'s low-poly head naturally like draped superhero fabric."""
        n = self._hood_pts_n
        u = np.linspace(-1.0, 1.0, n, dtype=np.float32)  # -1 left, 0 crown, +1 right
        abs_u = np.abs(u)
        ang = u * (math.pi * 0.64)

        # Gentle pointed cowl crown (wraps gracefully over top of forehead)
        crown_peak = np.exp(-(u / 0.30) ** 2) * 0.08
        temple_bulge = np.exp(-((abs_u - 0.56) / 0.28) ** 2) * 0.11
        cheek_taper = np.where(abs_u > 0.72, np.maximum(0.0, abs_u - 0.72) ** 1.35 * 0.38, 0.0)

        # Inner zari rim hugs the face closely (top edge dips slightly over crown)
        in_x = np.sin(ang) * (0.76 + temple_bulge * 0.45 - cheek_taper * 0.40)
        in_y = 0.80 * np.cos(ang * 0.84) + 0.04 + crown_peak * 0.35 - 0.50 * (abs_u ** 2.4)
        in_z = 0.48 - 0.22 * (abs_u ** 1.5) + crown_peak * 0.18

        # Outer crimson fabric silhouette — thick enough to showcase spiderwebs & folds
        out_x = np.sin(ang) * (1.20 + temple_bulge * 1.15)
        out_y = 1.12 * np.cos(ang * 0.82) + 0.16 + crown_peak * 0.72 - 0.40 * (abs_u ** 2.2)
        out_z = -0.14 - 0.28 * (abs_u ** 1.2)

        # Mid fabric ridge
        mid_x = 0.46 * in_x + 0.54 * out_x
        mid_y = 0.42 * in_y + 0.58 * out_y + 0.06 * (1.0 - abs_u ** 2)
        mid_z = 0.40 * in_z + 0.60 * out_z + 0.28 * (1.0 - abs_u ** 2)

        # Recessed dark inner lining behind the face mask border
        back_x = np.sin(ang) * (0.86 + temple_bulge * 0.45)
        back_y = 0.90 * np.cos(ang * 0.85) + 0.08 - 0.58 * (abs_u ** 2.1)
        back_z = -0.46 - 0.18 * abs_u

        # Drop the lower front flaps down smoothly past the jawline into shoulder drape
        in_y = np.where(abs_u > 0.68, in_y - (abs_u - 0.68) * 0.85, in_y)
        out_y = np.where(abs_u > 0.66, out_y - (abs_u - 0.66) * 0.95, out_y)

        self._hood_inner = np.stack([in_x, in_y, in_z], axis=1)
        self._hood_mid = np.stack([mid_x, mid_y, mid_z], axis=1)
        self._hood_outer = np.stack([out_x, out_y, out_z], axis=1)
        self._hood_back = np.stack([back_x, back_y, back_z], axis=1)

    # ── animation ───────────────────────────────────────────────────────────

    def _mouth_step(self, dt: float, amp: float, live: bool,
                    v_open: float | None, v_level: float | None) -> None:
        if v_open is None:
            shape = 1.0
        else:
            self._v_open += (v_open - self._v_open) * _rate(dt, _TAU_SHAPE)
            shape = self._v_open

        if v_level is None:
            gated = max(0.0, (amp - _MIC_FLOOR) / (1.0 - _MIC_FLOOR))
            drive = (gated ** 0.6) * (shape ** 0.75)
        else:
            self._v_peak = max(v_level, self._v_peak - dt * 0.55)
            ref = max(0.18, self._v_peak)
            q = (v_level - _CLOSE_FRAC * ref) / (ref * (1.0 - _CLOSE_FRAC))
            drive = max(0.0, min(1.0, q)) ** 0.85 * (shape ** 0.75)

        target = min(1.0, drive) if live else 0.0
        if target > self._mouth:
            tau = _TAU_OPEN
        elif live:
            tau = _TAU_SHUT
        else:
            tau = _TAU_REST
        self._mouth += (target - self._mouth) * _rate(dt, tau)
        if self._mouth < 0.002:
            self._mouth = 0.0

    def step(self, dt: float, amp: float, speaking: bool = False,
             muted: bool = False, state: str = "",
             v_open: float | None = None, v_wide: float = 0.0,
             v_level: float | None = None,
             v_seq: list | None = None, v_hop: float = 0.02) -> None:
        dt = max(0.001, min(0.10, float(dt)))
        self._t += dt
        t = self._t
        amp = max(0.0, min(1.0, float(amp)))
        live = speaking and not muted

        st = (state or "").upper()
        self._state = st
        self._speaking = bool(speaking)
        self._muted = bool(muted)

        thinking = st in ("THINKING", "PROCESSING")
        listening = st == "LISTENING" and not muted
        asleep = st in ("SLEEPING", "STANDBY", "OFFLINE")

        # Gentle breathing motion
        self._breath = math.sin(t * (1.15 if not muted else 0.55)) * 0.016

        # Integrated sway phase prevents teleport snaps on state transitions
        speed = (1.0 if not muted else 0.45) * (1.32 if live else (0.85 if listening else 1.0))
        self._sway += dt * speed
        s = self._sway

        # Holographic ring rotation phase (faster when thinking or speaking)
        ring_speed = 0.25 if muted else (2.1 if thinking else (1.35 if live else 0.65))
        self._ring_phase += dt * ring_speed

        # Subtle natural head movement
        yaw_amp = 0.16 if listening else (0.20 if live else 0.21)
        pitch_amp = 0.045 if listening else 0.052
        self._yaw = yaw_amp * math.sin(s * 0.31) + 0.065 * math.sin(s * 0.73 + 1.3)
        self._pitch = (pitch_amp * math.sin(s * 0.23 + 0.7)
                       + 0.020 * math.sin(s * 0.61))

        # Slight forward head lean when listening
        lean_tgt = 1.0 if listening else (0.35 if live else 0.0)
        self._lean += (lean_tgt - self._lean) * _rate(dt, 0.24)
        self._pitch += self._lean * 0.035

        # Viseme-driven lip sync
        if v_seq is not None:
            for lv, op, _wd in v_seq:
                self._mouth_step(v_hop, amp, live, op, lv)
        else:
            self._mouth_step(dt, amp, live, v_open, v_level)

        # Syllable emphasis
        self._emph += (self._mouth - self._emph) * _rate(
            dt, 0.055 if self._mouth > self._emph else 0.32)
        self._pitch -= self._emph * 0.026
        self._yaw += 0.018 * math.sin(t * 1.7) * self._emph

        env = amp if live else 0.0
        self._amp_slow += (env - self._amp_slow) * _rate(
            dt, 0.16 if env > self._amp_slow else 0.36)

        if live:
            if t >= self._expr_at:
                self._expr_tgt = random.uniform(-0.32, 0.95)
                self._expr_at = t + 1.1 + 2.0 * random.random()
        else:
            self._expr_tgt = 0.0
            self._expr_at = t + 0.8
        self._expr += (self._expr_tgt - self._expr) * 0.075

        brow_t = 0.55 * self._amp_slow + 0.58 * self._expr + self._brow_bias
        emo_brow = {"happy_excited": 0.18, "urgent": 0.12, "frustrated": -0.22, "stressed": -0.15, "hesitant": 0.10}.get(self._emotion, 0.0)
        self._brow += (max(-0.4, min(1.2, brow_t + emo_brow)) - self._brow) * 0.20
        emo_tilt_tgt = {"happy_excited": 0.045, "hesitant": 0.06, "frustrated": -0.02}.get(self._emotion, 0.0)
        self._emo_tilt += (emo_tilt_tgt - self._emo_tilt) * _rate(dt, 0.35)
        self._pitch += self._emo_tilt * 0.35

        if thinking:
            if t >= self._bias_at:
                self._bias_tgt = [random.choice((-1.0, 1.0)) * random.uniform(0.35, 0.65),
                                  random.uniform(0.18, 0.45)]
                self._bias_at = t + 1.4 + 1.6 * random.random()
            brow_bias, lid_tgt = -0.26, 0.94
        elif asleep:
            self._bias_tgt = [0.0, -0.25]
            brow_bias, lid_tgt = -0.05, 0.22
        else:
            self._bias_tgt = [0.0, 0.0]
            self._bias_at = 0.0
            brow_bias = 0.14 if listening else 0.0
            lid_tgt = 1.0

        for i in (0, 1):
            self._gaze_bias[i] += (self._bias_tgt[i] - self._gaze_bias[i]) * 0.06
        self._lids += (lid_tgt - self._lids) * 0.08
        self._brow_bias += (brow_bias - self._brow_bias) * 0.06

        if t >= self._gaze_at:
            reach = 0.78 if live else (0.30 if thinking else 0.44)
            self._gaze_tgt = [random.uniform(-1.0, 1.0) * reach,
                              random.uniform(-1.0, 1.0) * reach * 0.48]
            if live:
                self._gaze_at = t + 0.60 + 1.7 * random.random()
            elif thinking:
                self._gaze_at = t + 1.8 + 2.4 * random.random()
            else:
                self._gaze_at = t + 1.5 + 2.8 * random.random()

        if self._glance is not None:
            gx, gy, until = self._glance
            if t < until:
                self._gaze_tgt = [gx, gy]
            else:
                self._glance = None

        for i, b in enumerate(self._gaze_bias):
            tgt = max(-1.0, min(1.0, self._gaze_tgt[i] + b))
            self._gaze[i] += (tgt - self._gaze[i]) * 0.30

        wide_t = v_wide if (live and v_open is not None) else 0.0
        self._wide += (max(-1.0, min(1.0, wide_t)) - self._wide) * _rate(dt, 0.030)

        target_glow = 0.0 if muted else (max(amp, 0.28) if listening else amp)
        self._glow += (target_glow - self._glow) * (0.32 if target_glow > self._glow else 0.10)

        scan_speed = (1.65 if thinking else 0.55) + 1.3 * self._glow
        self._scan += dt * scan_speed
        if self._scan > 1.35:
            self._scan = -1.75

        if self._blink > 0.0:
            self._blink = max(0.0, self._blink - dt * 8.5)
        elif t >= self._blink_at:
            if asleep:
                self._blink_at = t + 6.0
            else:
                self._blink = 1.0
                gap = 5.5 if thinking else 3.4
                self._blink_at = t + gap + 3.1 * random.random()

    def glance(self, dx: float, dy: float, hold: float = 1.1) -> None:
        self._glance = (max(-1.0, min(1.0, float(dx))),
                        max(-1.0, min(1.0, float(dy))),
                        self._t + max(0.1, float(hold)))

    def set_emotion(self, emotion: str) -> None:
        """Couple holographic brow/tilt micro-expressions to live vocal emotion (#59)."""
        self._emotion = str(emotion or "calm").strip().lower()

    # ── posing ──────────────────────────────────────────────────────────────

    def _rot_matrix(self) -> np.ndarray:
        cy, sy = math.cos(self._yaw), math.sin(self._yaw)
        cp, sp = math.cos(self._pitch), math.sin(self._pitch)
        return np.array([
            [cy, 0.0, sy],
            [sp * sy, cp, -sp * cy],
            [-cp * sy, sp, cp * cy],
        ], dtype=np.float32)

    def _pose(self):
        v = self._v
        np.copyto(v, self._v0)

        if self._brow > 0.004 or self._brow < -0.004:
            v[:, 1] += self._brow_w * (self._brow * _BROW_LIFT)

        if abs(self._wide) > 0.01 and self._mouth > 0.0:
            k = self._lips_w * (self._wide * self._mouth)
            v[:, 0] += k * (v[:, 0] - self._lip_c[0]) * 0.55
            v[:, 1] += k * (v[:, 1] - self._lip_c[1]) * 0.30
            v[:, 2] -= k * 0.055

        if self._mouth > 0.004:
            px, py, pz = JAW_PIVOT
            ang = self._jaw * (self._mouth * JAW_MAX)
            ca, sa = np.cos(ang), np.sin(ang)
            dy = v[:, 1] - py
            dz = v[:, 2] - pz
            v[:, 1] = py + dy * ca - dz * sa
            v[:, 2] = pz + dy * sa + dz * ca

        m = self._rot_matrix()
        return v @ m.T, self._n0 @ m.T, m

    def _project_pts(self, pts: np.ndarray, cx: float, cy: float, r: float):
        w = _CAM_D - pts[:, 2]
        np.maximum(w, 0.35, out=w)
        k = (_CAM_D / w) * r
        return cx + pts[:, 0] * k, cy - pts[:, 1] * k

    # ── metallic cyan LUT ───────────────────────────────────────────────────

    def _lut(self, bg: QColor, primary: QColor):
        """Dramatic deep metallic-blue-to-holographic-cyan ramp matching the
        sculpted contrast of the concept reference (never washed out)."""
        key = (bg.rgb(), primary.rgb(), self._muted)
        if self._lut_key != key:
            if self._muted:
                c_dark = (10, 14, 24)
                c_mid = (38, 18, 32)
                c_hi = (108, 36, 54)
                c_spec = (165, 68, 86)
            else:
                pr, pg, pb = primary.red(), primary.green(), primary.blue()
                c_dark = (2, 16, 42)
                c_mid = (0, int(pg * 0.42 + 12), int(pb * 0.62 + 18))
                c_hi = (int(pr * 0.32), int(pg * 0.80), min(255, int(pb * 0.96 + 10)))
                c_spec = (min(255, int(pr + 70)), min(255, int(pg + 28)), 255)

            ramps = []
            for i in range(_LUT_N):
                t = (i + 0.5) / _LUT_N
                if t < 0.38:
                    col = _lerp_rgb(c_dark, c_mid, t / 0.38)
                elif t < 0.82:
                    col = _lerp_rgb(c_mid, c_hi, (t - 0.38) / 0.44)
                else:
                    col = _lerp_rgb(c_hi, c_spec, (t - 0.82) / 0.18)
                ramps.append(QBrush(col))
            self._lut_cache = ramps
            self._lut_key = key
        return self._lut_cache

    # ── main paint ──────────────────────────────────────────────────────────

    def paint(self, p: QPainter, cx: float, cy: float, r: float,
              primary: QColor, accent: QColor, bg: QColor | None = None) -> None:
        if bg is None:
            bg = QColor(Theme.NAVY_DEEP)

        # Apply subtle breathing bob + forward listening lean
        cy_eff = cy - self._breath * r
        r_eff = r * (1.0 + 0.036 * self._lean + 0.012 * abs(self._breath) * 20.0)
        amp = self._glow
        muted = self._muted
        listening = self._state == "LISTENING" and not muted
        thinking = self._state in ("THINKING", "PROCESSING") and not muted
        speaking = self._speaking and not muted

        # 1. Layered holographic HUD rings behind avatar
        self._paint_hud_rings(p, cx, cy_eff, r_eff, primary, accent, amp,
                              thinking=thinking, listening=listening, muted=muted)

        # 2. Glowing cyan elliptical projection platform beneath avatar
        self._paint_projection_platform(p, cx, cy_eff + r_eff * 1.48, r_eff, primary, accent, amp, muted)

        # 3. Pose face and hood with shared 3D rotation matrix
        verts, norms, rot_m = self._pose()
        xs, ys = self._project_pts(verts, cx, cy_eff, r_eff)

        # Project hood curves using the exact same head rotation (damped slightly
        # on the back drape so it feels anchored to the shoulders).
        hood_in = (self._hood_inner @ rot_m.T)
        hood_mid = (self._hood_mid @ rot_m.T)
        hood_out = (self._hood_outer @ rot_m.T)
        hood_back = (self._hood_back @ rot_m.T)

        # Damping the very lowest drape points keeps the shoulders grounded
        n = self._hood_pts_n
        in_x, in_y = self._project_pts(hood_in, cx, cy_eff, r_eff)
        md_x, md_y = self._project_pts(hood_mid, cx, cy_eff, r_eff)
        ot_x, ot_y = self._project_pts(hood_out, cx, cy_eff, r_eff)
        bk_x, bk_y = self._project_pts(hood_back, cx, cy_eff, r_eff)

        # 4. Hood back interior cavity & dark shadow mantle (behind the face)
        self._paint_hood_back(p, cx, cy_eff, r_eff, in_x, in_y, bk_x, bk_y, ot_x, ot_y,
                              primary, amp, muted)

        # 5. Soft cyan aura around the face inside the hood
        ar = r_eff * 1.55
        aura_strength = (14 if muted else (52 + 62 * amp + (28 if listening else 0)))
        grad = QRadialGradient(cx, cy_eff, ar)
        grad.setColorAt(0.00, _c(primary, aura_strength))
        grad.setColorAt(0.45, _c(primary, aura_strength * 0.45))
        grad.setColorAt(1.00, _c(primary, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(grad))
        p.drawEllipse(QRectF(cx - ar, cy_eff - ar, ar * 2, ar * 2))

        # 6. Original cyan low-poly 3D face + wireframe + golden-orange glowing eyes + lip-sync mouth
        if self.shaded:
            self._paint_surface(p, xs, ys, norms, verts, primary, bg, amp)
        self._paint_wire(p, xs, ys, norms, verts, primary, bg, amp)
        self._paint_features(p, xs, ys, norms, r_eff, primary, accent, bg, amp,
                             listening=listening, thinking=thinking, speaking=speaking, muted=muted)

        # 7. Subtle cyan scanning sweep when THINKING
        if thinking and not self.reduced_effects:
            self._paint_scan_sweep(p, cx, cy_eff, r_eff, primary)

        # 8. Foreground crimson hood cowl shell, spiderweb fabric pattern, golden zari embroidery & chest mantle
        self._paint_hood_front(p, cx, cy_eff, r_eff, in_x, in_y, md_x, md_y, ot_x, ot_y,
                               primary, amp, muted, speaking, thinking)

        # 9. Metallic golden spider emblem centered neatly on the chest/throat collar
        self._paint_chest_emblem(p, cx + self._yaw * r_eff * 0.14,
                                 cy_eff + r_eff * 1.26, r_eff,
                                 speaking=speaking, thinking=thinking,
                                 muted=muted, amp=amp)

    # ── layered HUD rings behind the avatar ─────────────────────────────────

    def _paint_hud_rings(self, p: QPainter, cx: float, cy: float, r: float,
                         primary: QColor, accent: QColor, amp: float,
                         thinking: bool = False, listening: bool = False,
                         muted: bool = False) -> None:
        if self.reduced_effects:
            # Minimal static rings for lower-end hardware
            p.setBrush(Qt.BrushStyle.NoBrush)
            for rr, a in ((1.48, 70), (1.28, 45)):
                rad = r * rr
                p.setPen(QPen(_c(primary, a), 1.1))
                p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))
            return

        t = self._ring_phase
        p.save()
        p.setBrush(Qt.BrushStyle.NoBrush)
        col_main = QColor(Theme.CRIMSON_MUTE) if muted else primary
        col_alt = QColor(Theme.GOLD) if (thinking or self._speaking) and not muted else QColor(Theme.ROYAL_BLUE)
        alpha_boost = 0.42 if muted else (1.0 + 0.35 * amp + (0.22 if listening else 0.0) + (0.25 if thinking else 0.0))

        # Ambient halo ring behind head
        halo_r = r * 1.66
        hg = QRadialGradient(cx, cy, halo_r)
        hg.setColorAt(0.0, _c(col_main, 24 * alpha_boost))
        hg.setColorAt(0.62, _c(col_main, 16 * alpha_boost))
        hg.setColorAt(1.0, _c(col_main, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(hg))
        p.drawEllipse(QRectF(cx - halo_r, cy - halo_r, halo_r * 2, halo_r * 2))
        p.setBrush(Qt.BrushStyle.NoBrush)

        # Thin concentric outer tech circles
        for rr, alpha, wid in ((1.60, 48, 1.0), (1.44, 72, 1.15), (1.34, 42, 0.9)):
            rad = r * rr
            p.setPen(QPen(_c(col_main, min(200, alpha * alpha_boost)), wid))
            p.drawEllipse(QRectF(cx - rad, cy - rad, rad * 2, rad * 2))

        # Tick marks around outer dial
        maj, min_t = [], []
        tick_rot = t * 5.0
        for i in range(96):
            a = math.radians(i * 3.75 + tick_rot)
            ca, sa = math.cos(a), math.sin(a)
            if i % 8 == 0:
                maj.append(QLineF(cx + ca * r * 1.44, cy + sa * r * 1.44,
                                  cx + ca * r * 1.56, cy + sa * r * 1.56))
            elif i % 2 == 0:
                min_t.append(QLineF(cx + ca * r * 1.45, cy + sa * r * 1.45,
                                    cx + ca * r * 1.50, cy + sa * r * 1.50))
        p.setPen(QPen(_c(col_main, min(210, 95 * alpha_boost)), 1.5))
        p.drawLines(maj)
        p.setPen(QPen(_c(col_main, min(140, 46 * alpha_boost)), 1.0))
        p.drawLines(min_t)

        # Rotating segmented thick holographic arcs
        arc_specs = (
            (1.52, 68, 3, +14.0, col_main, 125, 2.6),
            (1.39, 96, 2, -19.0, col_main, 85,  1.8),
            (1.26, 48, 4, +24.0, col_alt,  110 if thinking else 55, 1.9),
            (1.68, 38, 3, -9.0,  col_main, 65,  1.4),
        )
        for rr, span, count, spd, col, alpha, wid in arc_specs:
            rad = r * rr
            box = QRectF(cx - rad, cy - rad, rad * 2, rad * 2)
            base = (t * spd) % 360.0
            p.setPen(QPen(_c(col, min(230, alpha * alpha_boost)), wid,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            for k in range(count):
                p.drawArc(box, int((base + k * (360.0 / count)) * 16), int(span * 16))

        # Horizontal tactical crosshairs outside the hood
        p.setPen(QPen(_c(col_main, min(130, 52 * alpha_boost)), 1.0))
        p.drawLine(QLineF(cx - r * 1.78, cy, cx - r * 1.48, cy))
        p.drawLine(QLineF(cx + r * 1.48, cy, cx + r * 1.78, cy))
        p.restore()

    def _paint_projection_platform(self, p: QPainter, cx: float, py: float,
                                   r: float, primary: QColor, accent: QColor,
                                   amp: float, muted: bool) -> None:
        """Glowing cyan elliptical projection rings underneath the avatar."""
        p.save()
        col = QColor(Theme.CRIMSON_MUTE) if muted else primary
        boost = 0.35 if muted else (1.0 + 0.45 * amp + (0.20 if self._speaking else 0.0))

        rx_outer = r * 1.72
        ry_outer = r * 0.24

        # Soft radial projection light pool
        p.setPen(Qt.PenStyle.NoPen)
        glow = QRadialGradient(cx, py, rx_outer * 1.05)
        glow.setColorAt(0.0, _c(col, min(130, 55 * boost)))
        glow.setColorAt(0.55, _c(col, min(80, 26 * boost)))
        glow.setColorAt(1.0, _c(col, 0))
        p.save()
        p.translate(cx, py)
        p.scale(1.0, ry_outer / max(1.0, rx_outer) * 1.4)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(0, 0), rx_outer * 1.05, rx_outer * 1.05)
        p.restore()

        # Layered glowing ellipses
        p.setBrush(Qt.BrushStyle.NoBrush)
        for frac, wid, alpha in ((1.00, 1.8, 120), (0.86, 2.8, 195), (0.74, 1.1, 90)):
            rx, ry = rx_outer * frac, ry_outer * frac
            p.setPen(QPen(_c(col, min(255, alpha * boost)), wid))
            p.drawEllipse(QRectF(cx - rx, py - ry, rx * 2, ry * 2))

        # Bright side projection arcs
        if not muted:
            p.setPen(QPen(_c(QColor("#A6F4FF"), min(255, 220 * boost)), 2.2))
            box = QRectF(cx - rx_outer * 0.86, py - ry_outer * 0.86,
                         rx_outer * 1.72, ry_outer * 1.72)
            p.drawArc(box, 148 * 16, 48 * 16)
            p.drawArc(box, -16 * 16, 48 * 16)
            p.drawArc(box, 200 * 16, 28 * 16)
            p.drawArc(box, 312 * 16, 28 * 16)
        p.restore()

    # ── 3D-tracked crimson embroidered hood ─────────────────────────────────

    def _paint_hood_back(self, p: QPainter, cx: float, cy: float, r: float,
                         in_x, in_y, bk_x, bk_y, ot_x, ot_y,
                         primary: QColor, amp: float, muted: bool) -> None:
        """Deep velvet inner hood cavity & smoothly fading shoulders."""
        n = self._hood_pts_n
        p.save()

        # Soft dark velvet backing tightly fitted behind face
        cowl = QPainterPath()
        cowl.moveTo(float(ot_x[0]), float(ot_y[0]))
        for i in range(1, n):
            cowl.lineTo(float(ot_x[i]), float(ot_y[i]))
        cowl.quadTo(cx + r * 1.15, cy + r * 1.28, cx + r * 1.48, cy + r * 1.46)
        cowl.quadTo(cx, cy + r * 1.56, cx - r * 1.48, cy + r * 1.46)
        cowl.quadTo(cx - r * 1.15, cy + r * 1.28, float(ot_x[0]), float(ot_y[0]))
        cowl.closeSubpath()

        # Fade vertical opacity smoothly down to zero into twilight background
        bg_grad = QLinearGradient(cx, cy - r * 1.0, cx, cy + r * 1.50)
        if muted:
            bg_grad.setColorAt(0.00, QColor(14, 14, 24, 250))
            bg_grad.setColorAt(0.55, QColor(28, 6, 14, 245))
            bg_grad.setColorAt(0.84, QColor(14, 4, 14, 185))
            bg_grad.setColorAt(1.00, QColor(3, 11, 27, 0))
        else:
            bg_grad.setColorAt(0.00, QColor(8, 12, 28, 248))
            bg_grad.setColorAt(0.50, QColor(34, 4, 14, 248))
            bg_grad.setColorAt(0.80, QColor(14, 6, 22, 200))
            bg_grad.setColorAt(1.00, QColor(3, 11, 27, 0))

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(bg_grad))
        p.drawPath(cowl)

        # Soft cyan bounce glow inside the dark velvet cavity around cheekbones
        if not muted:
            cg = QRadialGradient(cx, cy, r * 1.02)
            cg.setColorAt(0.0, _c(primary, 32 + 30 * amp))
            cg.setColorAt(0.72, _c(primary, 16 + 18 * amp))
            cg.setColorAt(1.0, _c(primary, 0))
            p.setBrush(QBrush(cg))
            p.drawEllipse(QPointF(cx, cy), r * 1.02, r * 1.05)

        p.restore()

    def _paint_hood_front(self, p: QPainter, cx: float, cy: float, r: float,
                          in_x, in_y, md_x, md_y, ot_x, ot_y,
                          primary: QColor, amp: float, muted: bool,
                          speaking: bool, thinking: bool) -> None:
        """Foreground crimson fabric ring with 3D folds, spiderweb embroidery,
        fine metallic golden Indian zari border trim, and saffron rim lighting."""
        n = self._hood_pts_n
        p.save()

        # Construct closed fabric ribbon between outer silhouette and inner rim
        ribbon = QPainterPath()
        ribbon.moveTo(float(ot_x[0]), float(ot_y[0]))
        for i in range(1, n):
            ribbon.lineTo(float(ot_x[i]), float(ot_y[i]))
        for i in range(n - 1, -1, -1):
            ribbon.lineTo(float(in_x[i]), float(in_y[i]))
        ribbon.closeSubpath()

        # Rich sculpted crimson velvet gradient with natural deep shadow contrast
        if muted:
            hood_grad = QLinearGradient(cx - r * 1.1, cy - r * 1.1, cx + r * 1.1, cy + r * 1.1)
            hood_grad.setColorAt(0.0, QColor(98, 16, 28, 240))
            hood_grad.setColorAt(0.45, QColor(52, 8, 18, 246))
            hood_grad.setColorAt(1.0, QColor(22, 4, 12, 246))
        else:
            hood_grad = QLinearGradient(cx - r * 1.15, cy - r * 1.12, cx + r * 1.12, cy + r * 1.08)
            hood_grad.setColorAt(0.00, QColor("#E5192D"))
            hood_grad.setColorAt(0.18, QColor("#B90820"))
            hood_grad.setColorAt(0.48, QColor("#6E0416"))
            hood_grad.setColorAt(0.78, QColor("#420310"))
            hood_grad.setColorAt(1.00, QColor("#7A081D"))

        p.setBrush(QBrush(hood_grad))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(ribbon)

        # Clip decorations strictly inside the crimson fabric ribbon
        p.save()
        p.setClipPath(ribbon)
        p.setBrush(Qt.BrushStyle.NoBrush)

        # Dramatic layered fabric folds radiating across the cowl
        fold_col_dark = QColor(18, 2, 6, 155)
        fold_col_light = QColor(255, 92, 68, 80 if not muted else 24)
        for i in range(2, n - 2, 3):
            p.setPen(QPen(fold_col_dark, max(2.2, r * 0.025)))
            p.drawLine(QLineF(float(in_x[i]), float(in_y[i]),
                              float(ot_x[i]), float(ot_y[i])))
            p.setPen(QPen(fold_col_light, max(0.9, r * 0.010)))
            p.drawLine(QLineF(float(in_x[i] + 2.0), float(in_y[i] + 1.4),
                              float(ot_x[i] + 2.0), float(ot_y[i] + 1.4)))

        # Crisp visible spiderweb fabric pattern woven into the crimson silk
        web_col = QColor(Theme.GOLD if not muted else "#88404B")
        web_col.setAlpha(115 if not muted else 45)
        web_dark = QColor(20, 2, 8, 165)

        rib_lines_dark, rib_lines_gold = [], []
        for i in range(1, n - 1, 2):
            rib_lines_dark.append(QLineF(float(in_x[i]), float(in_y[i]),
                                         float(ot_x[i]), float(ot_y[i])))
            rib_lines_gold.append(QLineF(float(in_x[i]), float(in_y[i]),
                                         float(ot_x[i]), float(ot_y[i])))
        p.setPen(QPen(web_dark, 1.8))
        p.drawLines(rib_lines_dark)
        p.setPen(QPen(web_col, 0.9))
        p.drawLines(rib_lines_gold)

        # Curved concentric web strands wrapping across the hood
        for frac in (0.28, 0.50, 0.72, 0.90):
            strand_path = QPainterPath()
            for i in range(n):
                sx = float(in_x[i] + (ot_x[i] - in_x[i]) * frac)
                sy = float(in_y[i] + (ot_y[i] - in_y[i]) * frac)
                if i == 0:
                    strand_path.moveTo(sx, sy)
                else:
                    px_prev = float(in_x[i - 1] + (ot_x[i - 1] - in_x[i - 1]) * frac)
                    py_prev = float(in_y[i - 1] + (ot_y[i - 1] - in_y[i - 1]) * frac)
                    mx = 0.5 * (px_prev + sx)
                    my = 0.5 * (py_prev + sy)
                    dip_x = float(in_x[i] + (ot_x[i] - in_x[i]) * (frac - 0.08))
                    dip_y = float(in_y[i] + (ot_y[i] - in_y[i]) * (frac - 0.08))
                    strand_path.quadTo(0.62 * mx + 0.38 * dip_x,
                                       0.62 * my + 0.38 * dip_y, sx, sy)
            p.setPen(QPen(web_dark, 1.5))
            p.drawPath(strand_path)
            p.setPen(QPen(web_col, 0.85))
            p.drawPath(strand_path)

        # Delicate fine golden Indian zari embroidery strictly hugging the inner rim
        zari_col = QColor(Theme.GOLD if not muted else "#8F5A48")
        zari_hi = QColor(Theme.GOLD_BRIGHT if not muted else "#AD7862")
        inner_band = QPainterPath()
        outer_zari = QPainterPath()
        for i in range(n):
            bx = float(in_x[i] + (ot_x[i] - in_x[i]) * 0.09)
            by = float(in_y[i] + (ot_y[i] - in_y[i]) * 0.09)
            ox2 = float(in_x[i] + (ot_x[i] - in_x[i]) * 0.17)
            oy2 = float(in_y[i] + (ot_y[i] - in_y[i]) * 0.17)
            if i == 0:
                inner_band.moveTo(bx, by)
                outer_zari.moveTo(ox2, oy2)
            else:
                inner_band.lineTo(bx, by)
                outer_zari.lineTo(ox2, oy2)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(64, 24, 6, 220), max(4.2, r * 0.055)))
        p.drawPath(inner_band)
        p.setPen(QPen(_c(zari_col, 235), max(1.8, r * 0.020)))
        p.drawPath(inner_band)
        p.setPen(QPen(_c(zari_hi, 200), max(0.85, r * 0.009)))
        p.drawPath(outer_zari)

        # Fine repeating Indian chevron / lotus bead embroidery along zari band
        for i in range(1, n - 1):
            ax, ay = float(in_x[i]), float(in_y[i])
            bx, by = float(ot_x[i]), float(ot_y[i])
            dx, dy = bx - ax, by - ay
            norm = max(1e-4, math.hypot(dx, dy))
            nx, ny = dx / norm, dy / norm
            tx, ty = -ny, nx
            mx = ax + dx * 0.09
            my = ay + dy * 0.09
            sz = max(2.0, r * 0.024)
            if i % 2 == 0:
                poly = QPolygonF([
                    QPointF(mx + nx * sz, my + ny * sz),
                    QPointF(mx + tx * sz * 0.65, my + ty * sz * 0.65),
                    QPointF(mx - nx * sz, my - ny * sz),
                    QPointF(mx - tx * sz * 0.65, my - ty * sz * 0.65),
                ])
                p.setBrush(QBrush(zari_hi if (i % 4 == 0) else zari_col))
                p.setPen(QPen(QColor(62, 18, 4, 210), 0.5))
                p.drawPolygon(poly)
            else:
                p.setBrush(QBrush(zari_hi))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(mx, my), sz * 0.30, sz * 0.30)

        # Subtle warm saffron-gold rim specular highlight along left outer crest
        rim_left = QPainterPath()
        for i in range(n // 2 + 3):
            rx = float(ot_x[i] - (ot_x[i] - in_x[i]) * 0.03)
            ry = float(ot_y[i] - (ot_y[i] - in_y[i]) * 0.03)
            if i == 0:
                rim_left.moveTo(rx, ry)
            else:
                rim_left.lineTo(rx, ry)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 180, 82, 175 if not muted else 45), max(2.2, r * 0.026)))
        p.drawPath(rim_left)

        p.restore()  # end clip to fabric ribbon

        # Crisp glowing gold leading edge around the face opening
        inner_edge = QPainterPath()
        inner_edge.moveTo(float(in_x[0]), float(in_y[0]))
        for i in range(1, n):
            inner_edge.lineTo(float(in_x[i]), float(in_y[i]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        if not muted and not self.reduced_effects:
            p.setPen(QPen(QColor(255, 140, 0, 95 + int(45 * amp)), max(3.6, r * 0.032)))
            p.drawPath(inner_edge)
        p.setPen(QPen(_c(zari_hi, 235 if not muted else 105), max(1.3, r * 0.014)))
        p.drawPath(inner_edge)

        # Dramatic electric-red / gold outer silhouette rim lighting
        outer_edge = QPainterPath()
        outer_edge.moveTo(float(ot_x[0]), float(ot_y[0]))
        for i in range(1, n):
            outer_edge.lineTo(float(ot_x[i]), float(ot_y[i]))
        if not muted:
            p.setPen(QPen(QColor(255, 48, 64, 170), max(1.6, r * 0.018)))
            p.drawPath(outer_edge)
        else:
            p.setPen(QPen(QColor(135, 32, 46, 130), 1.3))
            p.drawPath(outer_edge)

        # Shoulder collar crimson trim drapes fading smoothly down to platform edge
        for side in (-1.0, 1.0):
            idx_end = 0 if side < 0 else (n - 1)
            drape = QPainterPath()
            drape.moveTo(float(in_x[idx_end]), float(in_y[idx_end]))
            drape.quadTo(cx + side * r * 0.66, cy + r * 1.15,
                         cx + side * r * 1.15, cy + r * 1.46)
            drape.lineTo(cx + side * r * 1.42, cy + r * 1.46)
            drape.quadTo(cx + side * r * 1.00, cy + r * 0.96,
                         float(ot_x[idx_end]), float(ot_y[idx_end]))
            drape.closeSubpath()

            dgrad = QLinearGradient(cx + side * r * 0.7, cy + r * 0.88,
                                    cx + side * r * 1.2, cy + r * 1.46)
            dgrad.setColorAt(0.0, QColor("#A8081F" if not muted else "#4A0C18"))
            dgrad.setColorAt(0.60, QColor("#4A0310" if not muted else "#24060E"))
            dgrad.setColorAt(1.0, QColor(3, 11, 27, 0))
            p.setBrush(QBrush(dgrad))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPath(drape)

            # Fine gold collar border running down onto shoulder
            gold_edge = QPainterPath()
            gold_edge.moveTo(float(in_x[idx_end]), float(in_y[idx_end]))
            gold_edge.quadTo(cx + side * r * 0.64, cy + r * 1.15,
                             cx + side * r * 1.08, cy + r * 1.42)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_c(zari_col, 195 if not muted else 80), max(1.2, r * 0.013)))
            p.drawPath(gold_edge)

        p.restore()

    def _paint_chest_emblem(self, p: QPainter, cx: float, cy: float, r: float,
                            speaking: bool, thinking: bool, muted: bool,
                            amp: float) -> None:
        """Sleek metallic golden spider emblem centered neatly on the chest/throat."""
        pulse = 0.5 + 0.5 * math.sin(self._t * (4.2 if thinking else 2.2))
        sz = r * 0.30 * (1.0 + (0.06 * pulse if thinking else 0.025 * amp))

        if muted:
            fill = QColor(125, 86, 62, 165)
            outline = QColor(65, 28, 22, 180)
            glow = QColor(0, 0, 0, 0)
        else:
            fill = QColor(Theme.GOLD_BRIGHT if (speaking or thinking) else Theme.GOLD)
            outline = QColor("#8F4E00")
            ga = 55 + int(85 * pulse) if thinking else (65 + int(95 * amp) if speaking else 38)
            glow = QColor(Theme.SAFFRON)
            glow.setAlpha(min(185, ga))

        draw_spider_emblem(p, cx, cy, sz, fill=fill, outline=outline, glow=glow,
                           sharp_header_style=False)

    def _paint_scan_sweep(self, p: QPainter, cx: float, cy: float, r: float,
                          primary: QColor) -> None:
        """Subtle horizontal cyan scan beam gliding across the face while thinking."""
        y = cy - self._scan * r
        if abs(y - cy) > r * 1.15:
            return
        w = r * 1.05
        grad = QLinearGradient(cx - w, y, cx + w, y)
        grad.setColorAt(0.0, _c(primary, 0))
        grad.setColorAt(0.25, _c(primary, 85))
        grad.setColorAt(0.5, _c(QColor("#D0FAFF"), 155))
        grad.setColorAt(0.75, _c(primary, 85))
        grad.setColorAt(1.0, _c(primary, 0))
        p.save()
        p.setPen(QPen(QBrush(grad), 2.2))
        p.drawLine(QLineF(cx - w, y, cx + w, y))
        p.restore()

    # ── face surface, wire, and glowing golden-orange eyes ──────────────────

    def _paint_surface(self, p: QPainter, xs, ys, norms, verts,
                       primary: QColor, bg: QColor, amp: float) -> None:
        a, b, c = self._fa, self._fb, self._fc
        fn = np.cross(verts[b] - verts[a], verts[c] - verts[a])
        fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-9)

        ref = norms[a] + norms[b] + norms[c]
        fn *= np.sign((fn * ref).sum(1))[:, None]

        nz = fn[:, 2]
        area = np.abs((xs[b] - xs[a]) * (ys[c] - ys[a])
                      - (xs[c] - xs[a]) * (ys[b] - ys[a]))
        vis = np.flatnonzero((nz > 0.015) & (area > 2.5))
        if vis.size == 0:
            return
        fn = fn[vis]
        nz = nz[vis]

        ax, ay = xs[a][vis], ys[a][vis]
        bx, by = xs[b][vis], ys[b][vis]
        cxx, cyy = xs[c][vis], ys[c][vis]

        # Key light on left cheek + rim light for dramatic sculpted cyan facets
        fres = np.clip(1.0 - nz, 0.0, 2.0) ** 1.65
        lam = np.clip(fn[:, 0] * -0.58 + fn[:, 1] * 0.48 + nz * 0.54, 0.0, 1.0)
        bright = 0.22 + 0.24 * fres + 0.72 * (lam ** 1.05)
        bright *= (self._fade[a][vis] + self._fade[b][vis] + self._fade[c][vis]) / 3.0
        state_lift = 0.55 if self._muted else (1.06 if self._state == "LISTENING" else 0.94)
        bright *= state_lift + 0.24 * amp

        idx = np.clip((bright * _LUT_N).astype(np.int32), 0, _LUT_N - 1)
        fz = (verts[a, 2][vis] + verts[b, 2][vis] + verts[c, 2][vis]) * (1.0 / 3.0)
        order = np.argsort(self._fgroup[vis] * 1000.0 + fz, kind="stable")
        tris = np.stack([ax, ay, bx, by, cxx, cyy], axis=1)[order].tolist()
        shade = idx[order].tolist()
        lut = self._lut(bg, primary)

        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(Qt.PenStyle.NoPen)
        for q, sh in zip(tris, shade):
            p.setBrush(lut[sh])
            p.drawPolygon(QPolygonF([QPointF(q[0], q[1]), QPointF(q[2], q[3]),
                                     QPointF(q[4], q[5])]))
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    def _paint_wire(self, p: QPainter, xs, ys, norms, verts,
                    primary: QColor, bg: QColor, amp: float) -> None:
        nz = norms[:, 2]
        fres = np.abs(1.0 - np.abs(nz)) ** 1.45
        if self.shaded:
            front = nz > -0.05
            va = np.where(front, 0.14 + 0.48 * fres, 0.0)
            va += 0.34 * np.exp(-((verts[:, 1] - self._scan) / 0.13) ** 2) * front
        else:
            va = np.where(nz < 0.0, 0.13 + 0.26 * fres, 0.28 + 0.72 * fres)
            va += 0.42 * np.exp(-((verts[:, 1] - self._scan) / 0.13) ** 2)
        va *= self._fade * ((0.38 if self._muted else 0.88) + 0.45 * amp)

        ea = 0.5 * (va[self._e0] + va[self._e1])
        keep = np.flatnonzero(ea > _MIN_ALPHA)
        if keep.size == 0:
            return

        bucket = np.clip((ea[keep] * _BUCKETS).astype(np.int32), 0, _BUCKETS - 1)
        order = np.argsort(bucket, kind="stable")
        keep = keep[order]
        bounds = np.searchsorted(bucket[order], np.arange(_BUCKETS + 1))

        e0, e1 = self._e0[keep], self._e1[keep]
        quad = np.stack([xs[e0], ys[e0], xs[e1], ys[e1]], axis=1).tolist()
        lines = [QLineF(q[0], q[1], q[2], q[3]) for q in quad]

        skin = _blend(bg, primary, 130) if self.shaded else bg
        p.setBrush(Qt.BrushStyle.NoBrush)
        for b in range(_BUCKETS):
            lo, hi = int(bounds[b]), int(bounds[b + 1])
            if hi <= lo:
                continue
            seg = lines[lo:hi]
            a = 255.0 * min(1.0, (b + 0.5) / _BUCKETS)
            if self.shaded:
                p.setPen(QPen(_blend(skin, primary, a * 0.82), 1.0))
            else:
                p.setPen(QPen(_blend(bg, primary, a), 1.0))
            p.drawLines(seg)

    def _ring(self, xs, ys, idx) -> QPolygonF:
        return QPolygonF([QPointF(float(x), float(y))
                          for x, y in zip(xs[idx], ys[idx])])

    def _paint_features(self, p: QPainter, xs, ys, norms, r: float,
                        primary: QColor, accent: QColor, bg: QColor,
                        amp: float, listening: bool = False,
                        thinking: bool = False, speaking: bool = False,
                        muted: bool = False) -> None:
        face = max(0.0, math.cos(self._yaw) * math.cos(self._pitch)) ** 2
        if face < 0.02:
            return

        lm = self._lm
        vis = 1.0 - self._blink

        # ── Glowing golden-orange eyes (signature Indian Spider-Man look) ───
        eye_glow_col = QColor(Theme.CRIMSON_MUTE) if muted else (
            QColor(Theme.GOLD_BRIGHT) if speaking else QColor(Theme.SAFFRON)
        )
        eye_core_col = QColor("#9C4858") if muted else (
            QColor("#E6FCFF") if listening else QColor("#FFF2B8")
        )

        for key in ("eye_l", "eye_r"):
            idx = lm[key]
            ex, ey = xs[idx], ys[idx]
            mid_y = float(ey.mean())
            if vis < 0.999:
                ey = mid_y + (ey - mid_y) * max(0.04, vis)
            poly = QPolygonF([QPointF(float(a), float(b)) for a, b in zip(ex, ey)])

            # Deep metallic socket shadow
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(4, 18, 36, 235)))
            p.drawPolygon(poly)

            # Illuminated eye rim
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_c(primary, (110 if muted else 235) * face), 1.4))
            p.drawPolygon(poly)

            if vis > 0.30:
                br = poly.boundingRect()
                gx = br.center().x() + self._gaze[0] * br.width() * 0.14
                gy = br.center().y() + self._gaze[1] * br.height() * 0.18
                cpt = QPointF(gx, gy)
                rad = min(br.height() * 0.72, br.width() * 0.24)
                intensity = (0.35 if muted else (1.0 + 0.45 * amp + (0.28 if listening else 0.0)))

                # Fiery golden-orange outer halo
                halo_r = rad * 2.15
                eg = QRadialGradient(cpt, halo_r)
                eg.setColorAt(0.00, _c(eye_core_col, min(255, 240 * intensity * face * vis)))
                eg.setColorAt(0.32, _c(QColor(Theme.GOLD), min(255, 215 * intensity * face * vis)))
                eg.setColorAt(0.62, _c(eye_glow_col, min(200, 125 * intensity * face * vis)))
                eg.setColorAt(1.00, _c(eye_glow_col, 0))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(eg))
                p.drawEllipse(cpt, halo_r, halo_r * max(0.38, vis))

                # Crisp iris ring & glowing pupil
                p.setBrush(QBrush(_c(QColor(Theme.GOLD if not muted else "#78303E"),
                                     min(255, 245 * face * vis))))
                p.drawEllipse(cpt, rad * 0.78, rad * 0.78 * vis)
                p.setBrush(QBrush(_c(eye_core_col, min(255, 255 * face * vis))))
                p.drawEllipse(cpt, rad * 0.38, rad * 0.38 * vis)

        # ── Brows ───────────────────────────────────────────────────────────
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_c(primary, (90 if muted else 175) * face), 1.8))
        for key in ("brow_l", "brow_r"):
            idx = lm[key]
            p.drawPolyline(self._ring(xs, ys, idx))

        # ── Mouth with real-time viseme lip-sync ────────────────────────────
        inner = self._ring(xs, ys, lm["lips_in"])
        open_h = inner.boundingRect().height()

        p.setPen(Qt.PenStyle.NoPen)
        if self._mouth > 0.02:
            p.setBrush(QBrush(_blend(bg, primary, 16 + 26 * self._mouth)))
            p.drawPolygon(inner)

            ux, uy = xs[self._lip_up], ys[self._lip_up]
            th = open_h * 0.30
            pts = [QPointF(float(x), float(y)) for x, y in zip(ux, uy)]
            pts += [QPointF(float(x), float(y) + th)
                    for x, y in zip(ux[::-1], uy[::-1])]
            p.setBrush(QBrush(_blend(bg, primary, 155 + 65 * self._mouth)))
            p.drawPolygon(QPolygonF(pts))

            p.setBrush(QBrush(_c(QColor(Theme.SAFFRON if speaking else accent),
                                 48 * self._mouth * face)))
            p.drawPolygon(inner)

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(_c(primary, (150 + 75 * self._mouth) * face * (0.6 if muted else 1.0)), 1.35))
        p.drawPolygon(inner)
        p.setPen(QPen(_c(primary, (118 if not muted else 60) * face), 1.1))
        p.drawPolygon(self._ring(xs, ys, lm["lips_out"]))
