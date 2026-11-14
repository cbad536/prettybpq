# prettybpq

A prettier web UI for the BPQ node on this machine (hostname bpq, 192.168.1.229).
(Renamed from bpq-ui on 2026-11-13; same goals.)

## Goals (from the user, 2026-11-12)
- An HTML chat window (BPQ chat).
- BBS access (read, write and send mail) from the browser.
- (2026-11-14) Easy to add on top of an already configured BPQ: a short series of terminal commands
  (clone, cd, ./install.sh; see README.md) downloads pretty, puts the files in place, reads bpq32.cfg
  (read-only) for the callsign, ports and the BPQ login, and installs the systemd service.
- (2026-11-14) install.sh menu, two options (user): 1) BPQ already configured and operating: add
  pretty; asks callsign, BPQ password, pretty password, http and telnet ports (suggested from
  bpq32.cfg, read-only); BPQ config NOT modified. 2) Quick start (recommended for a new station):
  installs BPQ (linbpq for the CPU, linbpq service) + pretty and writes simple configs
  (pretty/quickstart.py): callsign, name, location, passwords, neighbor call (no SSID = -2) and its
  BBS command, TNC; all mail forwarded to the neighbor, chat linked to NEIGHBOR-9.
  Test it here only in scratch folders with other ports (BPQ_DIR, BPQ_PORTS, RADIO_DEVICE=a fake path,
  PRETTYBPQ_HOME); never with the real TNC or the live node's dir/service.

## Design rules (from the user, 2026-11-13)
- Publishable: other stations will install it with their own callsign and settings. Nothing
  station-specific (KO4SSA, ports, paths, passwords) is hardcoded; it all comes from pretty's own config.
  The KO4SSA details below describe this dev machine only.
- Never modify BPQ code, and never do anything that could crash or destabilise BPQ.
- Talk to BPQ only through its own interfaces: the web/HTTP pages (port 7777 here) and telnet (8010 here).
  The one exception is `pretty setup` (pretty/bpqcfg.py), which reads bpq32.cfg, chatconfig.cfg and
  linmail.cfg, read-only, to fill in pretty's settings (user, 2026-11-14).
- pretty is hands-off: it never changes BPQ config files or node settings on its own. The chat,
  terminal, message and BBS windows don't write config. But anything the user types by hand
  (e.g. in the Terminal: REBOOT, TXDELAY 1 50, ...) is sent as-is, unfiltered: it's their node,
  and they may change or even break it (user, 2026-11-13).
- BPQ is the single source of truth for station info (chat name/QTH, BBS user details, ...): pretty
  reads it from BPQ (e.g. chat /U) and doesn't keep its own copy, so the two always agree.
- Pretty stores the station's BPQ login (callsign + password) so it can log in to WebMail (send mail),
  the mail admin pages (/Mail) and telnet (terminal). It lives in pretty's own secrets file outside the
  repo, mode 600, gitignored. It is used server-side only: never sent to the browser, never logged,
  never shown in the UI after entry. Pretty's own web UI needs its own login so the stored BPQ
  credentials aren't usable by anyone who can reach the page.
- The single exception is a **Quickstart** feature for setting up a new station, which writes BPQ config
  files (bpq32.cfg, linmail.cfg, chatconfig.cfg). It must say very clearly, before anything is written,
  which files it will create or replace, require explicit confirmation, and back up the originals
  first. Since 2026-11-14 (user) it shows a summary of the answers, one per line, not the whole files;
  the full files (or a diff) only on request ("d"). Config writing belongs in that one isolated module only.

## The node it talks to (state on 2026-11-13)
- This machine IS the live KO4SSA node now; it replaced the TARPN pi (192.168.1.249), which is
  switched off. Same calls: node KO4SSA-2 (alias KO4SSA), BBS KO4SSA-1 (VBBB2), chat KO4SSA-9 (ZSSA09).
  Never put the pi and this machine on the air at the same time.
- linbpq 6.0.26.1, **32-bit build**, in ~/bpq (~/bpq/linbpq; the 64-bit build is ~/bpq/linbpq64, not
  used yet). Runs as the systemd service `linbpq` (as user `user`): `sudo systemctl restart linbpq`,
  logs in `journalctl -u linbpq` and ~/bpq/logs. Config: ~/bpq/bpq32.cfg (node), ~/bpq/linmail.cfg
  (BBS), ~/bpq/chatconfig.cfg (chat). It is live on RF and forwards mail to N4SD — don't change
  these configs or restart the node casually; ask the user first.
- pretty here runs as the service `prettybpq`: `sudo systemctl restart prettybpq`, log
  `journalctl -u prettybpq -f`, settings in ~/.config/prettybpq/.
- 64-bit check (2026-11-14, on a scratch copy with test ports and no TNC): linbpq64 read this node's
  data exactly like the live 32-bit node (54 messages with forwarding state, users, FWD settings,
  message bodies byte-identical, chat), and the 32-bit build read back a message linbpq64 wrote.
  Same DIRMES.SYS record size (308 bytes). Switching is just pointing ExecStart at linbpq64 (ask first).
- Ports (all on this machine): telnet 8010, FBB/BPQTermTCP 8011, web 7777 (stock pages in ~/bpq/HTML,
  WebMail at /WebMail, mail admin at /Mail). Web/telnet sysop login: user ko4ssa (password in
  bpq32.cfg USER= lines; never print or commit it).
- Radio: NinoTNC (FTDI FT231X, serial D30GPH6M) on USB, /dev/serial/by-id/usb-FTDI_FT231X_USB_UART_D30GPH6M-if00-port0,
  port 1 (point-to-point link to N4SD-2). Kept attached by ~/bpq-watch (service bpq-tnc-watch here,
  plus bpq-usb.sh on the NAS). Not part of this project.
- Partners: N4SD (BBS VBBBS:N4SD-11, reached with "C 1 N4SD-2|C VBBBS"), K4VBX (often off the air),
  N3MEL routes via N4SD.
- Temporary since 2026-11-13 (user's request): K4VBX's direct script "c 1 k4vbx-2" never connects from
  here (port 1 only reaches N4SD-2), so K4VBX forwarding is disabled (Enabled/Reverse off, To/At calls
  cleared) and N4SD's At calls gained K4VBX: mail @K4VBX goes via N4SD. Changed through Mail Mgmt
  (/Mail/FWD), not by editing the file. Original: ~/bpq/linmail.cfg.bak-2026-11-13. To undo, on the
  FWD page set K4VBX To=K4VBX, At=K4VBX, tick Enable Forwarding + Reverse; remove K4VBX from N4SD At.
  2026-11-14 (user's request): K4VBX's bulletin HRoutes (was USA.NOAM) cleared too, so no bulletins
  queue for K4VBX (backup ~/bpq/linmail.cfg.bak-2026-11-14). To undo, set it back to USA.NOAM.
- ~/bpq-tests/connect_test.py "CMD:secs" … logs in to the node over telnet and runs commands — handy
  for exploring the node/BBS/chat text interfaces.

## Machine
- `user` has passwordless sudo. 1 CPU, ~940 MB RAM: keep builds and services light.
- The router's DNS name `bpq` wrongly points to .239; use 192.168.1.229 or bpq.local.
- Give the user times in US Eastern.
- Node.js (v20, apt) is installed only for checking the web UI: run `node --check web/app.js`
  after every JS change, before telling the user to reload. pretty itself needs only Python 3.11+.
- Screenshots from the user land in ~/screenshots: the Samba guest share smb://bpq.local/screenshots
  (writable, files owned by user), or scp.

## Reference screenshots (2026-11-12)
The three "Screenshot 2026-11-12 at 8.07/8.08 PM.png" files in ~/screenshots show the TARPN Home app (V2.4) on the pi, http://192.168.1.249:8085: the Chat tab (log, chatters list, Join/Leave, needs a SWITCH toggle on first), the Node tab (raw node terminal) and the BBS tab (message table with Compose/Refresh/Kill/Reply/Forward/Print and a content pane). This is the old UI the new one should improve on.

## GitHub
- Private repo https://github.com/cbad536/prettybpq, remote `origin` = git@github-prettybpq:cbad536/prettybpq.git.
- Push access is a deploy key (~/.ssh/prettybpq_deploy, ssh alias github-prettybpq in ~/.ssh/config) with write
  access to this repo only. There is no gh CLI or account login on this machine, so no PRs/issues from here.
- Commit identity is set in this repo only: cbad536 <cbad536@users.noreply.github.com>.
- Never commit passwords (bpq32.cfg / linmail.cfg contents) or the deploy key.
