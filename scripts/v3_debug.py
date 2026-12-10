import json, collections, datetime, math
from pathlib import Path
D=Path("data")
def load(n): return json.loads((D/n).read_text())
weights=[6,5,5,5,4,6,3,3,4,3,1,7,5,4,4,5,4,4,2,3,2,2,2,1,3,2,3,2]
assert sum(weights)==100
rows=load("deepseek-candidate.json")["records"]
ledger=load("verification-ledger.json")["tasks"]
formal=load("model-history.json")["records"]
series=collections.defaultdict(lambda:collections.defaultdict(set))
for r in rows:
    if r.get("issues") or not isinstance(r.get("value"),(int,float)) or not math.isfinite(r["value"]): continue
    try:
        date=datetime.date.fromisoformat(r["date"])
        p=datetime.datetime.fromisoformat(r["published_at"])
        if p.tzinfo is None or p>datetime.datetime.combine(date,datetime.time(20),datetime.timezone(datetime.timedelta(hours=8))): continue
    except (ValueError,TypeError,KeyError): continue
    if not datetime.date(2026,11,10)<=date<=datetime.date(2026,12,9): continue
    if r.get("refinery"): continue
    key=tuple(str(r.get(k)) for k in ("id","grade","series","scope","unit","source_name","session","contract"))
    series[key][date].add(r["value"])
def sign(x): return (x>0)-(x<0)
def score(x,thresholds): return sign(x)*25*sum(abs(x)>=t for t in thresholds)
out=[]
for key,days in series.items():
    clean=sorted((d,next(iter(v))) for d,v in days.items() if len(v)==1)
    item={"series":key,"days":len(clean),"conflict_days":sum(len(v)>1 for v in days.values()),"experiments":{}}
    if key[0] in ("diesel_price","gasoline92_price","brent","wti","sc") and len(clean)>=3:
        for lag in (1,3,5):
            for horizon in (1,3,7):
                trials=[]
                for i in range(lag,len(clean)-horizon):
                    d,v=clean[i]; old=clean[i-lag][1]; future=clean[i+horizon][1]
                    if old<=0 or v<=0: continue
                    change=100*(v/old-1)
                    pred=score(change,[.3,1,2,3])
                    actual=sign(future-v)
                    trials.append({"date":str(d),"target_date":str(clean[i+horizon][0]),"score":pred,"actual":actual,"correct":sign(pred)==actual})
                item["experiments"][f"quote_lag{lag}_horizon{horizon}"]={"n":len(trials),"accuracy":sum(t["correct"] for t in trials)/len(trials) if trials else None,"trials":trials}
    if key[0] in ("diesel_sales_ratio","gasoline_sales_ratio"):
        tests=[]
        for i in range(1,len(clean)):
            d,v=clean[i]; prev=clean[i-1][1]
            if (d-clean[i-1][0]).days!=1: continue
            base=score(v-prev,[5,10,20,30])
            factor=.4 if v<60 else .6 if v<80 else .8 if v<100 else 1
            tests.append({"date":str(d),"ratio":v,"change":v-prev,"base":base,"experimental":base*factor if base>0 else base})
        item["sales_low_base_test"]=tests
    out.append(item)
report={"status":"experimental_only","candidate_count":len(rows),"ledger_tasks":len(ledger),"formal_count":len(formal),"weights":weights,"series":sorted(out,key=lambda x:-x["days"]),"limitations":["Candidate evidence not independently verified; no formal PTI or procurement advice.","Quote horizons are observation counts, not calendar days.","Exact series keys deliberately prevent mixing; missing session remains unknown.","No 52-week history, actual margins, inventory trajectory or executable freight quotes; full B0-B5 and ten-model validation blocked.","Sales correction is a sensitivity test, not predictive validation."]}
(D/"v3-debug-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps({k:v for k,v in report.items() if k!="series"},ensure_ascii=False))
print("series",len(out),"experiments",sum(len(x["experiments"]) for x in out))
