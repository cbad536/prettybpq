"use strict";
const $ = (id) => document.getElementById(id);

async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Pretty": "1" },
    body: JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  if (r.status === 401 && path !== "/api/login") { showLogin(); throw new Error("login"); }
  return { status: r.status, data: await r.json().catch(() => ({})) };
}

// ---- login ------------------------------------------------------------------------------
function showLogin() {
  if (source) { source.close(); source = null; }
  if (termSource) { termSource.close(); termSource = null; }
  $("app").hidden = true; $("login").hidden = false; $("pw").focus();
}
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").hidden = true;
  const { status } = await api("/api/login", { password: $("pw").value });
  $("pw").value = "";
  if (status === 200) start().then(restoreTab);
  else { $("login-error").textContent = "Wrong password."; $("login-error").hidden = false; }
});
$("logout").addEventListener("click", async () => { await api("/api/logout", {}); showLogin(); });

// ---- chat -------------------------------------------------------------------------------
let source = null, state = "left", mycall = "", atBottom = true;
const log = $("log");
log.addEventListener("scroll", () => {
  atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
});

const STATE_TEXT = { left: "Not in chat", joining: "Joining…", joined: "In chat",
                     reconnecting: "Reconnecting…" };
function setState(s) {
  state = s;
  const pill = $("chat-state");
  pill.textContent = STATE_TEXT[s] || s;
  pill.className = "pill" + (s === "joined" ? " joined" : s === "left" ? "" : " busy");
  const inChat = s === "joined";
  $("join").textContent = s === "left" ? "Join chat" : "Leave chat";
  $("join").className = s === "left" ? "" : "secondary";
  $("text").disabled = $("send").disabled = !inChat;
  $("text").placeholder = inChat ? "Message everyone (/S CALL text for one station)"
                                 : "Join chat to talk";
  if (inChat) $("text").focus();
}

function callColor(call) {
  let h = 0;
  for (const c of call) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `hsl(${h} 60% 45%)`;
}
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
const timeFmt = new Intl.DateTimeFormat([], { hour: "2-digit", minute: "2-digit" });

function addEvent(ev) {
  const li = el("li", ev.kind + (ev.own ? " own" : ""));
  li.append(el("span", "time", timeFmt.format(new Date(ev.t * 1000))));
  if (ev.kind === "message") {
    const call = el("span", "call", ev.call);
    call.style.color = callColor(ev.call);
    li.append(call, el("span", "name", ev.name), document.createTextNode(ev.text));
  } else if (ev.kind === "presence") {
    li.append(document.createTextNode(`${ev.call} (${ev.name}) ${ev.text}`));
  } else {
    li.append(document.createTextNode(ev.text));
  }
  log.append(li);
  trimLog();
  if (atBottom) log.scrollTop = log.scrollHeight;
}

// Keep about three screenfuls of history; drop the oldest lines beyond that.
const SCREENS = 3;
function trimLog() {
  const limit = SCREENS * log.clientHeight;
  if (!limit) return;                      // not laid out yet (hidden)
  let removed = 0;
  while (log.children.length > 1 && log.scrollHeight - removed > limit) {
    const first = log.firstElementChild;
    removed += first.offsetHeight;
    first.remove();
  }
  if (removed && !atBottom) log.scrollTop -= removed;   // keep the reader's place
}
window.addEventListener("resize", trimLog);

function showUsers(users) {
  const ul = $("users");
  ul.replaceChildren();
  $("user-count").textContent = users.length ? `(${users.length})` : "";
  for (const u of users) {
    const li = el("li");
    const call = el("span", "call", u.call);
    call.style.fontWeight = 650;
    call.style.color = callColor(u.call);
    li.append(call, el("span", "name", " " + u.name));
    const idle = u.idle < 120 ? "active" : `idle ${Math.round(u.idle / 60)} min`;
    li.append(el("div", "meta", [u.qth, `via ${u.node}`, u.topic, idle].filter(Boolean).join(" · ")));
    ul.append(li);
  }
}

function connect() {
  source = new EventSource("/api/chat/stream");
  source.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.kind === "state") {
      setState(ev.state);
      if (ev.mycall) mycall = ev.mycall;
      if (ev.users) showUsers(ev.users);
      if (ev.state === "left") showUsers([]);
    } else if (ev.kind === "users") showUsers(ev.users);
    else addEvent(ev);
  };
  source.onerror = async () => {
    // EventSource retries by itself; check we're still logged in and the page is current.
    try {
      const { data } = await api("/api/me");
      if (uiVersion && data.ui !== uiVersion) location.reload();
    } catch { /* showLogin already ran */ }
  };
}

$("join").addEventListener("click", async () => {
  $("join").disabled = true;
  try { await api(state === "left" ? "/api/chat/join" : "/api/chat/leave", {}); }
  finally { $("join").disabled = false; }
});

$("say").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (!text) return;
  $("text").value = "";
  const { data } = await api("/api/chat/send", { text });
  if (data.error) addEvent({ kind: "system", t: Date.now() / 1000, text: data.error });
});

// ---- tabs -------------------------------------------------------------------------------
for (const tab of document.querySelectorAll(".tab[data-tab]")) {
  tab.addEventListener("click", () => showTab(tab.dataset.tab));
}
function showTab(name) {
  for (const t of document.querySelectorAll(".tab[data-tab]"))
    t.classList.toggle("active", t.dataset.tab === name);
  for (const v of document.querySelectorAll(".view")) v.hidden = v.id !== name;
  try { localStorage.setItem("pretty.tab", name); } catch {}
  if (name === "term") { screen.scrollTop = screen.scrollHeight; $("term-text").focus(); }
  else { log.scrollTop = log.scrollHeight; trimLog(); }
}

// ---- terminal ---------------------------------------------------------------------------
let termSource = null, termState = "disconnected", screenAtBottom = true;
const screen = $("screen");
const MAX_SCREEN_LINES = 2000;
screen.addEventListener("scroll", () => {
  screenAtBottom = screen.scrollHeight - screen.scrollTop - screen.clientHeight < 40;
});

const TERM_TEXT = { disconnected: "Disconnected", connecting: "Connecting…",
                    connected: "Connected" };
function setTermState(ev) {
  termState = ev.state;
  const pill = $("term-state");
  pill.textContent = TERM_TEXT[ev.state] || ev.state;
  pill.className = "pill" + (ev.state === "connected" ? " joined"
                          : ev.state === "connecting" ? " busy" : "");
  const on = ev.state === "connected";
  $("term-where").textContent = !on ? "" : ev.at_node
    ? `at node ${ev.nodecall || ""} · settings commands blocked`
    : `connected to ${ev.where} · commands go to ${ev.where}`;
  $("term-connect").textContent = ev.state === "disconnected" ? "Connect" : "Disconnect";
  $("term-connect").className = ev.state === "disconnected" ? "" : "secondary";
  $("term-text").disabled = $("term-send").disabled = !on;
  for (const c of document.querySelectorAll("#quick .chip")) c.disabled = !on;
  $("term-text").placeholder = on ? "Type a command, Enter to send (↑/↓ for history)"
                                  : "Connect to use the node";
}

let partialLine = null;     // a prompt shown without its newline yet
function termWrite(ev) {
  if (partialLine) { partialLine.remove(); partialLine = null; }
  const line = el("div", ev.kind === "out" ? "" : ev.kind);
  if (ev.kind === "in") line.textContent = "> " + ev.text;
  else if (ev.kind === "blocked") line.textContent = `> ${ev.text}\n  ${ev.why}`;
  else line.textContent = ev.text || "\u00a0";
  screen.append(line);
  if (ev.partial) partialLine = line;
  while (screen.childElementCount > MAX_SCREEN_LINES) screen.firstChild.remove();
  if (screenAtBottom) screen.scrollTop = screen.scrollHeight;
}

function termConnect() {
  termSource = new EventSource("/api/term/stream");
  termSource.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.kind === "state") setTermState(ev);
    else termWrite(ev);
  };
}

$("term-connect").addEventListener("click", async () => {
  $("term-connect").disabled = true;
  try {
    await api(termState === "disconnected" ? "/api/term/connect" : "/api/term/disconnect", {});
  } finally { $("term-connect").disabled = false; }
});

let history = [];
try { history = JSON.parse(localStorage.getItem("pretty.history") || "[]"); } catch {}
let histPos = history.length;

async function termSend(text) {
  if (text && history[history.length - 1] !== text) {
    history.push(text);
    history = history.slice(-100);
    try { localStorage.setItem("pretty.history", JSON.stringify(history)); } catch {}
  }
  histPos = history.length;
  screenAtBottom = true;
  await api("/api/term/send", { text });   // errors and blocks come back on the stream
}

$("term-say").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("term-text").value;
  $("term-text").value = "";
  await termSend(text);          // an empty line is sent too: some prompts want Enter
});
$("term-text").addEventListener("keydown", (e) => {
  if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
  e.preventDefault();
  histPos = Math.max(0, Math.min(history.length, histPos + (e.key === "ArrowUp" ? -1 : 1)));
  $("term-text").value = history[histPos] || "";
});
for (const chip of document.querySelectorAll("#quick .chip")) {
  chip.addEventListener("click", () => {
    if (chip.dataset.cmd) termSend(chip.dataset.cmd);
    else { $("term-text").value = chip.dataset.fill; $("term-text").focus(); }
  });
}

// ---- start ------------------------------------------------------------------------------
let uiVersion = null;
async function start() {
  try {
    const { data } = await api("/api/me");
    if (uiVersion && data.ui !== uiVersion) { location.reload(); return; }  // newer page
    uiVersion = data.ui;
    $("station").textContent = data.callsign || "";
    document.title = `${data.callsign} · prettybpq`;
  } catch { return; }
  $("login").hidden = true; $("app").hidden = false;
  log.replaceChildren();
  screen.replaceChildren();
  connect();
  termConnect();
}
function restoreTab() {
  let saved = "chat";
  try { saved = localStorage.getItem("pretty.tab") || "chat"; } catch {}
  showTab(saved === "term" ? "term" : "chat");
}
start().then(restoreTab);
