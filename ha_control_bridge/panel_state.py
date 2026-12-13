"""Local-only diagnostic settings. No credentials; no Supervisor option writes.

Optional, explicit sharing uses the already authenticated Bridge status route.
The local store is separate from connection options and is not reset on update.
"""
import json
import os
import re
import secrets
import stat
import tempfile
import threading
import time
from pathlib import Path
from bridge import BridgeError

ROOT=Path("/data/ha-control-panel")
FILE="diagnostics.json"
FIELDS={"sensor":"sensor","supply":"sensor","returnSensor":"sensor","thermostat":"climate","secondThermostat":"climate"}
LOCK=threading.RLock()
NONCES={}
TTL=300
MAX_NONCES=32

def initialize(uid,gid,root=ROOT):
    try:
        root.mkdir(mode=0o700)
        os.chown(root,uid,gid,follow_symlinks=False)
    except FileExistsError:pass
    st=root.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=uid or st.st_gid!=gid or stat.S_IMODE(st.st_mode)!=0o700:
        raise BridgeError("PANEL_STORE_UNSAFE")

def check_root(root):
    try:st=root.lstat()
    except OSError:raise BridgeError("PANEL_STORE_UNAVAILABLE") from None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700:
        raise BridgeError("PANEL_STORE_UNSAFE")

def normalize(entities):
    if not isinstance(entities,dict) or set(entities)-set(FIELDS):raise BridgeError("DIAGNOSTIC_INVALID")
    out={}
    for key,value in entities.items():
        if not isinstance(value,str):raise BridgeError("DIAGNOSTIC_INVALID")
        value=value.strip()
        if not value:continue
        if not re.fullmatch(FIELDS[key]+r"\.[a-z0-9_]{1,150}",value):raise BridgeError("DIAGNOSTIC_INVALID")
        out[key]=value
    return out

def validate(data):
    if not isinstance(data,dict) or set(data)!={"revision","entities","share"} or type(data["revision"]) is not int or not 1<=data["revision"]<=2**53-1 or type(data["share"]) is not bool:
        raise BridgeError("PANEL_STORE_INVALID")
    return {"revision":data["revision"],"entities":normalize(data["entities"]),"share":data["share"]}

def load(root=ROOT):
    with LOCK:
        check_root(root)
        try:
            fd=os.open(root/FILE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        except FileNotFoundError:return {"revision":0,"entities":{},"share":False}
        except OSError:raise BridgeError("PANEL_STORE_UNSAFE") from None
        try:
            with os.fdopen(fd,"rb") as f:
                st=os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1:raise BridgeError("PANEL_STORE_UNSAFE")
                raw=f.read(4097)
                if len(raw)>4096:raise BridgeError("PANEL_STORE_INVALID")
                return validate(json.loads(raw))
        except (ValueError,TypeError,OSError):raise BridgeError("PANEL_STORE_INVALID") from None

def atomic_save(data,root):
    check_root(root)
    path=None
    try:
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=root,prefix=".diagnostics-",delete=False) as f:
            path=Path(f.name)
            os.fchmod(f.fileno(),0o600)
            json.dump(validate(data),f,separators=(",",":"),allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path,root/FILE)
        d=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(d)
        finally:os.close(d)
        if load(root)!=data:raise BridgeError("PANEL_SAVE_UNVERIFIED")
    except OSError:raise BridgeError("PANEL_SAVE_UNVERIFIED") from None
    finally:
        if path is not None:
            try:path.unlink(missing_ok=True)
            except OSError:pass

def form(root=ROOT,clock=time.monotonic):
    with LOCK:
        state=load(root)
        now=clock()
        for key in list(NONCES):
            if NONCES[key][0]<=now:del NONCES[key]
        while len(NONCES)>=MAX_NONCES:del NONCES[next(iter(NONCES))]
        nonce=secrets.token_urlsafe(32)
        NONCES[nonce]=(now+TTL,state["revision"])
        return {**state,"nonce":nonce}

def save(fields,root=ROOT,clock=time.monotonic):
    required={"nonce","consent",*FIELDS}
    if not isinstance(fields,dict) or not required<=set(fields)<=required|{"share"} or any(not isinstance(v,str) for v in fields.values()) or fields["consent"]!="yes" or len(fields["nonce"])!=43 or ("share" in fields and fields["share"]!="on"):
        raise BridgeError("DIAGNOSTIC_INVALID_FORM")
    with LOCK:
        grant=NONCES.pop(fields["nonce"],None)
        if grant is None or grant[0]<=clock():raise BridgeError("DIAGNOSTIC_CONFIRMATION_EXPIRED")
        old=load(root)
        if old["revision"]!=grant[1]:raise BridgeError("SETTINGS_CONFLICT")
        new={"revision":old["revision"]+1,"entities":normalize({k:fields[k] for k in FIELDS}),"share":fields.get("share")=="on"}
        atomic_save(new,root)
        NONCES.clear()
        return new

def shared(settings,root=ROOT):
    # No extra public MCP tool, no write API. Only share with an authenticated
    # full-read Bridge peer after local opt-in. Failure does not break status.
    try:state=load(root)
    except BridgeError:return {"status":"unavailable"} if settings.get("extended_read") and settings.get("read_scope")=="all" else None
    if not state["revision"]:return None
    if not state["share"] or not settings.get("extended_read") or settings.get("read_scope")!="all":return {"status":"local_only"}
    return {"status":"configured","revision":state["revision"],"entities":state["entities"]}

def probe(entities,reader):
    rows=[]
    for field in FIELDS:
        entity=entities.get(field)
        row={"field":field,"entity_id":entity,"status":"not_configured"}
        if entity:
            try:
                value=reader(entity)
                row["status"]="passed" if value.get("entity_id")==entity and isinstance(value.get("state"),str) and value["state"] not in ("unknown","unavailable","") else "failed"
            except BridgeError:row["status"]="failed"
        rows.append(row)
    return rows
