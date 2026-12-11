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
     Does NOT modify BPQ config.

  2) Quick start (recommended for a new station): installs BPQ and pretty and writes
     simple configs for BPQ, assuming many defaults. Customize later directly in BPQ.
```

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

## License

MIT; see [LICENSE](LICENSE).
