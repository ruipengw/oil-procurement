"""Regression checks for visibility, price scope and training priorities."""
import unittest
from datetime import date, timedelta
from unittest.mock import patch

import seven_factor_model as model


def row(ident, day, value, **extra):
    return {'id': ident, 'day': day, 'date': day.isoformat(), 'value': value,
            'released': model.cutoff(day), **extra}


class SevenFactorChecks(unittest.TestCase):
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
