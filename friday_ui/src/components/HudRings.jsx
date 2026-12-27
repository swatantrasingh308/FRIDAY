import React, { useEffect, useRef } from 'react';
import { fitArt, CROP, LANDMARKS } from '../engine/artGeometry.js';

const DEG = Math.PI / 180;

function ring(ctx, x, y, r, start, len, color, width, alpha) {
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath();
  ctx.arc(x, y, r, start, start + len);
  ctx.stroke();
}

function drawEllipse(ctx, x, y, rx, ry, start, len, color, width, alpha) {
  ctx.globalAlpha = alpha;
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath();
  ctx.ellipse(x, y, rx, ry, 0, start, start + len);
  ctx.stroke();
}

/**
 * Animated HUD arcs, projection base highlights, and silhouette-clipped particles.
 * Rear arcs are masked out behind the hair/face/shoulders silhouette so they never
 * cross her eyes or cheeks.
 */
export default function HudRings({
  engine,
  enabled = true,
  particles = true,
  reduceMotion = false,
  lightIntensity = 1.0,
}) {
  const ref = useRef(null);
  const latest = useRef({ enabled, particles, reduceMotion, lightIntensity });
  latest.current = { enabled, particles, reduceMotion, lightIntensity };

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext('2d');
    if (!ctx) return;

    let raf = 0;
    let w = 1, h = 1, dpr = 1;
    let pausedAt = 0, pausedTotal = 0;
    const start = performance.now();

    const size = () => {
      w = Math.max(1, canvas.clientWidth);
      h = Math.max(1, canvas.clientHeight);
      dpr = Math.min(devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
    };
    const ro = new ResizeObserver(size);
    ro.observe(canvas);
    size();

    const onVisibility = () => {
      if (document.hidden) pausedAt = performance.now();
      else if (pausedAt) {
        pausedTotal += performance.now() - pausedAt;
        pausedAt = 0;
      }
    };
    document.addEventListener('visibilitychange', onVisibility);

    function loop(now) {
      raf = requestAnimationFrame(loop);
      if (document.hidden) return;

      const s = latest.current;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      if (!s.enabled && !s.particles) return;

      const f = fitArt(w, h);
      const time = s.reduceMotion ? 0 : (now - pausedTotal - start) / 1000;
      const energy = engine.current?.frame.energy || 0;
      const li = Math.max(0, s.lightIntensity ?? 1.0);

      ctx.save();
      ctx.translate(f.x - CROP.x * f.scale, f.y - CROP.y * f.scale);
      ctx.scale(f.scale, f.scale);

      const [hx, hy] = LANDMARKS.ring;

      // ── Rear HUD arcs (spec §5 angular velocities, clipped behind silhouette) ──
      if (s.enabled) {
        ctx.save();
        // Clip out the head/hair/neck/shoulders region so rear arcs never cross her face
        const rows = [
          // Outer amber segments: clockwise, ~5 deg/s
          { r: 391, speed: 5 * DEG, n: 5, len: 0.56, c: '#ffc267', w: 1.8, a: 0.42 },
          { r: 368, speed: 5 * DEG, n: 7, len: 0.22, c: '#f3b659', w: 2.8, a: 0.36 },
          // Inner segmented cyan arcs: clockwise, ~11 deg/s
          { r: 334, speed: 11 * DEG, n: 4, len: 0.42, c: '#62e8ff', w: 2.0, a: 0.40 },
          { r: 292, speed: -8 * DEG, n: 6, len: 0.20, c: '#67d9ff', w: 1.4, a: 0.30 },
        ];
        ctx.lineCap = 'round';
        for (const row of rows) {
          for (let i = 0; i < row.n; i++) {
            const a = (i * Math.PI * 2) / row.n + time * row.speed + row.r * 0.017;
            ctx.shadowColor = row.c;
            ctx.shadowBlur = (3 + energy * 8) * li;
            ring(ctx, hx, hy, row.r, a, row.len, row.c, row.w, (row.a + energy * 0.20) * li);
          }
        }
        ctx.shadowBlur = 0;

        // Fine cyan tick markings: counterclockwise, ~8 deg/s
        ctx.strokeStyle = '#62e8ff';
        ctx.globalAlpha = 0.34 * li;
        ctx.lineWidth = 1;
        for (let i = 0; i < 80; i++) {
          const a = (i * 2 * Math.PI) / 80 - time * (8 * DEG);
          const r = 353;
          const len = i % 10 === 0 ? 11 : 4;
          ctx.beginPath();
          ctx.moveTo(hx + Math.cos(a) * r, hy + Math.sin(a) * r);
          ctx.lineTo(hx + Math.cos(a) * (r + len), hy + Math.sin(a) * (r + len));
          ctx.stroke();
        }

        // Silhouette punch-out so rear arcs never cross hair, eyes, or cheeks
        ctx.globalCompositeOperation = 'destination-out';
        ctx.globalAlpha = 1;
        ctx.fillStyle = '#000';
        ctx.beginPath();
        ctx.ellipse(770, 392, 198, 286, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.beginPath();
        ctx.ellipse(760, 690, 290, 95, 0, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();

        // Projection base: two opposing elliptical highlights anchored to platform (742, 760)
        const baseA = time * 0.65;
        ctx.lineCap = 'round';
        ctx.shadowColor = '#62e8ff';
        ctx.shadowBlur = (6 + energy * 10) * li;
        drawEllipse(ctx, 742, 760, 340, 27, baseA, 0.72, '#62e8ff', 2.2, (0.62 + energy * 0.25) * li);
        drawEllipse(ctx, 742, 760, 340, 27, baseA + Math.PI, 0.72, '#62e8ff', 2.2, (0.62 + energy * 0.25) * li);
        ctx.shadowColor = '#ffc267';
        drawEllipse(ctx, 742, 760, 272, 20, -baseA * 0.8, 0.55, '#ffc267', 1.8, (0.55 + energy * 0.22) * li);
        drawEllipse(ctx, 742, 760, 272, 20, -baseA * 0.8 + Math.PI, 0.55, '#ffc267', 1.8, (0.55 + energy * 0.22) * li);
        ctx.shadowBlur = 0;
      }

      // ── Internal gold & cyan particles rising from neck/collar, clipped to silhouette ──
      if (s.particles) {
        ctx.save();
        ctx.beginPath();
        ctx.ellipse(768, 415, 195, 290, 0, 0, Math.PI * 2);
        ctx.ellipse(760, 705, 330, 100, 0, 0, Math.PI * 2);
        ctx.clip();

        for (let i = 0; i < 42; i++) {
          const isGold = i % 2 === 0;
          const speed = 16 + (i % 5) * 6;
          // Rise upward from projector (y=755) and fade near the jaw (y=520)
          const cycle = ((time * speed + i * 37) % 260) / 260;
          const py = isGold ? 755 - cycle * 245 : 640 - ((time * (speed * 0.65) + i * 53) % 440);
          const spread = py > 620 ? 275 : 155;
          const px = 762 + Math.sin(i * 19.7 + time * 0.35) * spread;
          // Avoid obscuring eyes, nostrils, or mouth center
          const nearFaceCenter = Math.abs(px - 772) < 92 && py > 315 && py < 535;
          if (nearFaceCenter) continue;

          const fade = isGold ? Math.sin(cycle * Math.PI) : (0.28 + 0.24 * Math.sin(time * 2.2 + i));
          ctx.globalAlpha = Math.max(0, fade * (0.48 + energy * 0.42) * li);
          ctx.fillStyle = isGold ? '#ffc267' : '#62e8ff';
          ctx.beginPath();
          ctx.arc(px, py, i % 6 === 0 ? 1.7 : 0.85, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      ctx.restore();
      ctx.globalAlpha = 1;
    }

    raf = requestAnimationFrame(loop);
    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener('visibilitychange', onVisibility);
      ro.disconnect();
    };
  }, [engine]);

  return <canvas ref={ref} className="rings-layer" aria-hidden="true" />;
}
