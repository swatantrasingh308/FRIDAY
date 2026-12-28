import React, { useRef, useState } from 'react';
import Panel from './Panel.jsx';
import Icon from './Icon.jsx';

function statusBadge(entry) {
  if (!entry) return null;
  if (entry.status === 'uploading') return { text: 'READING…', cls: 'st-loading' };
  if (entry.status === 'learned') {
    const label = entry.chunks ? `LEARNED · ${entry.chunks}` : 'LEARNED';
    return { text: label, cls: 'st-learned' };
  }
  if (entry.status === 'error') return { text: 'ERROR', cls: 'st-error' };
  if (entry.status === 'attached') return { text: 'READY', cls: 'st-ready' };
  return { text: 'LOCAL', cls: 'st-local' };
}

/**
 * Combined Command Input + File Upload box:
 *   - Attach button (paperclip) inside the input bar
 *   - Drag & drop files anywhere on the panel
 *   - Paste screenshots/files directly with Ctrl+V
 *   - Compact live status chips (READING… / LEARNED · N / READY / ERROR)
 *   - Compact header pill listing persistent learned docs with one-click remove
 */
export default function CommandInput({
  onSubmit,
  onStop,
  onMic,
  mic,
  micMode = 'active',
  status,
  busy,
  files = [],
  onAddFiles,
  onRemoveFile,
  onPlayFile,
  knowledgeDocs = [],
  onForgetDoc,
  briefing = { active: false, count: 0 },
  onBriefingToggle,
  onBriefingRead,
}) {
  const [text, setText] = useState('');
  const [drag, setDrag] = useState(false);
  const [showDocs, setShowDocs] = useState(false);
  const fileInput = useRef(null);
  const dragDepth = useRef(0);

  const pushFiles = (list) => {
    const arr = Array.from(list || []).filter(Boolean);
    if (arr.length && onAddFiles) onAddFiles(arr);
  };

  const handleDragEnter = (e) => {
    e.preventDefault();
    dragDepth.current += 1;
    setDrag(true);
  };

  const handleDragOver = (e) => {
    e.preventDefault();
    if (!drag) setDrag(true);
  };

  const handleDragLeave = (e) => {
    e.preventDefault();
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDrag(false);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    dragDepth.current = 0;
    setDrag(false);
    pushFiles(e.dataTransfer?.files);
  };

  const handlePaste = (e) => {
    const items = Array.from(e.clipboardData?.items || []);
    const pasted = items
      .filter((it) => it.kind === 'file')
      .map((it) => it.getAsFile())
      .filter(Boolean);
    if (pasted.length) {
      e.preventDefault();
      pushFiles(pasted);
    }
  };

  const docsCount = knowledgeDocs.length;
  const headerActions = (
    <div className="cmd-header-pills">
      {onBriefingToggle && (
        <button
          type="button"
          className={'tiny-button brief-pill ' + (briefing?.active ? 'active' : '')}
          onClick={onBriefingToggle}
          title={briefing?.active
            ? 'Visible Briefing Notes mode is ON (click to stop & lock)'
            : 'Start visible consent-based Briefing Notes (locked by Face/Fingerprint)'}
        >
          {briefing?.active ? `● BRIEF ${briefing.count || 0}` : 'BRIEFING'}
        </button>
      )}
      {briefing?.count > 0 && onBriefingRead && (
        <button
          type="button"
          className="tiny-button brief-read-pill"
          onClick={onBriefingRead}
          title="Unlock & read briefing notes (requires Windows Hello Face/Fingerprint)"
        >
          UNLOCK
        </button>
      )}
      {docsCount > 0 && (
        <button
          type="button"
          className={'tiny-button kb-toggle ' + (showDocs ? 'active' : '')}
          onClick={() => setShowDocs((v) => !v)}
          title="View or manage files F.R.I.D.A.Y. has learned from"
          aria-expanded={showDocs}
        >
          {docsCount} {docsCount === 1 ? 'DOC' : 'DOCS'}
        </button>
      )}
    </div>
  );

  return (
    <Panel title="COMMAND INPUT" className={'command-panel ' + (drag ? 'cmd-drag-active' : '')} actions={headerActions}>
      <div
        className="command-drop-shell"
        onDragEnter={handleDragEnter}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
      >
        {drag && (
          <div className="cmd-drop-overlay" aria-hidden="true">
            <Icon name="upload" size={26} />
            <span>Drop files to attach &amp; learn</span>
          </div>
        )}

        <div className="command-status" role="status">{status}</div>

        {showDocs && docsCount > 0 && (
          <div className="kb-drawer" role="region" aria-label="Learned knowledge documents">
            {knowledgeDocs.map((doc) => (
              <div className="kb-item" key={doc.doc_id}>
                <span className="kb-name" title={`${doc.name} (${doc.chunk_count || 0} chunks, ${doc.chars || 0} chars)`}>
                  {doc.name}
                </span>
                <small>{doc.chunk_count || 0}c</small>
                {onForgetDoc && (
                  <button
                    type="button"
                    title={`Forget ${doc.name}`}
                    aria-label={`Forget ${doc.name}`}
                    onClick={() => onForgetDoc(doc.doc_id)}
                  >
                    <Icon name="close" size={12} />
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {files.length > 0 && (
          <div className="attached-list cmd-attached-list" aria-label="Attached files">
            {files.map((entry) => {
              const badge = statusBadge(entry);
              const tip = entry.error || entry.summary || entry.file?.name || '';
              return (
                <div className="attached-file cmd-chip" key={entry.id} title={tip}>
                  <span className="chip-name">{entry.file?.name || entry.name}</span>
                  {badge && <b className={'chip-status ' + badge.cls}>{badge.text}</b>}
                  {entry.file?.type?.startsWith('audio/') && onPlayFile && (
                    <button
                      type="button"
                      aria-label={'Play ' + (entry.file?.name || 'audio')}
                      title="Preview audio"
                      onClick={() => onPlayFile(entry.file)}
                    >
                      <Icon name="play" size={13} />
                    </button>
                  )}
                  <button
                    type="button"
                    title="Remove file"
                    aria-label={'Remove ' + (entry.file?.name || 'file')}
                    onClick={() => onRemoveFile?.(entry.id)}
                  >
                    <Icon name="close" size={13} />
                  </button>
                </div>
              );
            })}
          </div>
        )}

        <input
          type="file"
          multiple
          ref={fileInput}
          className="sr-only"
          aria-label="Attach files to command"
          onChange={(e) => {
            pushFiles(e.target.files);
            e.target.value = '';
          }}
        />

        <form
          className="command-form"
          onSubmit={(e) => {
            e.preventDefault();
            const val = text.trim();
            if (val && !busy) {
              onSubmit(val);
              setText('');
            }
          }}
        >
          <button
            type="button"
            className="attach-button"
            onClick={() => fileInput.current?.click()}
            title="Attach file (PDF, DOC, image, code, CSV, audio…)"
            aria-label="Attach file"
          >
            <Icon name="attach" size={19} />
          </button>
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            onPaste={handlePaste}
            placeholder="Command, question, or drop/paste file…"
            aria-label="Command"
          />
          <button
            type="submit"
            className="send-button"
            disabled={busy || !text.trim()}
            aria-label="Send command"
            title="Send command"
          >
            <Icon name="send" size={20} />
          </button>
        </form>

        <div className="command-actions">
          <button type="button" className="stop-button" onClick={onStop}>
            <Icon name="stop" size={18} /> STOP [ESC]
          </button>
          <button
            type="button"
            className={'mic-button ' + (micMode === 'muted' ? 'mic-muted' : micMode === 'standby' ? 'mic-standby' : mic ? 'mic-on' : '')}
            onClick={(e) => onMic({ hardMute: e.shiftKey })}
            title="Click: Mute/Unmute VOICE ONLY (mic stays ON!) | Shift+Click: Hard MIC OFF"
            aria-label={micMode === 'muted' ? 'Microphone off — click to activate' : micMode === 'standby' ? 'Voice muted, microphone still on — click to unmute voice' : 'Microphone and voice active — click to mute voice only, Shift+Click for hard mic off'}
          >
            <Icon name="mic" size={20} />
            {micMode === 'muted' ? 'MIC OFF' : micMode === 'standby' ? 'VOICE MUTED' : mic ? 'MIC ACTIVE' : 'ENABLE MIC'}
          </button>
        </div>
      </div>
    </Panel>
  );
}
