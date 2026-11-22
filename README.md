# prettybpq

A friendlier web UI for a [linbpq](https://www.cantab.net/users/john.wiseman/Documents/) packet node:
BPQ chat, the BBS (read, write and send mail), a node terminal and a radio monitor (every frame
sent and received on BPQ's radio ports), in the browser.

**Project workflow:** use the [Issues](https://github.com/cbad536/prettybpq/issues) tab for all
bugs, feature requests, anything. Claude will handle them and do the coding. Pull requests are
not accepted or necessary.

pretty talks to BPQ only through BPQ's own telnet, FBB and web ports. It never changes BPQ's files
or settings. The Monitor tab uses BPQ's FBB port (`FBBPORT` in the Telnet port of `bpq32.cfg`, 8011
by default) the way BPQTermTCP does; it only listens.

## Install

On the machine that runs (or will run) BPQ, as the user you normally use (not root), copy and
paste:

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

`install.sh` asks what you want to do:

```
  1) BPQ is already configured and operating: add pretty.
     pretty asks the five things it needs to interact with BPQ: your callsign, the BPQ
     password, a password for pretty's web page, and BPQ's http (web) and telnet ports.
     Does NOT modify BPQ parameters.
  2) Quick start (recommended for a new station): installs BPQ and pretty and writes
     simple configs for BPQ, assuming many defaults. Customize later directly in BPQ.
```

**1) BPQ is already configured and operating: add pretty.** pretty asks the five things it needs
to interact with BPQ: your callsign, the BPQ password, a password for pretty's web page, and BPQ's
http (web) and telnet ports. If it finds your `bpq32.cfg` (next to the running linbpq, or in
`~/bpq`, `~/linbpq`, `/opt/linbpq`, ...) it **reads** it, without changing it, to suggest the
answers (`NODECALL`, the SYSOP `USER=` login, `HTTPPORT`, `TCPPORT`, `FBBPORT`, and the chat and BBS
`APPLICATION` names), so pressing Enter accepts them. Without one it suggests BPQ's usual defaults
(7777 and 8010) and tells you what BPQ needs to match. BPQ's configuration is **not** modified.
Options: `--bpq /path/to/bpq` if your BPQ folder isn't found, `--yes` to take the found settings
and ask only pretty's password.

**2) Quick start (recommended for a new station).** Installs BPQ and pretty and writes simple
configs for BPQ, assuming many defaults; customize later directly in BPQ. It says "Plug in the
TNC now.", downloads the linbpq build for your CPU (x86, 64-bit x86, Pi 32- or 64-bit) from
[G8BPQ's site](https://www.cantab.net/users/john.wiseman/Downloads/) into `~/bpq`, installs a
`linbpq` systemd service, then asks:

- your callsign (no SSID): the node becomes CALL-2, the BBS CALL-1, chat CALL-9
- your first name and location (QTH): they go in your BBS user record, and pretty uses them
  in chat too
- a password for BPQ (messages and the sysop login) and one for pretty's web interface; they may
  be the same
- your neighbor's callsign: the station you forward mail to. Give the call of their **node**; with
  no SSID, **-2** is used (e.g. `W1AW` means `W1AW-2`)
- the command that enters the neighbor's BBS once connected to their node (default `BBS`; some
  nodes use another name, e.g. `C MYBBS`)
- the TNC for radio port 1: a KISS TNC on USB serial such as a NinoTNC, picked from a list

It then shows a summary of your answers, one per line, and the three BPQ files it will create or
replace (`bpq32.cfg`, `linmail.cfg`, `chatconfig.cfg`). Type `d` to see the files themselves
(passwords hidden). Nothing is written until you type `yes`, and existing files are backed up
first. Mail forwarding is set up so that **all mail that isn't for your own BBS goes to the
neighbor** (personal mail and bulletins; in BPQ terms the neighbor's At calls are `NEIGHBOR|*` and
its routes `WW`). It connects with `C 1 NEIGHBOR-2`, then the BBS command. No home addresses are
needed; fine-tune routing later in BPQ's web pages (Mail Mgmt, Forwarding) if you like. Chat is
linked to the neighbor's chat node `NEIGHBOR-9`. Your neighbor must add you as a forwarding
partner on their BBS, and your chat node `CALL-9` to their chat's node list, too. Then BPQ starts
and pretty is set up to use it. Run option 2 with BPQ stopped (`sudo systemctl stop linbpq`). It's
meant for a new station: on an existing one it replaces those files, including BBS users and
partners.

Both options finish by offering to install the `prettybpq` service (so pretty starts at boot) and
printing the full address to paste into your browser, e.g. `http://192.168.1.50:8090/`.

pretty's web page is served over plain HTTP on **port 8090** by default (`listen_port` in
`config.toml`, or answer "n" at "Use these settings?" during setup to pick another).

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
