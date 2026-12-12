const REPORT_URL = 'https://raw.githubusercontent.com/ruipengw/oil-procurement/main/data/v33-live-report.json';
const direction = {upward:'价格支撑', downward:'下行压力', neutral:'持平', unknown:'缺少变化依据', mixed:'变化方向不一致'};
const scope = {shandong:'山东独立炼厂', national:'全国独立炼厂'};
const number = value => typeof value === 'number' && Number.isFinite(value) ? value.toFixed(2) : '—';
function element(tag, text, parent, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  parent.append(node);
  return node;
}
export function renderV33(report, root, currentDate) {
  root.replaceChildren();
  element('h2','V3.3 模型 · 挂牌价优先',root);
  element('p','价格规则：挂牌均价优先，缺失时成交均价补缺；回测两个端点使用同一序列。',root);
  element('p',`信息边界：${report.as_of} 北京时间20:00 · 山东优先，全国补缺 · 周度`,root);
  if (report.as_of < currentDate) element('p','当前展示上述信息边界的报告；不代表今日实时行情。',root,'notice');
  const grid=element('div','',root,'grid');
  for (const [fuel,label] of [['gasoline','汽油'],['diesel','柴油']]) {
    const entry=Object.entries(report.fuels||{}).find(([name])=>name.includes(label));
    const item=entry?.[1]?.inventory_indicator;
    const card=element('div','',grid,'card');
    element('h3',`${label}库存 · ${direction[item?.price_pressure]||'待补数据'}`,card);
    element('p',`采用来源：${scope[item?.selected_scope]||'暂无有效数据'} · 观测日：${item?.observation_date||'—'}`,card);
    element('p',`库容率 ${number(item?.capacity_rate_pct)}% · 周变化 ${number(item?.weekly_change_pp)} 个百分点`,card);
    if(item?.fallback_reason)element('p',`采用全国：${item.fallback_reason}`,card);
    if(item?.conflict)element('p','山东与全国方向冲突，本次采用山东。',card,'notice');
    if(item?.source?.startsWith('https://')) {
      const a=element('a','查看库存来源',card); a.href=item.source;a.target='_blank';a.rel='noopener';
    }
  }
  const utilization=report.utilization_indicator;
  if (utilization) {
    const card=element('div','',root,'card');
    element('h3','炼厂开工率',card);
    element('p',`${scope[utilization.selected_scope]||'暂无有效数据'} · ${utilization.observation_date||'—'} · ${number(utilization.rate_pct)}%`,card);
    element('p',`同口径周变化 ${number(utilization.weekly_change_pp)} 个百分点`,card);
    if(utilization.fallback_reason)element('p','山东开工率缺失，采用全国独立炼厂产能利用率。',card);
    if(utilization.source?.startsWith('https://')) {
      const link=element('a','查看开工率来源',card); link.href=utilization.source; link.target='_blank'; link.rel='noopener';
    }
  }
  const details=element('details','',root);
  element('summary','五牌号模型结果与库存依据',details);
  for(const [name,item] of Object.entries(report.fuels||{})) {
    const box=element('div','',details,'card');
    element('h3',name,box);
    const selection=item.price_selection;
    const priceType=selection?.selected_basis==='posted'?'挂牌均价':selection?.selected_basis==='transaction'?'成交均价（补缺）':'暂无当日可用价格';
    element('p',`预测价格口径：${priceType} · 基准价 ${number(selection?.base_price_cny_t)} 元/吨`,box);
    if(selection?.selected_series)element('p',`价格序列：${selection.selected_series}`,box);
    if(selection?.fallback_reason)element('p',selection.fallback_reason,box);
    const inv=item.inventory_indicator;
    element('p',`库存因素：${scope[inv?.selected_scope]||'缺失'} · ${direction[inv?.price_pressure]||'待补数据'}`,box);
    for(const [h,forecast] of Object.entries(item.forecasts||{})) {
      element('p',`${h}日后（${forecast.target_date}）：${number(forecast.price_cny_t)} 元/吨，累计变化 ${number(forecast.change_cny_t)} 元/吨`,box);
    }
    if(!Object.keys(item.forecasts||{}).length)element('p','缺少当期同口径报价，价格预测暂缺。',box);
    const metrics=item.metrics_by_price_basis;
    if(metrics)for(const [basis,label] of [['posted','挂牌价'],['transaction','成交价补缺']]) {
      const m=metrics[basis]?.held_out_metrics?.['1'];
      element('p',`${label}次日留出验证：${m?.n||0}次 · 方向命中 ${m?.direction_hit_rate==null?'—':(100*m.direction_hit_rate).toFixed(1)+'%'} · MAE ${number(m?.mae_cny_t)} 元/吨`,box);
    }
    element('p',item.coverage_status==='seven_groups_available'?'七类输入可用':'输入尚不完整，现有结果仅供研究参考。',box);
  }
  element('p','库存方向为单因素判断，最终预测综合其他指标。缺失数据留空，原模型权重不变。',root);
}
export async function loadV33(root) {
  try {
    const response=await fetch(`${REPORT_URL}?t=${Date.now()}`,{cache:'no-store'});
    if(!response.ok)throw new Error(`HTTP ${response.status}`);
    const report=await response.json();
    if(report.version!=='3.3'||report.deployment_feature!=='unified-inventory-v1'||report.price_policy?.version!=='posted-primary-v1')throw new Error('模型报告版本不匹配');
    renderV33(report,root,new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date()));
  } catch(error) {
    root.replaceChildren();element('h2','V3.3 模型',root);element('p','模型报告读取失败，请稍后刷新；不采用旧缓存补齐。',root);
  }
}
if(typeof document!=='undefined') {
  const root=document.getElementById('v33Model');
  if(root) {
    loadV33(root);
    document.getElementById('trigger')?.addEventListener('click',()=>loadV33(root));
  }
}
