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
  element('h2','V3.3 模型 · 统一库存指标',root);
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
  const details=element('details','',root);
  element('summary','五牌号模型结果与库存依据',details);
  for(const [name,item] of Object.entries(report.fuels||{})) {
    const box=element('div','',details,'card');
    element('h3',name,box);
    const inv=item.inventory_indicator;
    element('p',`库存因素：${scope[inv?.selected_scope]||'缺失'} · ${direction[inv?.price_pressure]||'待补数据'}`,box);
    for(const [h,forecast] of Object.entries(item.forecasts||{})) {
      element('p',`${h}日后（${forecast.target_date}）：${number(forecast.price_cny_t)} 元/吨，累计变化 ${number(forecast.change_cny_t)} 元/吨`,box);
    }
    if(!Object.keys(item.forecasts||{}).length)element('p','缺少当期同口径报价，价格预测暂缺。',box);
    element('p',item.coverage_status==='seven_groups_available'?'七类输入可用':'输入尚不完整，现有结果仅供研究参考。',box);
  }
  element('p','库存方向为单因素判断，最终预测综合其他指标。缺失数据留空，原模型权重不变。',root);
}
export async function loadV33(root) {
  try {
    const response=await fetch(`${REPORT_URL}?t=${Date.now()}`,{cache:'no-store'});
    if(!response.ok)throw new Error(`HTTP ${response.status}`);
    const report=await response.json();
    if(report.version!=='3.3'||report.deployment_feature!=='unified-inventory-v1')throw new Error('模型报告版本不匹配');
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
