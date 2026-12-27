// F.R.I.D.A.Y. Companion MV3 Service Worker
// - Maintains per-profile MRU live tab order (distinct tab IDs; ignores incognito).
// - Handles narrow commands from native host ONLY (never clicks Join / never runs arbitrary JS).
// - Captures selected Google Meet tab audio ONLY after explicit user gesture from popup.

const HOST_NAME = "com.dimisi.friday.companion";
let port = null;
let profileId = "default";
let tabMru = [];           // newest-first array of tab IDs
let captureState = null;   // { tabId, origin, meetingCode }
let seq = 0;

chrome.storage.local.get(["profile_id"], (res) => {
  if (res && res.profile_id) {
    profileId = String(res.profile_id);
  } else {
    profileId = `chrome-${Math.random().toString(36).slice(2, 8)}`;
    chrome.storage.local.set({ profile_id: profileId });
  }
});

function connectHost() {
  if (port) return port;
  try {
    port = chrome.runtime.connectNative(HOST_NAME);
    port.onMessage.addListener(handleHostCommand);
    port.onDisconnect.addListener(() => {
      port = null;
      if (captureState) stopMeetCapture("bridge_disconnected");
    });
    sendPing();
    rebuildTabMru();
  } catch (e) {
    port = null;
  }
  return port;
}

function sendToHost(obj) {
  const p = connectHost();
  if (!p) return false;
  try {
    p.postMessage(obj);
    return true;
  } catch (e) {
    port = null;
    return false;
  }
}

function sendPing() {
  if (port) {
    try { port.postMessage({ type: "ping", profile_id: profileId }); } catch (_) {}
  } else {
    connectHost();
  }
}

// MV3-safe periodic wake/reconnect (replaces setInterval killed on SW suspend)
chrome.alarms.create("friday_keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "friday_keepalive") sendPing();
});

function recordTab(tabId) {
  if (!tabId || tabId < 0) return;
  tabMru = [tabId, ...tabMru.filter((id) => id !== tabId)].slice(0, 40);
}

async function rebuildTabMru() {
  try {
    const tabs = await chrome.tabs.query({});
    const eligible = tabs.filter((t) => !t.incognito);
    eligible.sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0));
    tabMru = eligible.map((t) => t.id).slice(0, 40);
  } catch (_) {}
}

chrome.runtime.onStartup.addListener(rebuildTabMru);
chrome.runtime.onInstalled.addListener(rebuildTabMru);

chrome.tabs.onActivated.addListener(async ({ tabId }) => {
  try {
    const tab = await chrome.tabs.get(tabId);
    if (!tab.incognito) recordTab(tabId);
  } catch (_) {}
});

chrome.tabs.onRemoved.addListener((tabId) => {
  tabMru = tabMru.filter((id) => id !== tabId);
  if (captureState && captureState.tabId === tabId) {
    stopMeetCapture("tab_closed");
  }
});

chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (captureState && captureState.tabId === tabId && changeInfo.url) {
    if (!isMeetUrl(changeInfo.url) || extractMeetingCode(changeInfo.url) !== captureState.meetingCode) {
      stopMeetCapture("meeting_changed");
    }
  }
});

function isMeetUrl(url) {
  try {
    const u = new URL(url || "");
    return u.origin === "https://meet.google.com";
  } catch (_) {
    return false;
  }
}

function extractMeetingCode(url) {
  try {
    const u = new URL(url || "");
    return u.pathname.replace(/^\/+|\/+$/g, "");
  } catch (_) {
    return "";
  }
}

async function focusTabAndWindow(tab) {
  await chrome.tabs.update(tab.id, { active: true });
  await chrome.windows.update(tab.windowId, { focused: true });
  recordTab(tab.id);
}

async function handleHostCommand(msg) {
  if (!msg || msg.type !== "command") return;
  const reply = (payload) => sendToHost({ type: "reply", id: msg.id, payload });

  try {
    const action = msg.action;
    const query = String(msg.query || "").toLowerCase();

    if (action === "previous_tab") {
      const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
      const activeId = active ? active.id : -1;
      for (const id of tabMru) {
        if (id === activeId) continue;
        try {
          const t = await chrome.tabs.get(id);
          if (!t.incognito) {
            await focusTabAndWindow(t);
            return reply({ ok: true, status: "FOCUSED", message: "Switched to previous active tab." });
          }
        } catch (_) {}
      }
      return reply({ ok: false, status: "UNAVAILABLE", message: "No previous live tab observed." });
    }

    if (action === "previous_tab_left") {
      const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
      if (!active) return reply({ ok: false, status: "UNAVAILABLE", message: "No active tab." });
      const tabs = await chrome.tabs.query({ windowId: active.windowId });
      const target = tabs.find((t) => t.index === active.index - 1);
      if (!target) return reply({ ok: false, status: "UNAVAILABLE", message: "No tab to the left." });
      await focusTabAndWindow(target);
      return reply({ ok: true, status: "FOCUSED", message: "Switched to the tab on the left." });
    }

    if (action === "focus_tab") {
      const tabs = (await chrome.tabs.query({})).filter((t) => !t.incognito);
      const matches = tabs.filter((t) => {
        const title = (t.title || "").toLowerCase();
        const url = (t.url || "").toLowerCase();
        if (query === "meet.google.com" || query === "meet") return isMeetUrl(t.url);
        return title.includes(query) || url.includes(query);
      });
      if (matches.length === 0) {
        return reply({ ok: false, status: "UNAVAILABLE", message: `No open tab matches '${query}'.` });
      }
      if (matches.length > 1) {
        return reply({
          ok: false,
          status: "AMBIGUOUS",
          message: `Multiple tabs match '${query}'.`,
          candidates: matches.slice(0, 6).map((t) => ({ id: t.id, title: t.title || "Untitled tab" })),
        });
      }
      await focusTabAndWindow(matches[0]);
      // Never click Join or auto-start Meet capture!
      return reply({ ok: true, status: "FOCUSED", message: `Focused tab '${matches[0].title || query}'.` });
    }

    if (action === "new_tab") {
      const win = await chrome.windows.getLastFocused();
      await chrome.tabs.create({ windowId: win.id, active: true });
      return reply({ ok: true, status: "FOCUSED", message: "Opened one new tab." });
    }

    if (action === "reopen_closed_tab") {
      const sessions = await chrome.sessions.getRecentlyClosed({ maxResults: 10 });
      const closedTab = sessions.find((s) => s.tab);
      if (!closedTab) {
        return reply({ ok: false, status: "UNAVAILABLE", message: "No recently closed tab found." });
      }
      await chrome.sessions.restore(closedTab.tab.sessionId);
      return reply({ ok: true, status: "FOCUSED", message: "Reopened the last closed tab." });
    }

    if (action === "restore_session") {
      const sessions = await chrome.sessions.getRecentlyClosed({ maxResults: 10 });
      const winCount = sessions.filter((s) => s.window).length;
      const tabCount = sessions.filter((s) => s.tab).length;
      return reply({
        ok: true,
        status: "AMBIGUOUS",
        message: `Found ${winCount} closed window(s) and ${tabCount} closed tab(s). Confirm in browser History to restore multiple windows.`,
      });
    }

    if (action === "stop_meet_capture") {
      await stopMeetCapture("user_requested");
      return reply({ ok: true, status: "FOCUSED", message: "Stopped Meet tab capture." });
    }

    if (action === "request_meet_capture") {
      return reply({
        ok: false,
        status: "CONNECTOR_REQUIRED",
        message: "Click the F.R.I.D.A.Y. Companion icon in Chrome and press 'Listen to this Meet tab' to authorize audio capture.",
      });
    }

    if (action.startsWith("meet_")) {
      const tabs = (await chrome.tabs.query({})).filter((t) => !t.incognito && isMeetUrl(t.url));
      if (!tabs.length) {
        return reply({ ok: false, status: "UNAVAILABLE", message: "No active Google Meet tab open." });
      }
      const targetTab = tabs[0];
      const domResp = await chrome.tabs.sendMessage(targetTab.id, { action, query: msg.query || "" });
      return reply(domResp || { ok: true });
    }

    return reply({ ok: false, status: "UNAVAILABLE", message: `Unsupported action: ${action}` });
  } catch (e) {
    return reply({ ok: false, status: "UNAVAILABLE", message: String(e) });
  }
}

// ── Selected-Tab Meet Audio Capture (ONLY on explicit popup user gesture) ────

async function ensureOffscreen() {
  const existing = await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] });
  if (existing && existing.length > 0) return;
  await chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: ["USER_MEDIA"],
    justification: "Capture authorized Google Meet tab audio for private live assistance.",
  });
}

async function startMeetCaptureForActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !isMeetUrl(tab.url)) {
    return { ok: false, message: "Open a Google Meet tab (meet.google.com) first." };
  }
  const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id });
  await ensureOffscreen();
  seq = 0;
  captureState = {
    tabId: tab.id,
    origin: "https://meet.google.com",
    meetingCode: extractMeetingCode(tab.url),
  };
  await chrome.runtime.sendMessage({
    target: "offscreen",
    type: "start_capture",
    streamId,
  });
  sendToHost({
    type: "meet_capture_state",
    active: true,
    tab_id: tab.id,
    origin: captureState.origin,
    meeting_code: captureState.meetingCode,
  });
  return { ok: true, message: `Listening to Meet tab (${captureState.meetingCode || "active"}).` };
}

async function stopMeetCapture(reason = "stopped") {
  captureState = null;
  try {
    await chrome.runtime.sendMessage({ target: "offscreen", type: "stop_capture" });
  } catch (_) {}
  sendToHost({ type: "meet_capture_state", active: false, reason });
  return { ok: true, message: "Stopped Meet tab capture." };
}

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg.type === "popup_start_meet") {
    startMeetCaptureForActiveTab().then(sendResponse);
    return true;
  }
  if (msg.type === "popup_stop_meet") {
    stopMeetCapture("popup_stop").then(sendResponse);
    return true;
  }
  if (msg.type === "popup_status") {
    sendResponse({ connected: Boolean(port), capture: captureState });
    return false;
  }
  if (msg.type === "offscreen_pcm" && captureState) {
    seq += 1;
    sendToHost({ type: "meet_pcm", seq, pcm_b64: msg.pcm_b64 });
    return false;
  }
  if (msg.type === "meet_dom_state") {
    sendToHost(msg);
    return false;
  }
  return false;
});

connectHost();
