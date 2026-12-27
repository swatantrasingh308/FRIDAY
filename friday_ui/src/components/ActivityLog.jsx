import React, { useEffect, useRef } from 'react';
import Panel from './Panel.jsx';
import Icon from './Icon.jsx';

export default function ActivityLog({ entries, onClear, onFeedback }) {
  const log = useRef(null);
  const stickRef = useRef(true);

  const handleScroll = () => {
    const el = log.current;
    if (!el) return;
    // Stay pinned only when user is within 48px of the bottom
    stickRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
  };

  useEffect(() => {
    if (log.current && stickRef.current) {
      log.current.scrollTop = log.current.scrollHeight;
    }
  }, [entries]);

  return (
    <Panel
      title="ACTIVITY LOG"
      className="activity-panel"
      actions={<button className="tiny-button" onClick={onClear}>CLEAR</button>}
    >
      <div className="log-list" ref={log} onScroll={handleScroll} role="log" aria-live="polite">
        {entries.length === 0 && <p className="muted">No activity yet.</p>}
        {entries.map((item) => (
          <div className={'log-entry ' + item.role.toLowerCase()} key={item.id}>
            <time>{item.time}</time> <b>{item.role}:</b> <span>{item.text}</span>
          </div>
        ))}
      </div>
      <div className="feedback-bar">
        <span>FEEDBACK</span>
        <button title="Helpful" onClick={() => onFeedback('helpful')} aria-label="Helpful">👍</button>
        <button title="Not helpful" onClick={() => onFeedback('not-helpful')} aria-label="Not helpful">👎</button>
        <button title="Save session note" aria-label="Save session note" onClick={() => onFeedback('save')}>★</button>
        <button title="Clear log" onClick={onClear} aria-label="Clear log"><Icon name="trash" size={15} /></button>
      </div>
    </Panel>
  );
}
