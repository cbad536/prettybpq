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
  else if (name === "bbs") { if (!bbsLoaded) bbsLoad(); }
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
    ? `at node ${ev.nodecall || ""}`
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
  await api("/api/term/send", { text });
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

// ---- bbs --------------------------------------------------------------------------------
const STATUS_TEXT = { N: "not read", Y: "read", F: "forwarded", K: "killed", H: "held",
                      D: "delivered", "$": "bulletin, being forwarded" };
const TYPE_TEXT = { P: "personal", B: "bulletin", T: "NTS traffic" };
let bbsView = "all", bbsMessages = [], bbsSelected = null, bbsLoaded = false, bbsLoading = 0;
let bbsShowKilled = false;

function bbsShowPane(which) {
  for (const p of ["empty", "read", "compose"]) $("pane-" + p).hidden = p !== which;
}

async function bbsLoad(quiet) {
  const ticket = ++bbsLoading;
  if (!quiet) { $("bbs-empty").hidden = false; $("bbs-empty").textContent = "Loading…"; }
  const { status, data } = await api("/api/bbs/list?view=" + bbsView);
  if (ticket !== bbsLoading) return;          // a newer load started
  if (status !== 200) {
    $("bbs-empty").hidden = false;
    $("bbs-empty").textContent = data.error || "Couldn't load the message list.";
    return;
  }
  bbsMessages = data.messages;
  bbsLoaded = true;
  bbsRender();
  $("bbs-updated").textContent = "updated " + timeFmt.format(new Date());
}

function bbsRender() {
  const f = $("bbs-filter").value.trim().toLowerCase();
  const rows = bbsMessages.filter(m => (bbsShowKilled || m.status !== "K") && (!f ||
    `${m.num} ${m.from} ${m.to} ${m.at} ${m.subject}`.toLowerCase().includes(f)));
  const tbody = $("bbs-rows");
  tbody.replaceChildren();
  for (const m of rows) {
    const tr = el("tr", (m.status === "N" ? "unread" : "") + (m.num === bbsSelected ? " sel" : ""));
    tr.dataset.num = m.num;
    const ts = el("span", "ts " + m.status, m.type + m.status);
    ts.title = `${TYPE_TEXT[m.type] || m.type}, ${STATUS_TEXT[m.status] || m.status}`;
    const tdTs = el("td"); tdTs.append(ts);
    tr.append(el("td", "num", m.num), el("td", "hide-narrow", m.date), tdTs, el("td", "", m.from),
              el("td", "hide-narrow", m.at ? `${m.to}@${m.at}` : m.to),
              el("td", "subj", m.subject), el("td", "num hide-narrow", m.size));
    tbody.append(tr);
  }
  $("bbs-empty").hidden = rows.length > 0;
  $("bbs-empty").textContent = f ? "No messages match the filter." : "No messages.";
}

$("bbs-rows").addEventListener("click", (e) => {
  const tr = e.target.closest("tr");
  if (tr) bbsOpen(Number(tr.dataset.num));
});

async function bbsOpen(num) {
  bbsSelected = num;
  for (const tr of $("bbs-rows").children) tr.classList.toggle("sel", Number(tr.dataset.num) === num);
  closeKill(); setKillMenu(false);
  bbsShowPane("read");
  $("read-hdrs").replaceChildren();
  $("read-files").replaceChildren(); $("read-files").hidden = true;
  $("read-body").textContent = "Loading…";
  const { status, data } = await api("/api/bbs/msg?n=" + num);
  if (bbsSelected !== num) return;
  if (status !== 200) { $("read-body").textContent = data.error || "Couldn't load it."; return; }
  const h = data.headers, dl = $("read-hdrs");
  for (const [label, key] of [["Subject", "Title"], ["From", "From"], ["To", "To"],
                              ["Date", "Date/Time"], ["Type", "Type/Status"], ["BID", "Bid"]]) {
    if (!h[key]) continue;
    dl.append(el("dt", "", label), el("dd", key === "Title" ? "title" : "", h[key]));
  }
  $("read-body").textContent = data.body;
  const files = $("read-files");
  files.replaceChildren();
  files.hidden = !data.attachments.length;
  for (const a of data.attachments) {
    const li = el("li");
    const dl = el("a", "btn-link", "Download");
    dl.href = `/api/bbs/attachment?n=${num}&i=${a.index}`;
    dl.setAttribute("download", a.name);
    li.append(el("span", "fname", a.name), el("span", "fsize", fmtSize(a.size)), dl);
    files.append(li);
  }
  const row = bbsMessages.find(m => m.num === num);
  if (row && row.status === "N") bbsLoad(true);     // BPQ may now show it as read
}

// kill: this message, or a group from the list as shown, always with an inline confirmation
const MONTHS = { Jan: 0, Feb: 1, Mar: 2, Apr: 3, May: 4, Jun: 5, Jul: 6, Aug: 7, Sep: 8, Oct: 9,
                 Nov: 10, Dec: 11 };
function msgDate(m) {              // BPQ lists "13-Nov" (UTC), no year: assume the last 12 months
  const [d, mon] = m.date.split("-");
  const now = new Date();
  let y = now.getUTCFullYear();
  if (MONTHS[mon] > now.getUTCMonth()) y -= 1;
  return Date.UTC(y, MONTHS[mon], Number(d));
}
function shownMessages() {         // exactly what the list shows now: view, filter, killed toggle
  const shown = new Set([...$("bbs-rows").children].map(tr => Number(tr.dataset.num)));
  return bbsMessages.filter(m => shown.has(m.num) && m.status !== "K");
}
const mycallBase = () => ($("station").textContent || "").toUpperCase();
let killTargets = [];

function setKillMenu(open) {
  $("kill-menu").hidden = !open;
  $("kill-more").setAttribute("aria-expanded", open);
}
function askKill(kind) {
  setKillMenu(false);
  const me = mycallBase();
  let list, what;
  if (kind === "one") { list = bbsMessages.filter(m => m.num === bbsSelected); what = `message #${bbsSelected}`; }
  else if (kind === "from") { list = shownMessages().filter(m => m.from.split("-")[0] === me); what = `from ${me}`; }
  else if (kind === "to") { list = shownMessages().filter(m => m.to.split("-")[0] === me); what = `to ${me}`; }
  else {
    const now = new Date();
    const cutoff = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()) - 86400e3;
    list = shownMessages().filter(m => msgDate(m) < cutoff);
    what = "older than 1 day";
  }
  if (kind === "one" && !list.length) list = [{ num: bbsSelected }];
  killTargets = list.map(m => m.num);
  if (!killTargets.length) {
    $("kill-text").textContent = `No messages ${what} in this list.`;
    $("kill-yes").hidden = true;
  } else {
    const unsent = list.filter(m => m.status === "$" ||
      (m.status === "N" && m.type !== "B" && m.to.split("-")[0] !== me)).length;
    $("kill-text").textContent = (kind === "one" ? `Kill ${what}?` :
      `Kill ${killTargets.length} message${killTargets.length > 1 ? "s" : ""} ${what} in this list?`) +
      (unsent ? ` ${unsent} may not have been forwarded yet; killing stops that.` : "") +
      " This removes them from the BBS.";
    $("kill-yes").textContent = killTargets.length > 1 ? `Kill ${killTargets.length}` : "Kill it";
    $("kill-yes").hidden = false;
  }
  $("kill-confirm").hidden = false; $("kill-split").hidden = true;
}
function closeKill() { $("kill-confirm").hidden = true; $("kill-split").hidden = false; killTargets = []; }

$("read-kill").addEventListener("click", () => askKill("one"));
$("kill-more").addEventListener("click", (e) => {
  e.stopPropagation();
  setKillMenu($("kill-menu").hidden);
});
for (const item of document.querySelectorAll("#kill-menu [data-kill]"))
  item.addEventListener("click", () => askKill(item.dataset.kill));
document.addEventListener("click", (e) => { if (!e.target.closest("#kill-split")) setKillMenu(false); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") setKillMenu(false); });
$("kill-no").addEventListener("click", closeKill);
$("kill-yes").addEventListener("click", async () => {
  const nums = killTargets.slice();
  if (!nums.length) return closeKill();
  $("kill-yes").disabled = true;
  $("kill-text").textContent = `Killing ${nums.length}…`;
  try {
    const { status, data } = await api("/api/bbs/kill", { nums });
    if (status !== 200) { bbsStatus(data.error || "Kill failed.", true); return; }
    if (nums.length > 1) bbsStatus(`Killed ${data.killed} messages.`);
    if (nums.includes(bbsSelected)) { bbsSelected = null; bbsShowPane("empty"); }
    await bbsLoad(true);
  } finally { $("kill-yes").disabled = false; closeKill(); }
});

// compose and reply
function bbsCompose(title, to = "", subject = "", type = "P") {
  $("compose-title").textContent = title;
  $("c-to").value = to; $("c-subj").value = subject; $("c-type").value = type;
  $("c-bid").value = ""; $("c-body").value = "";
  attachments = []; showAttachments();
  $("c-status").textContent = ""; $("c-status").className = "status";
  $("c-send").disabled = false;
  bbsShowPane("compose");
  (to ? $("c-body") : $("c-to")).focus();
}
$("bbs-compose").addEventListener("click", () => {
  bbsSelected = null; bbsRender(); bbsCompose("New message");
});
$("read-reply").addEventListener("click", async () => {
  const num = bbsSelected;
  const { status, data } = await api("/api/bbs/replyform?n=" + num);
  if (status !== 200) { $("read-body").textContent = data.error || "Couldn't start a reply."; return; }
  const subj = /^re:/i.test(data.subject) ? data.subject : "Re: " + data.subject;
  bbsCompose(`Reply to #${num}`, data.to, subj.slice(0, 60));
});
$("c-cancel").addEventListener("click", () => {
  if (bbsSelected) bbsOpen(bbsSelected); else bbsShowPane("empty");
});
$("compose").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (attachTotal() > MAX_ATTACH) return;
  const msg = { to: $("c-to").value.trim().toUpperCase(), subject: $("c-subj").value,
                type: $("c-type").value, bid: $("c-bid").value, body: $("c-body").value,
                attachments: attachments.map(a => ({ name: a.name, data: a.data })) };
  $("c-send").disabled = true;
  $("c-status").className = "status"; $("c-status").textContent = "Sending…";
  const { status, data } = await api("/api/bbs/send", msg);
  if (status !== 200) {
    $("c-send").disabled = false;
    $("c-status").className = "status bad";
    $("c-status").textContent = data.error || "Not sent.";
    return;
  }
  $("c-status").className = "status ok";
  $("c-status").textContent = `Saved to the BBS for ${msg.to}` +
    (attachments.length ? ` with ${attachments.length} attachment${attachments.length > 1 ? "s" : ""}.` : ".");
  bbsLoad(true);
});

// attachments: the browser's own file chooser (Finder on a Mac: every folder, network share,
// mounted and USB drive the computer can see). Files are read here and sent with the message.
const MAX_ATTACH = 100 * 1024;          // matches the server's limit (BPQ WebMail's own)
const WARN_ATTACH = 20 * 1024;
const RF_BYTES_PER_MIN = 1600;          // what the N4SD link managed on 2026-11-13
let attachments = [];
const attachTotal = () => attachments.reduce((n, a) => n + a.size, 0);
function fmtSize(n) { return n < 1024 ? `${n} B` : `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`; }
function fmtAir(n) {
  const min = n / RF_BYTES_PER_MIN;
  return min < 1 ? "under a minute" : `about ${Math.round(min)} min`;
}
function showAttachments() {
  const ul = $("c-files");
  ul.replaceChildren();
  attachments.forEach((a, i) => {
    const li = el("li");
    const rm = el("button", "", "×");
    rm.type = "button"; rm.title = "Remove"; rm.setAttribute("aria-label", "Remove " + a.name);
    rm.addEventListener("click", () => { attachments.splice(i, 1); showAttachments(); });
    li.append(el("span", "fname", a.name), el("span", "fsize", fmtSize(a.size)), rm);
    ul.append(li);
  });
  ul.hidden = !attachments.length;
  const total = attachTotal(), note = $("c-files-note");
  note.hidden = !attachments.length;
  if (total > MAX_ATTACH) {
    note.className = "hint bad";
    note.textContent = `${fmtSize(total)} attached — over the ${MAX_ATTACH / 1024} KB limit. Remove something to send.`;
  } else {
    note.className = "hint" + (total > WARN_ATTACH ? " warn" : "");
    note.textContent = `${fmtSize(total)} attached: ${fmtAir(total)} of radio time per hop` +
      (total > WARN_ATTACH ? ". That's a lot for a packet link." : ".");
  }
  $("c-send").disabled = total > MAX_ATTACH;
}
$("c-attach").addEventListener("click", () => $("c-file-input").click());
$("c-file-input").addEventListener("change", async () => {
  for (const f of $("c-file-input").files) {
    const buf = new Uint8Array(await f.arrayBuffer());
    let bin = "";
    for (let i = 0; i < buf.length; i += 8192) bin += String.fromCharCode(...buf.subarray(i, i + 8192));
    attachments.push({ name: f.name, size: f.size, data: btoa(bin) });
  }
  $("c-file-input").value = "";
  showAttachments();
});

// views, filter, refresh
for (const chip of document.querySelectorAll("#bbs-views .chip[data-view]")) {
  chip.addEventListener("click", () => {
    bbsView = chip.dataset.view;
    for (const c of document.querySelectorAll("#bbs-views .chip[data-view]"))
      c.classList.toggle("on", c === chip);
    bbsLoad();
  });
}
$("bbs-filter").addEventListener("input", bbsRender);
$("bbs-killed").addEventListener("click", () => {
  bbsShowKilled = !bbsShowKilled;
  $("bbs-killed").classList.toggle("on", bbsShowKilled);
  $("bbs-killed").setAttribute("aria-pressed", bbsShowKilled);
  bbsRender();
});

function bbsStatus(text, bad) {
  $("bbs-status").textContent = text;
  $("bbs-status").className = "bbs-status" + (bad ? " bad" : "");
  $("bbs-status").hidden = !text;
}
$("bbs-forward").addEventListener("click", async () => {
  $("bbs-forward").disabled = true;
  bbsStatus("Checking what's waiting to forward…");
  try {
    const { status, data } = await api("/api/bbs/forward", {});
    if (status !== 200) return bbsStatus(data.error || "Couldn't start forwarding.", true);
    if (!data.started.length) return bbsStatus("Nothing is waiting to forward.");
    bbsStatus("Forwarding started: " + data.started.map(q =>
      `${q.bbs} (${q.msgs} msg${q.msgs === 1 ? "" : "s"})`).join(", ") +
      ". Messages show F (forwarded) once sent; Refresh to check.");
  } finally { $("bbs-forward").disabled = false; }
});
$("bbs-refresh").addEventListener("click", async () => {
  const b = $("bbs-refresh");
  b.disabled = true; b.textContent = "Refreshing…";
  try { await bbsLoad(true); if (bbsSelected) await bbsOpen(bbsSelected); }
  finally { b.disabled = false; b.textContent = "Refresh"; }
});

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
  showTab(["chat", "term", "bbs"].includes(saved) ? saved : "chat");
}
start().then(restoreTab);
