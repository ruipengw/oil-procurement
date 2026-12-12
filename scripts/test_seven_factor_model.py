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
