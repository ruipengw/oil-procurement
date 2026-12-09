import os,json,datetime,urllib.request,pathlib
root=pathlib.Path(__file__).resolve().parents[1]
path=root/'ai-market.json'
now=datetime.datetime.now(datetime.timezone.utc)
day=(now+datetime.timedelta(hours=8)).date().isoformat()
try: old=json.loads(path.read_text())
except (OSError,ValueError): old={}
out={'checked_at':now.isoformat(),'status':'pending','report':old.get('report'),'report_at':old.get('report_at'),'sources':old.get('sources',[])}
key=os.environ.get('OPENAI_API_KEY')
if not key: out['status']='missing_key'
else:
 try:
  prompt=f"""北京时间日期 {day}。搜索隆众资讯、Mysteel能源化工、金联创、卓创、生意社、EIA、国家发改委公开且允许引用的信息。为陕西榆林柴油采购提供中文简报。优先山东地炼0号柴油区域均价、昨日变化、柴油产销率、东营滨州淄博潍坊报价、垦利仅参考、库存、开工率、原油、国内调价。每个数字注明观测日期、发布时间（未知则注明）、单位、来源并附网页引用。不同牌号和统计口径不混用。区分当天与旧数据；无法核实写缺失，不推算或编造。只输出事实和缺口，不给PTI/PVI分数或采购建议，不声称实时。仅摘要公开资料，不复制付费内容。"""
  body={'model':os.getenv('OPENAI_MODEL') or 'gpt-6.2-astra','tools':[{'type':'web_search','search_context_size':'medium','filters':{'allowed_domains':['oilchem.net','mysteel.com','315i.com','sci99.com','100ppi.com','eia.gov','ndrc.gov.cn']}}],'tool_choice':'required','input':prompt,'max_output_tokens':4500,'store':False}
  req=urllib.request.Request('https://api.openai.com/v1/responses',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
  with urllib.request.urlopen(req,timeout=240) as res: obj=json.load(res)
  if obj.get('status')!='completed': raise ValueError('incomplete response')
  parts=[]; sources=[]
  for item in obj.get('output',[]):
   for c in item.get('content',[]):
    if c.get('type')=='output_text':
     parts.append(c['text'])
     for a in c.get('annotations',[]):
      if a.get('type')=='url_citation' and a.get('url','').startswith('https://'): sources.append({'url':a['url'],'title':a.get('title','来源')})
  if not parts or not sources: raise ValueError('missing cited report')
  out.update(status='ok',report='\n'.join(parts),report_at=now.isoformat(),sources=list({s['url']:s for s in sources}.values()))
 except Exception as e: out.update(status='error',error=type(e).__name__,http_status=getattr(e,'code',None))
path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
