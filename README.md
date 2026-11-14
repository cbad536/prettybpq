# prettybpq

A friendlier web UI for a [linbpq](https://www.cantab.net/users/john.wiseman/Documents/) packet node:
BPQ chat, the BBS (read, write and send mail) and a node terminal, in the browser.

pretty talks to BPQ only through BPQ's own telnet and web ports. It never changes BPQ's files or
settings.

## Install

On the machine that already runs linbpq, as the user you normally use (not root):

```sh
git clone https://github.com/cbad536/prettybpq.git ~/prettybpq
cd ~/prettybpq
./install.sh
```

No git? Download and unpack it instead:

```sh
mkdir -p ~/prettybpq && curl -fsSL https://github.com/cbad536/prettybpq/archive/refs/heads/main.tar.gz | tar xz --strip-components=1 -C ~/prettybpq
cd ~/prettybpq && ./install.sh
```

`install.sh`:

1. Finds your `bpq32.cfg` (next to the running linbpq, or in `~/bpq`, `~/linbpq`, `/opt/linbpq`, ...)
   and **reads** it, without changing it, for your callsign (`NODECALL`), telnet and web ports
   (`TCPPORT`, `HTTPPORT`), the chat and BBS commands (`APPLICATION` lines) and a sysop login
   (`USER=` line with `SYSOP`). It shows what it found and asks before using it.
2. Asks for a password for pretty's own web page.
3. Tests the BPQ telnet login.
4. Offers to install a systemd service (`prettybpq`) so pretty starts at boot, then prints the
   full address to paste into your browser, e.g. `http://192.168.1.50:8090/`.

pretty's web page is served over plain HTTP on **port 8090** by default (`listen_port` in
`config.toml`, or answer "n" at "Use these settings?" during setup to pick another).

Options, passed on to setup: `--bpq /path/to/bpq` if your BPQ folder isn't found, `--yes` to use the
found settings without asking.

Needs Python 3.11 or newer (Debian 12 / Raspberry Pi OS bookworm or later). Nothing else to install.

## Settings

Kept in `~/.config/prettybpq/`:

- `config.toml`: callsign, BPQ host and ports, chat/BBS commands, pretty's port. Safe to edit.
- `secrets.json` (mode 600): the BPQ login and the hash of pretty's password. Used on the server
  only; never sent to the browser or logged.

Run `python3 -m pretty setup` to change them, then `sudo systemctl restart prettybpq`.

## Update

```sh
cd ~/prettybpq && git pull && ./install.sh
```

Your settings are kept: press Enter at the password prompt to keep the current one.

## Service

```sh
sudo systemctl restart prettybpq
journalctl -u prettybpq -f
```
