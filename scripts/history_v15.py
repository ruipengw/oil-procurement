"""V1.5 conservative admission and as-of model interface."""
import json,math,hashlib
from pathlib import Path
from datetime import datetime,date
from collections import defaultdict
ROOT=Path("data")
def read(name,default):
    p=ROOT/name
    return json.loads(p.read_text()) if p.exists() else default
def write(name,obj):
    p=ROOT/name; t=p.with_suffix(".tmp")
    t.write_text(json.dumps(obj,ensure_ascii=False,indent=2)); t.replace(p)
def timestamp(s):
    t=datetime.fromisoformat(s)
    if t.tzinfo is None: raise ValueError("timezone required")
    return t
def fingerprint(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def validate(x):
    for k in ("id","date","published_at","available_at","unit","series","scope","source_url","original_publisher","evidence","reviewer","reviewed_at","session"):
        if not isinstance(x.get(k),str) or not x[k].strip(): raise ValueError("missing "+k)
    date.fromisoformat(x["date"])
    if timestamp(x["available_at"])<timestamp(x["published_at"]): raise ValueError("availability before publication")
    if timestamp(x["reviewed_at"])<timestamp(x["published_at"]): raise ValueError("review before publication")
    if type(x.get("value")) not in (int,float) or not math.isfinite(x["value"]): raise ValueError("invalid value")
    if not x["source_url"].startswith("https://"): raise ValueError("invalid source")
    if x["id"] in ("diesel_price","gasoline92_price","gasoline95_price"):
        grades={"diesel_price":{"0#","-10#","-20#"},"gasoline92_price":{"92#"},"gasoline95_price":{"95#"}}
        if x.get("grade") not in grades[x["id"]] or x["unit"]!="元/吨" or "山东" not in x["scope"] or x.get("refinery"): raise ValueError("price scope/grade/unit")
    if x["id"] in ("brent","wti","sc") and not x.get("contract"): raise ValueError("missing contract")
    if x.get("decision")!="approved" or x.get("original_checked") is not True or x.get("unresolved_conflict") is not False: raise ValueError("review incomplete")
def series_key(x):
    return tuple(x.get(k) or "" for k in ("id","series","scope","grade","unit","session","contract","original_publisher","refinery"))
def build():
    candidates=read("deepseek-candidate.json",{"records":[]})["records"]
    ledger=read("verification-ledger.json",{"tasks":{}})["tasks"]
    reviews=read("history-reviewed.json",{"records":[]})["records"]
    evidence={(fingerprint(e),t.get("id"),t.get("date")):e for t in ledger.values() for e in t.get("evidence",[]) if e.get("url_matched") is True}
    accepted=defaultdict(list); rejected=[]
    for x in reviews:
        try:
            validate(x)
            e=evidence.get((x.get("evidence_hash"),x["id"],x["date"]))
            if not e or any(e.get(k)!=x.get(k) for k in ("value","unit","grade","scope","source_url","published_at","original_publisher","series","session","contract")): raise ValueError("evidence mismatch")
            accepted[(series_key(x),x["date"])].append(x)
        except (ValueError,TypeError,KeyError) as exc: rejected.append({"record":x,"reason":str(exc)})
    rows=[]
    for key,items in accepted.items():
        if len({x["value"] for x in items})!=1:
            rejected.extend({"record":x,"reason":"same series conflict"} for x in items)
        else: rows.append(min(items,key=lambda x:timestamp(x["available_at"])))
    rows.sort(key=lambda x:(x["id"],x["date"],x["series"]))
    write("model-history.json",{"schema":2,"status":"partial_verified" if rows else "blocked_pending_review","records":rows})
    write("v15-quality.json",{"candidate_count":len(candidates),"verification_tasks":len(ledger),"evidence_count":len(evidence),"review_count":len(reviews),"admitted":len(rows),"rejected":rejected})
def as_of(cutoff):
    t=timestamp(cutoff)
    return [x for x in read("model-history.json",{"records":[]})["records"] if timestamp(x["available_at"])<=t and timestamp(x["reviewed_at"])<=t and date.fromisoformat(x["date"])<=t.date()]
if __name__=="__main__": build()
