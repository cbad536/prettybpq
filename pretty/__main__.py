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
import sys

from .bbs import WebMail
from .bpqcfg import find_bpq32_cfg, read_bpq
from .chat import ChatService
from .terminal import TerminalService
from .config import DEFAULT_DIR, Secrets, load_config, write_config
from .telnet import BPQTelnet, TelnetError
from .web import App, hash_password


def ask(prompt, default):
    got = input(f"{prompt} [{default}]: ").strip()
    return got or default


def setup(cfg, secrets_, bpq_hint=None, use_found=False):
    print(f"Setting up prettybpq in {cfg.dir}. This writes only pretty's own files;")
    print("it does not change anything in BPQ.\n")
    found = detect_bpq(bpq_hint)
    if found and (use_found or not input("Use these settings? [Y/n]: ").strip().lower()
                  .startswith("n")):
        apply_found(cfg, secrets_, found)
    else:
        ask_settings(cfg, secrets_, found)
    ask_ui_password(secrets_)
    write_config(cfg)
    secrets_.save()
    print(f"\nSaved in {cfg.dir}.")


def detect_bpq(hint):
    """Read the station's existing BPQ setup (read-only). Returns BPQInfo or None."""
    path = find_bpq32_cfg(hint)
    if not path:
        print("No bpq32.cfg found" + (f" at {hint}" if hint else
              " (looked next to the running linbpq and in ~/bpq, ~/linbpq, /opt/linbpq, ...)")
              + ".\nAnswer the questions below, or run again with --bpq /path/to/bpq/folder.\n")
        return None
    try:
        info = read_bpq(path)
    except OSError as e:
        print(f"Found {path} but can't read it ({e.strerror}). Answer the questions below.\n")
        return None
    print(f"Read {path} (read only):")
    rows = [("Callsign", f"{info.callsign or '?'}  (NODECALL {info.nodecall or '?'})"),
            ("BPQ telnet port", info.telnet_port or "?"),
            ("BPQ web port", info.http_port or "?"),
            ("Chat command", info.chat_command or "?"),
            ("BBS command", info.bbs_command or "?"),
            ("BPQ login", f"{info.user}{' (SYSOP)' if info.user_is_sysop else ''}, password from "
                          "bpq32.cfg" if info.user else "?")]
    for k, v in rows:
        print(f"  {k:16} {v}")
    for n in info.notes:
        print("  Note:", n)
    print()
    complete = all([info.callsign, info.telnet_port, info.http_port, info.chat_command,
                    info.bbs_command, info.user])
    if not complete:
        print("Some settings are missing; answer the questions below (found values are the defaults).\n")
        return _Partial(info)
    return info


class _Partial:
    """Marks a BPQInfo that is not complete enough to use without questions."""
    def __init__(self, info):
        self.info = info

    def __bool__(self):
        return False


def apply_found(cfg, secrets_, info):
    cfg.bpq_host = "127.0.0.1"
    cfg.callsign = info.callsign
    cfg.telnet_port, cfg.http_port = info.telnet_port, info.http_port
    cfg.chat_command, cfg.bbs_command = info.chat_command, info.bbs_command
    secrets_.set("bpq_user", info.user)
    secrets_.set("bpq_password", info.password)


def ask_settings(cfg, secrets_, found=None):
    info = found.info if isinstance(found, _Partial) else found
    if info:                                           # found values become the defaults
        cfg.callsign = info.callsign or cfg.callsign
        cfg.telnet_port = info.telnet_port or cfg.telnet_port
        cfg.http_port = info.http_port or cfg.http_port
        cfg.chat_command = info.chat_command or cfg.chat_command
        cfg.bbs_command = info.bbs_command or cfg.bbs_command
    cfg.callsign = ask("Your callsign (no SSID)", cfg.callsign or "N0CALL").upper()
    cfg.bpq_host = ask("Machine running BPQ", cfg.bpq_host)
    cfg.telnet_port = int(ask("BPQ telnet port (bpq32.cfg TCPPORT)", cfg.telnet_port))
    cfg.http_port = int(ask("BPQ web port (bpq32.cfg HTTPPORT)", cfg.http_port))
    cfg.chat_command = ask("Node command that enters chat", cfg.chat_command)
    cfg.bbs_command = ask("Node command that enters the BBS", cfg.bbs_command)
    cfg.listen_port = int(ask("Port for pretty's web UI", cfg.listen_port))
    print("\nThe BPQ login pretty uses (a USER= line in bpq32.cfg). Stored in")
    print(f"{cfg.secrets_path} (mode 600); never shown in the browser or logs.")
    default_user = (info.user if info and info.user else None) or secrets_.get("bpq_user") \
        or cfg.callsign.lower()
    user = ask("BPQ user", default_user)
    secrets_.set("bpq_user", user)
    if info and info.user and user == info.user and info.password is not None:
        secrets_.set("bpq_password", info.password)
        print("Using that user's password from bpq32.cfg.")
    else:
        pw = getpass.getpass("BPQ password (Enter keeps the current one): ")
        if pw:
            secrets_.set("bpq_password", pw)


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


async def serve(cfg, secrets_):
    chat = ChatService(cfg, secrets_.get("bpq_user"), secrets_.get("bpq_password"))
    term = TerminalService(cfg, secrets_.get("bpq_user"), secrets_.get("bpq_password"))
    bbs = WebMail(cfg, secrets_.get("bpq_user"), secrets_.get("bpq_password"))
    app = App(cfg, secrets_, chat, term, bbs)
    server = await asyncio.start_server(app.handle, cfg.listen_host, cfg.listen_port)
    logging.info("prettybpq for %s on http://%s:%d/", cfg.callsign, cfg.listen_host,
                 cfg.listen_port)
    async with server:
        try:
            await server.serve_forever()
        finally:
            if chat.want_joined:
                await chat.leave()
            await term.disconnect()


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
                   help="setup: use the settings found in bpq32.cfg without asking")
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
