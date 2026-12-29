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
  const [hostConnected, setHostConnected] = useState(false);
  const [knowledgeDocs, setKnowledgeDocs] = useState([]);
  const [hostMicMode, setHostMicMode] = useState('active');
  const [briefing, setBriefing] = useState({ active: false, count: 0 });
  const [mouseControl, setMouseControl] = useState(true);
  const [pendingConfirm, setPendingConfirm] = useState(null);

  const clearVisemes = useCallback(() => {
    apiRef.current?.clearVisemes?.();
  }, []);

  const refreshKnowledge = useCallback(async () => {
    try {
      const res = await fetch('/api/knowledge', { cache: 'no-store' });
      if (!res.ok) return;
      const data = await res.json();
      if (Array.isArray(data?.docs)) setKnowledgeDocs(data.docs);
    } catch {}
  }, []);

  useEffect(() => {
    let closed = false;
    let es = null;
    let reconnectTimer = null;
    let probeTimer = null;
    let retryMs = 800;

    async function probeClock() {
      if (closed) return null;
      const t0 = performance.now();
      const res = await fetch('/api/health', { cache: 'no-store' });
      const t1 = performance.now();
      if (!res.ok) return null;
      const data = await res.json();
      if (data?.server_time) {
        apiRef.current?.updateClockProbe?.(data.server_time, t0, t1);
      }
      return data;
    }

    async function connect() {
      if (closed) return;
      try {
        const data = await probeClock();
        if (!data?.host || closed) return;
        setHostConnected(true);
        if (data.mic_mode) setHostMicMode(String(data.mic_mode));
        if (typeof data.briefing_active === 'boolean') {
          setBriefing({ active: data.briefing_active, count: Number(data.briefing_count) || 0 });
        }
        if (typeof data.mouse_control === 'boolean') {
          setMouseControl(data.mouse_control);
        }
        if (data.pending_confirm && data.pending_confirm.title) {
          setPendingConfirm({ title: String(data.pending_confirm.title), detail: String(data.pending_confirm.detail || '') });
        } else {
          setPendingConfirm(null);
        }
        retryMs = 800;
        refreshKnowledge().catch(() => {});

        // Refresh Python↔WebView2 clock offset periodically without impacting SSE.
        if (!probeTimer) {
          probeTimer = setInterval(() => {
            probeClock().catch(() => {});
          }, 15000);
        }

        es = new EventSource('/api/events');
        es.onopen = () => {
          if (!closed) {
            setHostConnected(true);
            retryMs = 800;
            probeClock().catch(() => {});
          }
        };
        es.onmessage = (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (!msg?.type) return;
            if (msg.type === 'sync') {
              if (Number.isFinite(msg.server_time)) {
                apiRef.current?.updateClockOneWay?.(msg.server_time, performance.now());
              }
              if (msg.mic_mode) setHostMicMode(String(msg.mic_mode));
              if (typeof msg.briefing_active === 'boolean') {
                setBriefing({ active: msg.briefing_active, count: Number(msg.briefing_count) || 0 });
              }
              if (typeof msg.mouse_control === 'boolean') {
                setMouseControl(msg.mouse_control);
              }
              if ('pending_confirm' in msg) {
                setPendingConfirm(msg.pending_confirm && msg.pending_confirm.title
                  ? { title: String(msg.pending_confirm.title), detail: String(msg.pending_confirm.detail || '') }
                  : null);
              }
            } else if (msg.type === 'mouseControl') {
              setMouseControl(Boolean(msg.enabled));
            } else if (msg.type === 'confirm') {
              setPendingConfirm({ title: String(msg.title || 'Confirm action'), detail: String(msg.detail || '') });
            } else if (msg.type === 'confirmHide') {
              setPendingConfirm(null);
            } else if (msg.type === 'micMode') {
              if (msg.mode) setHostMicMode(String(msg.mode));
            } else if (msg.type === 'briefingStatus') {
              setBriefing({ active: Boolean(msg.active), count: Number(msg.count) || 0 });
            } else if (msg.type === 'emotion') {
              window.dispatchEvent(new CustomEvent('friday:emotion', { detail: msg }));
            } else if (msg.type === 'log') {
              window.dispatchEvent(new CustomEvent('friday:log', { detail: { role: msg.role || 'SYS', text: msg.text || '' } }));
            } else if (msg.type === 'state') {
              const st = String(msg.state || 'idle').toLowerCase();
              // The native writer emits LISTENING at the end of playback.
              // Flush queued mouth frames without sending a Stop to the host.
              if (['idle', 'sleeping', 'muted', 'standby', 'listening', 'thinking', 'processing'].includes(st)) {
                clearVisemes();
              }
              window.dispatchEvent(new CustomEvent('friday:state', { detail: { state: st } }));
            } else if (msg.type === 'audioLevel') {
              window.dispatchEvent(new CustomEvent('friday:audioLevel', { detail: { level: msg.level ?? 0 } }));
            } else if (msg.type === 'fileStatus') {
              window.dispatchEvent(new CustomEvent('friday:fileStatus', { detail: msg }));
              if (msg.status === 'learned') refreshKnowledge().catch(() => {});
            } else if (msg.type === 'viseme') {
              if (msg.end) {
                clearVisemes();
                apiRef.current?.stop?.();
              } else if (Array.isArray(msg.frames) && msg.frames.length > 0) {
                // Calibrated rAF-polled ring buffer queue: zero setTimeout burst/drift!
                apiRef.current?.enqueueVisemeBatch?.(msg);
              } else if (msg.shape) {
                apiRef.current?.pushShape?.(
                  msg.open ?? 0,
                  msg.width ?? 0,
                  msg.round ?? 0,
                  msg.energy ?? 0,
                  msg.durationMs ?? 180,
                  null,
                  msg.closure ?? 0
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
      clearVisemes();
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (probeTimer) clearInterval(probeTimer);
      try { es?.close(); } catch {}
    };
  }, [clearVisemes]);

  const handleReady = useCallback((api) => {
    apiRef.current = api;
    window.fridayApi = api;
  }, []);

  const uploadFile = useCallback(async (file, { signal, notify = true } = {}) => {
    const buf = await file.arrayBuffer();
    const res = await fetch(
      `/api/upload?name=${encodeURIComponent(file.name || 'attachment.bin')}&notify=${notify ? '1' : '0'}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream' },
        body: buf,
        signal,
      }
    );
    if (!res.ok) throw new Error(`Upload failed (${res.status})`);
    const data = await res.json();
    if (data?.status === 'learned') refreshKnowledge().catch(() => {});
    return data;
  }, [refreshKnowledge]);

  const handleFileAttach = useCallback(async (file) => {
    return await uploadFile(file, { notify: true });
  }, [uploadFile]);

  const handleFileRemove = useCallback((path) => {
    fetch('/api/files/remove', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: String(path || '') }),
    }).catch(() => {});
  }, []);

  const handleForgetDoc = useCallback(async (docId) => {
    try {
      const res = await fetch('/api/knowledge/remove', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ doc_id: String(docId || '') }),
      });
      if (res.ok) refreshKnowledge().catch(() => {});
    } catch {}
  }, [refreshKnowledge]);

  const handleCommand = useCallback(async (text, { files, uploadedPaths, signal } = {}) => {
    if (signal?.aborted) return undefined;
    try {
      // Reuse paths already uploaded immediately on attach; upload only any not yet sent.
      const savedPaths = Array.isArray(uploadedPaths) ? [...uploadedPaths] : [];
      if (savedPaths.length === 0) {
        for (const f of files || []) {
          if (f && typeof f.arrayBuffer === 'function') {
            try {
              const data = await uploadFile(f, { signal, notify: false });
              if (data?.path) savedPaths.push(data.path);
            } catch (uploadErr) {
              if (signal?.aborted) return undefined;
              window.dispatchEvent(new CustomEvent('friday:log', { detail: { role: 'SYS', text: `Attachment '${f.name}' failed: ${uploadErr.message}` } }));
            }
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
  }, [uploadFile]);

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

  const handleConfirm = useCallback(async (accepted) => {
    setPendingConfirm(null);
    try {
      await fetch('/api/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ accepted: Boolean(accepted) }),
      });
    } catch {}
  }, []);

  const handleStop = useCallback(() => {
    clearVisemes();
    fetch('/api/action', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ key: 'stop' }),
    }).catch(() => {});
  }, [clearVisemes]);

  const handleBriefingToggle = useCallback(() => {
    handleAction('briefing_toggle');
  }, [handleAction]);

  const handleBriefingRead = useCallback(() => {
    handleAction('briefing_read');
  }, [handleAction]);

  return (
    <FridayDashboard
      onCommand={hostConnected ? handleCommand : undefined}
      onAction={hostConnected ? handleAction : undefined}
      onFeedback={hostConnected ? handleFeedback : undefined}
      onStop={hostConnected ? handleStop : undefined}
      onFileAttach={hostConnected ? handleFileAttach : undefined}
      onFileRemove={hostConnected ? handleFileRemove : undefined}
      knowledgeDocs={knowledgeDocs}
      onForgetDoc={hostConnected ? handleForgetDoc : undefined}
      hostMicMode={hostConnected ? hostMicMode : undefined}
      briefing={briefing}
      mouseControl={mouseControl}
      onBriefingToggle={hostConnected ? handleBriefingToggle : undefined}
      onBriefingRead={hostConnected ? handleBriefingRead : undefined}
      pendingConfirm={pendingConfirm}
      onConfirm={hostConnected ? handleConfirm : undefined}
      onReady={handleReady}
    />
  );
}
