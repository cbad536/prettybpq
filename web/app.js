"use strict";
const $ = (id) => document.getElementById(id);

// ---- skins ------------------------------------------------------------------------------
// Colour schemes, picked in the top bar and remembered per browser. Blue (the original) and
// Green and Pink follow the system's light/dark setting; Light and Dark are fixed.
const SKINS = ["blue", "green", "light", "dark", "pink"];
function setSkin(name) {
  if (!SKINS.includes(name)) name = "blue";
  document.documentElement.dataset.skin = name;
  $("skin").value = name;
  try { localStorage.setItem("pretty.skin", name); } catch {}
}
{
  let saved = "blue";
  try { saved = localStorage.getItem("pretty.skin") || "blue"; } catch {}
  setSkin(saved);
}
$("skin").addEventListener("change", () => setSkin($("skin").value));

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
  if (monSource) { monSource.close(); monSource = null; }
  clearInterval(mailTimer); mailTimer = null;
  clearInterval(bbsTimer); bbsTimer = null;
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

// ---- sounds -----------------------------------------------------------------------------
// Five alert sounds, subtle to attention-grabbing, each under a second (issue #22), chosen
// separately for chat, personal mail to me and bulletins, and remembered per browser.
// Generated with Web Audio, so there are no sound files. Browsers only allow sound once the
// user has clicked or typed on the page, so the first event after a fresh load may be silent.
const SOUNDS = {                             // notes: [Hz, start s, length s, wave, peak]
  soft:  { name: "Soft beep", notes: [[880, 0, 0.15, "sine", 0.25]] },
  chime: { name: "Chime", notes: [[660, 0, 0.18, "sine", 0.25], [990, 0.2, 0.35, "sine", 0.25]] },
  bell:  { name: "Bell", notes: [[1046, 0, 0.9, "sine", 0.3], [2092, 0, 0.5, "sine", 0.1],
                                 [2887, 0, 0.3, "sine", 0.06]] },
  trio:  { name: "Rising trio", notes: [[523, 0, 0.22, "triangle", 0.35],
                                        [659, 0.13, 0.22, "triangle", 0.35],
                                        [784, 0.26, 0.45, "triangle", 0.35]] },
  alert: { name: "Alert", notes: [[880, 0, 0.16, "square", 0.12], [1175, 0.2, 0.16, "square", 0.12],
                                  [880, 0.4, 0.16, "square", 0.12], [1175, 0.6, 0.3, "square", 0.12]] },
};
const SOUND_FOR = { chat: "soft", mail: "chime", bull: "off" };   // defaults: as before
try {
  const oldMute = localStorage.getItem("pretty.sound") === "off";  // the old on/off button
  for (const k of Object.keys(SOUND_FOR)) {
    const v = localStorage.getItem("pretty.sound." + k);
    if (v === "off" || SOUNDS[v]) SOUND_FOR[k] = v;
    else if (oldMute) SOUND_FOR[k] = "off";
  }
} catch {}
let audioCtx = null;
function audio() {
  if (!audioCtx) {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    audioCtx = new AC();
  }
  return audioCtx;
}
for (const t of ["pointerdown", "keydown"])
  document.addEventListener(t, () => { const c = audio(); if (c && c.state === "suspended") c.resume(); });

function beep(notes) {
  const ctx = audio();
  if (!ctx) return;
  const play = () => {
    const t0 = ctx.currentTime;
    for (const [f, at, len, wave, peak] of notes) {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = wave; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t0 + at);
      g.gain.exponentialRampToValueAtTime(peak, t0 + at + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t0 + at + len);
      o.connect(g); g.connect(ctx.destination);
      o.start(t0 + at); o.stop(t0 + at + len + 0.05);
    }
  };
  if (ctx.state === "running") play(); else ctx.resume().then(play).catch(() => {});
}
function playSound(name) { if (SOUNDS[name]) beep(SOUNDS[name].notes); }
const chatSound = () => playSound(SOUND_FOR.chat);
const mailSound = () => playSound(SOUND_FOR.mail);
const bullSound = () => playSound(SOUND_FOR.bull);

function showSound() {
  const all = Object.values(SOUND_FOR).every(v => v === "off");
  $("sound").textContent = all ? "🔕 Muted ▾" : "🔔 Sounds ▾";
}
for (const k of Object.keys(SOUND_FOR)) {
  const sel = $("snd-" + k);
  for (const [v, s] of [...Object.entries(SOUNDS), ["off", { name: "Off" }]])
    sel.append(Object.assign(el("option", "", s.name), { value: v }));
  sel.value = SOUND_FOR[k];
  sel.addEventListener("change", () => {
    SOUND_FOR[k] = sel.value;
    try { localStorage.setItem("pretty.sound." + k, sel.value); } catch {}
    showSound();
    playSound(sel.value);                    // so you hear what you picked
    if (k === "bull" && sel.value !== "off") { forgetBulls(); checkMail(); }  // watch from now
  });
}
function setSoundPop(open) {
  $("sound-pop").hidden = !open;
  $("sound").setAttribute("aria-expanded", String(open));
}
$("sound").addEventListener("click", () => setSoundPop($("sound-pop").hidden));
document.addEventListener("click", (e) => {
  if (!$("sound-pop").hidden && !e.target.closest(".sound-wrap")) setSoundPop(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("sound-pop").hidden) { setSoundPop(false); $("sound").focus(); }
});
showSound();

// ---- new mail ---------------------------------------------------------------------------
// While the page is open, check the "to me" list every minute (a local request to BPQ's
// WebMail, nothing goes over the air); the BBS tab shows how many are unread. Each new
// message chimes once: the highest message number already chimed for is kept in this
// browser, so a reload, a second tab or a later check doesn't chime for it again, and
// several arriving together get one chime.
const MAIL_CHECK_MS = 60 * 1000;
// Bulletins are watched the same way, with their own mark, only while their sound is on.
let mailTimer = null, mailChecking = false;
const heardMem = { mail: 0, bull: 0 };
function heardMark(which, num) {             // read (no number) or raise the high-water mark
  const key = which === "mail" ? "pretty.mailHeard" : "pretty.bullHeard";
  try {
    if (num === undefined) return Math.max(heardMem[which], Number(localStorage.getItem(key)) || 0);
    localStorage.setItem(key, String(num));
  } catch {}
  heardMem[which] = Math.max(heardMem[which], num || 0);
  return heardMem[which];
}
const mailHeard = (num) => heardMark("mail", num);
function forgetBulls() {                     // bulletin sound switched on: start from now
  heardMem.bull = 0;
  try { localStorage.removeItem("pretty.bullHeard"); } catch {}
}
async function checkBulls() {
  let res;
  try { res = await api("/api/bbs/list?view=bulls"); } catch { return; }
  if (res.status !== 200 || !Array.isArray(res.data.messages)) return;
  const newest = Math.max(0, ...res.data.messages.filter(m => m.status !== "K")
                                                 .map(m => Number(m.num) || 0));
  const heard = heardMark("bull");
  if (newest > heard) {
    heardMark("bull", newest);
    if (heard) {                             // first check: just note where we are
      bullSound();
      if (!$("bbs").hidden) bbsLoad(true);
    }
  }
}
async function checkMail() {
  if (mailChecking) return;                  // one check at a time, or both would chime
  mailChecking = true;
  try {
    let res;
    try { res = await api("/api/bbs/list?view=received"); } catch { return; }
    if (res.status !== 200 || !Array.isArray(res.data.messages)) return;
    const msgs = res.data.messages.filter(m => m.status !== "K");
    const unread = msgs.filter(m => m.status === "N").length;
    const badge = $("bbs-badge");
    badge.hidden = !unread;
    badge.textContent = unread;
    badge.title = `${unread} unread to you`;
    const newest = Math.max(0, ...msgs.map(m => Number(m.num) || 0));
    const heard = mailHeard();
    if (newest > heard) {
      mailHeard(newest);
      if (heard) {                           // first run in this browser: just note where we are
        mailSound();
        if (!$("bbs").hidden) bbsLoad(true);
      }
    }
    if (SOUND_FOR.bull !== "off") await checkBulls();
  } finally { mailChecking = false; }
}
function startMailCheck() {
  clearInterval(mailTimer);
  checkMail();
  mailTimer = setInterval(checkMail, MAIL_CHECK_MS);
  clearInterval(bbsTimer);
  bbsTimer = setInterval(bbsAutoRefresh, BBS_WATCH_MS);
}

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

// Stations get colours in the order they first appear (the chat history replays oldest
// first, so they stay much the same from one load to the next), from 12 hand-picked colours
// that are easy to tell apart, readable on light and dark skins. A hash of the callsign gave
// two regular stations nearly the same colour (issue #8). Past 12 stations, the colours repeat.
const CALL_COLORS = ["hsl(215 75% 52%)", "hsl(5 72% 50%)", "hsl(140 60% 38%)",
                     "hsl(280 55% 55%)", "hsl(30 88% 46%)", "hsl(185 75% 36%)",
                     "hsl(330 68% 52%)", "hsl(50 85% 38%)", "hsl(250 45% 58%)",
                     "hsl(95 55% 38%)", "hsl(15 45% 42%)", "hsl(200 30% 48%)"];
const callColors = new Map();
function callColor(call) {
  if (!callColors.has(call)) callColors.set(call, CALL_COLORS[callColors.size % CALL_COLORS.length]);
  return callColors.get(call);
}
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
const timeFmt = new Intl.DateTimeFormat([], { hour: "2-digit", minute: "2-digit" });

// Some chat clients post automatic status lines like "V2.4 > $TH:IDL11-13-2026 11:05".
const STATUS_PING_RE = /^V[\d.]+ > \$TH:/;

// Every chat line is also kept here (the newest MAX_CHAT_EVENTS), so lines trimmed from the
// screen or hidden by "Hide grey lines" can be shown again.
const MAX_CHAT_EVENTS = 1500;
let chatEvents = [];
function addEvent(ev) {
  chatEvents.push(ev);
  if (chatEvents.length > MAX_CHAT_EVENTS) chatEvents.splice(0, chatEvents.length - MAX_CHAT_EVENTS);
  renderEvent(ev);
  trimLog();
  if (atBottom) log.scrollTop = log.scrollHeight;
}
function renderEvent(ev) {
  // Automatic status lines are grey (like joins and leaves) and hidden with them.
  const ping = ev.kind === "message" && STATUS_PING_RE.test(ev.text);
  const li = el("li", ev.kind + (ev.own ? " own" : "") + (ping ? " ping" : "") +
                     (ev.direct ? " direct" : ""));
  li.append(el("span", "time", timeFmt.format(new Date(ev.t * 1000))));
  if (ev.kind === "message") {
    // "CALL:" for the topic, "CALL>" for a message to you alone (issues #20, #24); one you
    // sent with /S shows who it went to.
    const mark = ev.to ? ` → ${ev.to}>` : ev.direct ? ">" : ":";
    const call = el("span", "call", ev.call + mark);
    call.style.color = callColor(ev.call);
    li.append(call, el("span", "name", ev.name), document.createTextNode(ev.text));
  } else if (ev.kind === "presence") {
    li.append(document.createTextNode(`${ev.call}${ev.name ? ` (${ev.name})` : ""} ${ev.text}`));
  } else {
    li.append(document.createTextNode(ev.text));
  }
  log.append(li);
}

// "Hide grey lines": joins, leaves and notes stay in the log, only hidden, so unticking
// shows them again (handy when following a connection problem). Remembered per browser.
function setHideGrey(on) {
  log.classList.toggle("hide-grey", on);
  $("hide-grey").checked = on;
  try { localStorage.setItem("pretty.hideGrey", on ? "1" : ""); } catch {}
  log.replaceChildren();                   // redraw from memory, trimmed lines included
  for (const ev of chatEvents) renderEvent(ev);
  trimLog();
  log.scrollTop = log.scrollHeight;
  atBottom = true;
}
$("hide-grey").addEventListener("change", () => setHideGrey($("hide-grey").checked));

// Keep about three screenfuls on screen; older lines stay in chatEvents.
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
let hideGreySaved = false;
try { hideGreySaved = localStorage.getItem("pretty.hideGrey") === "1"; } catch {}
setHideGrey(hideGreySaved);

// Idle times (issue #11) count from each station's last real message: BPQ's own idle time
// restarts on automatic status lines too. pretty knows who spoke since heardSince (when it
// joined chat, unless it has stayed in since): someone it hasn't heard since then has been
// quiet at least that long. Redrawn every half minute so the times move on.
const IDLE_SHOWN_MAX = 72 * 3600;
let chatUsers = [], heardSince = null, serverSkew = 0;
function fmtIdle(s) {
  const m = Math.floor(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}
function idleText(u) {
  const now = Date.now() / 1000 + serverSkew;
  if (u.said && (!heardSince || u.said >= heardSince)) {
    const idle = now - u.said;
    if (idle >= IDLE_SHOWN_MAX) return "idle > 3 days";
    return idle < 120 ? "active" : `idle ${fmtIdle(idle)}`;
  }
  if (!heardSince) return null;            // no idea yet (not in chat)
  const quiet = now - heardSince;          // nothing heard from them since then
  if (quiet >= IDLE_SHOWN_MAX) return "idle > 3 days";
  return quiet < 120 ? null : `idle > ${fmtIdle(quiet)}`;
}
function setUsers(ev) {
  chatUsers = ev.users || [];
  if ("heard_since" in ev) heardSince = ev.heard_since;
  if (ev.now) serverSkew = ev.now - Date.now() / 1000;
  showUsers(chatUsers);
}
setInterval(() => { if (chatUsers.length) showUsers(chatUsers); }, 30e3);

function showUsers(users) {
  const ul = $("users");
  ul.replaceChildren();
  $("user-count").textContent = users.length ? `(${users.length})` : "";
  usersCount = users.length;
  if ($("chat").classList.contains("no-users"))
    $("users-toggle").textContent = `Show stations${usersCount ? ` (${usersCount})` : ""}`;
  for (const u of users) {
    const li = el("li");
    const call = el("span", "call", u.call);
    call.style.fontWeight = 650;
    call.style.color = callColor(u.call);
    li.append(call, el("span", "name", " " + u.name));
    li.append(el("div", "meta", [u.qth, `via ${u.node}`, u.topic, idleText(u)].filter(Boolean).join(" · ")));
    ul.append(li);
  }
}

// Chat tones only when a conversation starts: a message from someone else after at least
// five minutes with no messages (anyone's, including mine; status lines don't count).
const CHAT_QUIET_MS = 5 * 60 * 1000;
let streamOpened = 0, lastChatMsg = 0;
function connect() {
  source = new EventSource("/api/chat/stream");
  streamOpened = Date.now();
  source.onopen = () => { streamOpened = Date.now(); };
  source.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.kind === "state") {
      setState(ev.state);
      if (ev.mycall) mycall = ev.mycall;
      if (ev.users) setUsers(ev);
      if (ev.state === "left") setUsers({ users: [] });
    } else if (ev.kind === "users") setUsers(ev);
    else {
      addEvent(ev);
      if (ev.kind === "message" && !STATUS_PING_RE.test(ev.text)) {
        const u = chatUsers.find(x => x.call === ev.call);
        if (u && !(u.said >= ev.t)) { u.said = ev.t; showUsers(chatUsers); }
      }
      if (ev.kind === "message" && !STATUS_PING_RE.test(ev.text)) {
        // The stream replays recent history when it (re)connects: those lines only set the
        // clock (by their own time); live lines use the time they arrive.
        const live = Date.now() - streamOpened > 1500;
        const at = live ? Date.now() : ev.t * 1000;
        if (live && !ev.own && (ev.direct || at - lastChatMsg >= CHAT_QUIET_MS)) chatSound();
        lastChatMsg = Math.max(lastChatMsg, at);
      }
    }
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

// Stations list: hide it for more room (issue #5). Remembered per browser.
let usersCount = 0;
function setUsersHidden(on) {
  $("chat").classList.toggle("no-users", on);
  $("users-toggle").textContent = on ? `Show stations${usersCount ? ` (${usersCount})` : ""}`
                                     : "Hide stations";
  $("users-toggle").setAttribute("aria-pressed", on ? "true" : "false");
  try { localStorage.setItem("pretty.hideUsers", on ? "1" : ""); } catch {}
  trimLog();
}
$("users-toggle").addEventListener("click", () =>
  setUsersHidden(!$("chat").classList.contains("no-users")));
let hideUsersSaved = false;
try { hideUsersSaved = localStorage.getItem("pretty.hideUsers") === "1"; } catch {}
setUsersHidden(hideUsersSaved);

// Emoji picker (issue #6): inserts at the cursor. Chat is UTF-8; an emoji is 4 bytes and
// the server cuts lines by bytes, so a line of emojis holds fewer of them than letters.
const EMOJIS = ["🙂", "😀", "😂", "😉", "😎", "🤔", "😮", "😢", "👍", "👎", "👋", "🙏",
                "👏", "💪", "🎉", "❤️", "🔥", "⚡", "📻", "📡", "🛰️", "📶", "🔋", "🔧",
                "☕", "🍺", "🌧️", "☀️", "❄️", "🌪️", "✅", "❌"];
for (const e of EMOJIS) {
  const b = el("button", "", e);
  b.type = "button";
  b.title = e;
  $("emoji-pop").append(b);
}
function setEmojiOpen(on) {
  $("emoji-pop").hidden = !on;
  $("emoji").setAttribute("aria-expanded", on ? "true" : "false");
}
$("emoji").addEventListener("click", () => setEmojiOpen($("emoji-pop").hidden));
$("emoji-pop").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const t = $("text");
  if (t.disabled) { setEmojiOpen(false); return; }
  const start = t.selectionStart ?? t.value.length, end = t.selectionEnd ?? start;
  t.setRangeText(b.textContent, start, end, "end");
  t.focus();
});
document.addEventListener("click", (e) => {
  if (!$("emoji-pop").hidden && !e.target.closest("#emoji-pop, #emoji")) setEmojiOpen(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("emoji-pop").hidden) { setEmojiOpen(false); $("text").focus(); }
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
  else if (name === "mon") monScreen.scrollTop = monScreen.scrollHeight;
  else if (name === "bbs") { bbsSplitRestore(); bbsLoad(bbsLoaded); }   // quietly if the list is already there
  else { log.scrollTop = log.scrollHeight; trimLog(); }
}

// ---- terminal ---------------------------------------------------------------------------
let termSource = null, termState = "disconnected", screenAtBottom = true;
const screen = $("screen");
const MAX_SCREEN_LINES = 300;            // terminal and monitor: older lines drop off (issue #12)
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
  for (const c of document.querySelectorAll("#quick .chip:not(.local)")) c.disabled = !on;
  $("term-text").placeholder = on ? "Type a command, Enter to send (↑/↓ for history)"
                                  : "Connect to use the node";
}

// A line shown before its newline came (a prompt, or half a line from a slow link). The next
// text from the node replaces it: pretty sends the line again, whole (issue #21). What you
// type leaves it as it is.
let partialLine = null;
function termWrite(ev) {
  if (partialLine) {
    if (ev.kind === "out") partialLine.remove();
    partialLine = null;
  }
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
for (const chip of document.querySelectorAll("#quick .chip:not(.local)")) {
  chip.addEventListener("click", () => {
    if (chip.dataset.cmd) termSend(chip.dataset.cmd);
    else { $("term-text").value = chip.dataset.fill; $("term-text").focus(); }
  });
}

// Station info (issue #7): pretty answers this itself, from this computer and BPQ's own
// web pages; nothing goes to the node's command line, so it works while disconnected too.
function fmtBytes(n) {
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n >= 10 || i === 0 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
}
function textBar(frac, width = 20) {
  const n = Math.round(Math.max(0, Math.min(1, frac)) * width);
  return "▕" + "█".repeat(n) + "░".repeat(width - n) + "▏";
}
function infoLine(label, value, extra) {
  const line = el("div", "pinfo", label.padEnd(16) + value);
  if (extra) line.append(extra);
  screen.append(line);
}
async function showStationInfo() {
  $("pinfo").disabled = true;
  let res;
  try { res = await api("/api/info"); } finally { $("pinfo").disabled = false; }
  const { status, data } = res;
  screenAtBottom = true;
  if (partialLine) { partialLine.remove(); partialLine = null; }
  if (status !== 200) { infoLine("Station info", data.error || "not available"); return; }
  const h = data.host, p = data.pretty, b = data.bpq;
  const head = el("div", "pinfo head",
                  `── Station info: ${data.callsign} · ${timeFmt.format(new Date())} ──`);
  screen.append(head);
  infoLine("This computer", [h.hostname, h.lan_ip || "no LAN address"].join(" · "));
  infoLine("  System", `${h.os} · kernel ${h.kernel}`);
  if (h.uptime) infoLine("  Uptime", h.uptime + (h.load
    ? ` · load ${h.load.join(" ")} (${h.cpus} CPU${h.cpus === 1 ? "" : "s"})` : ""));
  if (h.memory) {
    const used = h.memory.total - h.memory.available;
    infoLine("  Memory", `${fmtBytes(used)} of ${fmtBytes(h.memory.total)} used  `,
             el("span", "bar", textBar(used / h.memory.total)));
  }
  if (h.disk) {
    const used = h.disk.total - h.disk.free;
    infoLine("  Disk", `${fmtBytes(used)} of ${fmtBytes(h.disk.total)} used  `,
             el("span", "bar", textBar(used / h.disk.total)));
  }
  if (h.cpu_temp == null) infoLine("  CPU temp", "not available on this machine");
  else {
    const t = h.cpu_temp;     // a bar from 30 °C to 85 °C (a Pi throttles at about 80-85)
    const cls = t >= 75 ? "bar hot" : t >= 60 ? "bar warm" : "bar";
    infoLine("  CPU temp", `${t.toFixed(1)} °C`.padEnd(10), el("span", cls, textBar((t - 30) / 55)));
  }
  infoLine("pretty", `${p.version} · Python ${p.python} · up ${p.uptime}`);
  const where = b.same_machine ? "on this computer" : `at ${b.host}`;
  if (b.error) infoLine("BPQ node", `${where} · ${b.error}`);
  else {
    infoLine("BPQ node", [b.version ? `linbpq ${b.version}` : null, where,
                          b.uptime ? `up ${b.uptime}` : null, b.nodes].filter(Boolean).join(" · "));
    for (const port of b.ports || []) {
      const nb = (port.neighbors || []).map(n =>
        `${n.call} (${n.linked ? "linked" : "not linked"}, quality ${n.quality})`).join(", ");
      infoLine(`  Port ${port.port}`, `${port.driver.padEnd(8)} ${port.id}` +
                                      (nb ? ` · neighbor ${nb}` : ""));
    }
  }
  while (screen.childElementCount > MAX_SCREEN_LINES) screen.firstChild.remove();
  screen.scrollTop = screen.scrollHeight;
}
$("pinfo").addEventListener("click", showStationInfo);

// ---- monitor ----------------------------------------------------------------------------
// Every frame BPQ sends or hears on its radio ports, from BPQ's own monitor (read only).
let monSource = null, monState = "stopped", monAtBottom = true;
// The screen keeps what pretty keeps (issue #23): the last keep_seconds of frames, counted from
// the newest, or keep_lines lines if that's more, never over max_lines. pretty sends the numbers.
let monKeep = { lines: MAX_SCREEN_LINES, seconds: 30 * 60, max: 20000 };
const monScreen = $("mon-screen");
monScreen.addEventListener("scroll", () => {
  monAtBottom = monScreen.scrollHeight - monScreen.scrollTop - monScreen.clientHeight < 40;
});
const MON_TEXT = { stopped: "Stopped", starting: "Starting…", running: "Monitoring",
                   reconnecting: "Reconnecting…" };
function setMonState(ev) {
  monState = ev.state;
  if (ev.keep_lines) monKeep = { lines: ev.keep_lines, seconds: ev.keep_seconds ?? monKeep.seconds,
                                 max: ev.max_lines || monKeep.max };
  const pill = $("mon-state");
  pill.textContent = MON_TEXT[ev.state] || ev.state;
  pill.className = "pill" + (ev.state === "running" ? " joined"
                          : ev.state === "stopped" ? "" : " busy");
  $("mon-start").textContent = ev.state === "stopped" ? "Start" : "Stop";
  $("mon-start").className = ev.state === "stopped" ? "" : "secondary";
  const ports = (ev.ports || []).map((p) => `${p.num} ${p.desc}`).join(" · ");
  if (ev.ports && ev.ports.length) $("mon-ports").textContent = `ports: ${ports}`;
  if (ev.state === "stopped") $("mon-ports").textContent = "";
}
function monWrite(ev) {
  const add = (cls, text) => {
    const d = el("div", cls, text || "\u00a0");
    d.dataset.t = ev.t || Date.now() / 1000;
    monScreen.append(d);
  };
  if (ev.kind === "frame") {
    const tx = ev.dir === "T";
    add(tx ? "tx" : "", `${ev.time} ${tx ? "TX" : "RX"} ${ev.head}`);
    for (const line of ev.info || []) add("info" + (tx ? " tx" : ""), line);
  } else add("note", ev.text);
  const newest = Number(monScreen.lastChild.dataset.t);
  while (monScreen.childElementCount > monKeep.lines &&
         (monScreen.childElementCount > monKeep.max ||
          newest - Number(monScreen.firstChild.dataset.t) > monKeep.seconds))
    monScreen.firstChild.remove();
  if (monAtBottom) monScreen.scrollTop = monScreen.scrollHeight;
}
function monConnect() {
  monSource = new EventSource("/api/mon/stream");
  monSource.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    if (ev.kind === "state") setMonState(ev);
    else monWrite(ev);
  };
}
$("mon-start").addEventListener("click", async () => {
  $("mon-start").disabled = true;
  try { await api(monState === "stopped" ? "/api/mon/start" : "/api/mon/stop", {}); }
  finally { $("mon-start").disabled = false; }
});
$("mon-clear").addEventListener("click", () => monScreen.replaceChildren());

// ---- bbs --------------------------------------------------------------------------------
const STATUS_TEXT = { N: "not read", Y: "read", F: "forwarded", K: "killed", H: "held",
                      D: "delivered", "$": "bulletin, being forwarded" };
const TYPE_TEXT = { P: "personal", B: "bulletin", T: "NTS traffic" };
let bbsView = "all", bbsMessages = [], bbsSelected = null, bbsLoaded = false, bbsLoading = 0;
let bbsSplitRestore = () => {};
let bbsShowKilled = false, bbsCurrent = null;    // bbsCurrent: the message open in the read pane

function bbsShowPane(which) {
  for (const p of ["empty", "read", "compose"]) $("pane-" + p).hidden = p !== which;
  if (which !== "read") setBbsFull(false);
}

// Full screen: the open message across the whole width and nearly all the height, for small
// screens. Back to the list with the same button or Escape (also when the message closes).
function setBbsFull(on) {
  $("bbs").classList.toggle("full", on);
  $("read-full").textContent = on ? "← Back to list" : "⤢ Full screen";
  $("read-full").setAttribute("aria-pressed", on ? "true" : "false");
  if (on) $("pane-read").scrollTop = 0;
}
$("read-full").addEventListener("click", () => setBbsFull(!$("bbs").classList.contains("full")));
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("bbs").classList.contains("full") && $("kill-confirm").hidden &&
      $("kill-menu").hidden) setBbsFull(false);
});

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
  const before = bbsMessages.find(m => m.num === bbsSelected);
  bbsMessages = data.messages;
  bbsLoaded = true;
  bbsRender();
  if (KILL_BY[killKind]) askKill(killKind);    // keep a "Kill all from …" count current
  const after = bbsMessages.find(m => m.num === bbsSelected);
  if (before && after && before.status !== after.status && !$("pane-read").hidden &&
      $("kill-confirm").hidden) bbsOpen(bbsSelected);   // its Type/Status header changed
  $("bbs-updated").textContent = "updated " + timeFmt.format(new Date());
  if (mailTimer) checkMail();                 // keep the unread count in step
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
    const rx = m.rx ? new Date(m.rx * 1000) : null;   // when it reached this BBS (or was written)
    tr.append(el("td", "num", m.num), el("td", "hide-narrow", rx ? dayFmt(rx) : m.date),
              el("td", "hide-narrow", rx ? timeFmt.format(rx) : ""), tdTs, el("td", "", m.from),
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
  bbsSelected = num; bbsCurrent = null;
  for (const tr of $("bbs-rows").children) tr.classList.toggle("sel", Number(tr.dataset.num) === num);
  closeKill(); setKillMenu(false);
  bbsShowPane("read");
  $("read-hdrs").replaceChildren();
  $("read-files").replaceChildren(); $("read-files").hidden = true;
  $("read-body").textContent = "Loading…";
  const { status, data } = await api("/api/bbs/msg?n=" + num);
  if (bbsSelected !== num) return;
  if (status !== 200) { $("read-body").textContent = data.error || "Couldn't load it."; return; }
  bbsCurrent = data;
  if (mailTimer) checkMail();                 // reading may have cleared an unread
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

const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dayFmt = (d) => `${String(d.getDate()).padStart(2, "0")}-${MONTH_NAMES[d.getMonth()]}`;  // like BPQ's, local

// kill: this message, or a group from the list as shown, always with an inline confirmation
const MONTHS = { Jan: 0, Feb: 1, Mar: 2, Apr: 3, May: 4, Jun: 5, Jul: 6, Aug: 7, Sep: 8, Oct: 9,
                 Nov: 10, Dec: 11 };
function msgDate(m) {              // BPQ lists "13-Nov" (UTC), no year: assume the last 12 months
  if (m.rx) return m.rx * 1000;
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
let killTargets = [], killKind = null;
const baseCall = (c) => c.toUpperCase().split("-")[0];
const KILL_BY = {                  // the "Kill all from/to/@ …" options: which column, how it matches
  "from-call": { label: "Kill all from", what: "from", col: (m) => m.from },
  "to-call": { label: "Kill all to", what: "to", col: (m) => m.to },
  "at-call": { label: "Kill all @", what: "@", col: (m) => m.at },
};
function killMatch(kind, m, call) {   // N0CALL matches every SSID, N0CALL-5 only that one;
  const v = (KILL_BY[kind].col(m) || "").toUpperCase();     // @ W1AW also matches W1AW.#NE.USA...
  if (kind === "at-call") return v === call || v.split(".")[0] === call;
  return call.includes("-") ? v === call : baseCall(v) === call;
}

function setKillMenu(open) {
  $("kill-menu").hidden = !open;
  $("kill-more").setAttribute("aria-expanded", open);
}
function askKill(kind) {
  setKillMenu(false);
  killKind = kind;
  const me = mycallBase();
  let list, what;
  $("kill-ask").hidden = !KILL_BY[kind];
  if (KILL_BY[kind]) {
    const by = KILL_BY[kind], call = $("kill-call").value.trim().toUpperCase();
    $("kill-ask-label").textContent = by.label;
    const dl = $("kill-calls");
    if (document.activeElement !== $("kill-call")) {       // suggestions: the calls in the list
      dl.replaceChildren();
      for (const c of [...new Set(shownMessages().map(by.col).filter(Boolean))].sort())
        dl.append(Object.assign(document.createElement("option"), { value: c }));
    }
    list = call ? shownMessages().filter(m => killMatch(kind, m, call)) : [];
    what = `${by.what} ${call}`;
    if (!call) {
      killTargets = [];
      $("kill-text").textContent = "";
      $("kill-yes").hidden = true;
      $("kill-confirm").hidden = false; $("kill-split").hidden = true;
      return;
    }
  } else if (kind === "one") { list = bbsMessages.filter(m => m.num === bbsSelected); what = `message #${bbsSelected}`; }
  else if (kind === "from") { list = shownMessages().filter(m => m.from.split("-")[0] === me); what = `from ${me}`; }
  else if (kind === "to") { list = shownMessages().filter(m => m.to.split("-")[0] === me); what = `to ${me}`; }
  else {
    const now = new Date();
    const cutoff = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()) - 86400e3;
    list = shownMessages().filter(m => m.rx ? m.rx * 1000 < now - 86400e3 : msgDate(m) < cutoff);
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
function closeKill() {
  $("kill-confirm").hidden = true; $("kill-split").hidden = false; killTargets = []; killKind = null;
}

$("read-kill").addEventListener("click", () => askKill("one"));
$("kill-more").addEventListener("click", (e) => {
  e.stopPropagation();
  setKillMenu($("kill-menu").hidden);
});
for (const item of document.querySelectorAll("#kill-menu [data-kill]"))
  item.addEventListener("click", () => {
    $("kill-call").value = "";
    askKill(item.dataset.kill);
    if (KILL_BY[item.dataset.kill]) $("kill-call").focus();
  });
$("kill-call").addEventListener("input", () => { if (KILL_BY[killKind]) askKill(killKind); });
$("kill-call").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !$("kill-yes").hidden) $("kill-yes").click();
  else if (e.key === "Escape") closeKill();
});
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

// compose, reply and forward (issue #13). A new message and a reply start with no
// attachments; Forward brings the original's files, shown in the list like any other, so
// they can be removed. (pretty also clears BPQ's WebMail session before sending: reading a
// message used to leave its files there, and they went out with the next message unseen.)
function bbsCompose(title, to = "", subject = "", type = "P", body = "", files = []) {
  $("compose-title").textContent = title;
  $("c-to").value = to; $("c-subj").value = subject; $("c-type").value = type;
  $("c-bid").value = ""; $("c-body").value = body;
  attachments = files; showAttachments();
  $("c-status").textContent = ""; $("c-status").className = "status";
  bbsShowPane("compose");
  const b = $("c-body");
  b.setSelectionRange(0, 0); b.scrollTop = 0;
  (to ? b : $("c-to")).focus();
}
function quoted(msg) {             // the original, quoted below the reply, to trim as wanted
  const h = msg.headers;
  const lines = msg.body.split("\n").map(l => l ? "> " + l : ">");
  return `\n\n${h["Date/Time"] ? `On ${h["Date/Time"]} ` : ""}${h.From || "they"} wrote:\n` +
         lines.join("\n") + "\n";
}
function forwarded(msg) {
  const h = msg.headers;
  return "\n\n---------- Forwarded message ----------\n" +
    [["From", h.From], ["To", h.To], ["Date", h["Date/Time"]], ["Subject", h.Title]]
      .filter(([, v]) => v).map(([k, v]) => `${k}: ${v}`).join("\n") + "\n\n" + msg.body + "\n";
}
$("bbs-compose").addEventListener("click", () => {
  bbsSelected = null; bbsRender(); bbsCompose("New message");
});
$("read-reply").addEventListener("click", async () => {
  const num = bbsSelected;
  const { status, data } = await api("/api/bbs/replyform?n=" + num);
  if (status !== 200) { $("read-body").textContent = data.error || "Couldn't start a reply."; return; }
  const subj = /^re:/i.test(data.subject) ? data.subject : "Re: " + data.subject;
  const msg = bbsCurrent && bbsCurrent.num === num ? bbsCurrent : null;
  bbsCompose(`Reply to #${num}`, data.to, subj.slice(0, 60), "P", msg ? quoted(msg) : "");
});
$("read-fwd").addEventListener("click", async () => {
  const msg = bbsCurrent;
  if (!msg) return;
  const b = $("read-fwd");
  b.disabled = true;
  try {
    const files = [];
    for (const a of msg.attachments) {         // fetched through pretty, as Download does
      const r = await fetch(`/api/bbs/attachment?n=${msg.num}&i=${a.index}`);
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        bbsStatus(`Couldn't forward ${a.name}: ${err.error || r.status}`, true);
        return;
      }
      const buf = new Uint8Array(await r.arrayBuffer());
      files.push({ name: a.name, size: buf.length, data: toBase64(buf) });
    }
    const t = msg.headers.Title || "";
    const subj = /^fwd?:/i.test(t) ? t : "Fwd: " + t;
    bbsCompose(`Forward #${msg.num}`, "", subj.slice(0, 60), "P", forwarded(msg), files);
  } finally { b.disabled = false; }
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
  bbsWatch();
  bbsLoad(true);
});

// attachments: the browser's own file chooser (Finder on a Mac: every folder, network share,
// mounted and USB drive the computer can see). Files are read here and sent with the message.
const MAX_ATTACH = 100 * 1024;          // matches the server's limit (BPQ WebMail's own)
const WARN_ATTACH = 20 * 1024;
const RF_BYTES_PER_MIN = 1600;          // about what a 1200-baud link managed in testing
let attachments = [];
function toBase64(buf) {
  let bin = "";
  for (let i = 0; i < buf.length; i += 8192) bin += String.fromCharCode(...buf.subarray(i, i + 8192));
  return btoa(bin);
}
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
    attachments.push({ name: f.name, size: f.size, data: toBase64(new Uint8Array(await f.arrayBuffer())) });
  }
  $("c-file-input").value = "";
  showAttachments();
});

// The list and the message pane can be resized (issue #15): drag the bar between them, or
// focus it and use the arrow keys; double-click puts it back. Side by side the list's width
// is kept, stacked (narrow screens) its height; each remembered per browser.
{
  const split = $("bbs-split"), gutter = $("bbs-gutter");
  const narrow = matchMedia("(max-width: 860px)");
  const MIN = 120;                         // px left for either side
  const prop = () => narrow.matches ? "--bbs-list-h" : "--bbs-list-w";
  const key = () => "pretty.bbsSplit." + (narrow.matches ? "h" : "w");
  function setSize(px, save) {
    const r = split.getBoundingClientRect();
    const total = narrow.matches ? r.height : r.width;
    if (px == null || !total) { split.style.removeProperty(prop()); }
    else {
      px = Math.round(Math.max(MIN, Math.min(total - MIN - 7, px)));
      split.style.setProperty(prop(), `${px}px`);
    }
    if (save) try {
      if (px == null) localStorage.removeItem(key()); else localStorage.setItem(key(), String(px));
    } catch {}
  }
  function restore() {
    split.style.removeProperty("--bbs-list-w"); split.style.removeProperty("--bbs-list-h");
    let saved = null;
    try { saved = localStorage.getItem(key()); } catch {}
    if (saved && !$("bbs").hidden) setSize(Number(saved), false);
  }
  const listSize = () => { const r = $("bbs-list-wrap").getBoundingClientRect();
                           return narrow.matches ? r.height : r.width; };
  gutter.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    gutter.setPointerCapture(e.pointerId);
    const start = narrow.matches ? e.clientY : e.clientX, size = listSize();
    split.classList.add("dragging"); gutter.classList.add("drag");
    const move = (m) => setSize(size + (narrow.matches ? m.clientY : m.clientX) - start, false);
    const up = () => {
      gutter.removeEventListener("pointermove", move);
      split.classList.remove("dragging"); gutter.classList.remove("drag");
      setSize(listSize(), true);
    };
    gutter.addEventListener("pointermove", move);
    gutter.addEventListener("pointerup", up, { once: true });
    gutter.addEventListener("pointercancel", up, { once: true });
  });
  gutter.addEventListener("dblclick", () => setSize(null, true));
  gutter.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key];
    if (!step) return;
    e.preventDefault();
    setSize(listSize() + step * (e.shiftKey ? 80 : 20), true);
  });
  narrow.addEventListener("change", restore);
  window.addEventListener("resize", () => { const v = split.style.getPropertyValue(prop());
                                            if (v) setSize(parseFloat(v), false); });
  bbsSplitRestore = restore;
}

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
    bbsWatch();
    bbsStatus("Forwarding started: " + data.started.map(q =>
      `${q.bbs} (${q.msgs} msg${q.msgs === 1 ? "" : "s"})`).join(", ") +
      ". Messages change to F (forwarded) here once sent.");
  } finally { $("bbs-forward").disabled = false; }
});
$("bbs-refresh").addEventListener("click", async () => {
  const b = $("bbs-refresh");
  b.disabled = true; b.textContent = "Refreshing…";
  try { await bbsLoad(true); if (bbsSelected) await bbsOpen(bbsSelected); }
  finally { b.disabled = false; b.textContent = "Refresh"; }
});

// While the BBS tab is open, the list refreshes itself so status changes (N -> F once a message
// is forwarded, new mail, ...) show up: every 30 s, every 10 s for 5 minutes after Send or
// Forward now. Local requests to BPQ's WebMail only; nothing goes over the air.
const BBS_REFRESH_MS = 30e3, BBS_WATCH_MS = 10e3, BBS_WATCH_FOR = 5 * 60e3;
let bbsWatchUntil = 0, bbsLastAuto = 0, bbsTimer = null;
function bbsWatch() { bbsWatchUntil = Date.now() + BBS_WATCH_FOR; }
function bbsAutoRefresh() {       // runs every BBS_WATCH_MS while logged in (startMailCheck)
  if ($("bbs").hidden || document.hidden || !bbsLoaded) return;
  const every = Date.now() < bbsWatchUntil ? BBS_WATCH_MS : BBS_REFRESH_MS;
  if (Date.now() - bbsLastAuto < every - 500) return;
  bbsLastAuto = Date.now();
  bbsLoad(true).catch(() => {});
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
  chatEvents = [];
  screen.replaceChildren();
  monScreen.replaceChildren();
  connect();
  termConnect();
  monConnect();
  startMailCheck();
}
function restoreTab() {
  let saved = "chat";
  try { saved = localStorage.getItem("pretty.tab") || "chat"; } catch {}
  showTab(["chat", "term", "bbs", "mon"].includes(saved) ? saved : "chat");
}
start().then(restoreTab);
