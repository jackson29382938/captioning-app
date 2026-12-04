"use strict";

const $ = (id) => document.getElementById(id);
const operator = document.body.dataset.page === "operator";
const wired = location.pathname === "/display";
const stateText = {
  idle: "Standby", live: "Live", delayed: "Delayed", finishing: "Finishing",
  finished: "Finished", offline: "Reconnecting", unpaired: "Pairing required"
};

function chip(element, state, label = stateText[state]) {
  if (element.dataset.state === state && element.textContent.trim() === label) return;
  element.dataset.state = state;
  const dot = document.createElement("i");
  dot.setAttribute("aria-hidden", "true");
  element.replaceChildren(dot, document.createTextNode(" " + label));
}

function clock(seconds) {
  const whole = Math.max(0, Math.floor(seconds));
  const mm = String(Math.floor(whole / 60)).padStart(2, "0");
  return mm + ":" + String(whole % 60).padStart(2, "0");
}

function notice(element, message) {
  element.textContent = message || "";
  element.hidden = !message;
}

async function post(path, body = {}) {
  const response = await fetch(path, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "The request failed.");
  return result;
}

let paused = false;
const transcript = $("transcript");
function scrollLatest() {
  if (!paused) transcript.scrollTop = transcript.scrollHeight;
}

$("follow").addEventListener("click", () => {
  paused = !paused;
  $("follow").textContent = paused ? "Resume scroll" : "Pause scroll";
  $("follow").setAttribute("aria-pressed", paused);
  scrollLatest();
});

function gapClock(seconds) {
  const hundredths = Math.floor(seconds * 100) % 100;
  return clock(seconds) + "." + String(hundredths).padStart(2, "0");
}

function lineView(line) {
  const row = document.createElement("li");
  row.className = line.type;
  row.dataset.start = line.start;
  const time = document.createElement("time");
  time.dateTime = "PT" + line.start + "S";
  time.textContent = line.type === "gap"
    ? "Audio gap · " + gapClock(line.start) + "–" + gapClock(line.end)
    : clock(line.start);
  const text = document.createElement("p");
  text.textContent = line.text;
  row.append(time, text);
  return row;
}

function appendLine(line, announce) {
  const target = $("lines");
  let following = target.lastElementChild;
  while (following && Number(following.dataset.start) > line.start) {
    following = following.previousElementSibling;
  }
  const item = lineView(line);
  if (following) following.after(item);
  else target.prepend(item);
  $("empty").hidden = true;
  if (announce && line.type === "final" && $("announce")?.checked) {
    const reader = $("reader");
    const spoken = document.createElement("div");
    spoken.textContent = line.text;
    reader.append(spoken);
    while (reader.childElementCount > 8) reader.firstElementChild.remove();
  }
  scrollLatest();
}

function draftView(draft) {
  $("draft").hidden = !draft;
  $("draft-text").textContent = draft?.text || "";
}

function connect() {
  const stream = new EventSource("/events");
  let id = "", sequence = -1, heard = false, closed = false, heartbeat = performance.now();
  let renderedState = "idle";

  function feed(state) {
    renderedState = state;
    if (operator) return;
    chip($("feed-state"), state, state === "idle" ? "Waiting for captions" : stateText[state]);
    if (state !== "offline" && state !== "unpaired") notice($("viewer-note"), "");
  }

  function close() {
    closed = true;
    stream.close();
  }

  function reconnecting() {
    if (closed || operator) return;
    if (!wired && renderedState === "finished") {
      if (stream.readyState === EventSource.CLOSED) close();
      return;
    }
    if (!wired && stream.readyState === EventSource.CLOSED) {
      close();
      feed("unpaired");
      notice($("viewer-note"), "Open a current viewer link from the operator.");
    } else if (heard || wired) {
      feed("offline");
      notice($("viewer-note"), "Connection lost. Last received captions remain visible.");
    } else {
      feed("unpaired");
      notice($("viewer-note"), "Open a current viewer link from the operator.");
    }
  }

  stream.onmessage = (message) => {
    const event = JSON.parse(message.data);
    heartbeat = performance.now();
    if (event.type === "revoked") {
      close();
      feed("unpaired");
      $("lines").replaceChildren();
      draftView(null);
      $("empty").hidden = false;
      notice($("viewer-note"), "The operator revoked this viewer. Open a new link to reconnect.");
      return;
    }
    heard = true;
    if (event.type === "heartbeat") {
      feed(event.state);
    } else if (event.type === "snapshot") {
      const previousScroll = transcript.scrollTop;
      id = event.id;
      sequence = event.sequence;
      $("lines").replaceChildren(...event.lines.map(lineView));
      $("empty").hidden = !!event.lines.length;
      $("source-label").textContent = event.source || (operator ? "Waiting for a session" : "");
      draftView(event.draft);
      if (paused) transcript.scrollTop = previousScroll;
      else scrollLatest();
      feed(event.state);
    } else if (event.id === id && event.sequence > sequence) {
      sequence = event.sequence;
      if (event.type === "draft") draftView(event.draft);
      if (event.line) appendLine(event.line, true);
      if (event.type === "status") feed(event.state);
    }
  };
  stream.onerror = reconnecting;
  if (!operator) {
    const timer = setInterval(() => {
      if (closed) clearInterval(timer);
      else if (performance.now() - heartbeat > 5000) reconnecting();
    }, 1000);
  }
}

async function viewer() {
  const fragment = new URLSearchParams(location.hash.slice(1));
  const ticket = fragment.get("pair");
  if (location.hash) history.replaceState(null, "", location.pathname);
  $("size").addEventListener("change", () => {
    $("display").dataset.size = $("size").value;
    scrollLatest();
  });
  $("contrast").addEventListener("click", () => {
    const enabled = document.body.classList.toggle("contrast");
    $("contrast").setAttribute("aria-pressed", enabled);
  });
  $("announce").addEventListener("change", () => {
    const reader = $("reader");
    reader.replaceChildren();
    if ($("announce").checked) reader.setAttribute("role", "log");
    else reader.removeAttribute("role");
  });
  if (!document.fullscreenEnabled) $("fullscreen").hidden = true;
  $("fullscreen").addEventListener("click", async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch {
      notice($("viewer-note"), "Browser policy blocked full screen. You can maximize the browser window.");
    }
  });
  document.addEventListener("fullscreenchange", () => {
    const active = !!document.fullscreenElement;
    $("fullscreen").setAttribute("aria-pressed", active);
    $("fullscreen").textContent = active ? "Exit full screen" : "Full screen";
  });
  if (ticket) {
    try {
      await post("/pair", {ticket});
    } catch (error) {
      chip($("feed-state"), "unpaired");
      notice($("viewer-note"), error.message);
      return;
    }
  }
  connect();
}

function consolePage() {
  let state = {}, request = false, requestError = "", qrUrl = null, statusError = "";
  const modes = Array.from(document.querySelectorAll('[name="mode"]'));
  const selectedMode = () => modes.find((input) => input.checked).value;
  const selectDevice = () => Number($("device").value);
  let inputList = "";

  function clearPair() {
    if (qrUrl) URL.revokeObjectURL(qrUrl);
    qrUrl = null;
    $("pair-details").hidden = true;
    $("qr").removeAttribute("src");
    $("pair-link").value = "";
  }

  function sync(next) {
    const mode = selectedMode();
    const active = ["running", "stopping", "tail", "finalizing", "failing"].includes(next.phase);
    const finished = ["finished", "failed"].includes(next.phase);
    const canExport = finished && next.released;
    if (next.id !== state.id || finished) clearPair();
    state = next;
    const inputs = JSON.stringify(next.inputs || []);
    if (inputs !== inputList) {
      inputList = inputs;
      const previous = $("device").value;
      $("device").replaceChildren(...(next.inputs || []).map((input) =>
        new Option(input.name + " · " + input.rate + " Hz", input.id)
      ));
      if ([...$("device").options].some((item) => item.value === previous)) $("device").value = previous;
    }
    const mic = mode === "microphone";
    $("device-panel").hidden = !mic;
    $("device").disabled = active || next.meter;
    for (const input of modes) input.disabled = active || (input.value === "microphone" && next.demo_only);
    $("source-note").textContent = mic
      ? (next.input_error || "Choose the venue mixer or microphone and check its input level.")
      : (next.demo_only ? "Synthetic audio plays at normal speed with scripted captions."
        : "The prerecorded WAV plays at normal speed through local Whisper.");
    $("refresh").disabled = active || next.meter || next.demo_only;
    $("meter").disabled = active || !next.inputs?.length;
    $("meter").textContent = next.meter ? "Stop input check" : "Check input";
    $("start").hidden = active;
    $("start").disabled = !next.model || request || (mic && !next.inputs?.length) || (finished && !next.released);
    $("start").firstChild.textContent = mic ? "Start capture " : "Start replay ";
    $("stop").hidden = next.phase !== "running" && next.phase !== "stopping";
    $("stop").disabled = next.phase !== "running" || request;
    $("tail").hidden = next.phase !== "tail";
    $("keep").disabled = $("discard").disabled = request;
    $("record").disabled = active;
    $("pair").disabled = next.phase !== "running" || !next.viewer_origin || request;
    $("pair").textContent = qrUrl ? "Replace viewer link" : "Create viewer link";
    $("pair-note").textContent = next.viewer_origin
      ? (qrUrl ? "The link pairs one browser. Replacing it disconnects the current viewer."
        : active ? "Open the temporary link on the Chromebook." : "Start a session to create a temporary viewer link.")
      : "LAN pairing is disabled. Use the wired display on this computer.";
    $("network").textContent = next.viewer_origin || "Wired display only";
    $("txt").hidden = $("vtt").hidden = !canExport;
    $("wav").hidden = !canExport || !next.recording;
    $("clear").disabled = !canExport || request;
    $("model").textContent = next.model || "Unavailable";
    $("backend").textContent = [next.backend, next.precision].filter(Boolean).join(" · ");
    $("backlog").textContent = next.backlog == null ? "—" : next.backlog.toFixed(2) + " s";
    $("decode-time").textContent = next.decode_ms ? "Last decode " + next.decode_ms + " ms" : "Awaiting decode";
    $("viewers").textContent = (next.viewers || 0) + " / 1";
    $("elapsed").textContent = clock(next.elapsed || 0);
    $("drops").textContent = (next.dropped || 0).toFixed(1) + " s flagged";
    $("level").value = next.level || 0;
    $("level-text").textContent = next.level ? Math.round(20 * Math.log10(next.level)) + " dBFS" : "—";
    chip($("operator-state"), statusError ? "offline" : (next.state || "idle"),
      next.phase === "failed" && !statusError ? "Failed" : undefined);
    notice($("error"), requestError || statusError || next.error);
  }

  async function perform(path, body) {
    if (request) return;
    request = true;
    requestError = "";
    sync(state);
    try {
      const result = await post("/api/" + path, body);
      if (path === "pair") {
        clearPair();
        qrUrl = URL.createObjectURL(new Blob([result.qr], {type: "image/svg+xml"}));
        $("qr").src = qrUrl;
        $("pair-link").value = result.link;
        $("pair-details").hidden = false;
        $("copy").textContent = "Copy link";
      } else {
        sync(result);
      }
    } catch (error) {
      requestError = error.message;
    } finally {
      request = false;
      sync(state);
    }
  }

  $("refresh").onclick = () => perform("devices");
  $("meter").onclick = () => perform("meter", {device: state.meter ? null : selectDevice()});
  $("start").onclick = () => perform("start", {
    mode: selectedMode(), device: selectDevice(), record: $("record").checked
  });
  $("stop").onclick = () => perform("stop");
  $("keep").onclick = () => perform("tail", {keep: true});
  $("discard").onclick = () => perform("tail", {keep: false});
  $("pair").onclick = () => perform("pair");
  $("clear").onclick = () => perform("clear");
  $("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("pair-link").value);
      $("copy").textContent = "Copied";
    } catch {
      $("pair-link").focus();
      $("pair-link").select();
    }
  };
  for (const input of modes) input.onchange = () => {
    if (input.value === "replay" && state.meter) perform("meter", {device: null});
    else sync(state);
  };
  async function poll() {
    try {
      if (!request) {
        const response = await fetch("/api/status");
        if (!response.ok) throw new Error();
        const next = await response.json();
        if (!request) {
          statusError = "";
          sync(next);
        }
      }
    } catch {
      statusError = "The local operator service is unreachable.";
      sync(state);
    } finally {
      setTimeout(poll, 350);
    }
  }
  connect();
  poll();
}

if (operator) consolePage();
else viewer();
