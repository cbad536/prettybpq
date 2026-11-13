# bpq-ui

A prettier web UI for the BPQ node on this machine (hostname bpq, 192.168.1.229).

## Goals (from the user, 2026-11-12)
- An HTML chat window (BPQ chat).
- BBS access (read, write and send mail) from the browser.

## Facts
- linbpq 6.0.26.1 (64-bit, newest as of 2026-11-12) is in ~/bpq with its stock web pages in ~/bpq/HTML. It is not configured or running yet; there is no bpq32.cfg.
- The reference node is the TARPN pi (192.168.1.249, linbpq 6.0.21.40, ~/bpq/bpq32.cfg). Read it, never change it unless the user says so.
- `user` has passwordless sudo here. 1 CPU, ~940 MB RAM: keep builds and services light.
- Give the user times in US Eastern.
- Screenshots from the user land in ~/screenshots: the Samba guest share smb://bpq.local/screenshots (writable, files owned by user), or scp.

## Reference screenshots (2026-11-12)
The three "Screenshot 2026-11-12 at 8.07/8.08 PM.png" files in ~/screenshots show the TARPN Home app (V2.4) on the pi, http://192.168.1.249:8085: the Chat tab (log, chatters list, Join/Leave, needs a SWITCH toggle on first), the Node tab (raw node terminal) and the BBS tab (message table with Compose/Refresh/Kill/Reply/Forward/Print and a content pane). This is the old UI the new one should improve on.
