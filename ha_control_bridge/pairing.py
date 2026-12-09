"""Local, consent-gated export of the active connection. No remote pairing API.
The bundle is a bearer credential, not an expiring or one-time access token.
Only the local authenticated Supervisor Ingress may invoke the export.
"""
import json
import re
import secrets
import threading
import time
from urllib.parse import urlsplit
from bridge import BridgeError

LOCK=threading.Lock()
ACTIVE=None
NONCES={}
TTL=120
MAX_NONCES=32
PREFIX="HA-CONTROL-PAIR/1\n"
HOST=re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[0-9]{1,5})?\Z")
TOKEN=re.compile(r"[A-Za-z0-9_-]{43,128}\Z")

def panel_url(value):
    # Navigation only. Never fetch this destination or attach the bundle.
    if not isinstance(value,str) or not value or len(value)>512 or any(c.isspace() or ord(c)<32 or c=="\\" for c in value):return None
    try:
        u=urlsplit(value)
        if u.scheme!="https" or not u.hostname or not HOST.fullmatch(u.netloc) or "." not in u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ("","/") or u.port not in (None,443):return None
        return "https://"+u.netloc+"/"
    except ValueError:return None

def activate(settings):
    global ACTIVE
    with LOCK:
        ACTIVE=None;NONCES.clear()
        if not settings.get("enabled") or not isinstance(settings.get("host"),str) or not HOST.fullmatch(settings["host"]) or not isinstance(settings.get("token"),str) or not TOKEN.fullmatch(settings["token"]):
            return
        ACTIVE={"endpoint":"https://"+settings["host"]+"/mcp","token":settings["token"],"mode":settings["provider"],"read_scope":settings["read_scope"],"writes_enabled":settings["writes_enabled"] is True}

def deactivate():
    global ACTIVE
    with LOCK:
        ACTIVE=None;NONCES.clear()

def form(clock=time.monotonic):
    with LOCK:
        if ACTIVE is None:return None
        now=clock()
        for k in list(NONCES):
            if NONCES[k]<=now:del NONCES[k]
        while len(NONCES)>=MAX_NONCES:del NONCES[next(iter(NONCES))]
        nonce=secrets.token_urlsafe(32)
        NONCES[nonce]=now+TTL
        return {k:v for k,v in ACTIVE.items() if k!="token"}|{"nonce":nonce}

def export(fields,clock=time.monotonic):
    if not isinstance(fields,dict) or set(fields)!={"nonce","consent"} or fields.get("consent")!="yes" or not isinstance(fields.get("nonce"),str) or len(fields["nonce"])!=43:
        raise BridgeError("PAIRING_INVALID_FORM")
    with LOCK:
        expiry=NONCES.pop(fields["nonce"],None)
        if expiry is None or expiry<=clock() or ACTIVE is None:
            raise BridgeError("PAIRING_CONFIRMATION_EXPIRED")
        return PREFIX+json.dumps({"version":1,"endpoint":ACTIVE["endpoint"],"token":ACTIVE["token"]},separators=(",",":"))
