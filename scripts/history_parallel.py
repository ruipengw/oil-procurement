"""Parallel network workers; single writer; resumable per-task checkpoints."""
import os,json,hashlib,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import date
from pathlib import Path
from deepseek_history import groups,collect,atomic,pending,candidate
from history_quality import audit
from history_checkpoint import checkpoint
def token(task):
    return hashlib.sha256(json.dumps(task,sort_keys=True).encode()).hexdigest()
def execute(task):
    g,a,b,ids=task
    accumulated={}
    stats={}
    for attempt in range(3):
        try:
            rows,stats=collect(g,date.fromisoformat(a),date.fromisoformat(b),ids)
            for x in rows: accumulated[token({k:v for k,v in x.items() if k not in ("raw_path","collected_at")})]=x
            if rows and stats.get("response_status")=="completed" and all(any(x.get("id")==i and not x.get("issues") for x in rows) for i in ids.split()): return {"rows":list(accumulated.values()),"stats":stats,"status":"complete"}
        except Exception as e:
            stats={"error":type(e).__name__,"http_status":getattr(e,"code",None)}
        time.sleep(2**attempt)
    return {"rows":list(accumulated.values()),"stats":stats,"status":"retry"}
def main():
    report=audit()
    batches={}
    for gap in report["gaps"]:
        k=(gap["group"],gap["start"],gap["end"])
        batches.setdefault(k,[]).append(gap["id"])
    tasks=[(*k," ".join(ids[n:n+3])) for k,ids in batches.items() for n in range(0,len(ids),3)]
    path=Path("data/v15-checkpoints"); path.mkdir(exist_ok=True)
    def identity(x): return token({k:v for k,v in x.items() if k not in ("raw_path","collected_at")})
    known={identity(x) for x in pending["records"]}
    def merge(result):
        for x in result["rows"]:
            h=identity(x)
            if h not in known: pending["records"].append(x); known.add(h)
        atomic(candidate,pending)
    todo=[]
    for task in tasks:
        p=path/(token(task)+".json")
        if p.exists():
            result=json.loads(p.read_text())
            if result["status"]=="complete": merge(result); continue
        todo.append(task)
    with ThreadPoolExecutor(max_workers=int(os.getenv("V15_WORKERS","6"))) as pool:
        futures={pool.submit(execute,t):t for t in todo}
        for n,f in enumerate(as_completed(futures),1):
            t=futures[f]; result=f.result()
            atomic(path/(token(t)+".json"),result)
            merge(result)
            print(t,result["status"],len(result["rows"]),flush=True)
            checkpoint(n)
    audit()
    checkpoint(len(todo),force=True)
if __name__=="__main__": main()
