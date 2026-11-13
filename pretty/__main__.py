"""prettybpq: a friendlier web UI for a linbpq node.

  python3 -m pretty setup    store your station settings and logins (pretty's own files only)
  python3 -m pretty check    test the BPQ telnet login
  python3 -m pretty          run the web UI

Neither setup nor running pretty changes any BPQ file.
"""
import argparse
import asyncio
import getpass
import logging
import sys

from .bbs import WebMail
from .chat import ChatService
from .terminal import TerminalService
from .config import DEFAULT_DIR, Secrets, load_config, write_config
from .telnet import BPQTelnet, TelnetError
from .web import App, hash_password


def ask(prompt, default):
    got = input(f"{prompt} [{default}]: ").strip()
    return got or default


def setup(cfg, secrets_):
    print(f"Setting up prettybpq in {cfg.dir}. This writes only pretty's own files;")
    print("it does not change anything in BPQ.\n")
    cfg.callsign = ask("Your callsign (no SSID)", cfg.callsign or "N0CALL").upper()
    cfg.bpq_host = ask("Machine running BPQ", cfg.bpq_host)
    cfg.telnet_port = int(ask("BPQ telnet port (bpq32.cfg TCPPORT)", cfg.telnet_port))
    cfg.http_port = int(ask("BPQ web port (bpq32.cfg HTTPPORT)", cfg.http_port))
    cfg.chat_command = ask("Node command that enters chat", cfg.chat_command)
    cfg.bbs_command = ask("Node command that enters the BBS", cfg.bbs_command)
    cfg.listen_port = int(ask("Port for pretty's web UI", cfg.listen_port))
    print("\nThe BPQ login pretty uses (a USER= line in bpq32.cfg). Stored in")
    print(f"{cfg.secrets_path} (mode 600); never shown in the browser or logs.")
    secrets_.set("bpq_user", ask("BPQ user", secrets_.get("bpq_user") or cfg.callsign.lower()))
    pw = getpass.getpass("BPQ password (Enter keeps the current one): ")
    if pw:
        secrets_.set("bpq_password", pw)
    while True:
        ui = getpass.getpass("Password for pretty's web UI (Enter keeps the current one): ")
        if not ui and secrets_.get("ui_password"):
            break
        if len(ui) < 6:
            print("Use at least 6 characters.")
            continue
        if getpass.getpass("Again: ") == ui:
            secrets_.set("ui_password", hash_password(ui))
            break
        print("They didn't match.")
    write_config(cfg)
    secrets_.save()
    print(f"\nSaved. Run `python3 -m pretty check`, then `python3 -m pretty` and open "
          f"http://<this machine>:{cfg.listen_port}/")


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
    p.add_argument("command", nargs="?", default="run", choices=["run", "setup", "check"])
    p.add_argument("--dir", default=str(DEFAULT_DIR), help="pretty's settings directory")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from pathlib import Path
    cfg = load_config(Path(args.dir).expanduser())
    secrets_ = Secrets(cfg.secrets_path)
    if args.command == "setup":
        return setup(cfg, secrets_)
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
