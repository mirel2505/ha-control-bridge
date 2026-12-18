"""Local-only SSH identity provisioning. No SSH login or command transport."""
import base64
import hashlib
import os
import re
import secrets
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from bridge import BridgeError

ROOT=Path("/data/ha-control-ssh")
KEY_NAME="write_ed25519"
KEYGEN="/usr/bin/ssh-keygen"
LOCK=threading.RLock()
NONCES={}
TTL=300
MAX_NONCES=32

def initialize(uid,gid):
    try:
        ROOT.mkdir(mode=0o700)
        os.chown(ROOT,uid,gid,follow_symlinks=False)
    except FileExistsError:
        pass
    meta=ROOT.lstat()
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=uid or meta.st_gid!=gid or stat.S_IMODE(meta.st_mode)!=0o700:
        raise BridgeError("SSH_IDENTITY_STORE_UNSAFE")

def _directory():
    meta=ROOT.lstat()
    if not stat.S_ISDIR(meta.st_mode) or meta.st_uid!=os.getuid() or stat.S_IMODE(meta.st_mode)!=0o700:
        raise BridgeError("SSH_IDENTITY_STORE_UNSAFE")

def _key_meta(path):
    meta=path.lstat()
    if not stat.S_ISREG(meta.st_mode) or meta.st_uid!=os.getuid() or stat.S_IMODE(meta.st_mode)!=0o600 or meta.st_nlink!=1 or not 1<=meta.st_size<=4096:
        raise BridgeError("SSH_IDENTITY_STORE_UNSAFE")

def _derive(path):
    _key_meta(path)
    result=subprocess.run([KEYGEN,"-y","-f",str(path)],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=5,check=True)
    words=result.stdout.decode("ascii").strip().split()
    if len(words) not in (2,3) or words[0]!="ssh-ed25519" or not re.fullmatch(r"[A-Za-z0-9+/]{68}",words[1]):
        raise BridgeError("SSH_IDENTITY_INVALID")
    blob=base64.b64decode(words[1],validate=True)
    if len(blob)!=51 or blob[:19]!=b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20":
        raise BridgeError("SSH_IDENTITY_INVALID")
    fingerprint="SHA256:"+base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")
    return {"public_key":"ssh-ed25519 "+words[1]+" ha-control-write","fingerprint":fingerprint}

def _state():
    _directory()
    path=ROOT/KEY_NAME
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    return _derive(path)

def _nonce():
    now=time.monotonic()
    for key in list(NONCES):
        if NONCES[key]<=now:del NONCES[key]
    while len(NONCES)>=MAX_NONCES:del NONCES[next(iter(NONCES))]
    token=secrets.token_urlsafe(32)
    NONCES[token]=now+TTL
    return token

def view():
    with LOCK:
        try:
            state=_state()
            return {"status":"generated",**state} if state else {"status":"not_generated","nonce":_nonce()}
        except (OSError,ValueError,subprocess.SubprocessError,BridgeError):
            return {"status":"unavailable"}

def generate(nonce):
    with LOCK:
        grant=NONCES.pop(nonce,None)
        if grant is None or grant<=time.monotonic():raise BridgeError("SSH_IDENTITY_CONFIRMATION_EXPIRED")
        NONCES.clear()
        try:
            existing=_state()
            if existing is not None:raise BridgeError("SSH_IDENTITY_ALREADY_EXISTS")
            with tempfile.TemporaryDirectory(prefix=".generate-",dir=ROOT) as folder:
                path=Path(folder)/KEY_NAME
                subprocess.run([KEYGEN,"-q","-t","ed25519","-N","","-C","ha-control-write","-f",str(path)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=True)
                evidence=_derive(path)
                with path.open("rb") as stream:os.fsync(stream.fileno())
                # Exclusive publication: never replace an existing identity.
                os.link(path,ROOT/KEY_NAME,follow_symlinks=False)
                path.unlink()
                directory=os.open(ROOT,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:os.fsync(directory)
                finally:os.close(directory)
                return evidence
        except (OSError,ValueError,subprocess.SubprocessError):
            raise BridgeError("SSH_IDENTITY_GENERATION_FAILED") from None
