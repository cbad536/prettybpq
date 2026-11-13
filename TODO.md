# To do

- Add a generic systemd unit for pretty to the repo (e.g. `contrib/prettybpq.service`), with no
  station-specific user or paths, so other stations can run pretty at boot. This dev machine's
  unit is `/etc/systemd/system/prettybpq.service` (installed 2026-11-13).
- Note the `prettybpq` service in CLAUDE.md: `sudo systemctl restart prettybpq`, log
  `journalctl -u prettybpq -f`, settings in `~/.config/prettybpq/`.
