import React, { useCallback, useRef, useState } from 'react';
import FullHoloAvatar from './FullHoloAvatar.jsx';
import HologramAvatar from './HologramAvatar.jsx';
import HudRings from './HudRings.jsx';

const MIN_ZOOM = 0.72;
const MAX_ZOOM = 2.25;
const clampZoom = (z) => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, Math.round(z * 100) / 100));

/**
 * Clean stage hosting F.R.I.D.A.Y.'s Full Holo workshop view (default) with
 * smooth zoom in/out (`−` / `100%` / `+` + scroll wheel + drag-pan), natural
 * hand gestures & full facial expressions, plus the Portrait hologram view.
 */
export default function BodyStage({ engine, settings, setSettings, mic = false, busy = false }) {
  const [failed, setFailed] = useState(false);
  const [gestureLabel, setGestureLabel] = useState('');
  const gestureRef = useRef(null);
  const rawView = settings.avatarView;
  const view = failed ? 'portrait' : (rawView === 'portrait' ? 'portrait' : 'holo');
  const zoom = clampZoom(Number(settings.holoZoom) || 1.0);

  const handleGestureChange = useCallback((code, label) => {
    setGestureLabel(code === 'neutral' ? '' : (label || code));
  }, []);

  const nudgeZoom = useCallback((delta) => {
    setSettings((s) => ({
      ...s,
      holoZoom: clampZoom((Number(s.holoZoom) || 1.0) + delta),
    }));
  }, [setSettings]);

  const resetZoom = useCallback(() => {
    setSettings((s) => ({ ...s, holoZoom: 1.0 }));
  }, [setSettings]);

  return (
    <div
      className="art-stage"
      data-model-source={view === 'holo' ? 'full-holo' : 'portrait'}
      data-workshop-source={view === 'holo' ? 'workshop-holo-wide' : 'portrait-holo'}
      data-anims-source="shader-2.5d"
      data-zoom={view === 'holo' ? zoom.toFixed(2) : undefined}
    >
      {view === 'portrait' ? (
        <>
          <HologramAvatar
            engine={engine}
            mic={mic}
            busy={busy}
            enabled={settings.hologram}
            scan={settings.scan}
            reduceMotion={settings.reduceMotion}
            lightIntensity={settings.lightIntensity ?? 1}
          />
          <HudRings
            engine={engine}
            enabled={settings.hud}
            particles={settings.particles ?? true}
            reduceMotion={settings.reduceMotion}
            lightIntensity={settings.lightIntensity ?? 1}
          />
        </>
      ) : (
        <>
          <FullHoloAvatar
            engine={engine}
            mic={mic}
            busy={busy}
            zoom={zoom}
            enabled={settings.hologram}
            scan={settings.scan}
            reduceMotion={settings.reduceMotion}
            lightIntensity={settings.lightIntensity ?? 1}
            gestureRef={gestureRef}
            onGestureChange={handleGestureChange}
            onZoomWheel={nudgeZoom}
            onError={() => setFailed(true)}
          />
          {settings.particles && !settings.reduceMotion && (
            <div aria-hidden="true" className="chamber workshop-fx">
              <div className="flecks flecks-subtle">
                {Array.from({ length: 22 }, (_, i) => (
                  <i
                    key={i}
                    style={{
                      left: (12 + ((i * 37) % 76)) + '%',
                      animationDelay: -(i * 1.41) + 's',
                      animationDuration: (8 + (i % 7)) + 's',
                    }}
                  />
                ))}
              </div>
            </div>
          )}
        </>
      )}
      <div className="framing" role="group" aria-label="View">
        {[
          ['holo', 'Full Holo'],
          ['portrait', 'Portrait'],
        ].map(([name, label]) => (
          <button
            key={name}
            aria-pressed={view === name}
            onClick={() => {
              setFailed(false);
              setSettings((s) => ({ ...s, avatarView: name }));
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {view === 'holo' && (
        <div className="holo-right-hud">
          {gestureLabel && !settings.reduceMotion && (
            <div className="gesture-badge" role="status" aria-live="polite">{gestureLabel}</div>
          )}
          <div className="zoom-controls" role="group" aria-label="Full Holo zoom">
            <button type="button" onClick={() => nudgeZoom(-0.18)} disabled={zoom <= MIN_ZOOM + 0.01} title="Zoom out (smaller)">−</button>
            <button type="button" className="zoom-readout" onClick={resetZoom} title="Reset zoom to 100%">{Math.round(zoom * 100)}%</button>
            <button type="button" onClick={() => nudgeZoom(0.18)} disabled={zoom >= MAX_ZOOM - 0.01} title="Zoom in (larger)">+</button>
            {!settings.reduceMotion && (
              <button
                type="button"
                className="gesture-btn"
                onClick={() => gestureRef.current?.cycle?.()}
                title="Cycle smooth hand gesture cues (Open Palms, Steepling, Thumbs Up, OK, Palms Down…)"
              >
                Gesture
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
