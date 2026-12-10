"""Read-only input audit; no API calls, no automatic admission."""
import json
from pathlib import Path
from collections import Counter, defaultdict
from urllib.parse import urlsplit, urlunsplit

def canonical(url):
    if not isinstance(url,str) or "…" in url: return None
    try:
        p=urlsplit(url)
        if p.scheme not in ("http","https") or not p.hostname: return None
        return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path,p.query,""))
    except ValueError: return None

def analyze(candidates,tasks):
    reports=defaultdict(list)
    usage=Counter()
    by_id=Counter()
    slots=Counter()
    issues=Counter()
    for row in candidates:
        issues.update(row.get("issues") or [])
    for key,t in tasks.items():
        u=t.get("usage") or {}
        for field in ("input_tokens","output_tokens","total_tokens"):
            usage[field]+=u.get(field,0) or 0
        usage["cached_tokens"]+=(u.get("input_tokens_details") or {}).get("cached_tokens",0) or 0
        usage.update({k:v for k,v in (u.get("server_tool_use") or {}).items() if isinstance(v,int)})
        by_id[t.get("id","unknown")]+=u.get("total_tokens",0) or 0
        slots[(t.get("id"),t.get("date"),t.get("channel"))]+=1
        for n,e in enumerate(t.get("evidence") or []):
            url=canonical(e.get("source_url"))
            if url:
                reports[url].append({"task":key,"index":n,"id":t.get("id"),"date":t.get("date"),"url_matched":e.get("url_matched",False)})
    index={url:{"references":refs,"status":"candidate_unverified"} for url,refs in reports.items()}
    audit={"candidates":len(candidates),"tasks":len(tasks),"usage_records":sum(bool(t.get("usage")) for t in tasks.values()),"recorded_usage":dict(usage),"usage_by_indicator":dict(by_id),"issues":dict(issues),"unique_task_slots":len(slots),"report_urls":len(index),"reused_report_urls":sum(len({r["task"] for r in refs})>1 for refs in reports.values()),"limitations":["Usage excludes overwritten retries and missing usage records.","URL identity is not independent-source verification.","No evidence is automatically admitted."]}
    return audit,index

def main():
    root=Path("data")
    candidates=json.loads((root/"deepseek-candidate.json").read_text())["records"]
    tasks=json.loads((root/"verification-ledger.json").read_text())["tasks"]
    audit,index=analyze(candidates,tasks)
    for name,obj in (("v16-offline-audit.json",audit),("v16-report-index.json",index)):
        p=root/name
        tmp=p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2))
        tmp.replace(p)
    print(json.dumps(audit,ensure_ascii=False))
if __name__=="__main__": main()
