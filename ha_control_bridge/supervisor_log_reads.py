"""Fixed, bounded log sampling via Core's authorized Supervisor proxy.
Never return log text, cursors, identifiers inside messages or stack traces.
"""
from datetime import datetime, timezone, timedelta
import math
import os
import re
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from bridge import BridgeError, NoRedirect
from core_reads import instant, stamp
from extended_read import SECRET

SYSTEM_SOURCES=("core","supervisor","host","dns","audio","multicast")
SLUG=re.compile(r"[a-z0-9_][a-z0-9_-]{0,79}\Z")
LINE=re.compile(r"^(\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)) (.*)$")
LEVEL=re.compile(r"^(?:(?:\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)?|\d\d:\d\d:\d\d)\s+)?(?:\[)?(DEBUG|INFO|WARNING|ERROR|CRITICAL)(?:\]|\s|:)",re.I)
MAX_BYTES=524288
SAMPLE_LINES=1000

def log_source(value):
    if not isinstance(value,str):return False
    return value in SYSTEM_SOURCES or value.startswith("app:") and value[4:]!="self" and bool(SLUG.fullmatch(value[4:])) and not SECRET.search(value[4:])

def fetch_log(source,start,end,token=None,opener=None):
    if not log_source(source):raise BridgeError("INVALID_ARGUMENTS")
    token=os.environ.get("SUPERVISOR_TOKEN") if token is None else token
    if not token:raise BridgeError("SUPERVISOR_TOKEN_MISSING")
    path="addons/"+source[4:] if source.startswith("app:") else source
    # The app's native Supervisor API grant is used, not Core's blocked
    # hassio proxy. No caller URL, headers or follow stream is accepted.
    req=Request("http://supervisor/"+path+"/logs?format=timestamp&no_colors=1",method="GET",headers={
        "Authorization":"Bearer "+token,"Accept":"text/plain","Accept-Encoding":"identity",
        "Range":f"realtime={start.timestamp():.6f}:{math.floor(end.timestamp())+1}:{SAMPLE_LINES}"})
    try:
        deadline=time.monotonic()+8
        with (opener or build_opener(ProxyHandler({}),NoRedirect())).open(req,timeout=5) as response:
            if response.headers.get("Content-Type","").split(";")[0].strip().lower()!="text/plain" or response.headers.get("Content-Encoding","identity")!="identity":
                raise BridgeError("INVALID_UPSTREAM_RESPONSE")
            data=bytearray()
            while True:
                if time.monotonic()>deadline:raise BridgeError("UPSTREAM_UNREACHABLE")
                chunk=response.read(min(16384,MAX_BYTES+1-len(data)))
                if not chunk:break
                data.extend(chunk)
                if len(data)>MAX_BYTES:raise BridgeError("RESPONSE_TOO_LARGE")
            return bytes(data).decode("utf-8")
    except HTTPError as exc:
        raise BridgeError({401:"SUPERVISOR_DIRECT_AUTH_REQUIRED",403:"SUPERVISOR_DIRECT_PERMISSION_REQUIRED",404:"SUPERVISOR_ENDPOINT_UNAVAILABLE"}.get(exc.code,"SUPERVISOR_UPSTREAM_FAILED")) from None
    except (OSError,URLError,TimeoutError):raise BridgeError("UPSTREAM_UNREACHABLE") from None
    except UnicodeError:raise BridgeError("INVALID_UPSTREAM_RESPONSE") from None

def read_log_sample(args,ws,fetch=fetch_log,now=None):
    if set(args)-{"dataset","source","start_time","end_time","level","limit"}:raise BridgeError("INVALID_ARGUMENTS")
    sources=args.get("source",["core"])
    limit=args.get("limit",100);level=args.get("level")
    if not isinstance(sources,list) or len(sources)!=1 or not log_source(sources[0]) or type(limit) is not int or not 1<=limit<=500 or ("level" in args and level not in ("debug","info","warning","error","critical")):
        raise BridgeError("INVALID_ARGUMENTS")
    source=sources[0]
    if level is not None and source not in ("core","supervisor"):raise BridgeError("INVALID_ARGUMENTS")
    now=now or datetime.now(timezone.utc)
    end=instant(args["end_time"]) if "end_time" in args else now
    start=instant(args["start_time"]) if "start_time" in args else end-timedelta(minutes=15)
    if not start<end<=now+timedelta(seconds=60) or end-start>timedelta(hours=24):raise BridgeError("INVALID_RANGE")
    if source.startswith("app:"):
        data=ws("supervisor/api",{"endpoint":"/addons","method":"get"})
        if not isinstance(data,dict) or data.get("result")=="error":raise BridgeError("ADMIN_READ_FAILED")
        data=data.get("data",data)
        rows=data.get("addons") if isinstance(data,dict) else None
        if not isinstance(rows,list) or len(rows)>5000:raise BridgeError("INVALID_UPSTREAM_RESPONSE")
        if sum(isinstance(row,dict) and row.get("slug")==source[4:] for row in rows)!=1:raise BridgeError("NOT_FOUND")
    body=fetch(source,start,end)
    if not isinstance(body,str) or len(body.encode("utf-8"))>MAX_BYTES:raise BridgeError("RESPONSE_TOO_LARGE")
    lines=body.splitlines()
    if len(lines)>20000:raise BridgeError("RESPONSE_TOO_LARGE")
    records=[];unparsed=0;outside=0
    severity_counts={k:0 for k in ("debug","info","warning","error","critical","unknown")}
    for line in lines:
        match=LINE.fullmatch(line)
        if not match:
            unparsed+=1
            continue
        try:ts=instant(match[1].replace(" ","T"))
        except BridgeError:
            unparsed+=1
            continue
        if not start<=ts<=end:
            outside+=1
            continue
        inferred=LEVEL.match(match[2]) if source in ("core","supervisor") else None
        severity=inferred[1].lower() if inferred else None
        severity_counts[severity or "unknown"]+=1
        if level and severity!=level:continue
        records.append({"timestamp":stamp(ts),"level":severity})
    # Even successful Core responses can end early, and continuation
    # lines may contain timestamp-like text. This is a sample, not
    # an authoritative count of journal records.
    records.sort(key=lambda r:r["timestamp"])
    in_window=sum(severity_counts.values())
    reason=("records_returned" if records else "empty_sample" if not lines else
            "no_parseable_records" if unparsed==len(lines) else
            "outside_window" if not in_window else "level_not_matched")
    coverage={"in_window_lines":in_window,"outside_window_lines":outside,"matched_lines":len(records),
              "severity_counts":severity_counts,"reason":reason}
    return {"dataset":"supervisor_log_sample","source":source,"start_time":stamp(start),"end_time":stamp(end),"result":records[:limit],
            "scanned_lines":len(lines),"unparsed_lines":unparsed,"output_limited":len(records)>limit,"complete":False,
            "filtered":True,"scope":"timestamped_log_sample","sample_coverage":coverage}
