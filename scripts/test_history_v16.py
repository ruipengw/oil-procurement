import unittest
from history_v16_offline import analyze,canonical
class Offline(unittest.TestCase):
    def test_reuse(self):
        e={"source_url":"https://example.com/report#section","url_matched":True}
        t={"id":"diesel_price","date":"2026-12-09","channel":"original","evidence":[e],"usage":{"total_tokens":100,"input_tokens":80,"output_tokens":20}}
        a,i=analyze([{"issues":["unknown_indicator"]}],{"a":t,"b":dict(t,id="gasoline92_price")})
        self.assertEqual(a["recorded_usage"]["total_tokens"],200)
        self.assertEqual(a["reused_report_urls"],1)
        self.assertEqual(i["https://example.com/report"]["status"],"candidate_unverified")
        self.assertEqual(a["issues"]["unknown_indicator"],1)
    def test_invalid(self):
        self.assertIsNone(canonical("https://example.com/…"))
        self.assertIsNone(canonical("file:///tmp/x"))
from history_v16_budget import Budget
from history_v16_plan import plan
class BudgetTest(unittest.TestCase):
    def test_reserve(self):
        b=Budget(100,40)
        self.assertTrue(b.acquire()); self.assertTrue(b.acquire()); self.assertFalse(b.acquire())
        b.finish({"total_tokens":20}); self.assertTrue(b.acquire())
        b.finish({"total_tokens":100}); self.assertFalse(b.acquire())
        b.finish({"total_tokens":10})
        self.assertEqual(b.snapshot()["inflight_reservation"],0)
    def test_fatal(self):
        b=Budget(100,40); b.acquire(); b.finish(None,402)
        self.assertFalse(b.acquire())
    def test_report_group(self):
        r={"id":"diesel_price","date":"2026-12-09","source_url":"https://example.com/a","value":1}
        p=plan([r,r,dict(r,id="gasoline92_price")],{})
        self.assertEqual(len(p["report_queue"]),1)
        self.assertEqual(len(p["report_queue"][0]["claims"]),2)
if __name__=="__main__": unittest.main()
