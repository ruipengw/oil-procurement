import os,json
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from deepseek_history import collect
def run(task):
    group,indicator=task
    try:
        rows,stats=collect(group,date(2026,12,9),date(2026,12,9),indicator)
        return {"indicator":indicator,"rows":len(rows),"clean":sum(not x.get("issues") for x in rows),"response_status":stats.get("response_status"),"searches":stats.get("searches",0),"status":stats.get("status")}
    except Exception as e:
        return {"indicator":indicator,"error":type(e).__name__,"http_status":getattr(e,"code",None)}
if __name__=="__main__":
    assert os.getenv("DEEPSEEK_API_KEY"),"missing API key"
    tasks=[("price","diesel_price"),("price","gasoline92_price"),("sales","diesel_sales_ratio"),("sales","gasoline_sales_ratio"),("crude","brent"),("crude","wti")]
    with ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(run,tasks))
    print(json.dumps(results,ensure_ascii=False,indent=2))
    assert all(x.get("response_status")=="completed" and x.get("searches",0)>0 and x.get("rows",0)>0 for x in results),"live collection incomplete"
