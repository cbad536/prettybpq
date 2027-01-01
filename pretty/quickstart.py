"""Quickstart: a basic BPQ setup for a new station, plus pretty's own settings.

This is the ONLY part of pretty that writes BPQ config files (bpq32.cfg, linmail.cfg,
chatconfig.cfg, and chat's user list STUsers.txt). Before anything is written it shows a summary of the answers and which files it
will create or replace, asks for an explicit "yes" (the full files, or a diff, are shown on
request with "d", passwords masked), and copies the originals to a dated backup folder. Nothing
else in pretty writes BPQ config.

What it sets up: node CALL-2, BBS CALL-1, chat CALL-9, a KISS serial TNC on port 1, telnet/web
access with one SYSOP login, and mail forwarding: everything not for this BBS goes to one
neighbor BBS over port 1 (At calls NEIGHBOR|*, routes WW). Fine-tune later in BPQ.
Chat links to the neighbor's chat node NEIGHBOR-9. The station's own chat user starts with
echo on (BPQ's default is off), so chat sends your own lines back and pretty shows them.
"""
import difflib
import getpass
import re
import shutil
import sys
import time
from pathlib import Path

from .bpqcfg import read_bpq
from .config import Secrets, load_config, write_config
from .web import hash_password

CALL_RE = re.compile(r"^[A-Z0-9]{1,2}[0-9][A-Z0-9]{1,4}$")          # base callsign, no SSID
CALL_SSID_RE = re.compile(r"^([A-Z0-9]{1,2}[0-9][A-Z0-9]{1,4})(?:-([0-9]|1[0-5]))?$")
NEIGHBOR_DEFAULT_SSID = 2                     # neighbors' nodes are CALL-2, like ours
FILES = ("bpq32.cfg", "linmail.cfg", "chatconfig.cfg", "STUsers.txt")
CHAT_ECHO = 0x0002            # BPQ chat's per-user flag u_echo: the user's own lines come back
BBS_APPL, CHAT_APPL = 3, 2


# ---- questions ----------------------------------------------------------------------------
def ask(prompt, default=None):
    suffix = f" [{default}]" if default not in (None, "") else ""
    got = input(f"{prompt}{suffix}: ").strip()
    return got or (default if default is not None else "")


def ask_password(prompt):
    while True:
        pw = getpass.getpass(prompt + ": ")
        if not pw:
            print("Type a password (any length).")
            continue
        if any(c in pw for c in ",;|^\"\\") or pw != pw.strip():
            print("Please don't use , ; | ^ \" \\ or leading/trailing spaces (BPQ's files use them).")
            continue
        if getpass.getpass("Again: ") == pw:
            return pw
        print("They didn't match.")


def ask_callsign():
    while True:
        c = ask("Your callsign (no SSID, e.g. N0CALL)").upper()
        if CALL_RE.match(c):
            return c
        print("That doesn't look like a callsign without an SSID.")


def ask_text(prompt, what, bad=",^|\"\\", default=None):
    """A short free-text answer that BPQ's files and chat can carry."""
    while True:
        t = " ".join(ask(prompt, default).split())
        if not t:
            print(f"Please type your {what}.")
        elif any(c in t for c in bad):
            print("Please don't use " + " ".join(bad) + " (BPQ uses them as separators).")
        elif len(t) > 40:
            print("Please keep it under 40 characters.")
        else:
            return t


GRID_RE = re.compile(r"^[A-R]{2}[0-9]{2}(?:[A-X]{2})?$", re.I)


def ask_grid():
    """The station's grid square (Maidenhead, 4 or 6 characters) for bpq32.cfg LOCATOR, which
    puts the node on the BPQ node map. Enter skips it (LOCATOR=NONE)."""
    while True:
        g = ask("Your grid square (e.g. FN31 or FN31pr; Enter to skip)").replace(" ", "")
        if not g:
            return ""
        if GRID_RE.match(g):
            return g[:4].upper() + g[4:].lower()
        print("A grid square is 2 letters, 2 digits and optionally 2 more letters, e.g. FN31pr.")


def ask_neighbor(mycall):
    while True:
        n = ask(f"Your neighbor's callsign, the station you forward mail to "
                f"(no SSID means -{NEIGHBOR_DEFAULT_SSID})").upper()
        m = CALL_SSID_RE.match(n)
        if not m:
            print("That doesn't look like a callsign (e.g. W1AW or W1AW-2).")
            continue
        if m.group(1) == mycall:
            print("That's your own callsign; give your neighbor's.")
            continue
        ssid = int(m.group(2)) if m.group(2) is not None else NEIGHBOR_DEFAULT_SSID
        return m.group(1), ssid


def ask_neighbor_bbs_cmd(nb, ssid):
    """What to type on the neighbor's node to reach their BBS (e.g. BBS, or C MYBBS)."""
    while True:
        cmd = ask(f"Command that enters {nb}'s BBS after connecting to {nb}-{ssid} "
                  f"(e.g. BBS or C MYBBS)", "BBS").upper()
        if cmd and "|" not in cmd and '"' not in cmd:
            return cmd
        print("Type the node command, without | or quotes.")


def serial_devices():
    d = Path("/dev/serial/by-id")
    return sorted(str(p) for p in d.iterdir()) if d.is_dir() else []


def ask_radio_device():
    print("\nThe KISS TNC for radio port 1 (e.g. a NinoTNC on USB).")
    devs = serial_devices()
    while not devs:
        print("No TNC found (nothing in /dev/serial/by-id). Plug in the TNC now.")
        got = input("Press Enter to look again, or type the TNC's device path: ").strip()
        if got.startswith("/"):
            return got
        devs = serial_devices()
    for i, d in enumerate(devs, 1):
        print(f"  {i}) {d}")
    while True:
        got = ask("Which one? (number, or a device path)", "1")
        if got.isdigit() and 1 <= int(got) <= len(devs):
            return devs[int(got) - 1]
        if got.startswith("/"):
            return got
        print("Type a number from the list or a /dev path.")


# ---- the files ----------------------------------------------------------------------------
def alias(prefix, call):
    """A node alias of at most 6 characters, e.g. BBS + the end of the callsign."""
    return (prefix + call[-(6 - len(prefix)):]) if prefix else call[:6]


def make_bpq32(s):
    call, nb = s["call"], s["neighbor"]
    return f"""; bpq32.cfg for {call}, written by prettybpq quickstart on {s['date']}.
; Node {call}-2, BBS {call}-1, chat {call}-9. Edit freely: pretty doesn't change this file again
; unless you run quickstart again (which asks first and backs up this file).

SIMPLE                          ; sensible defaults for everything not set below
MINQUAL=100                     ; add nodes of quality 100+ (SIMPLE's default drops relayed ones)
NODECALL={call}-2
NODEALIAS={alias('', call)}
L4WINDOW=7                      ; NET/ROM (level 4) window: frames in flight per circuit
LOCATOR={s['locator'] or 'NONE'}{' ' * max(1, 24 - len('LOCATOR=' + (s['locator'] or 'NONE')))}; your grid square, for the BPQ node map
BBS=1
NODE=1
LINMAIL                         ; run the BBS
LINCHAT                         ; run chat

IDMSG:
{call}-2 packet node
***

BTEXT:
{call}-2 {alias('', call)} packet node
***

INFOMSG:
Packet node {call}-2, operator {call}. BBS {call}-1, chat {call}-9.
***

CTEXT:
{call}-2 node. BBS, CHAT, CONNECT, NODES, PORTS, MHEARD, BYE
***
FULL_CTEXT=1

; ---- Radio: one KISS TNC (NinoTNC or similar) ---------------------------------------------
PORT
 PORTNUM=1
 ID=Radio link
 TYPE=ASYNC
 PROTOCOL=KISS
 COMPORT={s['device']}
 SPEED=57600
 CHANNEL=A
 FULLDUP=0
 PERSIST=205
 SLOTTIME=50
 TXTAIL=1
 QUALITY=192                    ; neighbors heard here: relayed nodes arrive at quality x 192/256
 MINQUAL=50                     ; send nodes of quality 50 and up in broadcasts on this port
 MAXFRAME=4                     ; up to 4 frames before waiting for an ack (faster mail)
 FRACK=9000
 RESPTIME=40
 RETRIES=20
 PACLEN=136
ENDPORT

; ---- Telnet and web access (pretty uses these) --------------------------------------------
PORT
 PORTNUM=32
 ID=Telnet
 DRIVER=Telnet
 CONFIG
 DisconnectOnClose=1
 TCPPORT={s['telnet_port']}
 FBBPORT={s['fbb_port']}
 HTTPPORT={s['http_port']}
 LOGINPROMPT=user:
 PASSWORDPROMPT=password:
 MAXSESSIONS=10
 USER={call.lower()},{s['password']},{call},,SYSOP
ENDPORT

; ---- Applications ------------------------------------------------------------------------
APPLICATION {CHAT_APPL},CHAT,,{call}-9,{alias('CHT', call)},255
APPLICATION {BBS_APPL},BBS,,{call}-1,{alias('BBS', call)},255
"""


STATS = ",".join([""] * 26)


def make_linmail(s):
    call, nb, nbssid = s["call"], s["neighbor"], s["neighbor_ssid"]
    ha = s["hroute"]
    return f"""main :
{{
  Streams = 10;
  BBSApplNum = {BBS_APPL};
  BBSName = "{call}";
  SYSOPCall = "{call}";
  H-Route = "{ha}";
  AMPRDomain = "";
  EnableUI = 0;
  RefuseBulls = 0;
  OnlyKnown = 0;
  SendSYStoSYSOPCall = 1;
  SendBBStoSYSOPCall = 0;
  DontHoldNewUsers = 1;
  DefaultNoWINLINK = 1;
  AllowAnon = 0;
  SMTPPort = 0;
  POP3Port = 0;
  NNTPPort = 0;
  Log_BBS = 1;
  Log_TCP = 1;
  WelcomeMsg = "Hello $I. Latest Message is $L, Last listed is $Z\\r\\n";
  NewUserWelcomeMsg = "Hello $I. Latest Message is $L, Last listed is $Z\\r\\n";
  ExpertWelcomeMsg = "$x unread\\r\\n";
  Prompt = "de {call}>\\r\\n";
  NewUserPrompt = "de {call}>\\r\\n";
  ExpertPrompt = "de {call}>\\r\\n";
  SignoffMsg = "";
  MaxTXSize = 99999;
  MaxRXSize = 99999;
  WarnNoRoute = 1;
  Localtime = 0;
}};
BBSForwarding :
{{
  {nb} :
  {{
    TOCalls = "{nb}";
    ConnectScript = "C 1 {nb}-{nbssid}|{s['neighbor_bbs_cmd']}";
    ATCalls = "{nb}|*";
    HRoutes = "WW";
    HRoutesP = "WW";
    FWDTimes = "0000-2359";
    Enabled = 1;
    RequestReverse = 1;
    AllowBlocked = 1;
    AllowCompressed = 1;
    UseB1Protocol = 1;
    UseB2Protocol = 1;
    SendCTRLZ = 0;
    FWDPersonalsOnly = 0;
    FWDNewImmediately = 1;
    FwdInterval = 3600;
    RevFWDInterval = 3600;
    MaxFBBBlock = 10000;
    ConTimeout = 120;
    BBSHA = "";
  }};
}};
Housekeeping :
{{
  MaxMsgno = 9999;
  BidLifetime = 60;
  MaxAge = 30;
  LogLifetime = 7;
  MaintInterval = 24;
  UserLifetime = 0;
  MaintTime = 0;
  PR = 30.0;
  PUR = 30.0;
  PF = 30.0;
  PNF = 30.0;
  BF = 30;
  BNF = 30;
  NTSD = 30;
  NTSF = 30;
  NTSU = 30;
  SuppressMaintEmail = 1;
  SendNonDeliveryMsgs = 1;
}};
BBSUsers :
{{
  {call} = "{s['name']}^{s['qth']}^{call}.{ha}^^{s['password']}^^^0^8^0^0^0^0^0^{STATS}^{STATS}";
  {nb} = "{nb}^^{nb}^^^^^0^131088^0^1^0^0^0^{STATS}^{STATS}";
}};
"""


def make_chatconfig(s):
    return f"""Chat :
{{
  ApplNum = {CHAT_APPL};
  MaxStreams = 20;
  reportChatEvents = 0;
  chatPaclen = 236;
  OtherChatNodes = "{s['neighbor']}-9:{s['neighbor']}-9";
  ChatWelcomeMsg = "Welcome to {s['call']} chat. /help for commands.";
  MapPosition = "";
  MapPopup = "";
  PopupMode = 0;
}};
"""


def make_stusers(s, old=""):
    """BPQ chat's user list (linbpq reads STUsers.txt from its own folder): the station with
    echo on, and its name and QTH, as chat's /E, /N and /Q would save them. BPQ keeps the name
    to its first word (the rest would be read as QTH). Other users' lines are kept as they are."""
    name = s["name"].split()[0] if s["name"].split() else s["call"]
    others = [line for line in old.splitlines()
              if line.split(" ", 1)[0].upper() != s["call"].upper()]
    mine = f"{s['call']} {CHAT_ECHO} {name} {s['qth']}".encode("utf-8").decode("latin-1")
    return "".join(line + "\n" for line in others) + mine + "\n"     # written as latin-1


def read_old(path):
    try:
        return path.read_text(encoding="latin-1")      # BPQ writes it byte for byte
    except FileNotFoundError:
        return ""


USER_PW_RE = re.compile(r"^(\s*USER\s*=\s*[^,]*,)([^,]*)", re.M | re.I)
BBSUSER_PW_RE = re.compile(r'^(\s*[A-Z0-9]+\s*=\s*"(?:[^"^]*\^){4})([^"^]*)', re.M)
BBSUSER_CMS_RE = re.compile(r'^(\s*[A-Z0-9]+\s*=\s*"(?:[^"^]*\^){6})([^"^]*)', re.M)  # CMS password
CFG_PW_RE = re.compile(r"^(\s*(?:PASSWORD|\w*Pass)\s*=\s*\"?)([^\";\s]*)", re.M | re.I)


def show_files(bpq_dir, new):
    """The full files (or a diff against the existing ones), passwords hidden."""
    for name, text in new.items():
        path = bpq_dir / name
        if path.exists():
            old = path.read_text(errors="replace")
            diff = list(difflib.unified_diff(mask(old).splitlines(), mask(text).splitlines(),
                                             str(path) + " (now)", str(path) + " (new)",
                                             lineterm="", n=1))
            print(f"\n{path}, changes:")
            print("\n".join(diff) if diff else "  (no changes apart from passwords)")
        else:
            print(f"\n{path}, new:")
            print("\n".join("  " + line for line in mask(text).splitlines()))
    print("\n(Passwords are shown as ******** here; the files get the real ones.)")


def mask(text):
    """Hide passwords (USER= lines, BBS user records, PASSWORD= / ...Pass fields) for display."""
    for rx in (USER_PW_RE, BBSUSER_PW_RE, BBSUSER_CMS_RE, CFG_PW_RE):
        text = rx.sub(lambda m: m.group(1) + ("********" if m.group(2) else ""), text)
    return text


# ---- main -----------------------------------------------------------------------------------
def run(bpq_dir: Path, pretty_dir: Path, device=None, ports=(8010, 8011, 7777), yes=False):
    bpq_dir = bpq_dir.expanduser()
    print(f"""
Basic BPQ setup for a new station. It writes these BPQ files in {bpq_dir}:
  bpq32.cfg (node), linmail.cfg (BBS), chatconfig.cfg (chat) and STUsers.txt (chat users),
plus pretty's own settings. We'll confirm before writing the config files.
""")
    s = {"date": time.strftime("%Y-%m-%d"), "telnet_port": ports[0], "fbb_port": ports[1],
         "http_port": ports[2], "hroute": "USA.NOAM"}
    s["call"] = ask_callsign()
    s["name"] = ask_text("Your first name", "name")
    s["qth"] = ask_text("Your location (QTH, e.g. Springfield)", "location", bad="^|\"\\")
    s["locator"] = ask_grid()
    print(f"\nBPQ requires a password for messages and the sysop login ({s['call'].lower()}).")
    print("prettybpq requires a password to log in to its web interface.")
    print("They may be the same.")
    s["password"] = ask_password("Password for BPQ")
    ui_password = ask_password("Password for prettybpq's web interface")
    print()
    s["neighbor"], s["neighbor_ssid"] = ask_neighbor(s["call"])
    s["neighbor_bbs_cmd"] = ask_neighbor_bbs_cmd(s["neighbor"], s["neighbor_ssid"])
    s["device"] = device or ask_radio_device()

    new = {"bpq32.cfg": make_bpq32(s), "linmail.cfg": make_linmail(s),
           "chatconfig.cfg": make_chatconfig(s), "STUsers.txt": make_stusers(s, read_old(bpq_dir / "STUsers.txt"))}
    new = {k: re.sub(r" :$", " : ", v, flags=re.M) for k, v in new.items()}   # BPQ's own style

    nb = s["neighbor"]
    rows = [("Callsign", s["call"]),
            ("Name", s["name"]),
            ("Location", s["qth"]),
            ("Grid square", s["locator"] or "(none; LOCATOR=NONE)"),
            ("BPQ password", "(set)"),
            ("pretty password", "(set)"),
            ("Neighbor", f"{nb}, reached with C 1 {nb}-{s['neighbor_ssid']} then {s['neighbor_bbs_cmd']}"),
            ("Mail", f"everything not for this BBS is forwarded to {nb}"),
            ("Chat", f"linked to {nb}-9; echo on, so your own lines show"),
            ("TNC (radio port 1)", s["device"]),
            ("Node / BBS / chat", f"{s['call']}-2 / {s['call']}-1 / {s['call']}-9"),
            ("BPQ ports", f"telnet {ports[0]}, web {ports[2]}")]
    print("\n" + "=" * 78)
    print("Summary\n")
    for k, v in rows:
        print(f"  {k + ':':20} {v}")
    print()
    existing = [n for n in FILES if (bpq_dir / n).exists()]
    for name in FILES:
        print(f"  {'Will replace' if name in existing else 'Will create'} {bpq_dir / name}")
    if existing:
        print("\n  The existing files are backed up first. Quickstart is for a new station: replacing")
        print("  them also replaces the BBS's users and forwarding partners and any settings made in")
        print("  BPQ's web pages.")
    print("=" * 78)

    while not yes:
        got = input("\nWrite the config files? Type yes to go ahead, d to see them first: ")
        got = got.strip().lower()
        if got == "yes":
            break
        if got == "d":
            show_files(bpq_dir, new)
            continue
        print("Nothing written.")
        return 1

    bpq_dir.mkdir(parents=True, exist_ok=True)
    existing = [n for n in FILES if (bpq_dir / n).exists()]
    if existing:
        backup = bpq_dir / f"backup-quickstart-{time.strftime('%Y%m%d-%H%M%S')}"
        backup.mkdir()
        for n in existing:
            shutil.copy2(bpq_dir / n, backup / n)
        print(f"Backed up {', '.join(existing)} to {backup}")
    for name, text in new.items():
        tmp = bpq_dir / (name + ".tmp")
        # STUsers.txt is kept byte for byte (BPQ's own separators aren't UTF-8)
        tmp.write_text(text, encoding="latin-1" if name == "STUsers.txt" else None)
        tmp.chmod(0o600)                     # these hold the BPQ password
        tmp.replace(bpq_dir / name)
        print(f"Wrote {bpq_dir / name}")

    # pretty's own settings, read back from the bpq32.cfg just written.
    cfg = load_config(pretty_dir)
    secrets_ = Secrets(cfg.secrets_path)
    info = read_bpq(bpq_dir / "bpq32.cfg")
    cfg.bpq_host, cfg.callsign = "127.0.0.1", info.callsign
    cfg.telnet_port, cfg.http_port = info.telnet_port, info.http_port
    cfg.fbb_port = info.fbb_port or cfg.fbb_port
    cfg.chat_command, cfg.bbs_command = info.chat_command, info.bbs_command
    secrets_.set("bpq_user", info.user)
    secrets_.set("bpq_password", info.password)
    secrets_.set("ui_password", hash_password(ui_password))
    write_config(cfg)
    secrets_.save()
    print(f"Saved pretty's settings in {cfg.dir}")
    print(f"\nTell {s['neighbor']} to add {s['call']} as a forwarding partner on their BBS too "
          f"(connect script \"C <their port> {s['call']}-2|BBS\")\n"
          f"and {s['call']}-9 to their chat's list of nodes to link to.")
    return 0


if __name__ == "__main__":
    sys.exit(run(Path("~/bpq"), load_config().dir))
