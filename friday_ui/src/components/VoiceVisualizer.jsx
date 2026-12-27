import React, { useEffect, useRef } from 'react';
import Icon from './Icon.jsx';

export default function VoiceVisualizer({
  engine,
  mode,
  mic,
  busy = false,
  reduceMotion = false,
}) {
  const ref = useRef(null);
  const state = useRef({ reduceMotion, mic, busy, mode });
  state.current = { reduceMotion, mic, busy, mode };

  useEffect(() => {
    let raf = 0;
    const el = ref.current;
    const ctx = el?.getContext('2d');
    if (!ctx) return;

    function draw(now) {
      raf = requestAnimationFrame(draw);
      if (document.hidden) return;
      const w = Math.max(1, el.clientWidth);
      const h = Math.max(1, el.clientHeight);
      const d = Math.min(devicePixelRatio || 1, 2);
      if (el.width !== Math.round(w * d) || el.height !== Math.round(h * d)) {
        el.width = Math.round(w * d);
        el.height = Math.round(h * d);
      }
      ctx.setTransform(d, 0, 0, d, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const f = engine.current?.frame;
      const s = state.current;
      const n = 75;
      const isSpeaking = s.mode !== 'idle' && s.mode !== 'paused';
      const isProcessing = s.busy && !isSpeaking;
      const isListening = s.mic && !isSpeaking && !isProcessing;

      // Single amber sweep while processing (spec §6)
      if (isProcessing) {
        const sweep = s.reduceMotion ? 0.5 : ((now * 0.0009) % 1);
        for (let i = 0; i < n; i++) {
          const pos = i / (n - 1);
          const dist = Math.abs(pos - sweep);
          const wave = Math.exp(-Math.pow(dist * 9, 2));
          const bar = 2 + wave * 18;
          const x = (i + 0.5) * w / n;
          ctx.fillStyle = '#ffc267';
          ctx.globalAlpha = 0.22 + wave * 0.78;
          ctx.shadowColor = '#ffc267';
          ctx.shadowBlur = wave > 0.3 ? 6 : 0;
          ctx.fillRect(x - 1.25, (h - bar) / 2, 2.5, bar);
        }
        ctx.shadowBlur = 0;
        ctx.globalAlpha = 1;
        return;
      }

      // Measured output energy during speaking; measured mic input during listening; flat on standby/paused
      const measured = isSpeaking ? (f?.energy || 0) : isListening ? (f?.inputLevel || 0) : 0;
      const active = isSpeaking || (isListening && measured > 0.01);

      for (let i = 0; i < n; i++) {
        const x = (i + 0.5) * w / n;
        const center = Math.exp(-Math.pow((i - (n - 1) * 0.5) / 15, 2));
        // Envelope follows real measured level; subtle spatial taper keeps bars crisp
        const taper = 0.50 + 0.50 * Math.cos(((i - (n - 1) * 0.5) * 0.42));
        const rawBar = active ? 2 + center * (6 + Math.min(1, measured * 1.15) * 34) * Math.max(0.28, taper) : 2;
        const bar = Math.min(h - 2, rawBar);
        ctx.fillStyle = i % 8 === 0 ? '#e6fbff' : '#62e8ff';
        ctx.globalAlpha = active ? 0.36 + center * 0.64 : 0.28 + center * 0.22;
        ctx.shadowColor = '#62e8ff';
        ctx.shadowBlur = active ? 5 : 0;
        ctx.fillRect(x - 1.25, (h - bar) / 2, 2.5, bar);
      }
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 1;
    }

    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [engine]);

  const isSpeaking = mode !== 'idle' && mode !== 'paused';
  const label = mode === 'paused'
    ? 'PAUSED'
    : isSpeaking
      ? 'SPEAKING'
      : busy
        ? 'PROCESSING'
        : mic
          ? 'LISTENING'
          : 'STANDBY';
  const iconName = isSpeaking ? 'wave' : busy ? 'cpu' : mic ? 'mic' : 'hud';

  return (
    <div className="voice-visualizer">
      <div className={'voice-status ' + (isSpeaking ? 'speaking' : busy ? 'processing' : '')} role="status">
        <Icon name={iconName} size={22} />
        <span>{label}</span>
      </div>
      <canvas ref={ref} className="waveform" aria-hidden="true" />
    </div>
  );
}
