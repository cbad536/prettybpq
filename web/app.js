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
  $("app").hidden = true; $("login").hidden = false; $("pw").focus();
}
$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").hidden = true;
  const { status } = await api("/api/login", { password: $("pw").value });
  $("pw").value = "";
  if (status === 200) start();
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
    // EventSource retries by itself; check we're still logged in.
    try { await api("/api/me"); } catch { /* showLogin already ran */ }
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

// ---- start ------------------------------------------------------------------------------
async function start() {
  try {
    const { data } = await api("/api/me");
    $("station").textContent = data.callsign || "";
    document.title = `${data.callsign} · prettybpq`;
  } catch { return; }
  $("login").hidden = true; $("app").hidden = false;
  log.replaceChildren();
  connect();
}
start();
