"""Persistent, bounded system intent ledger. Local filesystem, no network.
A running record survives process interruption and blocks new execution.
No approval nonce or credential is persisted. Recovered operations are never replayed.
Caller must be the single Bridge process and enforce local authorization.
"""
import json
import os
import sqlite3
import stat
import time
from pathlib import Path
from contextlib import contextmanager
from bridge import BridgeError
from system_operations import parse, PLAN
from extended_read import safe_text, REDACTED
import re
import math

MAX_RECORDS=500
# Keep recent completed projections for reconciliation. Compact older records
# into permanent consumed-ID tombstones (no operation data).
RETAIN_SECONDS=86400
MAX_TOMBSTONES=1000000
MAX_JSON=65536

def fail(code):raise BridgeError(code)

def encoded(value,limit=MAX_JSON):
    try:out=json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)
    except (TypeError,ValueError,RecursionError):fail("INVALID_ARGUMENTS")
    if len(out.encode())>limit:fail("INVALID_ARGUMENTS")
    return out

# Local display only: project fixed fields, never serialize raw configuration,
# credentials, arbitrary options, journal receipts or YAML contents into HTML.
def history_detail(op,observed,stage):
    def identifier(value):
        return value if isinstance(value,str) and len(value)<=180 and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]*",value) and safe_text(value)!=REDACTED else None
    def scalar(value):
        if type(value) is bool:return value
        if type(value) in (int,float) and abs(value)<=1e12 and math.isfinite(value):return value
        if isinstance(value,str) and len(value)<=120 and safe_text(value)!=REDACTED:return value
        return None
    kind=op.get("kind")
    if kind in ("system","configuration","yaml","managed_file"):
        detail={"action":identifier(op.get("action")),"target":identifier(op.get("target") or op.get("config_id") or op.get("path"))}
        if kind=="system" and op.get("action") in ("install_update","install_latest_update"):
            prior=op.get("prior")
            if isinstance(prior,dict):detail["before"]=scalar(prior.get("installed_version"))
            detail["requested"]=scalar(op.get("version"))
            # Do not infer the installed version from the requested value.
            if stage=="done" and isinstance(observed,dict) and observed.get("installed_version")==op.get("version") and isinstance(op.get("version"),str):
                detail["verified"]=scalar(observed["installed_version"])
        if kind=="system" and op.get("action") in ("skip_update","clear_skipped_update"):
            detail["requested"]=scalar(op.get("version"))
            # Never infer a marker or a cleared marker from an absent receipt.
            if stage=="done" and isinstance(observed,dict) and "skipped_version" in observed:
                marker=observed["skipped_version"]
                if op["action"]=="clear_skipped_update" and marker is None:detail["verified"]="Marcaj eliminat"
                elif op["action"]=="skip_update" and isinstance(marker,str) and marker==op.get("version"):detail["verified"]=scalar(marker)
        if kind=="system" and op.get("action") in ("backup_full","backup_partial") and stage=="done" and isinstance(observed,dict):
            detail["backup"]=identifier(observed.get("backup"))
            detail["verification"]=scalar(observed.get("verification"))
            size=observed.get("size_bytes")
            if type(size) is int and 0<size<=10**12:detail["size_bytes"]=size
        return detail
    if isinstance(op.get("service"),str) and isinstance(op.get("entity_id"),str):
        return {"action":identifier(op["service"]),"target":identifier(op["entity_id"]),"before":scalar(op.get("prior")),"requested":scalar(op.get("desired")),"verified":scalar(observed) if stage=="done" else None}
    return {}

def journal_consistency(db):
    """Bounded structural diagnostic, not native execution or archive verification."""
    total,active,missing=db.execute("SELECT count(*), coalesce(sum(stage IN ('running','uncertain')),0), coalesce(sum(stage='done' AND (observed IS NULL OR observed='null')),0) FROM operations").fetchone()
    overlap=db.execute("SELECT 1 FROM operations o JOIN consumed_ids c ON c.id=o.id LIMIT 1").fetchone() is not None
    orphan=db.execute("SELECT 1 FROM receipts r LEFT JOIN operations o ON o.id=r.id WHERE o.id IS NULL LIMIT 1").fetchone() is not None
    return {"consistent":total<=MAX_RECORDS and active<=1 and missing==0 and not overlap and not orphan,
            "records":total,"unresolved":active,"missing_observation":missing,
            "archived_overlap":overlap,"orphan_receipt":orphan}

def journal_payload_summary(db):
    """Read bounded JSON projections; never expose or repair stored content."""
    def unique(pairs):
        out={}
        for key,value in pairs:
            if key in out:raise ValueError("duplicate key")
            out[key]=value
        return out
    def finite(raw):
        value=float(raw)
        if not math.isfinite(value):raise ValueError("nonfinite")
        return value
    def constant(raw):
        raise ValueError("nonfinite")
    def valid(raw,limit,mapping=False):
        if not isinstance(raw,str):return False
        try:
            if len(raw.encode("utf-8"))>limit:return False
            value=json.loads(raw,object_pairs_hook=unique,parse_float=finite,parse_constant=constant)
            return isinstance(value,dict) if mapping else True
        except (ValueError,TypeError,UnicodeError,RecursionError):return False
    invalid=0
    rows=db.execute("SELECT CASE WHEN length(CAST(operation AS BLOB))<=? THEN operation ELSE '' END, CASE WHEN observed IS NULL THEN NULL WHEN length(CAST(observed AS BLOB))<=? THEN observed ELSE '' END FROM operations LIMIT ?",(MAX_JSON,MAX_JSON,MAX_RECORDS+1)).fetchall()
    for operation,observed in rows:
        if not valid(operation,MAX_JSON,True) or observed is not None and not valid(observed,MAX_JSON):invalid+=1
    receipts=db.execute("SELECT CASE WHEN length(CAST(evidence AS BLOB))<=1024 THEN evidence ELSE '' END FROM receipts LIMIT ?",(MAX_RECORDS+1,)).fetchall()
    invalid_receipts=sum(not valid(row[0],1024,True) for row in receipts)
    complete=len(rows)<=MAX_RECORDS and len(receipts)<=MAX_RECORDS
    return {"payloads_valid":complete and invalid==0 and invalid_receipts==0,
            "payload_scan_complete":complete,"invalid_records":invalid,"invalid_receipts":invalid_receipts}

class Journal:
    def __init__(self,directory,clock=time.time):
        self.clock=clock
        self.directory=Path(directory)
        self.path=self.directory/"system-operations.sqlite3"
        self._directory_check()
        try:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        except FileExistsError:pass
        else:
            os.close(fd)
            dfd=os.open(self.directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(dfd)
            finally:os.close(dfd)
        with self._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, operation TEXT NOT NULL, expires INTEGER NOT NULL, stage TEXT NOT NULL CHECK(stage IN ('running','uncertain','done','acknowledged_uncertain')), observed TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS consumed_ids (id TEXT PRIMARY KEY)")
            db.execute("CREATE TABLE IF NOT EXISTS receipts (id TEXT PRIMARY KEY, evidence TEXT NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS operations_retention ON operations(stage,expires)")
    def _compact(self,db):
        # Same transaction as begin: never discard a consumed ID. Retain all
        # unresolved operations, and only compact expired terminal records.
        cutoff=int(self.clock())-RETAIN_SECONDS
        rows=db.execute("SELECT id FROM operations WHERE stage IN ('done','acknowledged_uncertain') AND expires<=? ORDER BY expires,id LIMIT ?",(cutoff,MAX_RECORDS)).fetchall()
        if not rows:return
        if db.execute("SELECT count(*) FROM consumed_ids").fetchone()[0]+len(rows)>MAX_TOMBSTONES:
            fail("SYSTEM_JOURNAL_LIMIT")
        db.executemany("INSERT INTO consumed_ids(id) VALUES (?)",rows)
        db.executemany("DELETE FROM receipts WHERE id=?",rows)
        db.executemany("DELETE FROM operations WHERE id=? AND stage IN ('done','acknowledged_uncertain')",rows)
    def _directory_check(self):
        try:m=self.directory.lstat()
        except OSError:fail("SYSTEM_JOURNAL_UNAVAILABLE")
        if not stat.S_ISDIR(m.st_mode) or m.st_uid!=os.geteuid() or m.st_mode&0o077:fail("SYSTEM_JOURNAL_UNAVAILABLE")
    @contextmanager
    def _transaction(self):
        self._directory_check()
        try:m=self.path.lstat()
        except OSError:fail("SYSTEM_JOURNAL_UNAVAILABLE")
        if not stat.S_ISREG(m.st_mode) or m.st_uid!=os.geteuid() or m.st_nlink!=1 or m.st_mode&0o077:fail("SYSTEM_JOURNAL_UNAVAILABLE")
        db=None
        try:
            db=sqlite3.connect(self.path,timeout=5,isolation_level=None)
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except sqlite3.Error:
            if db is not None:db.rollback()
            fail("SYSTEM_JOURNAL_UNAVAILABLE")
        finally:
            if db is not None:db.close()
    def begin(self,id,args,prior,expires):
        if not isinstance(id,str) or not PLAN.fullmatch(id):fail("INVALID_ARGUMENTS")
        if type(expires) is not int or expires<=0:fail("INVALID_ARGUMENTS")
        self.begin_projected(id,{"kind":"system",**parse(args),"prior":prior},expires)
    def begin_projected(self,id,operation,expires):
        if not isinstance(id,str) or not PLAN.fullmatch(id) or type(expires) is not int or expires<=0 or not isinstance(operation,dict):fail("INVALID_ARGUMENTS")
        # Internal caller passes the public projection, never raw YAML, file content or approval nonce.
        if operation.get("kind") in ("yaml","managed_file") and any(k in operation for k in ("prior","desired","content")):fail("INVALID_ARGUMENTS")
        op=encoded(operation,4096 if operation.get("kind")=="system" else MAX_JSON)
        with self._transaction() as db:
            if db.execute("SELECT 1 FROM operations WHERE id=? UNION ALL SELECT 1 FROM consumed_ids WHERE id=?",(id,id)).fetchone():fail("PLAN_CONSUMED")
            if db.execute("SELECT 1 FROM operations WHERE stage IN ('running','uncertain') LIMIT 1").fetchone():fail("PLAN_BLOCKED")
            if db.execute("SELECT count(*) FROM operations").fetchone()[0]>=MAX_RECORDS:
                self._compact(db)
            if db.execute("SELECT count(*) FROM operations").fetchone()[0]>=MAX_RECORDS:fail("SYSTEM_JOURNAL_LIMIT")
            db.execute("INSERT INTO operations VALUES (?,?,?,'running',NULL)",(id,op,expires))
    def finish(self,id,stage,observed):
        if stage not in ("done","uncertain") or stage=="done" and observed is None:fail("INVALID_ARGUMENTS")
        # Only the fixed adapter's projected results may reach this internal method.
        with self._transaction() as db:
            row=db.execute("SELECT operation FROM operations WHERE id=? AND stage='running'",(id,)).fetchone()
            if row is None:fail("PLAN_CONSUMED")
            op=json.loads(row[0])
            if op.get("kind")=="yaml" and stage=="done":
                from yaml_editor import verified_yaml_observation
                if not verified_yaml_observation(id,op,observed):fail("WRITE_UNVERIFIED")
            value=encoded(observed,4096 if op.get("kind")=="system" else MAX_JSON)
            if db.execute("UPDATE operations SET stage=?, observed=? WHERE id=? AND stage='running'",(stage,value,id)).rowcount!=1:fail("PLAN_CONSUMED")
    def mark_uncertain(self,id):
        """Finalize only an interrupted running intent. Never replace terminal evidence."""
        with self._transaction() as db:
            return db.execute("UPDATE operations SET stage='uncertain' WHERE id=? AND stage='running'",(id,)).rowcount==1
    def record_receipt(self,id,evidence):
        value=encoded(evidence,1024)
        with self._transaction() as db:
            if not db.execute("SELECT 1 FROM operations WHERE id=? AND stage='running'",(id,)).fetchone():fail("PLAN_CONSUMED")
            db.execute("INSERT INTO receipts VALUES (?,?)",(id,value))
    def receipt(self,id):
        with self._transaction() as db:
            row=db.execute("SELECT evidence FROM receipts WHERE id=?",(id,)).fetchone()
            return json.loads(row[0]) if row else None
    def reconcile(self,id,observed):
        # Same bound as finish; do not convert absent evidence into success.
        if observed is None:fail("INVALID_ARGUMENTS")
        with self._transaction() as db:
            row=db.execute("SELECT operation FROM operations WHERE id=? AND stage='uncertain'",(id,)).fetchone()
            if row is None:fail("PLAN_CONSUMED")
            op=json.loads(row[0])
            if op.get("kind")=="yaml":
                from yaml_editor import verified_yaml_observation
                if not verified_yaml_observation(id,op,observed):fail("WRITE_UNVERIFIED")
            value=encoded(observed,4096 if op.get("kind")=="system" else MAX_JSON)
            if db.execute("UPDATE operations SET stage='done', observed=? WHERE id=? AND stage='uncertain'",(value,id)).rowcount!=1:fail("PLAN_CONSUMED")
    def recover(self):
        # Startup only, before serving requests; not while an executor is alive.
        with self._transaction() as db:
            return db.execute("UPDATE operations SET stage='uncertain' WHERE stage='running'").rowcount
    def status(self,id):
        with self._transaction() as db:
            row=db.execute("SELECT operation,expires,stage,observed FROM operations WHERE id=?",(id,)).fetchone()
            if row is None and db.execute("SELECT 1 FROM consumed_ids WHERE id=?",(id,)).fetchone():fail("PLAN_ARCHIVED")
        if row is None:fail("PLAN_NOT_FOUND")
        return {"id":id,"operation":json.loads(row[0]),"expires":row[1],"stage":row[2],"observed":json.loads(row[3]) if row[3] is not None else None}
    def unresolved(self):
        with self._transaction() as db:
            rows=db.execute("SELECT id,operation,expires,stage,observed FROM operations WHERE stage IN ('running','uncertain')").fetchall()
        return [{"id":r[0],"operation":json.loads(r[1]),"expires":r[2],"stage":r[3],"observed":json.loads(r[4]) if r[4] is not None else None} for r in rows]
    def consistency_summary(self):
        with self._transaction() as db:
            result=journal_consistency(db)
            payloads=journal_payload_summary(db)
            return {**result,**payloads,"consistent":result["consistent"] and payloads["payloads_valid"]}

    def local_history(self,limit=30,*,detail=False):
        if type(limit) is not int or not 1<=limit<=50:fail("INVALID_ARGUMENTS")
        with self._transaction() as db:
            rows=db.execute("SELECT id,operation,expires,stage,observed FROM operations ORDER BY CASE WHEN stage IN ('running','uncertain') THEN 0 ELSE 1 END, expires DESC,id DESC LIMIT ?",(limit,)).fetchall()
        allowed={"entity","yaml","managed_file","configuration","system"}
        result=[]
        for id,op,expires,stage,observed in rows:
            operation=json.loads(op)
            kind=operation.get("kind","entity")
            item={"id":id,"kind":kind if kind in allowed else "entity","expires":expires,"stage":stage}
            if detail:item["detail"]=history_detail(operation,json.loads(observed) if observed is not None else None,stage)
            result.append(item)
        return result

    def acknowledge(self,id):
        # Reserved for a future locally authenticated decision; no remote caller.
        with self._transaction() as db:
            if db.execute("UPDATE operations SET stage='acknowledged_uncertain' WHERE id=? AND stage='uncertain'",(id,)).rowcount!=1:fail("PLAN_CONSUMED")
