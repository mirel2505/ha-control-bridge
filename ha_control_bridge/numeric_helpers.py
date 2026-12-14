"""Local-only numeric helper observations; never return source values remotely."""
import math
import re
import statistics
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
    if mode=="mean":return math.fsum(values)/len(values)
    if mode=="median":return statistics.median(values)
    if mode=="range":return max(values)-min(values)
    if mode=="stdev" and len(values)>=2:return statistics.stdev(values)
    raise BridgeError("INVALID_CONFIGURATION")
def verify(ids,result,read,mode,unit):
    a=snapshot(ids,read)
    observed=snapshot([result],read)
    b=snapshot(ids,read)
    if a!=b or a[0]!=unit or observed[0]!=unit or not math.isclose(observed[1][0],expected(mode,a[1]),rel_tol=1e-9,abs_tol=1e-6):raise BridgeError("WRITE_UNVERIFIED")
