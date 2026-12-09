import os,json,urllib.request,re,math
from datetime import datetime,timezone,timedelta,date
from pathlib import Path
day=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
key=os.environ["DEEPSEEK_API_KEY"]
out={"date":day,"tests":[]}
for fuel in ["柴油","汽油"]:
 for domain in ["oilchem.net mysteel.com","315i.com","sci99.com"]:
    row={"fuel":fuel,"domains":domain,"observations":[],"attempts":[]}
    for attempt in range(2):
     try:
        prompt=f"北京时间{day}。仅针对{domain}的公开内容搜索山东独立炼厂{fuel}产销率（产销比），今日优先及最近5日。逐站使用site查询，找到网页后调用deepseek_read_url读取原文。区分午间、全天、样本范围，不得将开工率或销量增长率当产销率。只输出JSON对象，键 observations 为数组，每条含 value（百分数数值，如109）、date（YYYY-MM-DD）、published_at、scope、period（午间或全天等）、source_url、source_name、evidence（原文短句）。没有数据返回空数组。最多8条。不要Markdown或解释。"
        payload={"model":"deepseek-flash","input":prompt,"tools":[{"type":"deepseek_web_search"},{"type":"deepseek_read_url"}],"max_output_tokens":4000,"stream":False}
        req=urllib.request.Request("https://api.deepseek.com/v1/responses",data=json.dumps(payload).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=180) as res: obj=json.load(res)
        urls=set(); parts=[]
        for item in obj.get("output",[]):
            if item.get("type")=="web_search_call" and item.get("status")=="completed":
                for s in item.get("action",{}).get("sources",[]):
                    if s.get("url","").startswith("https://"): urls.add(s["url"])
            for c in item.get("content",[]):
                if c.get("type")=="output_text": parts.append(c.get("text",""))
        raw="\n".join(parts).strip()
        info={"usage":obj.get("usage",{}),"raw":raw,"sources":sorted(urls),"status":obj.get("status")}
        row["attempts"].append(info)
        if obj.get("status")!="completed": raise ValueError("incomplete")
        start=raw.find("{")
        if start<0: raise ValueError("no JSON")
        parsed=json.JSONDecoder().raw_decode(raw[start:])[0]
        from urllib.parse import urlparse
        for x in parsed["observations"]:
            try:
                host=urlparse(x["source_url"]).hostname or ""
                assert any(host==d or host.endswith("."+d) for d in domain.split())
                assert x["source_url"] in urls and type(x["value"]) in (int,float) and math.isfinite(x["value"]) and x["value"]>=0
                assert date.fromisoformat(x["date"])<=date.fromisoformat(day)
                assert all(x.get(k) for k in ["scope","period","evidence"])
                row["observations"].append(x)
            except Exception: pass
        break
     except Exception as e:
        row["attempts"].append({"error":str(getattr(e,"code",type(e).__name__))})
    out["tests"].append(row)
    Path("sales-audit.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print(fuel,domain,len(row["observations"]))
