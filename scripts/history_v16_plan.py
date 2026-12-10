"""Offline planning only. Never promotes evidence or rewrites source records."""
import json,hashlib
from collections import defaultdict,Counter
from pathlib import Path
from history_v16_offline import canonical
ALIASES={}
for target in ("brent","wti","sc"):
    for suffix in ("settle","settlement","futures_settlement"):
        ALIASES[target+"_"+suffix]=target
ALIASES.update({"brent_ice_settlement":"brent","eia_crude_stock_change":"eia_crude_change","eia_crude_stocks_change":"eia_crude_change","eia_crude_stock_change_actual":"eia_crude_change","eia_crude_stock_change_expected":"eia_crude_expected","api_crude_stock_change":"api_crude_change","opec_production_change":"opec_output_change"})
FIELDS=("value","unit","grade","series","scope","refinery","published_at","session","contract")
def digest(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def plan(rows,tasks):
    index=defaultdict(list)
    for key,t in tasks.items():
        for n,e in enumerate(t.get("evidence",[])):
            if e.get("url_matched") is True and canonical(e.get("source_url")):
                index[(t.get("id"),t.get("date"),canonical(e["source_url"]))].append((key,n,e))
    groups=defaultdict(list); mapped=[]; blocked=Counter(); reused=[]; seen=set()
    for row in rows:
        i=row.get("id"); target=ALIASES.get(str(i).lower(),i)
        if target!=i:
            mapped.append({"original_id":i,"proposed_id":target,"record_hash":digest(row),"status":"mapping_review_required"})
            continue
        if row.get("issues"):
            blocked.update(row["issues"]); continue
        url=canonical(row.get("source_url"))
        if not url: blocked["invalid_url"]+=1; continue
        claim={k:row.get(k) for k in FIELDS}
        key=digest([i,row.get("date"),url,claim])
        if key in seen: continue
        seen.add(key)
        matches=[{"task":t,"index":n} for t,n,e in index[(i,row.get("date"),url)] if all(e.get(k)==claim[k] for k in FIELDS)]
        item={"id":i,"date":row.get("date"),"claim":claim,"claim_hash":key}
        if matches: reused.append({**item,"references":matches,"status":"review_required"})
        else: groups[url].append(item)
    return {"status":"offline_plan_only","mapping_proposals":mapped,"blocked_issues":dict(blocked),"reusable_claims":reused,"report_queue":[{"url":u,"claims":v} for u,v in sorted(groups.items())]}
def main():
    p=Path("data")
    rows=json.loads((p/"deepseek-candidate.json").read_text())["records"]
    tasks=json.loads((p/"verification-ledger.json").read_text())["tasks"]
    result=plan(rows,tasks)
    tmp=p/"v16-plan.tmp"; tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2)); tmp.replace(p/"v16-plan.json")
    print({k:len(v) for k,v in result.items() if isinstance(v,(list,dict))})
if __name__=="__main__": main()
