// Captures authorized tab audio stream ONLY (no video).
// Routes captured audio to the user's output EXACTLY ONCE (supporting setSinkId when available),
// and streams 16 kHz mono int16 PCM via modern AudioWorkletNode off the main thread.

let mediaStream = null;
let audioCtx = null;
let workletNode = null;

function int16BytesToBase64(buf) {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin);
}

async function start(streamId, sinkId) {
  stop();
  mediaStream = await navigator.mediaDevices.getUserMedia({
    audio: {
      mandatory: {
        chromeMediaSource: "tab",
        chromeMediaSourceId: streamId,
      },
    },
    video: false,
  });
  audioCtx = new AudioContext();
  if (sinkId && typeof audioCtx.setSinkId === "function") {
    try { await audioCtx.setSinkId(sinkId); } catch (_) {}
  }
  const src = audioCtx.createMediaStreamSource(mediaStream);

  // Preserve playback to user's headphones/speakers EXACTLY ONCE
  src.connect(audioCtx.destination);

  // Off-main-thread transcription tap via AudioWorkletNode
  await audioCtx.audioWorklet.addModule("worklet_processor.js");
  workletNode = new AudioWorkletNode(audioCtx, "friday-pcm-worklet");
  workletNode.port.onmessage = (ev) => {
    chrome.runtime.sendMessage({
      type: "offscreen_pcm",
      pcm_b64: int16BytesToBase64(ev.data),
    });
  };
  const silentGain = audioCtx.createGain();
  silentGain.gain.value = 0;
  src.connect(workletNode);
  workletNode.connect(silentGain);
  silentGain.connect(audioCtx.destination);
}

function stop() {
  if (workletNode) {
    try { workletNode.disconnect(); } catch (_) {}
    workletNode = null;
  }
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  if (audioCtx) {
    try { audioCtx.close(); } catch (_) {}
    audioCtx = null;
  }
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.target !== "offscreen") return;
  if (msg.type === "start_capture") start(msg.streamId, msg.sinkId || "").catch(() => stop());
  if (msg.type === "stop_capture") stop();
});
