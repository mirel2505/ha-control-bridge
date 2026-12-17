"""Owner-approved file lifecycle in a dedicated, unprivileged workspace only.

This intentionally does not extend the privileged YAML broker to arbitrary paths.
Only bounded safe YAML files and empty directories are supported.
"""
import ctypes
import errno
import json
import os
import re
import secrets
import stat
from pathlib import Path, PurePosixPath
from bridge import BridgeError
from extended_read import valid_path, SAFE_PART, SECRET
from yaml_editor import validate_document, digest, HASH, BACKUP_ID, check_config, json_load
from source_documents import source_kind, validate as validate_source, delete_blueprint

ROOT=Path("/homeassistant/ha_control_managed")
BACKUPS=Path("/data/ha-control-managed-backups")
PREFIX="ha_control_managed/"
ACTIONS=("create_file","edit_file","delete_file","rename_file","copy_file","create_directory","delete_directory","rename_directory")
MAX_BYTES=12000
FORBIDDEN={"custom_components","www","ssl","backups","backup","media","deps","tts","node_modules"}

def enabled(settings):
    return settings.get("managed_files") is True and settings.get("writes_enabled") is True and settings.get("write_scope")=="approved" and settings.get("read_scope")=="all"

def initialize_workspace(uid,gid,root=ROOT,backups=BACKUPS):
    # Only two fixed directories, never chown existing objects. A failed
    # initialization disables this optional capability, not the whole app.
    for path,mode in ((root,0o755),(backups,0o700)):
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            created=False
            try:
                os.mkdir(path.name,0o700,dir_fd=fd)
                created=True
            except FileExistsError:pass
            child=os.open(path.name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            try:
                if created:
                    os.fchown(child,uid,gid)
                    os.fchmod(child,mode)
                    os.fsync(child);os.fsync(fd)
                m=os.fstat(child)
                if m.st_uid!=uid or m.st_gid!=gid or stat.S_IMODE(m.st_mode)!=mode or os.listxattr(child):
                    raise BridgeError("MANAGED_DIRECTORY_UNSAFE")
            finally:os.close(child)
        finally:os.close(fd)


def source_enabled(settings):
    return enabled(settings) and settings.get("source_file_lifecycle") is True and settings.get("config_writes") is True and settings.get("system_writes") is True

def source_files_opt_in(settings):
    return source_enabled(settings) and any(source_kind(p) for p in set(settings.get("yaml_write_files",()))&set(settings.get("yaml_raw_read_files",())))

def source_read_eligible(settings,path):
    return source_enabled(settings) and source_kind(path) is not None and path in settings.get("yaml_write_files",()) and path in settings.get("yaml_raw_read_files",())

def authorize_source(settings,action,path,destination=None):
    kind=source_kind(path)
    other=source_kind(destination) if destination is not None else None
    if kind is None and other is None:return
    if not kind or not source_enabled(settings) or action.endswith("directory") or destination is not None and other!=kind:
        raise BridgeError("SOURCE_FILE_NOT_ALLOWED")
    if kind in ("automation","script") and action=="rename_file":
        # Use copy + native guarded deletion, each separately approved.
        raise BridgeError("SOURCE_BLUEPRINT_RENAME_REQUIRES_COPY_DELETE")
    for item in (path,destination):
        if item is not None and (item not in settings.get("yaml_write_files",()) or item not in settings.get("yaml_raw_read_files",())):
            raise BridgeError("SOURCE_FILE_NOT_ALLOWED")

def relative(path,directory=False):
    if source_kind(path) is not None:
        if directory:raise BridgeError("MANAGED_PATH_NOT_ALLOWED")
        return PurePosixPath(path).parts
    if not isinstance(path,str) or not path.startswith(PREFIX):raise BridgeError("MANAGED_PATH_NOT_ALLOWED")
    name=path[len(PREFIX):]
    p=PurePosixPath(name)
    if not name or len(name)>400 or p.as_posix()!=name or not 1<=len(p.parts)<=6 or any(not SAFE_PART.fullmatch(x) or SECRET.search(x) or x.lower() in FORBIDDEN for x in p.parts):
        raise BridgeError("MANAGED_PATH_NOT_ALLOWED")
    if directory:
        if p.suffix.lower() in {".yaml",".yml"}:raise BridgeError("MANAGED_PATH_NOT_ALLOWED")
    elif not valid_path(name):raise BridgeError("MANAGED_PATH_NOT_ALLOWED")
    return p.parts

def trusted_dir(fd):
    m=os.fstat(fd)
    if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.geteuid() or m.st_mode&0o7022 or os.listxattr(fd):
        raise BridgeError("MANAGED_DIRECTORY_UNSAFE")

def parent(root,path,directory=False):
    parts=relative(path,directory)
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    source=source_kind(path) is not None
    fd=os.open(root.parent if source else root,flags)
    def ancestor(f):
        if not source:trusted_dir(f);return
        meta=os.fstat(f)
        if not stat.S_ISDIR(meta.st_mode) or meta.st_uid not in (0,os.geteuid()) or meta.st_mode&0o7022 or os.listxattr(f):
            raise BridgeError("MANAGED_DIRECTORY_UNSAFE")
    try:
        ancestor(fd)
        for part in parts[:-1]:
            child=os.open(part,flags,dir_fd=fd)
            try:ancestor(child)
            except BaseException:os.close(child);raise
            os.close(fd);fd=child
        # Only an already-writable directory owned by the unprivileged
        # Bridge user is eligible. No mkdir/chown or privileged broker.
        trusted_dir(fd)
        if source and not os.access(".",os.W_OK|os.X_OK,dir_fd=fd,effective_ids=True):raise BridgeError("MANAGED_DIRECTORY_UNSAFE")
        return fd,parts[-1]
    except BaseException:os.close(fd);raise

def stat_revision(m):
    # Compare during the read only. Keep persisted logical snapshots compatible
    # with older receipts and with atomic replacement/restore of content.
    return (m.st_dev,m.st_ino,m.st_mode,m.st_uid,m.st_gid,m.st_nlink,m.st_size,m.st_mtime_ns,m.st_ctime_ns)

def snapshot(fd,name,directory=False,path=None):
    try:
        f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|(os.O_DIRECTORY if directory else os.O_NONBLOCK),dir_fd=fd)
    except FileNotFoundError:return None
    try:
        m=os.fstat(f)
        if directory:
            trusted_dir(f)
            if stat.S_IMODE(m.st_mode)!=0o755:raise BridgeError("MANAGED_DIRECTORY_UNSAFE")
            if os.listdir(f):raise BridgeError("MANAGED_DIRECTORY_NOT_EMPTY")
            if stat_revision(os.fstat(f))!=stat_revision(m):raise BridgeError("STATE_CHANGED")
            return {"identity":[m.st_dev,m.st_ino],"mode":stat.S_IMODE(m.st_mode)}
        if not stat.S_ISREG(m.st_mode) or m.st_nlink!=1 or m.st_uid!=os.geteuid() or stat.S_IMODE(m.st_mode)!=0o644 or m.st_size>MAX_BYTES or os.listxattr(f):
            raise BridgeError("MANAGED_FILE_UNSAFE")
        with os.fdopen(f,"rb",closefd=False) as stream:data=stream.read(MAX_BYTES+1)
        if len(data)!=m.st_size or stat_revision(os.fstat(f))!=stat_revision(m) or os.listxattr(f):raise BridgeError("STATE_CHANGED")
        return {"sha256":digest(data),"content":validate_source(path,data) if source_kind(path) else validate_document(data),"identity":[m.st_dev,m.st_ino],"mode":stat.S_IMODE(m.st_mode)}
    finally:os.close(f)

def inspect(root,path,directory=False):
    try:
        fd,name=parent(root,path,directory)
        try:return snapshot(fd,name,directory,path)
        finally:os.close(fd)
    except OSError:raise BridgeError("MANAGED_FILES_IO_FAILED") from None

def operation(settings,args,root=ROOT):
    if not enabled(settings):raise BridgeError("MANAGED_FILES_DISABLED")
    if not isinstance(args,dict) or not isinstance(args.get("action"),str) or args.get("action") not in ACTIONS:raise BridgeError("INVALID_ARGUMENTS")
    action=args["action"]
    expected={"action","path"}|({"content"} if action=="create_file" else {"content","sha256"} if action=="edit_file" else {"sha256"} if action=="delete_file" else {"sha256","destination"} if action in ("rename_file","copy_file") else {"destination"} if action=="rename_directory" else set())
    if set(args)!=expected:raise BridgeError("MANAGED_FIELDS_INVALID")
    path=args["path"];directory=action.endswith("directory")
    authorize_source(settings,action,path,args.get("destination"))
    # Validate the request shape without opening a file. Path and source
    # authorization remain mandatory before reporting a hash error.
    relative(path,directory)
    if "destination" in args:relative(args["destination"],directory)
    if action in {"edit_file","delete_file","rename_file","copy_file"} and (not isinstance(args["sha256"],str) or not HASH.fullmatch(args["sha256"])):
        raise BridgeError("MANAGED_HASH_INVALID")
    prior=inspect(root,path,directory)
    if action.startswith("create"):
        if prior is not None:raise BridgeError("MANAGED_TARGET_EXISTS")
    elif prior is None:raise BridgeError("MANAGED_TARGET_MISSING")
    if action in {"edit_file","delete_file","rename_file","copy_file"}:
        if prior["sha256"]!=args["sha256"]:
            raise BridgeError("STATE_CHANGED")
    if action in {"create_file","edit_file"}:
        if not isinstance(args["content"],str):raise BridgeError("INVALID_ARGUMENTS")
        validate_source(path,args["content"].encode("utf-8")) if source_kind(path) else validate_document(args["content"].encode("utf-8"))
        if action=="edit_file" and digest(args["content"].encode("utf-8"))==prior["sha256"]:raise BridgeError("CONFIG_NO_CHANGE")
    if action in ("rename_file","copy_file","rename_directory"):
        if path==args["destination"] or inspect(root,args["destination"],directory) is not None:raise BridgeError("MANAGED_TARGET_EXISTS")
    return {"kind":"managed_file","action":action,"path":path,"prior":prior,
            "desired_hash":digest(args["content"].encode("utf-8")) if action in {"create_file","edit_file"} else prior["sha256"] if action in ("rename_file","copy_file") else None,
            **({"destination":args["destination"]} if action in ("rename_file","copy_file","rename_directory") else {}),
            **({"content":args["content"]} if action in {"create_file","edit_file"} else {})}

def input_for(op):
    a=op["action"];args={"action":a,"path":op["path"]}
    if a in {"create_file","edit_file"}:args["content"]=op["content"]
    if a in {"edit_file","rename_file","delete_file","copy_file"}:args["sha256"]=op["prior"]["sha256"]
    if a in ("rename_file","copy_file","rename_directory"):args["destination"]=op["destination"]
    return args

def save_record(backups,id,op,receipt=False):
    if not isinstance(id,str) or not BACKUP_ID.fullmatch(id):raise BridgeError("INVALID_ARGUMENTS")
    fd=os.open(backups,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        trusted_dir(fd)
        if os.fstat(fd).st_mode&0o077:raise BridgeError("UNSAFE_BACKUP_DIRECTORY")
        data=json.dumps(op,ensure_ascii=False,allow_nan=False).encode("utf-8")
        if len(data)>65536:raise BridgeError("BACKUP_FAILED")
        out=os.open(id+(".done.json" if receipt else ".json"),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            with os.fdopen(out,"wb",closefd=False) as stream:
                stream.write(data);stream.flush();os.fsync(out)
        finally:os.close(out)
        os.fsync(fd)
    finally:os.close(fd)

def load_record(backups,id,receipt=False):
    if not isinstance(id,str) or not BACKUP_ID.fullmatch(id):raise BridgeError("INVALID_ARGUMENTS")
    fd=os.open(backups,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        trusted_dir(fd)
        if os.fstat(fd).st_mode&0o077:raise BridgeError("UNSAFE_BACKUP_DIRECTORY")
        f=os.open(id+(".done.json" if receipt else ".json"),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            m=os.fstat(f)
            if not stat.S_ISREG(m.st_mode) or m.st_uid!=os.geteuid() or m.st_nlink!=1 or m.st_mode&0o077 or m.st_size>65536:raise BridgeError("BACKUP_INVALID")
            with os.fdopen(f,"rb",closefd=False) as stream:op=json_load(stream.read(65537))
        finally:os.close(f)
    finally:os.close(fd)
    return op

def save_verified_record(backups,id,op,receipt=False):
    # Reopen the private durable record and verify the exact serialized value.
    # A backup failure must never authorize the subsequent mutation.
    code="WRITE_UNVERIFIED" if receipt else "BACKUP_FAILED"
    try:
        save_record(backups,id,op,receipt)
        if record_digest(load_record(backups,id,receipt))!=record_digest(op):raise BridgeError(code)
    except (OSError,ValueError,TypeError,KeyError,BridgeError):raise BridgeError(code) from None

def inverse(op):
    a=op["action"];path=op["path"]
    if a=="create_file":return {"action":"delete_file","path":path,"sha256":op["desired_hash"]}
    if a=="edit_file":return {"action":"edit_file","path":path,"sha256":op["desired_hash"],"content":op["prior"]["content"]}
    if a=="delete_file":return {"action":"create_file","path":path,"content":op["prior"]["content"]}
    if a=="rename_file":return {"action":"rename_file","path":op["destination"],"destination":path,"sha256":op["desired_hash"]}
    if a=="copy_file":return {"action":"delete_file","path":op["destination"],"sha256":op["desired_hash"]}
    if a=="rename_directory":return {"action":"rename_directory","path":op["destination"],"destination":path}
    return {"action":"delete_directory" if a=="create_directory" else "create_directory","path":path}

def restore_operation(settings,args,root=ROOT,backups=BACKUPS):
    if not isinstance(args,dict) or set(args)!={"backup_id"}:raise BridgeError("INVALID_ARGUMENTS")
    try:
        op=load_record(backups,args["backup_id"])
        receipt=load_record(backups,args["backup_id"],True)
        if op.get("kind")!="managed_file" or op.get("action") not in ACTIONS or receipt.get("operation_digest")!=record_digest(op):
            raise BridgeError("BACKUP_INVALID")
        reverse=operation(settings,inverse(op),root)
        if reverse["prior"]!=receipt.get("after"):raise BridgeError("STATE_CHANGED")
        return reverse
    except (OSError,ValueError,TypeError,KeyError):raise BridgeError("BACKUP_INVALID") from None

def record_digest(op):
    return digest(json.dumps(op,sort_keys=True,ensure_ascii=False,allow_nan=False).encode("utf-8"))

def create_file(fd,name,content):
    # Publish a fully flushed file without replacing an existing destination.
    tmp=".ha-control-"+secrets.token_hex(16)+".tmp"
    out=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
    try:
        try:
            with os.fdopen(out,"wb",closefd=False) as stream:
                stream.write(content);stream.flush()
            os.fchmod(out,0o644)
            if os.listxattr(out):raise BridgeError("MANAGED_FILE_UNSAFE")
            os.fsync(out)
        finally:os.close(out)
        os.link(tmp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
    finally:os.unlink(tmp,dir_fd=fd)
    os.fsync(fd)

def replace_file(fd,name,prior,content,path=None):
    # Stage in the same trusted directory; never use the privileged broker.
    temp=".ha-control-"+secrets.token_hex(16)+".tmp"
    out=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
    try:
        try:
            with os.fdopen(out,"wb",closefd=False) as stream:
                stream.write(content);stream.flush()
            os.fchmod(out,0o644)
            if os.listxattr(out):raise BridgeError("MANAGED_FILE_UNSAFE")
            os.fsync(out)
        finally:os.close(out)
        if snapshot(fd,name,path=path)!=prior:raise BridgeError("STATE_CHANGED")
        os.replace(temp,name,src_dir_fd=fd,dst_dir_fd=fd)
        temp=None
        os.fsync(fd)
    finally:
        if temp is not None:os.unlink(temp,dir_fd=fd)

def read_exact(settings,args,root=ROOT):
    if not enabled(settings):raise BridgeError("MANAGED_FILES_DISABLED")
    if not isinstance(args,dict) or set(args)!={"path"}:raise BridgeError("INVALID_ARGUMENTS")
    authorize_source(settings,"read_file",args["path"])
    current=inspect(root,args["path"])
    if current is None:raise BridgeError("MANAGED_TARGET_MISSING")
    return {"path":args["path"],"sha256":current["sha256"],"content":current["content"],"raw_content":True,"scope":"explicit_safe_subset"}

def rename_empty_no_replace(fd,name,dst,target):
    # Linux renameat2 with RENAME_NOREPLACE: never replace an existing
    # empty destination, including one created between inspection and move.
    libc=ctypes.CDLL(None,use_errno=True)
    fn=getattr(libc,"renameat2",None)
    if fn is None:raise BridgeError("MANAGED_RENAME_UNSUPPORTED")
    fn.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
    fn.restype=ctypes.c_int
    if fn(fd,os.fsencode(name),dst,os.fsencode(target),1)!=0:
        code=ctypes.get_errno()
        if code==errno.EEXIST:raise BridgeError("MANAGED_TARGET_EXISTS")
        if code in (errno.ENOSYS,errno.EINVAL,errno.EOPNOTSUPP):raise BridgeError("MANAGED_RENAME_UNSUPPORTED")
        raise OSError(code,"managed directory rename failed")

def mutate(root,op):
    a=op["action"];directory=a.endswith("directory")
    fd,name=parent(root,op["path"],directory)
    try:
        if snapshot(fd,name,directory,op["path"])!=op["prior"]:raise BridgeError("STATE_CHANGED")
        if a=="create_file":create_file(fd,name,op["content"].encode("utf-8"))
        elif a=="edit_file":
            replace_file(fd,name,op["prior"],op["content"].encode("utf-8"),op["path"])
        elif a=="create_directory":os.mkdir(name,0o755,dir_fd=fd)
        elif a=="delete_file":
            if source_kind(op["path"]) in ("automation","script"):
                other,_=parent(root,op["path"])
                try:
                    a_stat,b_stat=os.fstat(fd),os.fstat(other)
                    if (a_stat.st_dev,a_stat.st_ino)!=(b_stat.st_dev,b_stat.st_ino) or snapshot(other,name,path=op["path"])!=op["prior"]:raise BridgeError("STATE_CHANGED")
                    delete_blueprint(op["path"])
                finally:os.close(other)
            else:os.unlink(name,dir_fd=fd)
        elif a=="delete_directory":os.rmdir(name,dir_fd=fd)
        elif a in ("copy_file","rename_directory"):
            dst,target=parent(root,op["destination"],directory)
            try:
                if snapshot(dst,target,directory,op["destination"]) is not None:raise BridgeError("MANAGED_TARGET_EXISTS")
                if snapshot(fd,name,directory,op["path"])!=op["prior"]:raise BridgeError("STATE_CHANGED")
                if a=="copy_file":create_file(dst,target,op["prior"]["content"].encode("utf-8"))
                else:rename_empty_no_replace(fd,name,dst,target)
                os.fsync(dst)
            finally:os.close(dst)
        else:
            dst,target=parent(root,op["destination"])
            try:
                if snapshot(dst,target,path=op["destination"]) is not None:raise BridgeError("MANAGED_TARGET_EXISTS")
                # No-overwrite link + unlink. The journal survives interruption;
                # a partial move is uncertain and must not be retried blindly.
                os.link(name,target,src_dir_fd=fd,dst_dir_fd=dst,follow_symlinks=False)
                os.fsync(dst)
                src_stat=os.stat(name,dir_fd=fd,follow_symlinks=False)
                dst_stat=os.stat(target,dir_fd=dst,follow_symlinks=False)
                if [src_stat.st_dev,src_stat.st_ino]!=op["prior"]["identity"] or (src_stat.st_dev,src_stat.st_ino)!=(dst_stat.st_dev,dst_stat.st_ino) or src_stat.st_nlink!=2:
                    raise BridgeError("WRITE_UNVERIFIED")
                os.unlink(name,dir_fd=fd)
                os.fsync(dst)
            finally:os.close(dst)
        os.fsync(fd)
    finally:os.close(fd)

def restored_snapshot(op,root):
    """Check original logical state; recreated objects need not keep inode identity."""
    action=op["action"]
    directory=action.endswith("directory")
    prior=op["prior"]
    current=inspect(root,op["path"],directory)
    if action.startswith("create"):
        return current is None
    if action in ("rename_file","rename_directory","copy_file"):
        return current==prior and inspect(root,op["destination"],directory) is None
    if current is None or prior is None:return False
    # Delete/recreate and atomic file replacement may allocate a new inode.
    return {k:v for k,v in current.items() if k!="identity"}=={k:v for k,v in prior.items() if k!="identity"}

def apply(settings,op,id,root=ROOT,backups=BACKUPS,check=check_config):
    try:
        if operation(settings,input_for(op),root)!=op:raise BridgeError("STATE_CHANGED")
        if check() is not True:raise BridgeError("INVALID_CONFIGURATION")
        save_verified_record(backups,id,op)
        mutate(root,op)
        a=op["action"];target=op.get("destination",op["path"])
        observed=inspect(root,target,a.endswith("directory"))
        if a in ("rename_file","rename_directory") and inspect(root,op["path"],a.endswith("directory")) is not None:raise BridgeError("WRITE_UNVERIFIED")
        if a in ("rename_file","rename_directory") and observed!=op["prior"]:raise BridgeError("WRITE_UNVERIFIED")
        if a=="copy_file" and inspect(root,op["path"])!=op["prior"]:raise BridgeError("WRITE_UNVERIFIED")
        if a.startswith("delete") and observed is not None or not a.startswith("delete") and observed is None or op["desired_hash"] is not None and observed.get("sha256")!=op["desired_hash"]:
            raise BridgeError("WRITE_UNVERIFIED")
        try:valid=check() is True
        except BridgeError:valid=False
        if not valid:
            try:
                reverse=operation(settings,inverse(op),root)
                if reverse["prior"]!=observed:raise BridgeError("STATE_CHANGED")
                mutate(root,reverse)
                restored=check() is True and restored_snapshot(op,root)
            except (BridgeError,OSError):restored=False
            raise BridgeError("YAML_ROLLED_BACK" if restored else "YAML_ROLLBACK_UNVERIFIED")
        # Recheck after native validation, before recording completion.
        if inspect(root,target,a.endswith("directory"))!=observed:raise BridgeError("WRITE_UNVERIFIED")
        if a in ("rename_file","rename_directory") and inspect(root,op["path"],a.endswith("directory")) is not None:raise BridgeError("WRITE_UNVERIFIED")
        if a=="copy_file" and inspect(root,op["path"])!=op["prior"]:raise BridgeError("WRITE_UNVERIFIED")
        save_verified_record(backups,id,{"operation_digest":record_digest(op),"after":observed},True)
        return {"action":a,"path":target,"sha256":op["desired_hash"],"backup_id":id,"configuration_valid":True,"reload_required":True}
    except OSError:raise BridgeError("MANAGED_FILES_IO_FAILED") from None

def public_operation(op):
    return {k:v for k,v in op.items() if k not in {"prior","content"}}|{"prior_hash":(op.get("prior") or {}).get("sha256")}
