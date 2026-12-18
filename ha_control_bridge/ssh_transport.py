"""Pinned local SSH connection to the official Terminal & SSH app.

No user-provided hostname, port, command, proxy, shell text or credential.
Only an owner-confirmed fingerprint can install a pin; never TOFU.
"""
import base64
import hashlib
import hmac
import os
import re
import secrets
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from bridge import BridgeError
import ssh_identity as identity

HOST="core-ssh"
PORT=22
USERNAME="root"
SSH="/usr/bin/ssh"
KEYSCAN="/usr/bin/ssh-keyscan"
PIN_NAME="known_hosts"
NONCES={}
LAST_TEST=None
FINGERPRINT=re.compile(r"SHA256:[A-Za-z0-9+/]{43}\Z")

def _fail(code):
    raise BridgeError(code)

def _public_blob(words):
    if len(words)!=3 or words[0]!=HOST or words[1]!="ssh-ed25519" or not re.fullmatch(r"[A-Za-z0-9+/]{68}",words[2]):
        _fail("SSH_HOST_KEY_INVALID")
    try:blob=base64.b64decode(words[2],validate=True)
    except ValueError:_fail("SSH_HOST_KEY_INVALID")
    if len(blob)!=51 or blob[:19]!=b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20":
        _fail("SSH_HOST_KEY_INVALID")
    return " ".join(words)+"\n","SHA256:"+base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")

def parse_scan(raw):
    if not isinstance(raw,bytes) or not 1<=len(raw)<=4096:_fail("SSH_HOST_KEY_INVALID")
    try:
        lines=[line.strip() for line in raw.decode("ascii").splitlines() if line.strip() and not line.startswith("#")]
    except UnicodeError:_fail("SSH_HOST_KEY_INVALID")
    if len(lines)!=1:_fail("SSH_HOST_KEY_INVALID")
    return _public_blob(lines[0].split())

def _read_pin():
    identity._directory()
    path=identity.ROOT/PIN_NAME
    try:
        meta=path.lstat()
    except FileNotFoundError:return None
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid!=os.getuid() or stat.S_IMODE(meta.st_mode)!=0o600 or meta.st_nlink!=1 or not 1<=meta.st_size<=4096:
        _fail("SSH_PIN_STORE_UNSAFE")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as stream:
        actual=os.fstat(stream.fileno())
        if (actual.st_dev,actual.st_ino)!=(meta.st_dev,meta.st_ino):_fail("SSH_PIN_STORE_UNSAFE")
        return parse_scan(stream.read(4097))

def _sync_directory():
    fd=os.open(identity.ROOT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def _new_nonce(action):
    now=time.monotonic()
    for key in list(NONCES):
        if NONCES[key][1]<=now:del NONCES[key]
    while len(NONCES)>=32:del NONCES[next(iter(NONCES))]
    token=secrets.token_urlsafe(32);NONCES[token]=(action,now+300)
    return token

def _consume(nonce,action):
    item=NONCES.pop(nonce,None)
    if not item or item[0]!=action or item[1]<=time.monotonic():_fail("SSH_CONFIRMATION_EXPIRED")
    NONCES.clear()

def _pin(expected):
    if not isinstance(expected,str) or not FINGERPRINT.fullmatch(expected):_fail("SSH_HOST_FINGERPRINT_INVALID")
    if _read_pin() is not None:_fail("SSH_HOST_ALREADY_PINNED")
    if identity._state() is None:_fail("SSH_IDENTITY_REQUIRED")
    try:
        result=subprocess.run([KEYSCAN,"-T","4","-t","ed25519","-p",str(PORT),HOST],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=8,check=True)
    except (OSError,subprocess.SubprocessError):_fail("SSH_SERVER_UNREACHABLE")
    line,actual=parse_scan(result.stdout)
    if not hmac.compare_digest(expected,actual):_fail("SSH_HOST_FINGERPRINT_MISMATCH")
    fd,name=tempfile.mkstemp(prefix=".pin-",dir=identity.ROOT)
    try:
        with os.fdopen(fd,"wb") as stream:
            stream.write(line.encode("ascii"));stream.flush();os.fsync(stream.fileno())
        os.link(name,identity.ROOT/PIN_NAME,follow_symlinks=False)
        os.unlink(name);_sync_directory()
    finally:
        try:os.unlink(name)
        except FileNotFoundError:pass

def _args():
    # Ignore ambient SSH configs, agents and global trust stores. No TOFU.
    path=identity.ROOT/identity.KEY_NAME
    identity._key_meta(path)
    if _read_pin() is None:_fail("SSH_HOST_NOT_PINNED")
    options={
        "BatchMode":"yes","StrictHostKeyChecking":"yes","UserKnownHostsFile":str(identity.ROOT/PIN_NAME),
        "GlobalKnownHostsFile":"/dev/null","HostKeyAlgorithms":"ssh-ed25519","UpdateHostKeys":"no",
        "IdentitiesOnly":"yes","IdentityAgent":"none","PasswordAuthentication":"no",
        "KbdInteractiveAuthentication":"no","PreferredAuthentications":"publickey","NumberOfPasswordPrompts":"0",
        "ClearAllForwardings":"yes","ForwardAgent":"no","ForwardX11":"no","PermitLocalCommand":"no",
        "ProxyCommand":"none","ProxyJump":"none","ConnectTimeout":"5","ConnectionAttempts":"1","ControlMaster":"no","ControlPath":"none"
    }
    args=[SSH,"-F","/dev/null","-T","-p",str(PORT),"-i",str(path)]
    for k,v in options.items():args.extend(["-o",k+"="+v])
    return args+["--",USERNAME+"@"+HOST]

def _probe():
    global LAST_TEST
    LAST_TEST=None
    pin=_read_pin()
    key=identity._state()
    if not pin or not key:_fail("SSH_CONNECTION_NOT_CONFIGURED")
    try:
        result=subprocess.run(_args()+["true"],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=12,check=False)
        status="authenticated" if result.returncode==0 else "failed"
    except (OSError,subprocess.SubprocessError):status="failed"
    LAST_TEST={"status":status,"host_fingerprint":pin[1],"identity_fingerprint":key["fingerprint"],"checked_at":datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return dict(LAST_TEST)

def view():
    with identity.LOCK:
        try:
            if identity._state() is None:return {"status":"identity_required"}
            pin=_read_pin()
            if pin is None:return {"status":"not_pinned","pin_nonce":_new_nonce("pin")}
            key=identity._state()
            last=LAST_TEST
            if last and (last["host_fingerprint"]!=pin[1] or last["identity_fingerprint"]!=key["fingerprint"]):last=None
            return {"status":"pinned","host_fingerprint":pin[1],"last_test":dict(last) if last else None,
                    "test_nonce":_new_nonce("test"),"forget_nonce":_new_nonce("forget")}
        except (OSError,ValueError,subprocess.SubprocessError,BridgeError):
            return {"status":"unavailable"}

def local_action(action,nonce,fingerprint=None):
    global LAST_TEST
    with identity.LOCK:
        if action not in ("pin","test","forget") or (action!="pin" and fingerprint is not None):_fail("SSH_INVALID_ACTION")
        _consume(nonce,action)
        try:
            if action=="pin":
                _pin(fingerprint);LAST_TEST=None
            elif action=="test":
                return _probe()
            else:
                if _read_pin() is None:_fail("SSH_HOST_NOT_PINNED")
                (identity.ROOT/PIN_NAME).unlink();_sync_directory();LAST_TEST=None
        except (OSError,ValueError,subprocess.SubprocessError):_fail("SSH_LOCAL_ACTION_FAILED")
        return {"status":"recorded"}

# The only first administrative operation. No external command strings.
MAINTENANCE_COMMANDS={"core_restart":"ha core restart"}

def _binding():
    pin=_read_pin()
    key=identity._state()
    if not pin or not key:_fail("SSH_CONNECTION_NOT_CONFIGURED")
    return hashlib.sha256((pin[1]+"\n"+key["fingerprint"]).encode("ascii")).hexdigest()

def maintenance_prior(target):
    with identity.LOCK:
        if target not in MAINTENANCE_COMMANDS:_fail("SSH_INVALID_ACTION")
        try:
            revision=_binding()
            if not LAST_TEST or LAST_TEST["status"]!="authenticated":_fail("SSH_AUTHENTICATION_REQUIRED")
            pin=_read_pin()
            key=identity._state()
            if LAST_TEST["host_fingerprint"]!=pin[1] or LAST_TEST["identity_fingerprint"]!=key["fingerprint"]:
                _fail("SSH_AUTHENTICATION_REQUIRED")
            checked=datetime.fromisoformat(LAST_TEST["checked_at"])
            age=(datetime.now(timezone.utc)-checked).total_seconds()
            if not 0<=age<=1800:_fail("SSH_AUTHENTICATION_REQUIRED")
            return {"transport":"ssh","connection_revision":revision,"configuration":"valid"}
        except (OSError,ValueError,subprocess.SubprocessError):_fail("SSH_CONNECTION_NOT_CONFIGURED")

def run_maintenance(target,prior):
    with identity.LOCK:
        if maintenance_prior(target)!=prior:_fail("STATE_CHANGED")
        if _probe()["status"]!="authenticated":_fail("SSH_AUTHENTICATION_REQUIRED")
        # No retry or fallback after sending the mutating request.
        try:
            result=subprocess.run(_args()+[MAINTENANCE_COMMANDS[target]],stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=45,check=False)
        except (OSError,subprocess.SubprocessError):_fail("SSH_RESULT_UNCERTAIN")
        if result.returncode!=0:_fail("SSH_RESULT_UNCERTAIN")
        return {"request_accepted":True,"restart_verified":False,"transport":"ssh"}
