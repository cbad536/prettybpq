"""pretty's own settings. Nothing station-specific is hardcoded: it all comes from these files.

config.toml  - station settings (callsign, where BPQ is, ports). Safe to share.
secrets.json - the BPQ login and the UI password hash. Mode 600, never committed, never sent
               to the browser or logged.
"""
import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DIR = Path(os.environ.get("PRETTYBPQ_HOME", "~/.config/prettybpq")).expanduser()


@dataclass
class Config:
    callsign: str = ""                 # your station callsign, e.g. N0CALL (no SSID)
    bpq_host: str = "127.0.0.1"        # machine running linbpq
    telnet_port: int = 8010            # bpq32.cfg TCPPORT
    fbb_port: int = 8011               # bpq32.cfg FBBPORT (the radio monitor uses it)
    http_port: int = 7777              # bpq32.cfg HTTPPORT
    chat_command: str = "CHAT"         # node command that enters chat (APPLICATION name)
    bbs_command: str = "BBS"           # node command that enters the BBS
    listen_host: str = "0.0.0.0"       # where pretty's web UI listens
    listen_port: int = 8090
    monitor_minutes: int = 30          # Monitor keeps this many minutes (at least 300 lines)
    dir: Path = field(default=DEFAULT_DIR)

    @property
    def secrets_path(self) -> Path:
        return self.dir / "secrets.json"

    @property
    def state_dir(self) -> Path:
        """pretty's own working files (e.g. the monitor history); never BPQ's."""
        return self.dir / "state"


def load_config(directory: Path = DEFAULT_DIR) -> Config:
    cfg = Config(dir=directory)
    path = directory / "config.toml"
    if path.exists():
        data = tomllib.loads(path.read_text())
        for key, value in data.items():
            if key in Config.__dataclass_fields__ and key != "dir":
                setattr(cfg, key, value)
    cfg.callsign = cfg.callsign.strip().upper()
    return cfg


def write_config(cfg: Config) -> None:
    cfg.dir.mkdir(parents=True, exist_ok=True)
    lines = ["# prettybpq settings\n"]
    for key in Config.__dataclass_fields__:
        if key == "dir":
            continue
        value = getattr(cfg, key)
        lines.append(f"{key} = {json.dumps(value)}\n")
    (cfg.dir / "config.toml").write_text("".join(lines))


class Secrets:
    """bpq_user / bpq_password: the BPQ login pretty uses for telnet, WebMail and /Mail.
    ui_password: scrypt hash of the password for pretty's own web UI."""

    def __init__(self, path: Path):
        self.path = path
        self.data = {}
        if path.exists():
            self.data = json.loads(path.read_text())

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        self.data[key] = value

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.data, f, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def __repr__(self):  # never leak contents into logs or tracebacks
        return f"<Secrets {self.path} keys={sorted(self.data)}>"
