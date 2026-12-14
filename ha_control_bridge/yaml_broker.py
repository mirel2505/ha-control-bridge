"""Private, bounded filesystem-only subprocess for explicitly enabled YAML writes.

The network-facing process remains unprivileged. The subprocess has no listener,
does not execute commands, and enforces a startup-pinned exact file allowlist.
Local approval is enforced by Plans in the caller, not by this IPC transport.
"""
import json
import os
import socket
import struct
import threading
from bridge import BridgeError
import yaml_editor as y

MAX_FRAME=65536
ERRORS=frozenset(("YAML_WRITE_NOT_ALLOWED","INVALID_ARGUMENTS","YAML_PERMISSION_OR_FILE_TYPE",
    "YAML_DIRECTORY_NOT_WRITABLE","YAML_METADATA_UNSUPPORTED","YAML_EDIT_UNSAFE",
    "YAML_EDIT_SIZE","STATE_CHANGED","YAML_WRITE_FAILED","YAML_PATH_NOT_ALLOWED",
    "YAML_FILE_NOT_ALLOWED","YAML_FILE_TOO_LARGE","CONFIG_NO_CHANGE"))

def recv_exact(sock,n):
    chunks=bytearray()
    while len(chunks)<n:
        chunk=sock.recv(n-len(chunks))
        if not chunk:raise EOFError()
        chunks.extend(chunk)
    return bytes(chunks)

def recv_frame(sock):
    n=struct.unpack("!I",recv_exact(sock,4))[0]
    if not 0<n<=MAX_FRAME:raise ValueError("frame")
    return json.loads(recv_exact(sock,n))

def send_frame(sock,value):
    raw=json.dumps(value,ensure_ascii=False,allow_nan=False).encode("utf-8")
    if not 0<len(raw)<=MAX_FRAME:raise ValueError("frame")
    sock.sendall(struct.pack("!I",len(raw))+raw)

def handle(root,scope,request,pins=None):
    if not isinstance(request,dict):raise BridgeError("INVALID_ARGUMENTS")
    op=request.get("op")
    fields={"preflight":{"op","path","expected"},"replace":{"op","path","expected","content"},"patch_preflight":{"op","path","expected","patch","result"},"patch_replace":{"op","path","expected","patch","result"}}
    if not isinstance(op,str) or op not in fields or set(request)!=fields[op]:
        raise BridgeError("INVALID_ARGUMENTS")
    path,expected=request["path"],request["expected"]
    if not isinstance(path,str) or not y.valid_path(path) or path not in scope:
        raise BridgeError("YAML_WRITE_NOT_ALLOWED")
    if not isinstance(expected,str) or not y.HASH.fullmatch(expected):
        raise BridgeError("INVALID_ARGUMENTS")
    if pins is not None and path not in pins:raise BridgeError("YAML_WRITE_NOT_ALLOWED")
    pinned=None if pins is None else pins[path]
    if op in ("patch_preflight","patch_replace"):
        if not isinstance(request["result"],str) or not y.HASH.fullmatch(request["result"]) or not y.valid_patch(request["patch"]):raise BridgeError("INVALID_ARGUMENTS")
        desired,_=y.patch_bytes(root,path,expected,request["patch"],request["result"])
        if op=="patch_preflight":y.preflight(root,path,expected,preserve_owner=True,pinned_parent=pinned,validated_patch=True)
        else:y.atomic_replace(root,path,expected,desired,preserve_owner=True,pinned_parent=pinned,validated_patch=True)
    elif op=="preflight":
        y.preflight(root,path,expected,preserve_owner=True,pinned_parent=pinned)
    else:
        if not isinstance(request["content"],str):raise BridgeError("INVALID_ARGUMENTS")
        y.atomic_replace(root,path,expected,request["content"].encode("utf-8"),preserve_owner=True,pinned_parent=pinned)
    return {"ok":True}

def serve(sock,root,scope,pins):
    with sock:
        while True:
            try:request=recv_frame(sock)
            except (EOFError,OSError,ValueError,TypeError,RecursionError):return
            try:result=handle(root,scope,request,pins)
            except BridgeError as e:
                code=str(e)
                result={"error":code if code in ERRORS else "YAML_WRITE_FAILED"}
            except (OSError,ValueError,TypeError,RecursionError):
                result={"error":"YAML_WRITE_FAILED"}
            try:send_frame(sock,result)
            except (OSError,ValueError):return

class Broker:
    def __init__(self,sock,pid):
        self.sock=sock;self.pid=pid;self.lock=threading.Lock()
        self.sock.settimeout(10)
    def call(self,request):
        with self.lock:
            try:
                send_frame(self.sock,request)
                result=recv_frame(self.sock)
            except (OSError,EOFError,ValueError,TypeError,RecursionError):
                self.sock.close()
                raise BridgeError("YAML_WRITE_FAILED") from None
        if result=={"ok":True}:return
        code=result.get("error") if isinstance(result,dict) else None
        raise BridgeError(code if isinstance(code,str) and code in ERRORS else "YAML_WRITE_FAILED")
    def preflight(self,path,expected):
        self.call({"op":"preflight","path":path,"expected":expected})
    def replace(self,path,expected,data):
        self.call({"op":"replace","path":path,"expected":expected,"content":data.decode("utf-8")})
    def patch_preflight(self,path,expected,patch,result):
        self.call({"op":"patch_preflight","path":path,"expected":expected,"patch":patch,"result":result})
    def patch_replace(self,path,expected,patch,result):
        self.call({"op":"patch_replace","path":path,"expected":expected,"patch":patch,"result":result})
    def close(self):
        self.sock.close()
        try:os.waitpid(self.pid,0)
        except ChildProcessError:pass

def start(raw,root=y.ROOT):
    # Existing owner-enabled exact write scope is mandatory. Never use a wildcard.
    if os.geteuid()!=0 or raw.get("remote_enabled") is not True or raw.get("remote_writes_enabled") is not True or raw.get("remote_extended_read") is not True:
        return None
    try:
        scope=y.file_scope(raw.get("remote_yaml_write_files",[]))
        from extended_read import yaml_scope
        read_scope=yaml_scope(raw.get("remote_yaml_files",[]))
    except BridgeError:return None
    if not scope or (read_scope!=("*",) and not scope.issubset(read_scope)):
        return None
    # Pin directory identity before forking. Missing or unsafe parents are not
    # authorized until a deliberate Bridge restart. Do not retain open file FDs.
    pins={}
    for path in scope:
        try:
            fd,_=y._parent(root,path)
            try:pins[path]=y.parent_identity(fd)
            finally:os.close(fd)
        except (OSError,BridgeError):continue
    if not pins:return None
    parent,child=socket.socketpair()
    try:pid=os.fork()
    except OSError:
        parent.close();child.close();raise
    if pid==0:
        parent.close()
        # The filesystem worker neither needs nor uses credentials.
        os.environ.clear()
        try:serve(child,root,scope,pins)
        finally:os._exit(0)
    child.close()
    return Broker(parent,pid)
