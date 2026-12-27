// F.R.I.D.A.Y. Google Meet Host Content Adapter (strictly scoped to meet.google.com)
// - Reports participant presence, video tiles, captions, and screen sharing state.
// - Executes typed Interview Host DOM commands ONLY when explicitly armed by the user.

(() => {
  let hostArmed = false;
  let lastDigest = "";

  function extractMeetCode() {
    return location.pathname.replace(/^\/+|\/+$/g, "");
  }

  function readParticipants() {
    const names = new Set();
    document.querySelectorAll("[data-participant-id] [data-self-name], [data-participant-id]").forEach((el) => {
      const n = (el.getAttribute("data-self-name") || el.querySelector("[jsname]")?.textContent || "").trim();
      if (n && n.length > 1 && n.length < 70 && !n.includes("\n")) {
        names.add(n);
      }
    });
    const list = [];
    for (const name of names) {
      list.push({ name, video: true, audio: false });
    }
    return list;
  }

  function readScreenShare() {
    const pres = document.querySelector("[aria-label*='presenting' i], [data-is-presenting='true']");
    return pres ? (pres.getAttribute("aria-label") || "Active screen presentation in Google Meet") : "";
  }

  function pushSnapshot() {
    const state = {
      type: "meet_dom_state",
      meeting_code: extractMeetCode(),
      participants: readParticipants(),
      screen_share_summary: readScreenShare(),
      in_call: Boolean(document.querySelector("[aria-label*='Leave call' i]")),
    };
    const digest = JSON.stringify(state);
    if (digest !== lastDigest) {
      lastDigest = digest;
      try { chrome.runtime.sendMessage(state); } catch (_) {}
    }
  }

  setInterval(pushSnapshot, 3500);

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || !msg.action) return false;
    const act = msg.action;

    if (act === "meet_set_host_mode") {
      hostArmed = (msg.query === "arm" || msg.query === "true");
      sendResponse({ ok: true, armed: hostArmed });
      return false;
    }

    if (act === "meet_get_state") {
      pushSnapshot();
      sendResponse({ ok: true, armed: hostArmed, meeting_code: extractMeetCode(), participants: readParticipants() });
      return false;
    }

    if (!hostArmed) {
      sendResponse({ ok: false, status: "HOST_NOT_ARMED", message: "Arm Interview Host Mode in F.R.I.D.A.Y. Companion first." });
      return false;
    }

    if (act === "meet_send_chat") {
      const box = document.querySelector("textarea[aria-label*='Send a message' i], textarea");
      const btn = document.querySelector("button[aria-label*='Send a message' i]");
      if (!box) {
        sendResponse({ ok: false, message: "Open the Meet chat panel first so F.R.I.D.A.Y. can send the reply." });
        return false;
      }
      box.value = String(msg.query || "");
      box.dispatchEvent(new Event("input", { bubbles: true }));
      if (btn) btn.click();
      sendResponse({ ok: true, sent: true });
      return false;
    }

    if (act === "meet_set_mic") {
      const micBtn = document.querySelector("button[aria-label*='microphone' i]");
      if (micBtn) {
        micBtn.click();
        sendResponse({ ok: true });
      } else {
        sendResponse({ ok: false, message: "Meet microphone button not found." });
      }
      return false;
    }

    if (act === "meet_admit_waiting") {
      const admitBtn = Array.from(document.querySelectorAll("button")).find((b) =>
        /admit/i.test(b.textContent || "")
      );
      if (admitBtn) {
        admitBtn.click();
        sendResponse({ ok: true, admitted: true });
      } else {
        sendResponse({ ok: false, message: "No waiting participant Admit button visible." });
      }
      return false;
    }

    if (act === "meet_click_join") {
      const joinBtn = Array.from(document.querySelectorAll("button")).find((b) =>
        /join now|ask to join/i.test(b.textContent || "")
      );
      if (joinBtn) {
        joinBtn.click();
        sendResponse({ ok: true, joined: true });
      } else {
        sendResponse({ ok: false, message: "Join button not visible." });
      }
      return false;
    }

    return false;
  });
})();
