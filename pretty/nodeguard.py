"""Decide whether a line typed at the BPQ node prompt would change the node.

The Terminal window must never change BPQ's configuration or running settings, so sysop
commands that save, restart, reconfigure or set parameters are refused before they're sent.
Display forms of the same commands (no value given) still work.

BPQ matches abbreviations: a word matches the first command in its table that starts with it,
as long as the word is at least that command's minimum length. The table below is BPQ's own,
in its own order (read from linbpq 6.0.26), as (name, minimum length).
"""

COMMANDS = [
    ("SAVENODES", 8), ("TELRECONFIG", 4), ("SAVEMH", 6), ("REBOOT", 6), ("RIGRECONFIG", 8),
    ("RESTART", 7), ("RESTARTTNC", 10), ("POLLNODES", 8), ("SENDNODES", 8), ("SENDRIF", 7),
    ("EXTRESTART", 10), ("TXDELAY", 3), ("MAXFRAME", 3), ("RETRIES", 3), ("FRACK", 3),
    ("RESPTIME", 3), ("PPACLEN", 3), ("QUALITY", 3), ("PERSIST", 2), ("TXTAIL", 3),
    ("XMITOFF", 7), ("DIGIFLAG", 5), ("DIGIPORT", 5), ("MAXUSERS", 4), ("L3ONLY", 6),
    ("BBSALIAS", 4), ("INP3ONLY", 8), ("ALLOWINP3", 9), ("ENABLEINP3", 10), ("MONTOFILE", 9),
    ("VALIDCALLS", 5), ("WL2KSYSOP", 5), ("STOPPORT", 4), ("STARTPORT", 5), ("STOPCMS", 7),
    ("STARTCMS", 8), ("STOPROUTE", 9), ("STARTROUTE", 10), ("FINDBUFFS", 4), ("KISS", 4),
    ("LORA", 4), ("GETPORTCTEXT", 9), ("EXCLUDE", 4), ("FULLDUP", 4), ("SOFTDCD", 4),
    ("OBSINIT", 7), ("OBSMIN", 6), ("NODESINT", 8), ("L3TTL", 5), ("L4RETRIES", 5),
    ("L4TIMEOUT", 5), ("T3", 2), ("NODEIDLETIME", 8), ("LINKEDFLAG", 10), ("IDINTERVAL", 5),
    ("MINQUAL", 7), ("FULLCTEXT", 6), ("HIDENODES", 8), ("L4DELAY", 7), ("L4WINDOW", 6),
    ("BTINTERVAL", 5), ("DEBUGINP3", 8), ("RIFINTERVAL", 11), ("MAXHOPS", 7),
    ("PREFERINP3", 10), ("MAXRTT", 6), ("MAXTT", 6), ("PASSWORD", 8),
    ("CQ", 2), ("CONNECT", 1), ("NC", 2), ("BYE", 1), ("QUIT", 1), ("INFO", 1), ("HELP", 1),
    ("VERSION", 1), ("NODES", 1), ("LINKS", 1), ("LISTEN", 3), ("L4T1", 2), ("PORTS", 1),
    ("PACLEN", 3), ("IDLETIME", 4), ("ROUTES", 1), ("STATS", 1), ("USERS", 1), ("STREAMS", 6),
    ("RHP", 3), ("UNPROTO", 2), ("?", 1), ("DUMP", 4), ("MHU", 3), ("MHL", 3), ("MHV", 3),
    ("MHUV", 3), ("MHLV", 3), ("MHEARD", 1), ("APRS", 2), ("ATTACH", 1), ("RADIO", 3),
    ("AXRESOLVER", 3), ("AXMHEARD", 3), ("TELSTATUS", 3), ("NRR", 1), ("NPING", 1),
    ("PING", 2), ("AGWSTATUS", 3), ("ARP", 3), ("NAT", 3), ("IPROUTE", 3), ("UZ7HO", 5),
    ("QTSM", 4),
]

# Always refused: they save, restart, reconfigure, poke hardware or elevate to sysop.
ALWAYS = {"SAVENODES", "TELRECONFIG", "SAVEMH", "REBOOT", "RIGRECONFIG", "RESTART",
          "RESTARTTNC", "POLLNODES", "SENDNODES", "SENDRIF", "EXTRESTART", "MONTOFILE",
          "WL2KSYSOP", "STOPPORT", "STARTPORT", "STOPCMS", "STARTCMS", "STOPROUTE",
          "STARTROUTE", "FINDBUFFS", "KISS", "LORA", "GETPORTCTEXT", "DEBUGINP3", "PASSWORD",
          "DUMP"}
# Per-port parameters: "TXDELAY 1" shows it, "TXDELAY 1 50" sets it.
PORT_PARAMS = {"TXDELAY", "MAXFRAME", "RETRIES", "FRACK", "RESPTIME", "PPACLEN", "QUALITY",
               "PERSIST", "TXTAIL", "XMITOFF", "DIGIFLAG", "DIGIPORT", "MAXUSERS", "L3ONLY",
               "BBSALIAS", "INP3ONLY", "ALLOWINP3", "ENABLEINP3", "FULLDUP", "SOFTDCD",
               "VALIDCALLS", "RADIO", "UZ7HO", "QTSM"}
# Node-wide parameters: bare word shows it, any value sets it.
NODE_PARAMS = {"EXCLUDE", "OBSINIT", "OBSMIN", "NODESINT", "L3TTL", "L4RETRIES", "L4TIMEOUT",
               "T3", "NODEIDLETIME", "LINKEDFLAG", "IDINTERVAL", "MINQUAL", "FULLCTEXT",
               "HIDENODES", "L4DELAY", "L4WINDOW", "BTINTERVAL", "RIFINTERVAL", "MAXHOPS",
               "PREFERINP3", "MAXRTT", "MAXTT"}


def resolve(word: str) -> str | None:
    word = word.upper()
    for name, minlen in COMMANDS:
        if len(word) >= minlen and name.startswith(word):
            return name
    return None


def refuse(line: str) -> str | None:
    """Return why `line` must not be sent to the node prompt, or None if it's fine."""
    words = line.split()
    if not words:
        return None
    cmd, args = resolve(words[0]), words[1:]
    if cmd is None:
        return None
    why = None
    if cmd in ALWAYS:
        why = {"PASSWORD": "it's for gaining sysop access",
               "KISS": "it sends raw commands to a TNC", "LORA": "it sends raw commands to a radio",
               "DUMP": "it's a sysop memory diagnostic", "FINDBUFFS": "it's a sysop diagnostic",
               "WL2KSYSOP": "it updates the station's Winlink record",
               }.get(cmd, "it saves, restarts or reconfigures the node")
    elif cmd in PORT_PARAMS and len(args) >= 2:
        why = "it changes a port setting"
    elif cmd in NODE_PARAMS and args:
        why = "it changes a node setting"
    elif cmd == "ROUTES" and len(args) >= 2:
        why = "it changes a route"
    elif cmd == "NODES" and args and args[0].upper() in ("ADD", "DEL", "DELETE"):
        why = "it changes the nodes table"
    if why:
        return f"Not sent: {cmd} — {why}. pretty's Terminal never changes BPQ settings."
    return None
