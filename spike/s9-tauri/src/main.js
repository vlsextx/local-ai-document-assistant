// S9 frontend: receives events from the Rust side over a Tauri channel.
const { invoke, Channel } = window.__TAURI__.core;

async function stream(url, fingerprint, list) {
  const received = [];
  const channel = new Channel();
  channel.onmessage = (ev) => {
    received.push(ev);
    if (list) {
      const li = document.createElement("li");
      li.textContent = `${ev.id} ${ev.event} ${ev.data}`;
      list.appendChild(li);
    }
  };
  const count = await invoke("stream_events", { url, fingerprint, onEvent: channel });
  return { count, received };
}

async function autotest(cfg) {
  const result = {};
  const t0 = performance.now();
  try {
    const { count, received } = await stream(`${cfg.url}?after=0`, cfg.fingerprint, document.getElementById("events"));
    const ids = received.map((e) => Number(e.id));
    result.pinned = {
      ok: true, count, received: received.length,
      in_order: ids.every((id, i) => id === i + 1),
      last_event: received.at(-1)?.event,
      ms: Math.round(performance.now() - t0),
    };
  } catch (e) {
    result.pinned = { ok: false, error: String(e) };
  }
  try {
    const { received } = await stream(`${cfg.url}?after=15`, cfg.fingerprint, null);
    result.resume_after_15 = received.map((e) => Number(e.id));
  } catch (e) {
    result.resume_after_15 = String(e);
  }
  const wrong = cfg.fingerprint.replace(/^./, (c) => (c === "0" ? "1" : "0"));
  try {
    await stream(`${cfg.url}?after=0`, wrong, null);
    result.wrong_fingerprint = { rejected: false };
  } catch (e) {
    result.wrong_fingerprint = { rejected: true, error: String(e).slice(0, 300) };
  }
  // The webview itself must not be able to reach the core with fetch (self-signed certificate, CSP).
  try {
    await fetch(`${cfg.url}?after=19`);
    result.webview_fetch = "allowed";
  } catch (e) {
    result.webview_fetch = `blocked: ${String(e).slice(0, 120)}`;
  }
  await invoke("report", { result: JSON.stringify(result) });
}

window.addEventListener("DOMContentLoaded", async () => {
  const cfg = await invoke("autotest_config");
  document.getElementById("status").textContent = cfg ? "autotest" : "set S9_URL and S9_FP to run";
  if (cfg) await autotest(cfg);
});
