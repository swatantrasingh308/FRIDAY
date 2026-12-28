import React, { useEffect, useRef, useState } from 'react';
import Icon from './Icon.jsx';

function AnalyticsBody({ connected }) {
  const [data, setData] = useState(null);
  const [intel, setIntel] = useState(null);
  const [iot, setIot] = useState(null);
  const [err, setErr] = useState('');

  useEffect(() => {
    if (!connected) return;
    let alive = true;
    const load = async () => {
      try {
        const [aRes, iRes, hRes] = await Promise.all([
          fetch('/api/analytics', { cache: 'no-store' }),
          fetch('/api/intelligence/summary', { cache: 'no-store' }),
          fetch('/api/iot/status', { cache: 'no-store' }),
        ]);
        if (!alive) return;
        if (aRes.ok) setData(await aRes.json());
        if (iRes.ok) setIntel(await iRes.json());
        if (hRes.ok) setIot(await hRes.json());
        setErr('');
      } catch (e) {
        if (alive) setErr(String(e?.message || e));
      }
    };
    load();
    const id = setInterval(load, 1500);
    return () => { alive = false; clearInterval(id); };
  }, [connected]);

  if (!connected) {
    return (
      <div className="settings-body">
        <p>Live telemetry requires the connected Python host (no simulated metrics are shown).</p>
      </div>
    );
  }

  const sys = data?.system || {};
  const aud = data?.audio || {};
  const tools = data?.tools || {};
  const fmt = (v, sfx = '') => (v === null || v === undefined ? '—' : `${v}${sfx}`);

  return (
    <div className="settings-body analytics-body">
      {err && <p className="analytics-warn">Telemetry error: {err}</p>}
      <div className="analytics-grid">
        <div className="stat-card"><small>CPU</small><b>{fmt(sys.cpu_pct, '%')}</b></div>
        <div className="stat-card"><small>RAM</small><b>{fmt(sys.ram_pct, '%')}</b><span>{fmt(sys.ram_used_gb)} / {fmt(sys.ram_total_gb, ' GB')}</span></div>
        <div className="stat-card"><small>DISK</small><b>{fmt(sys.disk_pct, '%')}</b></div>
        <div className="stat-card"><small>BATTERY</small><b>{fmt(sys.battery_pct, '%')}</b></div>
        <div className="stat-card"><small>NET RX / TX</small><b>{fmt(sys.net_rx_kbps)} / {fmt(sys.net_tx_kbps)}</b><span>KB/s</span></div>
        <div className="stat-card"><small>AUDIO JITTER P95</small><b>{fmt(aud.arr_p95_ms, ' ms')}</b><span>Rebuf: {aud.rebuffers ?? 0} · UF: {aud.underflows_mid ?? 0}</span></div>
        <div className="stat-card"><small>TOOLS (P50 / P95)</small><b>{fmt(tools.p50_ms)} / {fmt(tools.p95_ms, ' ms')}</b><span>{tools.calls ?? 0} calls · {tools.failures ?? 0} fail</span></div>
        <div className="stat-card"><small>MEMORY &amp; DOCS</small><b>{intel?.memory_count ?? '—'} mem · {intel?.knowledge_docs_count ?? '—'} doc</b><span>Autonomy L{intel?.stats?.autonomy_level ?? '—'}</span></div>
      </div>
      <div className="analytics-note">
        <strong>IoT Hub:</strong> {iot ? (iot.configured ? `Configured (${iot.registered_devices} device(s), HA=${iot.home_assistant_configured ? 'yes' : 'no'})` : iot.message) : 'Loading…'}
      </div>
      {intel?.note && <p className="analytics-sub">{intel.note}</p>}
      {Array.isArray(data?.alerts) && data.alerts.length > 0 && (
        <div className="analytics-alerts">
          <strong>Recent Alerts</strong>
          {data.alerts.slice(-4).map((al, idx) => (
            <div key={idx} className="analytics-warn">{al.message}</div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function SettingsDialog({ kind, settings, setSettings, onClose, onTest, connected, entries }) {
  const ref = useRef(null);
  const [voices, setVoices] = useState([]);
  useEffect(() => {
    const ss = window.speechSynthesis;
    if (!ss) return;
    const update = () => setVoices(ss.getVoices());
    update();
    ss.addEventListener('voiceschanged', update);
    return () => ss.removeEventListener('voiceschanged', update);
  }, []);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (kind && !dialog.open) dialog.showModal();
    if (!kind && dialog.open) dialog.close();
  }, [kind]);
  const update = (key, v) => setSettings((prev) => ({ ...prev, [key]: v }));
  const title = kind === 'settings' ? 'ASSISTANT SETTINGS' : kind === 'memory' ? 'SESSION MEMORY' : kind === 'analytics' ? 'LIVE TELEMETRY & ANALYTICS' : (kind === 'wake' ? 'WAKE WORD' : (kind || '').toUpperCase());

  return (
    <dialog ref={ref} className={'settings-dialog ' + (kind === 'analytics' ? 'analytics-dialog' : '')} onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <header>
        <h2>{title}</h2>
        <button aria-label="Close" onClick={onClose}><Icon name="close" /></button>
      </header>
      {kind === 'analytics' ? (
        <AnalyticsBody connected={connected} />
      ) : kind === 'settings' ? (
        <div className="settings-body">
          <label>Speech voice<select value={settings.voiceName} onChange={(e) => update('voiceName', e.target.value)}><option value="">System default</option>{voices.map((v) => <option key={v.voiceURI} value={v.name}>{v.name} ({v.lang})</option>)}</select></label>
          <label>Language<select value={settings.lang} onChange={(e) => update('lang', e.target.value)}><option value="en-IN">English (India)</option><option value="en-US">English (US)</option><option value="hi-IN">Hindi (India)</option></select></label>
          <label>Speech rate <span>{settings.rate.toFixed(2)}</span><input type="range" min=".7" max="1.3" step=".05" value={settings.rate} onChange={(e) => update('rate', +e.target.value)} /></label>
          <label>Voice pitch <span>{settings.pitch.toFixed(2)}</span><input type="range" min=".75" max="1.25" step=".05" value={settings.pitch} onChange={(e) => update('pitch', +e.target.value)} /></label>
          <label>Hologram light intensity <span>{Math.round((settings.lightIntensity ?? 1) * 100)}%</span><input type="range" min=".2" max="1.5" step=".05" value={settings.lightIntensity ?? 1} onChange={(e) => update('lightIntensity', +e.target.value)} /></label>
          {[['hud', 'Rotating HUD arcs'], ['particles', 'Internal rising particles'], ['hologram', 'Internal holographic motion'], ['scan', 'Scanning light'], ['reduceMotion', 'Reduce decorative motion']].map(([key, label]) => <label key={key} className="setting-toggle"><span>{label}</span><input type="checkbox" checked={Boolean(settings[key])} onChange={(e) => update(key, e.target.checked)} /></label>)}
          <button className="primary-button" onClick={onTest}><Icon name="play" size={16} /> TEST VOICE &amp; LIP SYNC</button>
        </div>
      ) : kind === 'memory' ? (
        <div className="settings-body">
          <p>Activity is retained only in this session unless your host application persists it.</p>
          <p>{entries.length} entries in this session.</p>
        </div>
      ) : (
        <div className="settings-body">
          <b>{connected ? 'Host command adapter is supplied.' : 'Host integration required.'}</b>
          <p>This panel is an integration entry point. Native remote control, wake-word detection, screen capture, OS actions, intelligence and plugins should be connected to your existing assistant through the onAction or onCommand callbacks. No operating-system access is granted by this UI.</p>
        </div>
      )}
    </dialog>
  );
}
