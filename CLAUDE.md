# prettybpq

A prettier web UI for a linbpq (BPQ) node. Details of the station it is developed on (calls, addresses,
paths, partners, services) are in CLAUDE.local.md, which is gitignored: keep them out of the repo.

## Goals
- An HTML chat window (BPQ chat).
- BBS access (read, write and send mail) from the browser.
- A Monitor tab (2026-11-15): every frame BPQ sends or hears on its radio ports. pretty/monitor.py
  logs in on BPQ's FBB port as BPQTermTCP (TelnetV6.c DataSocket_ReadFBB) and sends only the
  monitor-control line; read-only. The telnet port (TCPPORT) doesn't offer monitoring. It runs
  whenever pretty runs and keeps, in memory only, the last monitor_minutes (config.toml, default 30)
  or 300 lines, whichever is more (issue #23). Chat history (500 lines)
  is saved in pretty's state folder (state/chat.json) so it survives a restart.
- Easy to add on top of an already configured BPQ: a short series of terminal commands
  (clone, cd, ./install.sh; see README.md) downloads pretty, puts the files in place, reads bpq32.cfg
  (read-only) for the callsign, ports and the BPQ login, and installs the systemd service.
- install.sh menu, two options: 1) BPQ already configured and operating: add pretty; asks callsign,
  BPQ password, pretty password, http and telnet ports (suggested from bpq32.cfg, read-only); BPQ
  config NOT modified. 2) Quick start (recommended for a new station): installs BPQ (linbpq for the
  CPU, linbpq service) + pretty and writes simple configs (pretty/quickstart.py): callsign, name,
  location, grid square (LOCATOR), passwords, neighbor call (no SSID = -2) and its BBS command, TNC; all mail forwarded to
  the neighbor, chat linked to NEIGHBOR-9.
  Test it only in scratch folders with other ports (BPQ_DIR, BPQ_PORTS, RADIO_DEVICE=a fake path,
  PRETTYBPQ_HOME); never with a real TNC or a live node's dir/service.

## Design rules
- Publishable: other stations will install it with their own callsign and settings. Nothing
  station-specific (callsigns, ports, paths, passwords) is hardcoded; it all comes from pretty's own
  config. Examples in code and docs use example calls (N0CALL, W1AW), never the dev station's or its neighbors'.
- Never modify BPQ code, and never do anything that could crash or destabilise BPQ.
- Talk to BPQ only through its own interfaces: the web/HTTP pages, telnet and the FBB port (monitor
  only). The one exception is
  `pretty setup` (pretty/bpqcfg.py), which reads bpq32.cfg, chatconfig.cfg and linmail.cfg,
  read-only, to fill in pretty's settings.
- pretty is hands-off: it never changes BPQ config files or node settings on its own. The chat,
  terminal, message and BBS windows don't write config. But anything the user types by hand
  (e.g. in the Terminal: REBOOT, TXDELAY 1 50, ...) is sent as-is, unfiltered: it's their node,
  and they may change or even break it.
- BPQ is the single source of truth for station info (chat name/QTH, BBS user details, ...): pretty
  reads it from BPQ (e.g. chat /U) and doesn't keep its own copy, so the two always agree.
- Pretty stores the station's BPQ login (callsign + password) so it can log in to WebMail (send mail),
  the mail admin pages (/Mail) and telnet (terminal). It lives in pretty's own secrets file outside the
  repo, mode 600, gitignored. It is used server-side only: never sent to the browser, never logged,
  never shown in the UI after entry. Pretty's own web UI needs its own login so the stored BPQ
  credentials aren't usable by anyone who can reach the page.
- The single exception is a **Quickstart** feature for setting up a new station, which writes BPQ config
  files (bpq32.cfg, linmail.cfg, chatconfig.cfg, and STUsers.txt: chat's user list, with the
  station's echo on). It must say very clearly, before anything is written,
  which files it will create or replace, require explicit confirmation, and back up the originals
  first. It shows a summary of the answers, one per line, not the whole files; the full files (or a
  diff) only on request ("d"). Config writing belongs in that one isolated module only.

## Development
- pretty needs only Python 3.11+. Run `node --check web/app.js` after every JS change.
- Never commit passwords, BPQ config file contents, keys, or details of the dev station.
