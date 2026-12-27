const statusEl = document.getElementById("status");

function refresh() {
  chrome.runtime.sendMessage({ type: "popup_status" }, (res) => {
    if (!res) { statusEl.textContent = "Extension idle."; return; }
    const cap = res.capture ? `Listening: Meet (${res.capture.meetingCode || "active"})` : "Not capturing audio.";
    statusEl.textContent = `${res.connected ? "Bridge connected" : "Start F.R.I.D.A.Y. desktop app"} • ${cap}`;
  });
}

document.getElementById("start").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "popup_start_meet" }, (res) => {
    statusEl.textContent = (res && res.message) || "Failed to start.";
  });
});

document.getElementById("stop").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "popup_stop_meet" }, (res) => {
    statusEl.textContent = (res && res.message) || "Stopped.";
  });
});

let hostArmedUi = false;
document.getElementById("arm_host").addEventListener("click", async () => {
  hostArmedUi = !hostArmedUi;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !tab.url || !tab.url.startsWith("https://meet.google.com/")) {
    statusEl.textContent = "Open a Google Meet tab first.";
    return;
  }
  chrome.tabs.sendMessage(tab.id, { action: "meet_set_host_mode", query: hostArmedUi ? "arm" : "disarm" }, (res) => {
    document.getElementById("arm_host").textContent = hostArmedUi ? "Disarm Interview Host Mode" : "Arm Interview Host Mode";
    statusEl.textContent = res && res.armed ? "Interview Host Mode ARMED on this Meet tab." : "Interview Host Mode disarmed.";
  });
});

refresh();
