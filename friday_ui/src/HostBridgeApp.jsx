import React, { useCallback, useEffect, useRef, useState } from 'react';
import FridayDashboard from './FridayDashboard.jsx';

/**
 * Connects FridayDashboard to the native Python host over loopback HTTP + SSE.
 * Features:
 *   - Auto-reconnecting Server-Sent Events stream (log, state, audioLevel, full viseme batches)
 *   - Real file uploads via /api/upload so Python backend receives actual file paths
 *   - Native fullscreen handling inside the app window
 *   - Graceful standalone demo fallback when no host server is present
 */
export default function HostBridgeApp() {
  const apiRef = useRef(null);
  const visemeTimersRef = useRef([]);
  const activeTurnRef = useRef(null);
  const [hostConnected, setHostConnected] = useState(false);

  const clearVisemeTimers = useCallback(() => {
    for (const id of visemeTimersRef.current) clearTimeout(id);
    visemeTimersRef.current = [];
    activeTurnRef.current = null;
  }, []);

  useEffect(() => {
    let closed = false;
    let es = null;
    let reconnectTimer = null;
    let retryMs = 800;

    async function connect() {
      if (closed) return;
      try {
        const res = await fetch('/api/health', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        if (!data?.host || closed) return;
        setHostConnected(true);
        retryMs = 800;

        es = new EventSource('/api/events');
        es.onopen = () => {
          if (!closed) {
            setHostConnected(true);
            retryMs = 800;
          }
        };
        es.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (!msg?.type) return;
            if (msg.type === 'log') {
              window.dispatchEvent(new CustomEvent('friday:log', { detail: { role: msg.role || 'SYS', text: msg.text || '' } }));
            } else if (msg.type === 'state') {
              const st = String(msg.state || 'idle').toLowerCase();
              if (st === 'idle' || st === 'sleeping' || st === 'muted' || st === 'standby') {
                clearVisemeTimers();
              }
              window.dispatchEvent(new CustomEvent('friday:state', { detail: { state: st } }));
            } else if (msg.type === 'audioLevel') {
              window.dispatchEvent(new CustomEvent('friday:audioLevel', { detail: { level: msg.level ?? 0 } }));
            } else if (msg.type === 'viseme') {
              if (msg.end) {
                clearVisemeTimers();
                apiRef.current?.stop?.();
              } else if (Array.isArray(msg.frames) && msg.frames.length > 0) {
                // Keep pending future visemes for the SAME turn; only clear on a new turn or cancel!
                const msgTurn = msg.turn_id ?? 0;
                if (activeTurnRef.current !== null && msgTurn !== activeTurnRef.current) {
                  clearVisemeTimers();
                }
                activeTurnRef.current = msgTurn;
                const hopMs = Math.max(20, Number(msg.hop || 0.04) * 1000);
                const nowMs = Date.now();
                const originMs = Number.isFinite(msg.at) && msg.at > 0 ? msg.at * 1000 : nowMs;
                msg.frames.forEach((fr, idx) => {
                  const targetMs = originMs + idx * hopMs;
                  const delayMs = Math.max(0, Math.round(targetMs - nowMs));
                  const timerId = setTimeout(() => {
                    if (activeTurnRef.current !== msgTurn) return;
                    apiRef.current?.pushShape?.(
                      fr.open ?? 0,
                      fr.width ?? 0,
                      fr.round ?? 0,
                      fr.energy ?? 0,
                      Math.max(80, hopMs * 2.2)
                    );
                  }, delayMs);
                  visemeTimersRef.current.push(timerId);
                });
                // Prune finished timer IDs so the array stays small on long responses
                if (visemeTimersRef.current.length > 160) {
                  visemeTimersRef.current = visemeTimersRef.current.slice(-120);
                }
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
          try { es?.close(); } catch {}
          es = null;
          if (!closed) {
            // Keep hostConnected=true once the native host has been verified so transient
            // SSE reconnects never drop buttons back to LOCAL UI DEMO / browser SpeechRecognition.
            reconnectTimer = setTimeout(connect, retryMs);
            retryMs = Math.min(5000, Math.round(retryMs * 1.5));
          }
        };
      } catch {
        // Standalone static preview or temporary restart — retry quietly if previously connected
        if (!closed) {
          reconnectTimer = setTimeout(connect, retryMs);
          retryMs = Math.min(5000, Math.round(retryMs * 1.5));
        }
      }
    }

    connect();
    return () => {
      closed = true;
      clearVisemeTimers();
      if (reconnectTimer) clearTimeout(reconnectTimer);
      try { es?.close(); } catch {}
    };
  }, [clearVisemeTimers]);

  const handleReady = useCallback((api) => {
    apiRef.current = api;
    window.fridayApi = api;
  }, []);

  const uploadFile = async (file, signal) => {
    const buf = await file.arrayBuffer();
    const res = await fetch('/api/upload?name=' + encodeURIComponent(file.name || 'attachment.bin'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: buf,
      signal,
    });
    if (!res.ok) throw new Error(`Upload failed (${res.status})`);
    const data = await res.json();
    return data?.path || '';
  };

  const handleCommand = useCallback(async (text, { files, signal } = {}) => {
    if (signal?.aborted) return undefined;
    try {
      const savedPaths = [];
      for (const f of files || []) {
        if (f && typeof f.arrayBuffer === 'function') {
          try {
            const p = await uploadFile(f, signal);
            if (p) savedPaths.push(p);
          } catch (uploadErr) {
            if (signal?.aborted) return undefined;
            window.dispatchEvent(new CustomEvent('friday:log', { detail: { role: 'SYS', text: `Attachment '${f.name}' failed: ${uploadErr.message}` } }));
          }
        }
      }
      const res = await fetch('/api/command', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, files: savedPaths }),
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
    if (key === 'fullscreen') {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
        return true;
      } catch {
        return false;
      }
    }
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
    clearVisemeTimers();
    fetch('/api/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key: 'stop' }),
    }).catch(() => {});
  }, [clearVisemeTimers]);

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
