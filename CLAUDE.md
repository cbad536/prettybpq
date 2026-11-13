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
