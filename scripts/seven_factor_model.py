"""Seven-factor research model. Select settings using next-day error only."""
import argparse
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
import os
import sqlite3
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CHINA = timezone(timedelta(hours=8))
INVENTORY_POLICY = json.loads((ROOT / 'data/inventory-indicator-policy.json').read_text())
PRICE_POLICY = json.loads((ROOT / 'data/price-indicator-policy.json').read_text())
UTILIZATION_MAX_AGE = 10
MIN_TRAIN = 12
ALPHAS = (1.0, 10.0, 100.0)
FUELS = {
    '92#汽油': ('gasoline92_price', 'gasoline', 'gasoline_inventory_rate'),
    '95#汽油': ('gasoline95_price', 'gasoline', 'gasoline_inventory_rate'),
    '0#柴油': ('diesel0_verified_price', 'diesel', 'diesel_inventory'),
    '-10#柴油': ('diesel_minus10_verified_price', 'diesel', 'diesel_inventory'),
    '-20#柴油': ('diesel_minus20_verified_price', 'diesel', 'diesel_inventory'),
}


MARKET_SUPPLEMENT_PATH = ROOT / 'data/v33-market-2026-supplement.json'
MARKET_SUPPLEMENT = json.loads(MARKET_SUPPLEMENT_PATH.read_text())
CLOSURE = MARKET_SUPPLEMENT['shandong_market_closures']
SALES_IDS = {'gasoline_sales_ratio', 'diesel_sales_ratio'}


def shandong_market_closed(day):
    return CLOSURE['from'] <= day.isoformat() <= CLOSURE['through']


def supplemental_market_rows(existing):
    existing_days = {(r['id'], r['date']) for r in existing if isinstance(r.get('value'), (int, float))}
    for ident, dataset in MARKET_SUPPLEMENT['crude_sources'].items():
        for day, value, *timestamps in dataset['records']:
            if (ident, day) in existing_days:
                continue
            timing = (
                {'available_at': timestamps[0]} if timestamps
                else {'available_on': dataset['snapshot_date']}
            )
            yield {
                'id': ident, 'date': day, 'value': value, 'unit': 'USD/bbl',
                'series': dataset['series'], 'source': dataset['source'],
                'source_name': dataset['source_name'], **timing,
            }
    existing_adjustments = {
        (r['date'], r.get('fuel')) for r in existing if r['id'] == 'official_adjustment'
    }
    for event in MARKET_SUPPLEMENT['retail_adjustments']:
        for fuel in ('gasoline', 'diesel'):
            if (event['date'], fuel) in existing_adjustments:
                continue
            yield {
                'id': 'official_adjustment', 'date': event['date'], 'fuel': fuel,
                'value': event[fuel], 'unit': 'CNY/t', 'scope': '全国',
                'series': '国家发改委国内汽柴油价格调整', 'source': event['source'],
                'source_name': '国家发展改革委', 'announcement_date': event['announced_on'],
                'available_at': event['effective_at'], 'effective_at': event['effective_at'],
            }


def cutoff(day):
    return datetime.combine(day, time(20), CHINA)


def released(row):
    stamps = []
    if row.get('published_at'):
        stamp = datetime.fromisoformat(row['published_at'])
        if stamp.tzinfo is None:
            return None
        stamps.append(stamp)
    if row.get('available_at'):
        stamp = datetime.fromisoformat(row['available_at'])
        if stamp.tzinfo is None:
            return None
        stamps.append(stamp)
    if row.get('available_on'):
        stamps.append(datetime.combine(date.fromisoformat(row['available_on']), time.max, CHINA))
    return max(stamps) if stamps else None


NOON_PRICE_IDS = {
    '92#汽油': 'shandong_noon_gasoline92_price',
    '95#汽油': 'shandong_noon_gasoline95_price',
    '0#柴油': 'shandong_noon_diesel0_price',
    '-10#柴油': 'shandong_noon_diesel_minus10_price',
}


def read_noon_quotes():
    path = os.environ.get('SHANDONG_NOON_QUOTES_DB')
    if not path:
        return [], b''
    uri = Path(path).expanduser().resolve().as_uri() + '?mode=ro'
    query = '''
        SELECT "日期", "牌号", "价格", "发布时间", "来源网址"
        FROM "山东地炼午间报价均价"
        WHERE "记录类型" = '企业均价' AND "版本" = '午间'
          AND "单位" = '元/吨' AND "价格" > 0
        ORDER BY "日期", "牌号"
    '''
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        points = conn.execute(query).fetchall()
    rows = []
    for day, grade, price, published, url in points:
        if grade not in NOON_PRICE_IDS:
            continue
        stamp = datetime.fromisoformat(published)
        if stamp.tzinfo is None or stamp.astimezone(CHINA).date().isoformat() != day:
            raise ValueError(f'Invalid noon quote publication timestamp: {day}')
        rows.append({
            'date': day, 'id': NOON_PRICE_IDS[grade], 'value': price,
            'series': '山东地炼午间报价均价', 'source': url,
            'published_at': published, 'session': '午间',
        })
    return rows, json.dumps(rows, ensure_ascii=False).encode('utf-8')


def read_data(mode):
    path = ROOT / 'data/v22-market-backfill.json'
    raw = path.read_bytes()
    policy_raw = ((ROOT / 'data/inventory-indicator-policy.json').read_bytes()
                  + (ROOT / 'data/price-indicator-policy.json').read_bytes())
    rows = json.loads(raw)['records']
    if mode == 'daily_final':
        daily_raw = (ROOT / 'data/v33-weekly-daily.json').read_bytes()
        daily_rows = json.loads(daily_raw)['records']
        mapped_ids = {'gasoline_inventory_rate', 'diesel_inventory', 'utilization'}
        rows = [r for r in rows if r['id'] not in mapped_ids] + daily_rows
        raw += daily_raw
    rows.extend(supplemental_market_rows(rows))
    noon_rows, noon_raw = read_noon_quotes()
    rows += noon_rows
    raw += noon_raw + MARKET_SUPPLEMENT_PATH.read_bytes()
    # Preserve previously published evidence when a later screenshot revised a value.
    previous = [r['previous_record'] for r in rows if r.get('previous_record')]
    result = []
    for row in rows + previous:
        if not isinstance(row.get('value'), (int, float)) or isinstance(row['value'], bool):
            continue
        if not np.isfinite(row['value']):
            raise ValueError('Non-finite observation')
        stamp = released(row)
        day = date.fromisoformat(row['date'])
        confirmed_noon = row.get('published_at_basis') == 'user_confirmed_image_noon_china' and stamp is not None
        if mode == 'reconstruction' and row.get('screenshot') and not confirmed_noon:
            # An explicit assumption for historical experiments, never strict OOS.
            stamp = cutoff(day)
        if mode == 'daily_final' and not row.get('weekly_auxiliary'):
            if row['id'].endswith('_futures_settlement'):
                # Overseas settlement on T is a domestic next-morning input.
                day += timedelta(days=1)
            if row.get('effective_at'):
                day = datetime.fromisoformat(row['effective_at']).date()
            if not confirmed_noon and row.get('session') != '午间':
                stamp = cutoff(day)
        if row['id'] in SALES_IDS and day.year == 2026:
            if shandong_market_closed(day):
                continue
            published = day.isoformat() + 'T' + MARKET_SUPPLEMENT['daily_sales_availability']['local_time']
            row = {**row, 'source_published_at': row.get('published_at'),
                   'published_at': published, 'publication_time_basis': 'user_confirmed'}
            stamp = datetime.fromisoformat(published)
        if row['id'].endswith('_futures_close'):
            # The continuous close has its own next-day availability rule.
            stamp = released(row)
        result.append({**row, 'day': day, 'released': stamp})
    return result, sha256(raw + policy_raw).hexdigest()


def observations(rows, ident, origin, mode, max_age=None):
    visible = [r for r in rows if r['id'] == ident and r['day'] <= origin
               and r['released'] is not None and r['released'] <= cutoff(origin)]
    if ident.endswith('_futures_settlement') and visible:
        latest = max(visible, key=lambda r: (r['day'], r['released']))
        visible = [r for r in visible if r.get('contract') == latest.get('contract')]
    by_day = defaultdict(list)
    for row in visible:
        by_day[row['day']].append(row)
    clean = {}
    for day, group in by_day.items():
        confirmed = [r for r in group if r.get('screenshot')]
        values = {r['value'] for r in (confirmed or group)}
        if len(values) == 1 and (max_age is None or (origin - day).days <= max_age):
            clean[day] = next(iter(values))
    return clean


def latest_pair(values):
    items = sorted(values.items())
    if not items:
        return None, None, None
    day, value = items[-1]
    delta = value - items[-2][1] if len(items) > 1 else None
    return day, value, delta


def features(rows, price_rows, ids, origin, mode, demand_features=False):
    price_id, fuel, inventory_id = ids
    prices = observations(price_rows, price_id, origin, mode)
    if origin not in prices:
        return None
    days = sorted(prices)
    current = prices[origin]
    values = {}
    groups = {}

    def put(group, name, value):
        values[name] = value
        groups[name] = group

    for lag in (1, 3, 5):
        prior = days[-1-lag] if len(days) > lag else None
        usable = prior is not None and (origin - prior).days <= lag * 3
        change = 100 * (current / prices[prior] - 1) if usable and prices[prior] > 0 else None
        put('炼厂价格', f'price_{lag}', change)
    velocity = None
    if len(days) >= 3 and (origin-days[-3]).days <= 6:
        p, q = prices[days[-2]], prices[days[-3]]
        velocity = values['price_1'] - 100*(p/q-1) if q > 0 and values['price_1'] is not None else None
    put('炼厂价格', 'price_velocity', velocity)
    sales = observations(rows, fuel+'_sales_ratio', origin, mode)
    recent = [sales.get(origin-timedelta(days=i)) for i in range(3)]
    put('产销比', 'sales_level', recent[0]-100 if recent[0] is not None else None)
    put('产销比', 'sales_delta', recent[0]-recent[1] if None not in recent[:2] else None)
    put('产销比', 'sales_mean3', sum(recent)/3-100 if None not in recent else None)
    if demand_features:
        # Test whether replenishment confirms a rebound or fades after a rally.
        level, delta = values['sales_level'], values['sales_delta']
        trend = values['price_3']
        put('产销比', 'sales_surplus', max(level, 0) if level is not None else None)
        put('产销比', 'sales_deficit', min(level, 0) if level is not None else None)
        put('产销比', 'rebound_confirmation',
            max(-trend, 0) * max(delta, 0) if trend is not None and delta is not None else None)
        put('产销比', 'rally_demand_fade',
            max(trend, 0) * max(-delta, 0) if trend is not None and delta is not None else None)
    # Each oil representation has its own columns. Spot and futures stay separate.
    for ident in ('brent_spot', 'wti_spot', 'brent_futures_settlement', 'wti_futures_settlement'):
        points = observations(rows, ident, origin, mode, 14)
        days_oil = sorted(points)
        fresh = bool(days_oil) and (origin-days_oil[-1]).days <= 4
        for lag in (1, 3):
            valid = fresh and len(days_oil) > lag
            v = 100*(points[days_oil[-1]]/points[days_oil[-1-lag]]-1) if valid else None
            put('国际原油', ident+f'_{lag}', v)
    for benchmark in ('brent', 'wti'):
        ident = f'{benchmark}_futures_close'
        points = observations(rows, ident, origin, mode, 14)
        days_oil = sorted(points)
        fresh = bool(days_oil) and (origin-days_oil[-1]).days <= 4
        for lag in (1, 3):
            use_close = values[f'{benchmark}_futures_settlement_{lag}'] is None
            valid = use_close and fresh and len(days_oil) > lag
            change = 100*(points[days_oil[-1]]/points[days_oil[-1-lag]]-1) if valid else None
            put('国际原油', ident+f'_{lag}', change)
    inventory = unified_inventory_signal(rows, fuel, inventory_id, origin, mode)
    put('分油品库存', inventory_id+'_level', inventory['capacity_rate_pct'])
    put('分油品库存', inventory_id+'_weekly_delta', inventory['weekly_change_pp'])
    utilization = utilization_signal(rows, origin, mode)
    put('炼厂供给', 'utilization_level', utilization['rate_pct'])
    put('炼厂供给', 'utilization_weekly_delta', utilization['weekly_change_pp'])
    margins = observations(rows, 'refining_margin', origin, mode)
    day, value, _ = latest_pair(margins)
    fresh = day is not None and (origin - day).days <= 10
    prior = margins.get(day - timedelta(days=7)) if fresh else None
    put('炼油利润', 'refining_margin_level', value if fresh else None)
    put('炼油利润', 'refining_margin_weekly_delta', value - prior if prior is not None else None)
    adjustments = [r for r in rows if r['id'] == 'official_adjustment'
                   and r.get('scope') == '全国' and r['day'] <= origin
                   and r['released'] and r['released'] <= cutoff(origin)
                   and (r.get('fuel') in (None, fuel))]
    # Generic zero applies to both fuels. Nonzero needs an explicit fuel.
    adjustments = [r for r in adjustments if r['value'] == 0 or r.get('fuel') == fuel]
    last = max(adjustments, key=lambda r: r['day'], default=None)
    fresh = last is not None and (origin-last['day']).days <= 20
    put('零售调价', 'official_change', last['value'] if fresh else None)
    put('零售调价', 'days_since_adjustment', (origin-last['day']).days if fresh else None)
    shock = values['brent_futures_settlement_1']
    for key in ('price_5', 'sales_mean3'):
        value = shock*values[key] if shock is not None and values[key] is not None else None
        put('国际原油', 'oil_interaction_'+key, value)
    return current, values, groups



def utilization_signal(rows, origin, mode):
    """Choose a visible weekly utilization series at each forecast origin."""
    for ident, scope in (('utilization', 'shandong'),
                         ('national_independent_refinery_utilization', 'national')):
        points = observations(rows, ident, origin, mode)
        day = max(points, default=None)
        if day is None or (origin - day).days > UTILIZATION_MAX_AGE:
            continue
        value = points[day]
        prior = points.get(day - timedelta(days=7))
        matching = (r for r in rows if r['id'] == ident and r['day'] == day
                    and r['value'] == value and r['released'] is not None
                    and r['released'] <= cutoff(origin))
        record = max(matching, key=lambda r: (bool(r.get('screenshot')), r['released']))
        return {
            'selected_scope': scope,
            'observation_date': record.get('weekly_source_date', day.isoformat()),
            'rate_pct': value,
            'weekly_change_pp': round(value - prior, 8) if prior is not None else None,
            'source': record.get('source'),
            'fallback_reason': '缺少可用的山东开工率' if scope == 'national' else None,
        }
    return {'selected_scope': None, 'observation_date': None, 'rate_pct': None,
            'weekly_change_pp': None, 'source': None, 'fallback_reason': None}


def weekly_inventory_context(rows, origin, mode):
    """National source diagnostics; the unified selector controls model usage."""
    source_rows = [r for r in rows if r.get('weekly_auxiliary')
                   and r.get('period') == 'weekly' and r.get('scope') == '中国独立炼厂'
                   and r.get('unit') in ('%', 'percentage_point', '10k_t')]
    result = {'frequency': 'weekly', 'scope': '中国独立炼厂',
              'cutoff': cutoff(origin), 'max_age_days': 10,
              'role': 'national_source_diagnostics', 'counted_as_separate_factor': False,
              'fuels': {}}
    for fuel in ('gasoline', 'diesel', 'total'):
        ident = f'national_independent_{fuel}_inventory_capacity_rate'
        points = observations(source_rows, ident, origin, mode, 10)
        day, level, _ = latest_pair(points)
        item = {'status': 'missing_or_stale', 'observation_date': day,
                'capacity_rate_pct': level, 'weekly_change_pp': None,
                'volume_change_10k_t': None, 'price_pressure': 'unknown',
                'reason': '没有信息边界内、十日内的同口径周度资料'}
        if day is not None:
            # Changes must refer to this observation week; never pair other weeks.
            delta_id = f'national_independent_{fuel}_inventory_capacity_rate_wow_change'
            volume_id = f'national_independent_{fuel}_inventory_volume_wow_change'
            delta = observations(source_rows, delta_id, origin, mode).get(day)
            volume = observations(source_rows, volume_id, origin, mode).get(day)
            signals = [v for v in (delta, volume) if v is not None]
            signs = {int(np.sign(v)) for v in signals if v != 0}
            pressure = ('mixed' if len(signs) > 1 else 'downward' if 1 in signs
                        else 'upward' if -1 in signs else 'neutral' if signals else 'unknown')
            evidence = [r for r in source_rows if r['id'] == ident and r['day'] == day
                        and r['released'] is not None and r['released'] <= cutoff(origin)]
            item.update(status='available', weekly_change_pp=delta,
                        volume_change_10k_t=volume, price_pressure=pressure,
                        reason={'downward': '累库，对价格形成下行压力',
                                'upward': '去库，对价格形成支撑',
                                'mixed': '库容率与库存量变化方向不一致',
                                'neutral': '周度变化持平',
                                'unknown': '只有库存水平，缺少同周变化依据'}[pressure],
                        published_at=evidence[-1].get('published_at'),
                        available_at=evidence[-1].get('available_at'),
                        source=evidence[-1].get('source'),
                        sample_size=evidence[-1].get('sample_size'))
        result['fuels'][fuel] = item
    result['interpretation'] = '全国原始诊断按油品保存，总库存单列；实际生效来源由统一库存入口按山东优先选择，不重复计权。'
    return result



def unified_inventory_signal(rows, fuel, inventory_id, origin, mode):
    """One inventory factor, Shandong first; differences never span two scopes."""
    candidates = [r for r in rows if r['id'] == inventory_id
                  and r.get('unit') == '%' and '山东' in r.get('scope', '')
                  and r.get('period') not in ('monthly', 'month_to_date')]
    points = observations(candidates, inventory_id, origin, mode,
                          INVENTORY_POLICY['max_age_days'])
    day, level, _ = latest_pair(points)
    delta = None
    evidence = []
    if day is not None:
        prior = observations(candidates, inventory_id, origin, mode).get(day-timedelta(days=7))
        delta = level-prior if prior is not None else None
        evidence = [r for r in candidates if r['day'] == day
                    and r['released'] is not None and r['released'] <= cutoff(origin)]
    pressure = ('unknown' if delta is None else 'upward' if delta < 0
                else 'downward' if delta > 0 else 'neutral')
    shandong = {'status': 'available' if day is not None else 'missing_or_stale',
                'observation_date': day, 'capacity_rate_pct': level,
                'weekly_change_pp': delta, 'price_pressure': pressure,
                'source': evidence[-1].get('source') if evidence else None,
                'scope': '山东独立炼厂'}
    national = weekly_inventory_context(rows, origin, mode)['fuels'][fuel]
    selected_scope = 'shandong' if day is not None else 'national' if national['status'] == 'available' else None
    selected = shandong if selected_scope == 'shandong' else national if selected_scope == 'national' else shandong
    known = {'upward', 'downward', 'neutral'}
    conflict = (shandong['price_pressure'] in known and national['price_pressure'] in known
                and shandong['price_pressure'] != national['price_pressure'])
    return {**selected, 'indicator': '分油品库存', 'frequency': 'weekly',
            'selected_scope': selected_scope, 'source_priority': INVENTORY_POLICY['source_priority'],
            'conflict': conflict, 'conflict_resolution': 'shandong_wins' if conflict else None,
            'fallback_reason': '山东缺失、过期或尚未发布' if selected_scope == 'national' else None,
            'candidates': {'shandong': shandong, 'national': national},
            'interpretation': '库存下降提供价格支撑，上升形成下行压力；属于库存因素方向，不是最终价格预测。'}


def predict(train, query, alpha, horizon):
    names = list(query['x'])
    x = np.array([[r['x'][k] if r['x'][k] is not None else np.nan for k in names] for r in train])
    q = np.array([query['x'][k] if query['x'][k] is not None else np.nan for k in names])
    active = np.isfinite(x).any(axis=0)
    x, q = x[:, active], q[active]
    # All imputation and scaling use training rows only.
    median = np.nanmedian(x, axis=0)
    missing, query_missing = np.isnan(x), np.isnan(q)
    x, q = np.where(missing, median, x), np.where(query_missing, median, q)
    x, q = np.column_stack((x, missing)), np.concatenate((q, query_missing))
    center, scale = x.mean(axis=0), x.std(axis=0)
    scale[scale == 0] = 1
    z = (x-center)/scale
    y = np.array([r['labels'][horizon]['change'] for r in train])
    beta = np.linalg.solve(z.T@z+alpha*np.eye(x.shape[1]), z.T@(y-y.mean()))
    value = float(y.mean()+((q-center)/scale)@beta)
    available = [n for n, enabled in zip(names, active) if enabled and query['x'][n] is not None]
    return value, available


def score(trials):
    if not trials:
        return {'n': 0, 'mae_cny_t': None, 'direction_hit_rate': None}
    y = np.array([r['actual'] for r in trials])
    p = np.array([r['predicted'] for r in trials])
    return {'n': len(trials), 'mae_cny_t': float(np.abs(p-y).mean()),
            'direction_hit_rate': float((np.sign(p) == np.sign(y)).mean()),
            'hold_flat_mae_cny_t': float(np.abs(y).mean()),
            'last_change_mae_cny_t': float(np.mean([abs(r['last_change']-r['actual']) for r in trials]))}


def run_price_series(rows, prices, ids, as_of, mode, demand_features=False):
    # Caller supplies exactly one registered price series and one quote basis.
    price_id = ids[0]
    prices = [r for r in prices if not shandong_market_closed(r['day'])]
    origins = sorted({r['day'] for r in prices if r['day'] <= as_of})
    known_labels = observations(prices, price_id, as_of, mode)
    samples = []
    for origin in origins:
        built = features(rows, prices, ids, origin, mode, demand_features)
        if built is None:
            continue
        base, x, groups = built
        if x['price_1'] is None:
            continue
        labels = {}
        for horizon in (1, 2, 3):
            target = origin+timedelta(days=horizon)
            if target in known_labels:
                stamps = [r['released'] for r in prices if r['day'] == target and r['released']
                          and r['released'] <= cutoff(as_of) and r['value'] == known_labels[target]]
                labels[horizon] = {'change': known_labels[target]-base, 'released': min(stamps),
                                   'target_date': target}
        samples.append({'origin': origin, 'base': base, 'x': x, 'labels': labels})
    next_day = [s for s in samples if 1 in s['labels']]
    # The early 70% selects alpha exclusively on horizon 1. The remainder is held out.
    split = int(len(next_day)*0.7)
    boundary = next_day[split]['origin'] if split < len(next_day) else as_of
    losses = {}
    for alpha in ALPHAS:
        errors = []
        for query in next_day[:split]:
            train = [s for s in next_day if s['origin'] < query['origin']
                     and s['labels'][1]['released'] <= cutoff(query['origin'])]
            if len(train) >= MIN_TRAIN:
                value, _ = predict(train, query, alpha, 1)
                errors.append(abs(value-query['labels'][1]['change']))
        losses[alpha] = float(np.mean(errors)) if errors else None
    tested = [a for a in ALPHAS if losses[a] is not None]
    alpha = min(tested, key=losses.get) if tested else ALPHAS[1]
    trials = {h: [] for h in (1, 2, 3)}
    for query in samples:
        if query['origin'] < boundary:
            continue
        for h in trials:
            train = [s for s in samples if s['origin'] < query['origin'] and h in s['labels']
                     and s['labels'][h]['released'] <= cutoff(query['origin'])]
            if len(train) < MIN_TRAIN or h not in query['labels']:
                continue
            value, _ = predict(train, query, alpha, h)
            trials[h].append({'origin': query['origin'], 'predicted': value,
                             'actual': query['labels'][h]['change'],
                             'target_date': query['labels'][h]['target_date'],
                             'last_change': (query['base']-query['base']/(1+query['x']['price_1']/100))*h})
    built = features(rows, prices, ids, as_of, mode, demand_features)
    forecasts, coverage = {}, {}
    if built:
        base, x, groups = built
        query = {'x': x}
        previous_change = 0.0
        for h in (1, 2, 3):
            train = [s for s in samples if h in s['labels'] and s['labels'][h]['released'] <= cutoff(as_of)]
            item = {'target_date': as_of+timedelta(days=h), 'training_n': len(train),
                    'role': 'primary' if h == 1 else 'reference', 'change_cny_t': None,
                    'price_cny_t': None, 'daily_change_cny_t': None}
            if shandong_market_closed(item['target_date']):
                item['status'] = 'market_closed'
                forecasts[h] = item
                continue
            if len(train) >= MIN_TRAIN and x['price_1'] is not None:
                value, available = predict(train, query, alpha, h)
                item.update(change_cny_t=value, price_cny_t=base+value,
                            daily_change_cny_t=value-previous_change if previous_change is not None else None)
                previous_change = value
                if h == 1:
                    coverage = {g: {'available': [], 'missing': []} for g in set(groups.values())}
                    for name, group in groups.items():
                        coverage[group]['available' if name in available else 'missing'].append(name)
            else:
                previous_change = None
            forecasts[h] = item
    return {'price_series': '山东地炼均价', 'same_day_base': built[0] if built else None,
            'historical_feature_rows': len(samples),
            'coverage_status': 'seven_groups_available' if len(coverage) == 7 and all(g['available'] for g in coverage.values()) else 'incomplete_inputs',
            'alpha': alpha, 'alpha_selected_on_day1': bool(tested),
            'day1_tuning_mae': losses, 'held_out_metrics': {h: score(t) for h, t in trials.items()},
            'held_out_trials': trials, 'coverage': coverage, 'forecasts': forecasts,
            'weekly_inventory_context': weekly_inventory_context(rows, as_of, mode)['fuels'][ids[1]],
            'inventory_indicator': unified_inventory_signal(rows, ids[1], ids[2], as_of, mode)}



def price_pools(rows, price_id):
    """Keep raw database rows separate; normalize IDs only inside each isolated pool."""
    result = {}
    for entry in PRICE_POLICY['registry']:
        source_id = entry['ids'].get(price_id)
        if source_id is None:
            continue
        eligible = [r for r in rows if r['id'] == source_id
                    and not shandong_market_closed(r['day'])
                    and r.get('series') == entry['series']
                    and (entry['basis'] != 'posted' or r.get('eligible_for_posted_price_research') is not False)]
        result[entry['key']] = {'policy': entry, 'rows': [
            {**r, 'source_id': r['id'], 'source_series': r.get('series'),
             'id': price_id, 'series': '山东地炼均价', 'price_basis_type': entry['basis'],
             'price_series_key': entry['key']} for r in eligible]}
    return result


def choose_price(pools, price_id, origin, mode):
    for basis in PRICE_POLICY['priority']:
        for key, pool in sorted(pools.items(), key=lambda pair: pair[1]['policy']['rank']):
            if pool['policy']['basis'] != basis:
                continue
            point = observations(pool['rows'], price_id, origin, mode).get(origin)
            if point is not None:
                evidence = [r for r in pool['rows'] if r['day'] == origin and r['value'] == point
                            and r['released'] is not None and r['released'] <= cutoff(origin)]
                return {'source_evidence': [{'source': r.get('source'), 'source_id': r['source_id'],
                                             'published_at': r.get('published_at'),
                                             'released': r['released'], 'session': r.get('session')}
                                            for r in evidence],
                        'selected_basis': basis, 'selected_series_key': key,
                        'selected_series': pool['policy']['series'], 'base_price_cny_t': point,
                        'observation_date': origin, 'is_fallback': basis != 'posted',
                        'fallback_reason': '当日挂牌均价缺失、未发布或版本冲突不可用' if basis != 'posted' else None,
                        'primary_target': 'posted',
                        'classification_note': pool['policy'].get('legacy_classification_note')}
    return {'selected_basis': None, 'selected_series_key': None, 'selected_series': None,
            'base_price_cny_t': None, 'observation_date': origin, 'is_fallback': False,
            'fallback_reason': '挂牌价与成交价均无当日可用观测', 'primary_target': 'posted'}


def run_fuel(rows, ids, as_of, mode, demand_features=False):
    pools = price_pools(rows, ids[0])
    # Separate fitting, tuning and validation prevent posted/transaction level gaps
    # and different source sessions from turning into synthetic price changes.
    reports = {}
    for key, pool in pools.items():
        item = run_price_series(rows, pool['rows'], ids, as_of, mode, demand_features)
        item.update(price_series=pool['policy']['series'], price_basis=pool['policy']['basis'])
        for trials in item['held_out_trials'].values():
            for trial in trials:
                trial.update(price_basis=pool['policy']['basis'], price_series_key=key)
        for forecast in item['forecasts'].values():
            forecast.update(price_basis=pool['policy']['basis'], price_series_key=key,
                            prediction_target='挂牌价' if pool['policy']['basis'] == 'posted' else '成交价补缺')
        item['visible_price_days'] = len(observations(pool['rows'], ids[0], as_of, mode))
        reports[key] = item
    choice = choose_price(pools, ids[0], as_of, mode)
    chosen_key = choice['selected_series_key']
    # Missing origins still show diagnostics, never silently choose a historical base.
    selected = dict(reports[chosen_key or next(iter(reports))])
    if chosen_key is None:
        selected.update(same_day_base=None, forecasts={}, coverage={}, coverage_status='incomplete_inputs')
    preferred = {h: [] for h in (1, 2, 3)}
    choices = {}
    origins = sorted({r['day'] for pool in pools.values() for r in pool['rows'] if r['day'] <= as_of})
    for origin in origins:
        choices[origin] = choose_price(pools, ids[0], origin, mode)
    for key, report in reports.items():
        for h, trials in report['held_out_trials'].items():
            preferred[h].extend(t for t in trials if choices[t['origin']]['selected_series_key'] == key)
    for trials in preferred.values():
        trials.sort(key=lambda t: t['origin'])
    separated = {}
    for basis in PRICE_POLICY['priority']:
        trials = {h: [t for t in preferred[h] if t['price_basis'] == basis] for h in preferred}
        separated[basis] = {'held_out_metrics': {h: score(t) for h, t in trials.items()},
                            'selected_origins': sum(c['selected_basis'] == basis for c in choices.values()),
                            'available_price_days_by_series': {k: r['visible_price_days'] for k, r in reports.items()
                                                              if r['price_basis'] == basis}}
    selected.update(primary_prediction_target='posted', price_selection=choice,
                    price_series=choice['selected_series'],
                    held_out_metrics={h: score(t) for h, t in preferred.items()},
                    held_out_trials=preferred, metrics_by_price_basis=separated,
                    series_reports=reports,
                    price_policy_version=PRICE_POLICY['version'],
                    backtest_selection='午间挂牌均价优先，缺失时按原报价及成交补缺顺序选择，标签两端使用同一价格序列')
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', type=date.fromisoformat, required=True)
    parser.add_argument('--mode', choices=('strict', 'reconstruction', 'daily_final'), default='daily_final')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--demand-features', action='store_true',
                        help='Research candidate for replenishment confirmation and demand fading')
    args = parser.parse_args()
    rows, digest = read_data(args.mode)
    report = {'model': 'V3.3', 'version': '3.3', 'mode': args.mode,
              'as_of': args.as_of, 'cutoff': cutoff(args.as_of), 'input_sha256': digest,
              'primary_objective': 'posted-price first; next calendar day change MAE in CNY/t, transaction fallback reported separately',
              'status': 'research_only', 'reference_horizons': [2, 3], 'minimum_training_rows': MIN_TRAIN,
              'limitation': 'Daily-final mode maps same-week final values backwards. This is retrospective research, not point-in-time OOS. Missing weeks remain empty.',
              'demand_features': args.demand_features,
              'weekly_inventory_context': weekly_inventory_context(rows, args.as_of, args.mode),
              'inventory_policy': INVENTORY_POLICY,
              'utilization_indicator': utilization_signal(rows, args.as_of, args.mode),
              'price_policy': PRICE_POLICY,
              'shandong_market_closures': CLOSURE,
              'fuels': {fuel: run_fuel(rows, ids, args.as_of, args.mode, args.demand_features) for fuel, ids in FUELS.items()}}
    text = json.dumps(report, ensure_ascii=False, indent=2, default=str, allow_nan=False)+'\n'
    if args.output:
        args.output.write_text(text)
    else:
        print(text)


if __name__ == '__main__':
    main()
