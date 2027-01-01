"""prettybpq: a friendlier web UI for a linbpq node.

  python3 -m pretty setup    read your BPQ setup (bpq32.cfg, read-only) and store pretty's settings
                             and logins in pretty's own files
  python3 -m pretty quickstart  basic BPQ setup for a new station: writes bpq32.cfg, linmail.cfg and
                             chatconfig.cfg after showing a diff and asking (the only command that
                             writes BPQ files)
  python3 -m pretty check    test the BPQ telnet login
  python3 -m pretty          run the web UI

Apart from quickstart, nothing in pretty changes any BPQ file.
"""
import argparse
import asyncio
import getpass
import logging
import os
import re
import signal
import sys

from .bbs import WebMail
from .bpqcfg import find_bpq32_cfg, read_bpq
from .chat import ChatService
from .terminal import TerminalService
from .monitor import MonitorService
from .config import DEFAULT_DIR, Secrets, load_config, write_config
from .telnet import BPQTelnet, TelnetError
from .web import App, hash_password


CALL_RE = re.compile(r"[A-Z0-9]{1,2}[0-9][A-Z0-9]{1,4}")


def ask(prompt, default):
    shown = f" [{default}]" if default not in (None, "") else ""
    got = input(f"{prompt}{shown}: ").strip()
    return got or default


def setup(cfg, secrets_, bpq_hint=None, use_found=False):
    """pretty's settings, for a BPQ that is already configured and operating (install.sh option 1).
    Reads bpq32.cfg, if there is one, only to suggest answers. Never changes anything in BPQ."""
    print("BPQ is already configured and operating: this adds pretty.")
    print("BPQ's configuration will NOT be modified.\n")
    info = find_bpq(bpq_hint)
    found = bool(info and info.callsign and info.password is not None
                 and info.http_port and info.telnet_port)
    quiet = use_found and found
    if found and not quiet:
        # Everything pretty needs is in bpq32.cfg (issue #18): show it, one per line, and ask
        # only for pretty's own password if it's right.
        print(f"""Found in bpq32.cfg:
  Callsign:        {info.callsign}
  BPQ login:       {info.user} (password found, not shown)
  BPQ http port:   {info.http_port}
  BPQ telnet port: {info.telnet_port}
  BPQ FBB port:    {info.fbb_port or '(none: the Monitor tab needs FBBPORT)'}
  Chat / BBS:      {info.chat_command or 'CHAT'} / {info.bbs_command or 'BBS'}
""")
        quiet = ask("Use these? (Y/n)", "y").lower().startswith("y")
        print()
    if not quiet:
        print("Pretty requires the callsign, bpq password, pretty password, http port, and "
              "telnet port\nin order to interact with BPQ.\n")

    call = (info.callsign if info and info.callsign else cfg.callsign) or ""
    while not quiet:
        call = ask("Your callsign (no SSID)", call).upper()
        if CALL_RE.fullmatch(call):
            break
        print("That doesn't look like a callsign without an SSID.")
    cfg.callsign, cfg.bpq_host = call, cfg.bpq_host or "127.0.0.1"

    user = info.user if info and info.user else call.lower()
    if info and info.password is not None:
        known, note = info.password, f"Enter uses the one in bpq32.cfg for {user}"
    elif secrets_.get("bpq_password"):
        known, note = secrets_.get("bpq_password"), "Enter keeps the current one"
    else:
        known, note = None, ""
    while True:
        if quiet:
            pw = known
            break
        pw = getpass.getpass(f"BPQ password ({note}): " if note else "BPQ password: ")
        if not pw and known is not None:
            pw = known
            break
        if pw and getpass.getpass("Again: ") == pw:
            break
        print("Type the password, the same twice.")
    secrets_.set("bpq_user", user)
    secrets_.set("bpq_password", pw)

    ask_ui_password(secrets_)
    http = (info.http_port if info and info.http_port else cfg.http_port) or 7777
    telnet = (info.telnet_port if info and info.telnet_port else cfg.telnet_port) or 8010
    cfg.http_port = http if quiet else int(ask("BPQ http (web) port (bpq32.cfg HTTPPORT)", http))
    cfg.telnet_port = telnet if quiet else int(ask("BPQ telnet port (bpq32.cfg TCPPORT)", telnet))
    cfg.fbb_port = (info.fbb_port if info and info.fbb_port else cfg.fbb_port) or 8011
    cfg.chat_command = info.chat_command if info and info.chat_command else "CHAT"
    cfg.bbs_command = info.bbs_command if info and info.bbs_command else "BBS"
    write_config(cfg)
    secrets_.save()
    print(f"""
Saved in {cfg.dir}:
  Callsign:        {cfg.callsign}
  BPQ login:       {user} (password stored, not shown)
  pretty password: (set)
  BPQ http port:   {cfg.http_port}
  BPQ telnet port: {cfg.telnet_port}
  BPQ FBB port:    {cfg.fbb_port} (for the Monitor tab, from bpq32.cfg FBBPORT)
  Chat / BBS:      {cfg.chat_command} / {cfg.bbs_command}""")
    if not info:
        print(f"""
BPQ needs to match: a USER={user},<password>,{call},,SYSOP line and TCPPORT={cfg.telnet_port},
FBBPORT={cfg.fbb_port}, HTTPPORT={cfg.http_port} in its Telnet port, and APPLICATION lines named
CHAT and BBS.""")
    print("To change these later: python3 -m pretty setup")


def find_bpq(hint):
    """Read the station's bpq32.cfg (read-only) to suggest answers. Returns BPQInfo or None."""
    path = find_bpq32_cfg(hint)
    if not path:
        print("No bpq32.cfg found" + (f" at {hint}" if hint else
              " (looked next to the running linbpq and in ~/bpq, ~/linbpq, /opt/linbpq, ...)")
              + "; the suggested answers are BPQ's usual defaults.\n")
        return None
    try:
        info = read_bpq(path)
    except OSError as e:
        print(f"Found {path} but can't read it ({e.strerror}); using BPQ's usual defaults.\n")
        return None
    print(f"Read {path} (read only) for the suggested answers.")
    for n in info.notes:
        print("  Note:", n)
    print()
    return info


def ask_ui_password(secrets_):
    print("\npretty's web page has its own login, so the BPQ login it stores can't be used by")
    print("anyone who can reach the page.")
    while True:
        prompt = "Password for pretty's web page"
        if secrets_.get("ui_password"):
            prompt += " (Enter keeps the current one)"
        ui = getpass.getpass(prompt + ": ")
        if not ui and secrets_.get("ui_password"):
            break
        if not ui:
            print("Type a password (any length).")
            continue
        if getpass.getpass("Again: ") == ui:
            secrets_.set("ui_password", hash_password(ui))
            break
        print("They didn't match.")


async def check(cfg, secrets_):
    tn = BPQTelnet(cfg.bpq_host, cfg.telnet_port, secrets_.get("bpq_user"),
                   secrets_.get("bpq_password"))
    try:
        banner = await tn.connect()
        await tn.send_line("BYE")
        print("Telnet login OK:", " ".join(banner.split())[:100])
    except (OSError, TelnetError, asyncio.TimeoutError) as e:
        print("Telnet login failed:", e)
        return 1
    finally:
        await tn.close()
    return 0


REJOIN_DELAY = 5          # seconds after start before rejoining chat


async def serve(cfg, secrets_):
    chat = ChatService(cfg, secrets_.get("bpq_user"), secrets_.get("bpq_password"))
    term = TerminalService(cfg, secrets_.get("bpq_user"), secrets_.get("bpq_password"))
    bbs = WebMail(cfg, secrets_.get("bpq_user"), secrets_.get("bpq_password"))
    mon = MonitorService(cfg, secrets_.get("bpq_user"), secrets_.get("bpq_password"))
    app = App(cfg, secrets_, chat, term, bbs, mon)
    server = await asyncio.start_server(app.handle, cfg.listen_host, cfg.listen_port)
    await mon.start()                     # the monitor runs whenever pretty runs
    if chat.was_joined:                   # in chat when pretty stopped: rejoin, after a short
        async def rejoin():               # wait so BPQ has cleared the old chat session
            await asyncio.sleep(REJOIN_DELAY)
            if not chat.want_joined and chat.was_joined:   # nobody joined/left meanwhile
                await chat.join()
        rejoin_task = asyncio.create_task(rejoin())   # noqa: F841 (keep a reference)

    def on_term():                        # systemctl stop/restart: keep the chat history,
        chat.save()                       # then exit as before (BPQ sees the sessions drop)
        os._exit(0)
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, on_term)
    logging.info("prettybpq for %s on http://%s:%d/", cfg.callsign, cfg.listen_host,
                 cfg.listen_port)
    async with server:
        try:
            await server.serve_forever()
        finally:
            if chat.want_joined:
                await chat.leave(remember=False)
            await term.disconnect()
            if mon.want_on:
                await mon.stop()
            chat.save()


def main():
    p = argparse.ArgumentParser(prog="prettybpq")
    p.add_argument("command", nargs="?", default="run", choices=["run", "setup", "check", "quickstart"])
    p.add_argument("--dir", default=str(DEFAULT_DIR), help="pretty's settings directory")
    p.add_argument("--bpq", metavar="PATH", help="setup: BPQ folder or bpq32.cfg to read "
                   "(default: next to the running linbpq, then ~/bpq, ~/linbpq, /opt/linbpq, ...)")
    p.add_argument("--bpq-dir", default="~/bpq", help="quickstart: where to write BPQ's files")
    p.add_argument("--radio-device", help="quickstart: the TNC's serial device (default: ask)")
    p.add_argument("--bpq-ports", default="8010,8011,7777",
                   help="quickstart: BPQ telnet,FBB,web ports (default 8010,8011,7777)")
    p.add_argument("--yes", action="store_true",
                   help="setup: use the settings found in bpq32.cfg; ask only pretty's password")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from pathlib import Path
    cfg = load_config(Path(args.dir).expanduser())
    secrets_ = Secrets(cfg.secrets_path)
    if args.command == "quickstart":
        from .quickstart import run as quickstart
        ports = tuple(int(x) for x in args.bpq_ports.split(","))
        sys.exit(quickstart(Path(args.bpq_dir), cfg.dir, args.radio_device, ports))
    if args.command == "setup":
        return setup(cfg, secrets_, args.bpq, args.yes)
    if not (secrets_.get("bpq_user") and secrets_.get("bpq_password")
            and secrets_.get("ui_password")):
        sys.exit("Not set up yet. Run: python3 -m pretty setup")
    if args.command == "check":
        sys.exit(asyncio.run(check(cfg, secrets_)))
    try:
        asyncio.run(serve(cfg, secrets_))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
