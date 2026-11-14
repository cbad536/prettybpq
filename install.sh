#!/bin/sh
# prettybpq installer.
#   git clone https://github.com/cbad536/prettybpq.git ~/prettybpq && cd ~/prettybpq && ./install.sh
#
# Asks what you want:
#   1) Add pretty to the BPQ already on this machine. Reads bpq32.cfg (read-only) for your callsign,
#      ports and BPQ login. Never changes any BPQ file.
#   2) Install BPQ (linbpq) and pretty. You configure BPQ yourself, then run this again and pick 1.
#   3) Install BPQ and pretty, and do a basic setup: asks your callsign, the BPQ and pretty
#      passwords and your neighbor's callsign, and writes bpq32.cfg, linmail.cfg and chatconfig.cfg
#      (shown as a diff first, backed up, only after you type yes) with mail forwarding to the
#      neighbor's BBS over radio port 1.
# Run it again after `git pull` to update; your settings are kept.
set -e
cd "$(dirname "$0")"
DIR=$(pwd)
BPQ_DIR=${BPQ_DIR:-$HOME/bpq}     # where BPQ is (or goes). Also: BPQ_PORTS=telnet,fbb,web
                                  # RADIO_DEVICE=/dev/..., PRETTYBPQ_HOME=pretty's settings folder
BPQ_URL=https://www.cantab.net/users/john.wiseman/Downloads

if [ "$(id -u)" = 0 ]; then
    echo "Run install.sh as your normal user, not with sudo (it asks for sudo when it needs it)."
    exit 1
fi
PY=$(command -v python3 || true)
if [ -z "$PY" ] || ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
    echo "prettybpq needs Python 3.11 or newer (Debian 12 / Raspberry Pi OS bookworm or later)."
    exit 1
fi
HAVE_SYSTEMD=
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then HAVE_SYSTEMD=1; fi

yesno() {   # yesno "question" -> 0 for yes (the default), 1 for no
    printf "%s [Y/n]: " "$1"
    read -r ans </dev/tty || ans=n
    case "$ans" in [nN]*) return 1 ;; *) return 0 ;; esac
}

show_url() {
    PORT=$("$PY" -c 'from pretty.config import load_config; print(load_config().listen_port)')
    IP=$(hostname -I 2>/dev/null | awk '{print $1}')
    [ -n "$IP" ] || IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src") print $(i+1)}')
    echo
    echo "Open pretty in your browser (copy this into the address bar):"
    echo
    echo "    http://${IP:-$(hostname)}:$PORT/"
    echo
}

install_bpq() {
    # The linbpq build for this CPU, from G8BPQ's download page, into $BPQ_DIR.
    case "$(uname -m)" in
    x86_64) build=linbpq64 ;;
    i?86) build=linbpq ;;
    aarch64 | arm64) build=pilinbpq64 ;;
    armv6* | armv7* | armhf) build=pilinbpq ;;
    *) echo "No linbpq build for this CPU ($(uname -m)). See $BPQ_URL"; exit 1 ;;
    esac
    mkdir -p "$BPQ_DIR"
    if [ -x "$BPQ_DIR/linbpq" ]; then
        echo "Keeping the linbpq already in $BPQ_DIR."
    else
        echo "Downloading $build from $BPQ_URL ..."
        curl -fL --progress-bar -o "$BPQ_DIR/linbpq.part" "$BPQ_URL/$build"
        chmod +x "$BPQ_DIR/linbpq.part"
        mv "$BPQ_DIR/linbpq.part" "$BPQ_DIR/linbpq"
        echo "Installed $BPQ_DIR/linbpq"
    fi
    missing=$(ldd "$BPQ_DIR/linbpq" 2>/dev/null | awk '/not found/ {print $1}')
    if [ -n "$missing" ]; then
        echo "linbpq needs these libraries, which are missing: $missing"
        echo "Install them with apt (e.g. sudo apt install libcap2 libdbus-1-3 zlib1g), then run this again."
        exit 1
    fi
    if ! id -nG | tr ' ' '\n' | grep -qx dialout; then
        echo "Adding $(id -un) to the dialout group so BPQ can open the TNC's serial port (sudo)."
        sudo usermod -aG dialout "$(id -un)"
    fi
    if [ -n "$HAVE_SYSTEMD" ]; then
        if service_is_ours; then
            echo "Keeping the existing linbpq service."
        elif [ -e /etc/systemd/system/linbpq.service ]; then
            echo "There is already a linbpq service for a BPQ in another folder; leaving it alone."
        else
            tmp=$(mktemp)
            sed -e "s|@USER@|$(id -un)|" -e "s|@DIR@|$BPQ_DIR|g" contrib/linbpq.service >"$tmp"
            sudo install -m 644 "$tmp" /etc/systemd/system/linbpq.service
            rm -f "$tmp"
            sudo systemctl daemon-reload
            sudo systemctl enable linbpq >/dev/null 2>&1
            echo "Installed the linbpq service (starts at boot once $BPQ_DIR/bpq32.cfg exists)."
        fi
    fi
}

start_bpq() {
    if service_is_ours; then
        echo "Starting BPQ ..."
        sudo systemctl restart linbpq
    else
        echo "Starting BPQ (no systemd service; it stops when you log out) ..."
        (cd "$BPQ_DIR" && setsid ./linbpq </dev/null >"$BPQ_DIR/linbpq.out" 2>&1 &)
    fi
    "$PY" - <<'PYEOF' || echo "BPQ's telnet port isn't answering yet."
import socket, sys, time
from pretty.config import load_config
port = load_config().telnet_port
for _ in range(30):                      # wait up to 30 s for BPQ's telnet port
    try:
        socket.create_connection(("127.0.0.1", port), 1).close()
        sys.exit(0)
    except OSError:
        time.sleep(1)
sys.exit(1)
PYEOF
}

install_pretty_service() {
    if [ -z "$HAVE_SYSTEMD" ]; then
        echo; echo "To run pretty: cd $DIR && $PY -m pretty"; show_url; return
    fi
    echo
    if yesno "Install the prettybpq service so pretty starts at boot? (needs sudo)"; then
        tmp=$(mktemp)
        sed -e "s|@USER@|$(id -un)|" -e "s|@DIR@|$DIR|" -e "s|@PYTHON@|$PY|" \
            contrib/prettybpq.service >"$tmp"
        sudo install -m 644 "$tmp" /etc/systemd/system/prettybpq.service
        rm -f "$tmp"
        sudo systemctl daemon-reload
        sudo systemctl enable prettybpq >/dev/null 2>&1
        sudo systemctl restart prettybpq
        echo "pretty service installed and started. Log: journalctl -u prettybpq -f"
    else
        echo "To run pretty: cd $DIR && $PY -m pretty"
    fi
    show_url
}

bpq_running() {   # is a linbpq running from $BPQ_DIR?
    for p in $(pgrep linbpq 2>/dev/null); do
        [ "$(readlink -f "/proc/$p/cwd" 2>/dev/null)" = "$(readlink -f "$BPQ_DIR")" ] && return 0
    done
    return 1
}

service_is_ours() {   # does the linbpq service run the BPQ in $BPQ_DIR?
    [ -n "$HAVE_SYSTEMD" ] && [ -e /etc/systemd/system/linbpq.service ] &&
        [ "$(systemctl show -p WorkingDirectory --value linbpq 2>/dev/null)" = "$BPQ_DIR" ]
}

# ---- what to do ---------------------------------------------------------------------------
FOUND=$("$PY" -c 'from pretty.bpqcfg import find_bpq32_cfg; p = find_bpq32_cfg(); print(p or "")')
echo
echo "prettybpq installer"
echo
if [ -n "$FOUND" ]; then
    echo "  1) Add pretty to the BPQ already on this machine   (found $FOUND)"
    DEFAULT=1
else
    echo "  1) Add pretty to the BPQ already on this machine   (no bpq32.cfg found)"
    DEFAULT=3
fi
echo "  2) Install BPQ and pretty (you configure BPQ yourself)"
echo "  3) Install BPQ and pretty, and do a basic setup: your callsign, the BPQ and pretty"
echo "     passwords, your neighbor's callsign, and mail forwarding to the neighbor's BBS"
echo
printf "Choose 1, 2 or 3 [%s]: " "$DEFAULT"
read -r CHOICE </dev/tty || CHOICE=
CHOICE=${CHOICE:-$DEFAULT}

case "$CHOICE" in
1)
    "$PY" -m pretty setup "$@" </dev/tty
    "$PY" -m pretty check || echo "(Fix the BPQ login with: $PY -m pretty setup)"
    install_pretty_service
    ;;
2)
    install_bpq
    echo
    echo "BPQ is installed in $BPQ_DIR but not configured yet. Write $BPQ_DIR/bpq32.cfg"
    echo "(or run ./install.sh again and choose 3), start it with: sudo systemctl start linbpq"
    echo "Then run ./install.sh again and choose 1 to set up pretty."
    ;;
3)
    if bpq_running; then
        echo "BPQ is running. Stop it first (sudo systemctl stop linbpq), then run this again:"
        echo "BPQ rewrites its files while it runs, so the new setup can't be written safely."
        exit 1
    fi
    install_bpq
    "$PY" -m pretty quickstart --bpq-dir "$BPQ_DIR" ${BPQ_PORTS:+--bpq-ports "$BPQ_PORTS"} \
        ${RADIO_DEVICE:+--radio-device "$RADIO_DEVICE"} </dev/tty || exit 1
    start_bpq
    "$PY" -m pretty check || echo "(BPQ log: journalctl -u linbpq, or $BPQ_DIR/linbpq.out)"
    install_pretty_service
    ;;
*)
    echo "Nothing done."
    exit 1
    ;;
esac
