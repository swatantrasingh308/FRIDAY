import React, { useCallback, useEffect, useRef, useState } from 'react';
import FridayDashboard from './FridayDashboard.jsx';

/**
 * Connects FridayDashboard to the native Python host over loopback HTTP + SSE.
 * Works natively inside the dedicated Edge WebGL2 desktop app window with zero
 * QtWebEngine dependency. Falls back gracefully to standalone demo mode if no
 * host server is responding (e.g., static preview).
 */
export default function HostBridgeApp() {
  const apiRef = useRef(null);
  const [hostConnected, setHostConnected] = useState(false);

  useEffect(() => {
    let closed = false;
    let es = null;

    async function checkAndConnect() {
      try {
        const res = await fetch('/api/health', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        if (!data?.host || closed) return;
        setHostConnected(true);

        es = new EventSource('/api/events');
        es.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (!msg?.type) return;
            if (msg.type === 'log') {
              window.dispatchEvent(new CustomEvent('friday:log', { detail: { role: msg.role || 'SYS', text: msg.text || '' } }));
            } else if (msg.type === 'state') {
              window.dispatchEvent(new CustomEvent('friday:state', { detail: { state: msg.state || 'idle' } }));
            } else if (msg.type === 'audioLevel') {
              window.dispatchEvent(new CustomEvent('friday:audioLevel', { detail: { level: msg.level ?? 0 } }));
            } else if (msg.type === 'viseme') {
              if (msg.end) {
                apiRef.current?.stop?.();
              } else if (msg.shape) {
                apiRef.current?.pushShape?.(
                  msg.open ?? 0,
                  msg.width ?? 0,
                  msg.round ?? 0,
                  msg.energy ?? 0,
                  msg.durationMs ?? 180
                );
              } else {
                apiRef.current?.pushViseme?.(msg.viseme ?? 'REST', msg.energy ?? 0, msg.durationMs ?? 160);
              }
            }
          } catch {}
        };
        es.onerror = () => {
          if (!closed) {
            setHostConnected(false);
          }
        };
      } catch {
        // Standalone static preview — stay in demo mode cleanly
      }
    }

    checkAndConnect();
    return () => {
      closed = true;
      try { es?.close(); } catch {}
    };
  }, []);

  const handleReady = useCallback((api) => {
    apiRef.current = api;
    window.fridayApi = api;
  }, []);

  const handleCommand = useCallback(async (text, { files, signal } = {}) => {
    if (signal?.aborted) return undefined;
    try {
      const names = (files || []).map((f) => f?.name || '').filter(Boolean);
      const res = await fetch('/api/command', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, files: names }),
        signal,
      });
      if (!res.ok) {
        return { text: `Host error (HTTP ${res.status})` };
      }
      // Native Python backend responds asynchronously via SSE log + viseme events
      return null;
    } catch (e) {
      if (signal?.aborted) return undefined;
      return { text: 'Host bridge error: ' + e.message };
    }
  }, []);

  const handleAction = useCallback(async (key) => {
    try {
      const res = await fetch('/api/action', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key }),
      });
      return res.ok;
    } catch {
      return false;
    }
  }, []);

  const handleFeedback = useCallback((type, entry) => {
    fetch('/api/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type: String(type), entry: entry || {} }),
    }).catch(() => {});
  }, []);

  const handleStop = useCallback(() => {
    fetch('/api/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key: 'stop' }),
    }).catch(() => {});
  }, []);

  return (
    <FridayDashboard
      onCommand={hostConnected ? handleCommand : undefined}
      onAction={hostConnected ? handleAction : undefined}
      onFeedback={hostConnected ? handleFeedback : undefined}
      onStop={hostConnected ? handleStop : undefined}
      onReady={handleReady}
    />
  );
}
