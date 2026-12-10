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
if __name__=="__main__": unittest.main()
