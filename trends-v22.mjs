const DAY_MS = 86400000;
const DAILY_WINDOWS = [5, 10, 30];
const WEEKLY_WINDOWS = [1, 2, 3, 4];
const priceFiles = [
  'data/history-2026-12-09.json',
  'data/history-2026-12-09-supplement-01.json',
];

function validDate(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const ms = Date.parse(value);
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value;
}

function daysBefore(date, days) {
  return new Date(Date.parse(date) - days * DAY_MS).toISOString().slice(0, 10);
}

function sameDayObservations(records, asOf, kind) {
  const days = new Map();
  for (const row of records) {
    if (!validDate(row.date) || row.date > asOf || !Number.isFinite(row.value) ||
        (kind === 'relative' ? row.value <= 0 : row.value < 0)) continue;
    const values = days.get(row.date) ?? new Set();
    values.add(row.value);
    days.set(row.date, values);
  }
  return [...days].sort(([a], [b]) => a.localeCompare(b)).map(([date, values]) => ({
    date,
    value: values.size === 1 ? values.values().next().value : null,
  }));
}

function compare(current, reference, kind) {
  if (current?.value == null || reference?.value == null) return null;
  const delta = current.value - reference.value;
  return { reference, change: kind === 'relative' ? 100 * delta / reference.value : delta };
}

export function calculateTrend(records, { asOf, kind, cadence }) {
  const observations = sameDayObservations(records, asOf, kind);
  const current = observations.at(-1) ?? null;
  const byDate = new Map(observations.map(point => [point.date, point]));
  const windows = cadence === 'weekly' ? WEEKLY_WINDOWS : DAILY_WINDOWS;
  const changes = windows.map(window => {
    const reference = cadence === 'weekly'
      ? current && byDate.get(daysBefore(current.date, window * 7))
      : observations.at(-1 - window);
    return { window, result: compare(current, reference, kind) };
  });
  const calendar30 = cadence === 'daily' && current
    ? compare(current, byDate.get(daysBefore(current.date, 30)), kind)
    : null;
  return { current, changes, calendar30, conflicts: observations.filter(row => row.value === null).length };
}

function available(row, asOf) {
  if (!row.published_at) return true;
  if (!/(?:Z|[+-]\d{2}:\d{2})$/.test(row.published_at)) return false;
  const published = Date.parse(row.published_at);
  return Number.isFinite(published) && published <= Date.parse(asOf + 'T23:59:59.999+08:00');
}

export function buildSeries({ priceHistory, candidates, salesAudit, market, backfill }, asOf) {
  const supplemental = (backfill?.records ?? []).filter(row =>
    (row.available_on == null || (validDate(row.available_on) && row.available_on <= asOf)) &&
    available(row, asOf)
  );
  const sameSource = row => row.source_name?.includes('隆众');
  const candidateRows = (candidates?.records ?? []).filter(row =>
    Array.isArray(row.issues) && row.issues.length === 0 && !row.refinery &&
    sameSource(row) && row.published_at && available(row, asOf)
  );
  const priceRows = [...priceHistory.flatMap(file => file?.records ?? []), ...supplemental].filter(row =>
    row.series === '山东地炼午评' && row.unit === 'CNY/t' && available(row, asOf)
  );
  const auditRows = fuel => (salesAudit?.tests ?? [])
    .filter(test => test.fuel === fuel && test.domains === 'oilchem.net mysteel.com')
    .flatMap(test => test.observations ?? [])
    .filter(row => row.period === '全天' && row.published_at && available(row, asOf) &&
      /^(山东主流独立炼厂|山东独立炼厂|山东地炼)(?:（.*75%.*）)?$/.test(row.scope));
  const salesRows = (id, fuel) => {
    const confirmed = supplemental.filter(row =>
      row.id === id && row.unit === '%' && row.series === '山东独立炼厂全天产销率' && row.screenshot
    );
    const confirmedDates = new Set(confirmed.map(row => row.date));
    const otherRows = [
      ...auditRows(fuel),
      ...supplemental.filter(row => row.id === id && row.unit === '%' &&
        row.series === '山东独立炼厂全天产销率' && row.source_name === '隆众资讯'
      ),
      ...candidateRows.filter(row => row.id === id && row.unit === '%' &&
        /山东独立炼厂|^Shandong independent refineries$/i.test(row.scope) &&
        /日度|daily/i.test(row.series) && !/早间|午间|日内/.test(row.series)
      ),
    ];
    return [...confirmed, ...otherRows.filter(row => !confirmedDates.has(row.date))];
  };
  const inventoryRows = fuel => {
    const id = fuel === '汽油' ? 'gasoline_inventory_rate' : 'diesel_inventory';
    const reportRows = supplemental.filter(row => row.id === id && row.unit === '%' &&
      row.scope === '山东独立炼厂' && row.series === '山东独立炼厂厂内生产库容率' &&
      row.source_name === '隆众资讯' && row.value >= 0 && row.value <= 100
    );
    const extractedRows = candidateRows.filter(row => row.unit === '%' &&
      row.scope === '山东独立炼厂' && row.value <= 100 &&
      (fuel === '汽油'
        ? row.id === 'gasoline_inventory_rate' && row.series === '隆众-山东汽油生产库容率'
        : row.id === 'diesel_inventory' && row.series === '山东独立炼厂柴油厂内库存库容率（周度）')
    ).map(row => {
      // The source text identifies a Thursday snapshot. Some extraction rows
      // instead use the publication date, so derive the observation date.
      if (!/上周四/.test(row.evidence ?? '')) return row;
      const chinaDate = new Date(Date.parse(row.published_at) + 8 * 3600000).toISOString().slice(0, 10);
      const weekday = new Date(chinaDate).getUTCDay() || 7;
      return { ...row, date: daysBefore(chinaDate, weekday + 3) };
    });
    return [...reportRows, ...extractedRows];
  };
  const spotRows = key => [
    ...(market?.series?.[key]?.history ?? []),
    ...supplemental.filter(row => row.id === key + '_spot' && row.unit === 'USD/bbl'),
  ];
  return [
    { label: '92# 汽油午评', group: '成交价', unit: '元/吨', kind: 'relative', rows: priceRows.filter(row => row.id === 'gasoline92_price') },
    { label: '柴油市场午评（混合牌号参考）', group: '成交价', unit: '元/吨', kind: 'relative', rows: priceRows.filter(row => row.id === 'diesel_price') },
    { label: '汽油产销率', group: '产销率', unit: '%', kind: 'points', rows: salesRows('gasoline_sales_ratio', '汽油') },
    { label: '柴油产销率', group: '产销率', unit: '%', kind: 'points', rows: salesRows('diesel_sales_ratio', '柴油') },
    { label: 'Brent 现货', group: '国际原油', unit: '美元/桶', kind: 'relative', rows: spotRows('brent') },
    { label: 'WTI 现货', group: '国际原油', unit: '美元/桶', kind: 'relative', rows: spotRows('wti') },
    { label: '山东汽油厂内库容率', group: '库存', unit: '%', kind: 'points', cadence: 'weekly', rows: inventoryRows('汽油') },
    { label: '山东柴油厂内库容率', group: '库存', unit: '%', kind: 'points', cadence: 'weekly', rows: inventoryRows('柴油') },
  ].map(series => ({ ...series, cadence: series.cadence ?? 'daily' }));
}

function cell(row, tag, text) {
  const item = document.createElement(tag);
  item.textContent = text;
  if (tag === 'th') item.scope = row.parentElement.tagName === 'THEAD' ? 'col' : 'row';
  row.append(item);
  return item;
}

function showChange(row, result, kind) {
  const item = cell(row, 'td', result ? '' : '缺数据');
  if (!result) return;
  const rounded = Number(result.change.toFixed(2));
  const value = (rounded > 0 ? '+' : '') + rounded.toFixed(2);
  const change = document.createElement('strong');
  change.textContent = value + (kind === 'relative' ? '%' : ' 个百分点');
  const date = document.createElement('small');
  date.textContent = '基期 ' + result.reference.date;
  item.append(change, date);
}

function renderTable(container, series, asOf, weekly) {
  const table = document.createElement('table');
  const caption = table.createCaption();
  caption.textContent = weekly ? '炼厂库存 · 同口径周度变化' : '成交价、产销率与原油 · 多周期变化';
  const heading = table.createTHead().insertRow();
  const columns = weekly ? ['1周', '2周', '3周', '4周'] : ['5个观测', '10个观测', '30个观测', '30自然日'];
  for (const title of ['指标', '最新观测', ...columns]) cell(heading, 'th', title);
  const body = table.createTBody();
  for (const item of series) {
    const row = body.insertRow();
    const { current, changes, calendar30, conflicts } = calculateTrend(item.rows, {
      asOf, kind: item.kind, cadence: item.cadence,
    });
    cell(row, 'th', item.label);
    const latest = cell(row, 'td', current?.value == null
      ? (current ? '当日数值冲突' : '缺数据')
      : current.value.toLocaleString('zh-CN') + ' ' + item.unit);
    const date = document.createElement('small');
    date.textContent = current ? current.date + (conflicts ? ' · ' + conflicts + '日数据冲突' : '') : '';
    latest.append(date);
    for (const period of changes) showChange(row, period.result, item.kind);
    if (!weekly) showChange(row, calendar30, item.kind);
  }
  const scroll = document.createElement('div');
  scroll.className = 'trendScroll';
  scroll.tabIndex = 0;
  scroll.setAttribute('aria-label', caption.textContent);
  scroll.append(table);
  container.append(scroll);
}

async function loadTrends() {
  const target = document.getElementById('trendV22');
  if (!target) return;
  const status = document.getElementById('trendV22Status');
  const display = document.getElementById('trendV22Tables');
  const sequence = Number(target.dataset.request ?? 0) + 1;
  target.dataset.request = sequence;
  status.textContent = '正在读取仓库历史数据…';
  const files = [...priceFiles, 'data/deepseek-candidate.json', 'sales-audit.json', 'market.json', 'data/v22-market-backfill.json'];
  const results = await Promise.allSettled(files.map(async path => {
    const response = await fetch(new URL(path, import.meta.url), { cache: 'no-cache' });
    if (!response.ok) throw new Error(path);
    return response.json();
  }));
  if (Number(target.dataset.request) !== sequence) return;
  const [seed, supplement, candidates, salesAudit, market, backfill] = results.map(result =>
    result.status === 'fulfilled' ? result.value : null
  );
  const asOf = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Shanghai' }).format(new Date());
  const series = buildSeries({ priceHistory: [seed, supplement], candidates, salesAudit, market, backfill }, asOf);
  const loaded = results.filter(result => result.status === 'fulfilled').length;
  status.textContent = loaded
    ? '仓库数据已载入 ' + loaded + '/' + files.length + ' 份，时效见各行日期。'
    : '历史文件暂未载入，请通过网站或本地 HTTP 打开后重试。';
  display.replaceChildren();
  if (!loaded) return;
  renderTable(display, series.filter(item => item.cadence === 'daily'), asOf, false);
  renderTable(display, series.filter(item => item.cadence === 'weekly'), asOf, true);
}

if (typeof document !== 'undefined') {
  document.getElementById('refreshTrendV22')?.addEventListener('click', loadTrends);
  loadTrends();
}
