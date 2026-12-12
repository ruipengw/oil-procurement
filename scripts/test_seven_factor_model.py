"""Regression checks for visibility, price scope and training priorities."""
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import seven_factor_model as model


def row(ident, day, value, **extra):
    return {'id': ident, 'day': day, 'date': day.isoformat(), 'value': value,
            'released': model.cutoff(day), **extra}


class SevenFactorChecks(unittest.TestCase):
    def test_utilization_prefers_shandong_and_switches_only_to_visible_national_data(self):
        day = date(2026, 9, 10)
        national = 'national_independent_refinery_utilization'
        weekly = [
            row(national, day, 54, source='national'),
            row(national, day - timedelta(days=7), 56),
        ]
        shandong = [
            row('utilization', day - timedelta(days=1), 49, source='shandong'),
            row('utilization', day - timedelta(days=8), 48),
        ]
        for mode in ('strict', 'reconstruction', 'daily_final'):
            result = model.utilization_signal(weekly + shandong, day, mode)
            self.assertEqual((result['selected_scope'], result['rate_pct'],
                              result['weekly_change_pp']), ('shandong', 49, 1))
            result = model.utilization_signal(weekly, day, mode)
            self.assertEqual((result['selected_scope'], result['rate_pct'],
                              result['weekly_change_pp']), ('national', 54, -2))
            self.assertEqual(result['source'], 'national')
            stale = row('utilization', day - timedelta(days=11), 49)
            future = dict(shandong[0], released=model.cutoff(day + timedelta(days=1)))
            result = model.utilization_signal([weekly[0], stale, future], day, mode)
            self.assertEqual(result['selected_scope'], 'national')
            self.assertIsNone(result['weekly_change_pp'])
            self.assertIsNone(model.utilization_signal([stale, future], day, mode)['rate_pct'])

    def test_utilization_fallback_reaches_supply_features(self):
        day = date(2026, 9, 10)
        prices = [row('gasoline92_price', day, 8000)]
        rows = [row('national_independent_refinery_utilization', day, 54)]
        _, values, groups = model.features(rows, prices, model.FUELS['92#汽油'], day, 'strict')
        self.assertEqual(values['utilization_level'], 54)
        self.assertIsNone(values['utilization_weekly_delta'])
        self.assertEqual(groups['utilization_level'], '炼厂供给')

    def test_demand_candidate_is_optional_and_uses_visible_sales(self):
        day = date(2026, 10, 10)
        prices = [row('gasoline92_price', day-timedelta(days=i), 8000+i*20)
                  for i in range(4)]
        sales = [row('gasoline_sales_ratio', day-timedelta(days=1), 70),
                 row('gasoline_sales_ratio', day, 90),
                 row('gasoline_sales_ratio', day, 120,
                     released=model.cutoff(day+timedelta(days=1)))]
        ids = model.FUELS['92#汽油']
        normal = model.features(sales, prices, ids, day, 'strict')[1]
        candidate = model.features(sales, prices, ids, day, 'strict', True)[1]
        self.assertNotIn('sales_surplus', normal)
        self.assertEqual(candidate['sales_surplus'], 0)
        self.assertEqual(candidate['sales_deficit'], -10)
        self.assertGreater(candidate['rebound_confirmation'], 0)
        self.assertEqual(candidate['rally_demand_fade'], 0)

    def test_weekly_national_inventory_visibility_in_all_modes(self):
        for mode in ('strict', 'reconstruction', 'daily_final'):
            rows, _ = model.read_data(mode)
            before = model.weekly_inventory_context(rows, date(2026, 12, 9), mode)
            after = model.weekly_inventory_context(rows, date(2026, 12, 10), mode)
            # Earlier weeks can become available as the historical series is filled.
            # The Dec 10 observation itself must remain invisible on Dec 9.
            self.assertNotEqual(before['fuels']['gasoline']['observation_date'], date(2026, 12, 10))
            self.assertNotEqual(before['fuels']['diesel']['observation_date'], date(2026, 12, 10))
            self.assertEqual(after['fuels']['gasoline']['price_pressure'], 'upward')
            self.assertEqual(after['fuels']['diesel']['price_pressure'], 'downward')
            self.assertEqual(after['fuels']['total']['price_pressure'], 'downward')
            self.assertEqual(after['fuels']['gasoline']['weekly_change_pp'], -1.52)
            self.assertFalse(after['counted_as_separate_factor'])
            expired = model.weekly_inventory_context(rows, date(2026, 12, 21), mode)
            self.assertEqual(expired['fuels']['diesel']['status'], 'missing_or_stale')

    def test_weekly_auxiliary_uses_conservative_availability(self):
        r = {'published_at': '2026-12-10T15:33:40+08:00',
             'available_at': '2026-12-10T16:30:00+08:00'}
        self.assertEqual(model.released(r).isoformat(), r['available_at'])

    def test_weekly_changes_cannot_be_taken_from_a_different_week(self):
        day = date(2026, 12, 10)
        extra = {'weekly_auxiliary': True, 'period': 'weekly', 'scope': '中国独立炼厂'}
        rows = [row('national_independent_diesel_inventory_capacity_rate', day, 23.03,
                    unit='%', **extra),
                row('national_independent_diesel_inventory_capacity_rate_wow_change',
                    day-timedelta(days=7), -3, unit='percentage_point', **extra)]
        item = model.weekly_inventory_context(rows, day, 'strict')['fuels']['diesel']
        self.assertIsNone(item['weekly_change_pp'])
        self.assertEqual(item['price_pressure'], 'unknown')

    def inventory_rows(self, day, shandong=True):
        common = {'weekly_auxiliary': True, 'period': 'weekly', 'scope': '中国独立炼厂'}
        rows = [row('national_independent_gasoline_inventory_capacity_rate', day, 17.74,
                    unit='%', **common),
                row('national_independent_gasoline_inventory_capacity_rate_wow_change', day, -1.52,
                    unit='percentage_point', **common)]
        if shandong:
            rows += [row('gasoline_inventory_rate', day-timedelta(days=7), 20,
                         unit='%', scope='山东独立炼厂'),
                     row('gasoline_inventory_rate', day, 22,
                         unit='%', scope='山东独立炼厂')]
        return rows

    def test_unified_inventory_shandong_wins_conflict(self):
        day = date(2026, 12, 10)
        signal = model.unified_inventory_signal(self.inventory_rows(day), 'gasoline',
                                                 'gasoline_inventory_rate', day, 'strict')
        self.assertEqual(signal['selected_scope'], 'shandong')
        self.assertEqual(signal['weekly_change_pp'], 2)
        self.assertEqual(signal['price_pressure'], 'downward')
        self.assertTrue(signal['conflict'])

    def test_unified_inventory_fallback_reaches_existing_factor_columns(self):
        day = date(2026, 12, 10)
        rows = self.inventory_rows(day, False)
        prices = [row('gasoline92_price', day-timedelta(days=i), 8000+i*20)
                  for i in range(4)]
        values = model.features(rows, prices, model.FUELS['92#汽油'], day, 'strict')[1]
        self.assertEqual(values['gasoline_inventory_rate_level'], 17.74)
        self.assertEqual(values['gasoline_inventory_rate_weekly_delta'], -1.52)
        signal = model.unified_inventory_signal(rows, 'gasoline', 'gasoline_inventory_rate', day, 'strict')
        self.assertEqual(signal['selected_scope'], 'national')
        self.assertEqual(signal['price_pressure'], 'upward')

    def test_unified_inventory_stale_or_unreleased_shandong_uses_national(self):
        day = date(2026, 12, 10)
        for shandong in [row('gasoline_inventory_rate', day-timedelta(days=11), 22,
                             unit='%', scope='山东独立炼厂'),
                         row('gasoline_inventory_rate', day, 22, unit='%', scope='山东独立炼厂',
                             released=model.cutoff(day+timedelta(days=1)))]:
            rows = self.inventory_rows(day, False)+[shandong]
            signal = model.unified_inventory_signal(rows, 'gasoline', 'gasoline_inventory_rate', day, 'strict')
            self.assertEqual(signal['selected_scope'], 'national')

    def test_unified_inventory_no_cross_scope_delta_and_monthly_not_substituted(self):
        day = date(2026, 12, 10)
        rows = self.inventory_rows(day, False)+[
            row('gasoline_inventory_rate', day, 22, unit='%', scope='山东独立炼厂')]
        signal = model.unified_inventory_signal(rows, 'gasoline', 'gasoline_inventory_rate', day, 'strict')
        self.assertEqual(signal['selected_scope'], 'shandong')
        self.assertIsNone(signal['weekly_change_pp'])
        self.assertEqual(signal['price_pressure'], 'unknown')
        rows[-1]['period'] = 'monthly'
        signal = model.unified_inventory_signal(rows, 'gasoline', 'gasoline_inventory_rate', day, 'strict')
        self.assertEqual(signal['selected_scope'], 'national')
        empty = model.unified_inventory_signal([], 'gasoline', 'gasoline_inventory_rate', day, 'strict')
        self.assertIsNone(empty['selected_scope'])
        self.assertIsNone(empty['capacity_rate_pct'])

    def price_rows_with_posted(self, count=45, posted_last=5):
        start = date(2026, 10, 1)
        rows = []
        for i in range(count):
            day = start+timedelta(days=i)
            rows.append(row('gasoline92_price', day, 8000+3*i+i%4, series='山东地炼均价'))
            if i >= count-posted_last:
                rows.append(row('shandong_posted_gasoline92_price', day, 9000+2*i,
                                series='隆众山东独立炼厂企业挂牌均价（价格表单）'))
        return start, rows

    def test_posted_first_and_same_source_price_trend(self):
        start, rows = self.price_rows_with_posted(posted_last=45)
        day = start+timedelta(days=44)
        pools = model.price_pools(rows, 'gasoline92_price')
        choice = model.choose_price(pools, 'gasoline92_price', day, 'strict')
        self.assertEqual(choice['selected_basis'], 'posted')
        self.assertEqual(choice['base_price_cny_t'], 9088)
        posted = pools['posted_enterprise']['rows']
        values = model.features(rows, posted, model.FUELS['92#汽油'], day, 'strict')[1]
        self.assertAlmostEqual(values['price_1'], 100*(9088/9086-1))

    def test_posted_unreleased_or_conflicting_uses_transaction(self):
        start, rows = self.price_rows_with_posted(count=2, posted_last=2)
        day = start+timedelta(days=1)
        posted = [r for r in rows if r['id'].startswith('shandong_posted_')][-1]
        posted['released'] = model.cutoff(day+timedelta(days=1))
        pools = model.price_pools(rows, 'gasoline92_price')
        self.assertEqual(model.choose_price(pools, 'gasoline92_price', day, 'strict')['selected_basis'], 'transaction')
        posted['released'] = model.cutoff(day)
        rows.append({**posted, 'value': 9999})
        pools = model.price_pools(rows, 'gasoline92_price')
        self.assertEqual(model.choose_price(pools, 'gasoline92_price', day, 'strict')['selected_basis'], 'transaction')
        posted['eligible_for_posted_price_research'] = False
        rows[-1]['eligible_for_posted_price_research'] = False
        self.assertFalse(model.price_pools(rows, 'gasoline92_price')['posted_enterprise']['rows'][-1]['day'] == day)

    def test_posted_short_training_does_not_silently_override_price_target(self):
        start, rows = self.price_rows_with_posted()
        day = start+timedelta(days=44)
        result = model.run_fuel(rows, model.FUELS['92#汽油'], day, 'strict')
        self.assertEqual(result['price_selection']['selected_basis'], 'posted')
        self.assertEqual(result['same_day_base'], 9088)
        self.assertIsNone(result['forecasts'][1]['price_cny_t'])
        self.assertIsNotNone(result['series_reports']['transaction_main']['forecasts'][1]['price_cny_t'])
        # Preferred backtests cannot substitute the richer transaction model on posted origins.
        self.assertTrue(all(t['origin'] < start+timedelta(days=40)
                            for t in result['held_out_trials'][1]))

    def test_backtest_labels_stay_within_their_price_series(self):
        start, rows = self.price_rows_with_posted(posted_last=45)
        day = start+timedelta(days=44)
        result = model.run_fuel(rows, model.FUELS['92#汽油'], day, 'strict')
        for horizon, trials in result['held_out_trials'].items():
            for trial in trials:
                self.assertEqual(trial['price_basis'], 'posted')
                self.assertEqual(trial['price_series_key'], 'posted_enterprise')
                self.assertEqual(trial['actual'], 2*horizon)
        self.assertGreater(result['metrics_by_price_basis']['posted']['held_out_metrics'][1]['n'], 0)
        self.assertEqual(result['metrics_by_price_basis']['transaction']['held_out_metrics'][1]['n'], 0)

    def test_two_transaction_sources_are_not_concatenated(self):
        day = date(2026, 10, 1)
        rows = [row('accepted_workbook_92_closing_price', day-timedelta(days=1), 6000,
                    series='隆众山东地炼收市成交均价'),
                row('gasoline92_price', day, 8000, series='山东地炼均价')]
        result = model.run_fuel(rows, model.FUELS['92#汽油'], day, 'strict')
        self.assertEqual(result['price_selection']['selected_series_key'], 'transaction_main')
        self.assertEqual(result['historical_feature_rows'], 0)
        self.assertIsNone(result['forecasts'][1]['change_cny_t'])

    def test_later_release_is_unavailable(self):
        day = date(2026, 11, 1)
        r = row('diesel_sales_ratio', day, 90, released=model.cutoff(day+timedelta(days=1)))
        self.assertEqual(model.observations([r], r['id'], day, 'strict'), {})

    def test_visible_screenshot_wins_over_older_value(self):
        day = date(2026, 11, 1)
        rows = [row('diesel_sales_ratio', day, 80),
                row('diesel_sales_ratio', day, 90, screenshot='confirmed.png')]
        self.assertEqual(model.observations(rows, rows[0]['id'], day, 'strict')[day], 90)

    def test_conflicting_quotes_are_missing(self):
        day = date(2026, 11, 1)
        rows = [row('diesel_price', day, 8000), row('diesel_price', day, 8100)]
        self.assertEqual(model.observations(rows, 'diesel_price', day, 'strict'), {})

    def test_futures_roll_does_not_create_return(self):
        day = date(2026, 11, 1)
        rows = [row('brent_futures_settlement', day, 80, contract='A'),
                row('brent_futures_settlement', day+timedelta(days=1), 90, contract='B')]
        points = model.observations(rows, rows[0]['id'], day+timedelta(days=1), 'strict')
        self.assertEqual(len(points), 1)

    def test_reference_horizons_do_not_select_alpha(self):
        start = date(2026, 10, 1)
        rows = []
        for i in range(45):
            day = start+timedelta(days=i)
            rows.append(row('gasoline92_price', day, 8000+i*3+i%4, series='山东地炼均价'))
            rows.append(row('gasoline_sales_ratio', day, 95+i%9))
        actual_predict = model.predict
        def modified_predict(train, query, alpha, horizon):
            value, names = actual_predict(train, query, alpha, horizon)
            return (value+10000 if horizon > 1 else value), names
        ids = model.FUELS['92#汽油']
        first = model.run_fuel(rows, ids, start+timedelta(days=44), 'strict')
        with patch.object(model, 'predict', modified_predict):
            second = model.run_fuel(rows, ids, start+timedelta(days=44), 'strict')
        self.assertEqual(first['alpha'], second['alpha'])
        self.assertEqual(first['held_out_metrics'][1], second['held_out_metrics'][1])
        self.assertNotEqual(first['held_out_metrics'][2], second['held_out_metrics'][2])


if __name__ == '__main__':
    unittest.main()
