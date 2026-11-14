#!/bin/sh
# Install prettybpq on a machine that already runs linbpq.
#   git clone https://github.com/cbad536/prettybpq.git ~/prettybpq && cd ~/prettybpq && ./install.sh
# Reads bpq32.cfg (read-only) for your callsign, ports and BPQ login, stores pretty's settings in
# ~/.config/prettybpq, and (if you agree) installs a systemd service so pretty starts at boot.
# It never changes any BPQ file. Run it again after `git pull` to update; your settings are kept.
set -e
cd "$(dirname "$0")"
DIR=$(pwd)

if [ "$(id -u)" = 0 ]; then
    echo "Run install.sh as your normal user, not with sudo (it asks for sudo when it needs it)."
    exit 1
fi
PY=$(command -v python3 || true)
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "prettybpq needs Python 3.11 or newer (Debian 12 / Raspberry Pi OS bookworm or later)."
    exit 1
fi

# 1. pretty's settings, read from your BPQ setup.
"$PY" -m pretty setup "$@" </dev/tty

# 2. Check that pretty can log in to BPQ.
"$PY" -m pretty check || echo "(Fix the BPQ login with: $PY -m pretty setup)"

PORT=$("$PY" -c 'from pretty.config import load_config; print(load_config().listen_port)')
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
[ -n "$IP" ] || IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src") print $(i+1)}')
URL="http://${IP:-$(hostname)}:$PORT/"
show_url() {
    echo
    echo "Open pretty in your browser (copy this into the address bar):"
    echo
    echo "    $URL"
    echo
}

# 3. Start pretty at boot (systemd).
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
    printf "\nInstall the prettybpq service so pretty starts at boot? (needs sudo) [Y/n]: "
    read -r ans </dev/tty || ans=n
    case "$ans" in
    [nN]*) ;;
    *)
        tmp=$(mktemp)
        sed -e "s|@USER@|$(id -un)|" -e "s|@DIR@|$DIR|" -e "s|@PYTHON@|$PY|" \
            contrib/prettybpq.service >"$tmp"
        sudo install -m 644 "$tmp" /etc/systemd/system/prettybpq.service
        rm -f "$tmp"
        sudo systemctl daemon-reload
        sudo systemctl enable prettybpq >/dev/null 2>&1
        sudo systemctl restart prettybpq
        echo "Service installed and started. Log: journalctl -u prettybpq -f"
        show_url
        exit 0
        ;;
    esac
fi
echo
echo "To run pretty now: cd $DIR && $PY -m pretty"
show_url
