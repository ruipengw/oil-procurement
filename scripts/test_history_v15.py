import unittest,tempfile
from pathlib import Path
import history_v15 as m
class Admission(unittest.TestCase):
    def test_evidence_date_and_asof(self):
        with tempfile.TemporaryDirectory() as d:
            old=m.ROOT
            try:
                m.ROOT=Path(d)
                e=dict(value=7800,unit="元/吨",grade="0#",scope="山东独立炼厂",source_url="https://example.com/report",published_at="2026-12-09T12:00:00+08:00",original_publisher="test",series="成交均价",session="午评",url_matched=True)
                x=dict(e,id="diesel_price",date="2026-12-09",available_at=e["published_at"],reviewed_at="2026-12-10T12:00:00+08:00",reviewer="test",evidence="test",decision="approved",original_checked=True,unresolved_conflict=False,evidence_hash=m.fingerprint(e))
                m.write("history-reviewed.json",{"records":[x]})
                m.write("verification-ledger.json",{"tasks":{"a":{"id":"diesel_price","date":"2026-12-08","evidence":[e]}}})
                m.build()
                self.assertEqual(m.read("model-history.json",{})["records"],[])
                m.write("verification-ledger.json",{"tasks":{"a":{"id":"diesel_price","date":x["date"],"evidence":[e]}}})
                m.build()
                self.assertEqual(len(m.as_of("2026-12-10T13:00:00+08:00")),1)
                self.assertEqual(m.as_of("2026-12-09T13:00:00+08:00"),[])
            finally: m.ROOT=old
if __name__=="__main__": unittest.main()
