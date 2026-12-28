import React, { useState } from 'react';
import FullHoloAvatar from './FullHoloAvatar.jsx';
import HologramAvatar from './HologramAvatar.jsx';
import HudRings from './HudRings.jsx';

/**
 * Clean stage hosting F.R.I.D.A.Y.'s Full Holo workshop view (default) and
 * Portrait hologram view. Removes 3D Roam / Closer / Follow / Orbit completely.
 */
export default function BodyStage({ engine, settings, setSettings }) {
  const [failed, setFailed] = useState(false);
  const rawView = settings.avatarView;
  const view = failed ? 'portrait' : (rawView === 'portrait' ? 'portrait' : 'holo');

  return (
    <div
      className="art-stage"
      data-model-source={view === 'holo' ? 'full-holo' : 'portrait'}
      data-workshop-source={view === 'holo' ? 'workshop-holo-wide' : 'portrait-holo'}
      data-anims-source="shader-2.5d"
    >
      {view === 'portrait' ? (
        <>
          <HologramAvatar
            engine={engine}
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
            enabled={settings.hologram}
            scan={settings.scan}
            reduceMotion={settings.reduceMotion}
            lightIntensity={settings.lightIntensity ?? 1}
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
    </div>
  );
}
