import csv, io, json, datetime, urllib.request, pathlib, time, math
ROOT=pathlib.Path(__file__).resolve().parents[1]
OUT=ROOT/'market.json'
HISTORY_OBSERVATIONS = 60
now=datetime.datetime.now(datetime.timezone.utc)
try: old=json.loads(OUT.read_text())
except (OSError,ValueError): old={}
result={'checked_at':now.isoformat(),'series':{},'shandong':{'status':'unavailable','reason':'尚无已验证且允许自动采集的免费山东地炼接口；请手动录入。'}}
for key,series in [('brent','DCOILBRENTEU'),('wti','DCOILWTICO')]:
    url='https://fred.stlouisfed.org/graph/fredgraph.csv?id='+series
    try:
        req=urllib.request.Request(url,headers={'User-Agent':'oil-procurement-public-data/1.0'})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req,timeout=25) as resp: raw=resp.read().decode('utf-8-sig')
                break
            except Exception:
                if attempt==2: raise
                time.sleep(2**attempt)
        rows=[]
        for row in csv.DictReader(io.StringIO(raw)):
            try:
                date=row.get('observation_date') or row.get('DATE')
                datetime.date.fromisoformat(date)
                value=float(row[series])
                if not 0<value<1000: continue
                rows.append({'date':date,'value':value})
            except (ValueError,TypeError,KeyError): continue
        rows.sort(key=lambda x:x['date'])
        if len(rows)<2: raise ValueError('insufficient observations')
        a,b=rows[-2:]
        result['series'][key]={'status':'ok','source':'FRED / EIA','url':'https://fred.stlouisfed.org/series/'+series,'date':b['date'],'value':b['value'],'change_pct':round((b['value']/a['value']-1)*100,3),'previous_date':a['date'],'history':rows[-HISTORY_OBSERVATIONS:],'fetched_at':now.isoformat()}
    except Exception as exc:
        try:
            # EIA public historical spot-price workbook, independent of FRED transport.
            import pandas as pd
            code={'brent':'RBRTE','wti':'RWTC'}[key]
            backup='https://www.eia.gov/dnav/pet/hist_xls/'+code+'d.xls'
            req=urllib.request.Request(backup,headers={'User-Agent':'Mozilla/5.0'})
            with urllib.request.urlopen(req,timeout=40) as resp: payload=resp.read()
            df=pd.read_excel(io.BytesIO(payload),sheet_name='Data 1',skiprows=2)
            rows=[]
            for date,value in df.iloc[:,:2].itertuples(index=False,name=None):
                try:
                    day=pd.Timestamp(date).date().isoformat(); v=float(value)
                    if math.isfinite(v) and 0<v<1000: rows.append({'date':day,'value':v})
                except (ValueError,TypeError): continue
            rows.sort(key=lambda x:x['date'])
            if len(rows)<2: raise ValueError('insufficient observations')
            a,b=rows[-2:]
            result['series'][key]={'status':'ok','source':'EIA direct backup','url':backup,'date':b['date'],'value':b['value'],'change_pct':round((b['value']/a['value']-1)*100,3),'previous_date':a['date'],'history':rows[-HISTORY_OBSERVATIONS:],'fetched_at':now.isoformat()}
        except Exception as backup_exc:
            result['series'][key]={**old.get('series',{}).get(key,{}),'status':'error','error':type(exc).__name__,'backup_error':type(backup_exc).__name__}
OUT.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
