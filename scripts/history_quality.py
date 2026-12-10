"""Audit and targeted repair; never promote search candidates to verified data."""
import os,json,re
from collections import Counter,defaultdict
from datetime import date,timedelta,datetime,timezone
from deepseek_history import groups,collect,atomic,candidate,pending,db,save,root
A=date(2026,11,10); B=date(2026,12,9)
daily={"diesel_price","gasoline92_price","gasoline_sales_ratio","diesel_sales_ratio","brent","wti","sc","usd_cny","composite_crude_change","expected_adjustment"}
aliases={k+"_"+s:k for k in ("brent","wti","sc") for s in ("settle","settlement","futures_settlement")}
allowed={i:g for g,(ids,_) in groups.items() for i in ids.split()}
def audit():
    rows=[]; issues=Counter(); seen=set(); slots=defaultdict(list)
    for original in pending["records"]:
        x=dict(original); old=x.get("id",""); base=re.sub(r"_20\d{6}$","",old)
        x["normalized_id"]=aliases.get(base,old)
        flags=set(x.get("issues",[]))
        if x["normalized_id"]!=old: flags.add("alias_requires_review")
        try:
            day=date.fromisoformat(x["date"])
            if not A<=day<=B: flags.add("outside_project_window")
        except (ValueError,KeyError,TypeError): flags.add("invalid_date")
        if x["normalized_id"] not in allowed: flags.add("unknown_indicator")
        if x["normalized_id"] in ("brent","wti","sc") and not re.search(r"20\d{2}|\d{4}|合约",str(x.get("series",""))): flags.add("contract_requires_review")
        if x["normalized_id"] in ("diesel_price","gasoline92_price") and (x.get("refinery") or not re.search("成交",str(x.get("series","")))): flags.add("not_regional_transaction")
        identity=json.dumps([x.get(k) for k in ("normalized_id","date","series","scope","grade","refinery","unit","value","source_url","published_at")],ensure_ascii=False,sort_keys=True)
        if identity in seen: continue
        seen.add(identity)
        x["audit_issues"]=sorted(flags); x["status"]="candidate_unverified"
        issues.update(flags); rows.append(x)
        if not flags: slots[(x["normalized_id"],x.get("date"))].append(x)
    gaps=[]
    for i,g in allowed.items():
        if i in daily:
            for n in range((B-A).days+1):
                day=A+timedelta(days=n)
                if i not in ("diesel_sales_ratio","gasoline_sales_ratio") and day.weekday()>=5: continue
                if not slots.get((i,str(day))): gaps.append({"group":g,"id":i,"start":str(day),"end":str(day),"reason":"no_clean_candidate"})
        elif not any(k[0]==i for k in slots): gaps.append({"group":g,"id":i,"start":str(A),"end":str(B),"reason":"no_clean_candidate_in_window"})
    conflicts=[]
    for (i,d),items in slots.items():
        by=defaultdict(set)
        for x in items: by[tuple(str(x.get(k)) for k in ("series","scope","grade","refinery","unit","published_at"))].add(x.get("value"))
        for k,v in by.items():
            if len(v)>1: conflicts.append({"id":i,"date":d,"series_key":k,"values":sorted(v)})
    report={"generated_at":datetime.now(timezone.utc).isoformat(),"input":len(pending["records"]),"deduplicated":len(rows),"clean_candidates":sum(not x["audit_issues"] for x in rows),"verified":0,"issues":dict(issues),"gaps":gaps,"conflicts":conflicts,"status":"partial" if gaps or conflicts else "awaiting_verification","coverage_is_provisional":True}
    atomic(root/"history-quality.json",report)
    atomic(root/"history-audited.json",{"records":rows,"status":"candidate_unverified"})
    atomic(root/"model-history.json",{"schema":1,"status":"blocked_pending_independent_verification","records":[],"quality_report":"history-quality.json","missing":gaps})
    return report
if __name__=="__main__":
    report=audit()
    if os.getenv("REPAIR")=="1":
        if not os.getenv("DEEPSEEK_API_KEY"): raise SystemExit("missing API key")
        for gap in report["gaps"]:
            i=gap["id"]; g=gap["group"]; a=date.fromisoformat(gap["start"]); b=date.fromisoformat(gap["end"])
            try:
                rows,stats=collect(g,a,b,i)
                pending["records"].extend(rows); atomic(candidate,pending)
                db["runs"].append({"group":g,"start":str(a),"end":str(b),"repair_id":i,"candidates":len(rows),"accepted":0,**stats}); save()
            except Exception as e:
                db["runs"].append({"group":g,"repair_id":i,"start":str(a),"end":str(b),"status":"error","error":type(e).__name__}); save()
        report=audit()
    print(json.dumps({k:v for k,v in report.items() if k not in ("gaps","conflicts")},ensure_ascii=False))
