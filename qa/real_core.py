"""Packaged Bridge + actual disposable Core. No production endpoint or credentials."""
import os
import json
import time
import secrets
import tempfile
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler
from urllib.parse import urlencode
from unittest.mock import patch
from websockets.sync.client import connect
import bridge
import bridge_actions as a
import core_reads
import config_editor as c
import metadata_editor as m
import admin_reads
import yaml_editor as y
from system_journal import Journal

if os.getenv("GITHUB_ACTIONS")!="true" or os.getenv("HA_DISPOSABLE_BRIDGE_QA")!="1":
    raise RuntimeError("Disposable CI only")
ROOT=Path("/fixture")
ORIGIN="http://127.0.0.1:18123"
TOKEN=None
def api(path,method="GET",body=None,authenticated=True,form=False):
    assert path.startswith("/") and not path.startswith("//")
    headers={"Authorization":"Bearer "+TOKEN} if authenticated else {}
    data=None
    if body is not None:
        headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
        data=(urlencode(body) if form else json.dumps(body)).encode()
    with build_opener(ProxyHandler({}),bridge.NoRedirect()).open(Request(ORIGIN+path,data=data,headers=headers,method=method),timeout=15) as response:
        return json.load(response)
for attempt in range(120):
    try:
        state=api("/api/onboarding",authenticated=False)
        if any(s["step"]=="user" and not s["done"] for s in state):break
    except Exception:pass
    time.sleep(3)
else:raise RuntimeError("Fresh Core onboarding unavailable")
client=ORIGIN+"/"
auth=api("/api/onboarding/users","POST",{"name":"Disposable QA","username":"qaowner","password":secrets.token_hex(32),"client_id":client,"language":"en"},False)
TOKEN=api("/auth/token","POST",{"grant_type":"authorization_code","code":auth["auth_code"],"client_id":client},False,True)["access_token"]
os.environ["SUPERVISOR_TOKEN"]=TOKEN
assert api("/api/config")["version"]=="2026.11.3"
print("PASS real Core authenticated",flush=True)
# Test-only destination injection. All adapter request/response validation and
# actual network I/O remain intact. No Supervisor authentication claim.
for mod in (bridge,a,core_reads,c,y):
    mod.BASE=ORIGIN+"/api/"
def socket(url,**kwargs):
    assert url=="ws://supervisor/core/websocket"
    return connect("ws://127.0.0.1:18123/api/websocket",**kwargs)
def ws(command,params):
    return core_reads._exchange(command,params,connect=socket)
def read_admin(command,params):
    return core_reads.local_ws(command,params,connect=socket)
def io(domain,id,method="GET",value=None,prior=None):
    if domain in m.DOMAINS:
        return m.read(domain,id,ws) if method=="GET" else m.update(domain,id,prior,value,ws)
    return c.request(domain,id,method,value,prior=prior)
SETTINGS={"writes_enabled":True,"read_scope":"all","write_scope":"approved","extended_read":True,"config_writes":True,"yaml_write_files":frozenset({"qa_numbers.yaml"})}
failures=[]
passed=0
def probe(label,fn):
    global passed
    try:
        fn()
        passed+=1
        print("PASS "+label,flush=True)
    except Exception as exc:
        # Never output raw upstream payload or credential.
        failures.append(label)
        print("FAIL "+label+" "+type(exc).__name__+" "+(str(exc) if isinstance(exc,bridge.BridgeError) else ""),flush=True)
def denied(fn,code):
    try:fn()
    except bridge.BridgeError as e:
        assert str(e)==code,(str(e),code)
    else:raise AssertionError("Expected refusal")
with tempfile.TemporaryDirectory() as d:
    base=Path(d)
    journal_dir=base/"journal";journal_dir.mkdir(mode=0o700)
    backups=base/"config";backups.mkdir(mode=0o700)
    yaml_backups=base/"yaml";yaml_backups.mkdir(mode=0o700)
    def plans():
        p=a.Plans();p.attach_system_journal(Journal(journal_dir));return p
    def execute(p,row):
        denied(lambda:p.execute(SETTINGS,row["id"]),"CONFIRMATION_REQUIRED")
        nonce=next(r["nonce"] for r in p.local_pending() if r["id"]==row["id"])
        p.local_decision(row["id"],nonce,"approve")
        done=p.execute(SETTINGS,row["id"])
        assert done["stage"]=="done"
        return done
    def helper():
        p=plans()
        args={"entity_id":"input_number.qa_number","service":"input_number.set_value","value":7}
        denied(lambda:p.prepare({**SETTINGS,"writes_enabled":False},args),"WRITE_DISABLED")
        row=p.prepare(SETTINGS,args)
        result=execute(p,row)
        assert result["observed"]==7
        assert float(api("/api/states/input_number.qa_number")["state"])==7
        assert plans().status(row["id"])["stage"]=="done"
    probe("helper approved write and durable completion",helper)
    action={"action":"input_boolean.turn_on","target":{"entity_id":"input_boolean.qa_switch"}}
    def config_cycle(domain,value):
        # Use actual approved Plans execution; inject only the fixture paths
        # and fixed local network adapter into the editor.
        p=plans()
        original_apply=c.apply
        def apply(settings,op,id):return original_apply(settings,op,id,io,backups)
        def prepare(op,value=None):
            args={"domain":domain,"config_id":"qa_demo","operation":op}
            if value is not None:args["configuration"]=json.dumps(value)
            return p._save(c.operation(SETTINGS,args,io))
        with patch.object(c,"apply",apply):
            created=execute(p,prepare("create",value))
            field="name" if domain=="scene" else "alias"
            changed=execute(p,prepare("update",{**value,field:"QA Updated"}))
            restored=execute(p,p._save(c.restore_operation(SETTINGS,{"backup_id":changed["id"]},io,backups)))
            assert restored["observed"]["configuration"][field]=="QA Demo"
            deleted=execute(p,prepare("delete"))
            assert c.request(domain,"qa_demo") is None
            execute(p,p._save(c.restore_operation(SETTINGS,{"backup_id":deleted["id"]},io,backups)))
            assert c.request(domain,"qa_demo")[field]=="QA Demo"
    for domain,value in (
        ("automation",{"alias":"QA Demo","triggers":[{"trigger":"state","entity_id":"input_boolean.qa_switch","to":"off"}],"conditions":[],"actions":[action],"mode":"single","initial_state":False}),
        ("script",{"alias":"QA Demo","sequence":[action],"mode":"single"}),
        ("scene",{"name":"QA Demo","entities":{"input_boolean.qa_switch":"on"}})):
        probe(domain+" create/update/delete/restore",lambda domain=domain,value=value:config_cycle(domain,value))
    def yaml_cycle():
        import pwd
        import stat
        import yaml_broker
        user=pwd.getpwnam("bridge")
        # Actual fixture files are owned by the CI runner (not bridge).
        # Exercise the packaged privileged broker and drop UID in the caller.
        path=ROOT/"qa_numbers.yaml"
        before=path.read_bytes();meta=path.stat()
        assert meta.st_uid!=user.pw_uid
        private=base/"yaml-caller";private.mkdir(mode=0o700)
        base.chmod(0o711)
        os.chown(private,user.pw_uid,user.pw_gid)
        for name in ("journal","backups"):
            p=private/name;p.mkdir(mode=0o700);os.chown(p,user.pw_uid,user.pw_gid)
        broker=yaml_broker.start({"remote_enabled":True,"remote_writes_enabled":True,"remote_extended_read":True,"remote_yaml_write_files":["qa_numbers.yaml"],"remote_yaml_files":["qa_numbers.yaml"]},ROOT)
        assert broker is not None
        try:
            pid=os.fork()
            if pid==0:
                try:
                    os.setgroups([]);os.setgid(user.pw_gid);os.setuid(user.pw_uid)
                    y.ROOT=ROOT;y.FILESYSTEM_BROKER=broker
                    p=a.Plans();p.attach_system_journal(Journal(private/"journal"))
                    original_apply=y.apply
                    def apply(settings,op,id):return original_apply(settings,op,id,ROOT,private/"backups",y.check_config)
                    prior=y.read_exact(SETTINGS,"qa_numbers.yaml",ROOT)
                    desired=prior["content"].replace("max: 10","max: 12")
                    assert desired!=prior["content"]
                    with patch.object(y,"apply",apply):
                        row=p._save(y.operation(SETTINGS,{"path":prior["path"],"sha256":prior["sha256"],"content":desired},ROOT))
                        done=execute(p,row)
                        assert done["observed"]["configuration_valid"]
                        assert path.read_text()==desired
                        reverse=y.restore_operation(SETTINGS,{"backup_id":row["id"]},ROOT,private/"backups")
                        execute(p,p._save(reverse))
                        assert path.read_text()==prior["content"]
                    os._exit(0)
                except BaseException as exc:
                    print("YAML_CALLER_FAILURE "+type(exc).__name__+" "+(str(exc) if isinstance(exc,bridge.BridgeError) else ""),flush=True)
                    os._exit(1)
            _,status=os.waitpid(pid,0)
            assert os.waitstatus_to_exitcode(status)==0
        finally:broker.close()
        after=path.stat()
        assert path.read_bytes()==before
        assert (after.st_uid,after.st_gid,stat.S_IMODE(after.st_mode))==(meta.st_uid,meta.st_gid,stat.S_IMODE(meta.st_mode))
    probe("actual YAML write and restore with Core check_config",yaml_cycle)
    def registry():
        for dataset,cmd in (("areas","config/area_registry/list"),("floors","config/floor_registry/list"),("labels","config/label_registry/list")):
            assert isinstance(read_admin(cmd,{}),list)
        for domain,create,key in (("floor_registry","config/floor_registry/create","floor_id"),("label_registry","config/label_registry/create","label_id")):
            created=ws(create,{"name":"QA Demo"})
            id=created[key]
            old=m.read(domain,id,ws)
            changed={**old,"name":"QA Updated"}
            assert m.update(domain,id,old,changed,ws)==changed
            assert m.update(domain,id,changed,old,ws)==old
    probe("real floor and label registry read/update/restore",registry)
    def final_check():
        assert y.check_config() is True
    probe("final Core configuration validation",final_check)
print(f"BRIDGE_REAL_CORE_QA {passed} passed / {len(failures)} failed",flush=True)
if failures:raise SystemExit(1)
