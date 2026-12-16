"""Local-only numeric helper observations; never return source values remotely."""
import math
import re
import statistics
from datetime import datetime
from bridge import BridgeError
from extended_read import SECRET
UNIT=re.compile(r"[A-Za-z0-9 °%µμ²³/._-]{1,24}\Z")
def valid_unit(v):
    return v is None or isinstance(v,str) and UNIT.fullmatch(v) is not None and not SECRET.search(v)
def snapshot(ids,read):
    values=[]
    units=[]
    for e in ids:
        row=read("states/"+e)
        if not isinstance(row,dict) or row.get("entity_id")!=e or not isinstance(row.get("attributes"),dict) or not isinstance(row.get("state"),str) or len(row["state"])>64:raise BridgeError("NUMERIC_STATE_UNVERIFIED")
        try:v=float(row["state"])
        except (ValueError,TypeError,OverflowError):raise BridgeError("NUMERIC_STATE_UNVERIFIED") from None
        unit=row["attributes"].get("unit_of_measurement")
        if not math.isfinite(v) or abs(v)>1e12 or not valid_unit(unit):raise BridgeError("NUMERIC_STATE_UNVERIFIED")
        values.append(v);units.append(unit)
    if not units or any(u!=units[0] for u in units):raise BridgeError("NUMERIC_UNIT_MISMATCH")
    return units[0],values
def expected(mode,values):
    if mode=="min":return min(values)
    if mode=="max":return max(values)
    if mode=="sum":return math.fsum(values)
    if mode=="difference" and len(values)==2:return values[0]-values[1]
    if mode=="mean":return math.fsum(values)/len(values)
    if mode=="median":return statistics.median(values)
    if mode=="range":return max(values)-min(values)
    if mode=="stdev" and len(values)>=2:return statistics.stdev(values)
    if mode=="product":return math.prod(values)
    if mode=="first_available":return values[0]
    raise BridgeError("INVALID_CONFIGURATION")
def selected_snapshot(ids,read,mode):
    rows={}
    def capture(path):
        row=read(path)
        rows[path]=row
        return row
    unit,values=snapshot(ids,capture)
    stamps=[]
    if mode=="last":
        for e in ids:
            raw=rows["states/"+e].get("last_updated")
            if not isinstance(raw,str) or len(raw)>40 or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)",raw):raise BridgeError("NUMERIC_STATE_UNVERIFIED")
            try:stamp=datetime.fromisoformat(raw.replace("Z","+00:00"))
            except (ValueError,TypeError,OverflowError):raise BridgeError("NUMERIC_STATE_UNVERIFIED") from None
            if stamp.utcoffset() is None:raise BridgeError("NUMERIC_STATE_UNVERIFIED")
            stamps.append(stamp)
    return unit,values,stamps

def prepare(ids,read,mode):
    unit,values,_=selected_snapshot(ids,read,mode)
    if mode=="product":
        # A product of dimensional quantities cannot keep the same unit.
        result=expected(mode,values)
        if unit is not None or not math.isfinite(result) or abs(result)>1e12:raise BridgeError("NUMERIC_STATE_UNVERIFIED")
    return unit

def verify(ids,result,read,mode,unit):
    if mode not in ("last","first_available","product"):
        a=snapshot(ids,read)
        observed=snapshot([result],read)
        b=snapshot(ids,read)
        if a!=b or a[0]!=unit or observed[0]!=unit or not math.isclose(observed[1][0],expected(mode,a[1]),rel_tol=1e-9,abs_tol=1e-6):raise BridgeError("WRITE_UNVERIFIED")
        return
    a=selected_snapshot(ids,read,mode)
    row=read("states/"+result)
    observed=snapshot([result],lambda path:row)
    b=selected_snapshot(ids,read,mode)
    if a!=b or a[0]!=unit or observed[0]!=unit:raise BridgeError("WRITE_UNVERIFIED")
    if mode=="product":
        want=expected(mode,a[1])
        if unit is not None or not math.isfinite(want) or abs(want)>1e12:raise BridgeError("WRITE_UNVERIFIED")
    else:
        index=max(range(len(ids)),key=lambda i:a[2][i]) if mode=="last" else 0
        key="last_entity_id" if mode=="last" else "first_available_entity_id"
        if row["attributes"].get(key)!=ids[index]:raise BridgeError("WRITE_UNVERIFIED")
        want=a[1][index]
    if not math.isclose(observed[1][0],want,rel_tol=1e-9,abs_tol=1e-6):raise BridgeError("WRITE_UNVERIFIED")
