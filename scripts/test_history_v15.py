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
class ParallelRepair(unittest.TestCase):
    def test_retry_preserves_partial(self):
        from unittest.mock import patch
        import history_parallel as p
        a={"id":"diesel_price","value":1}
        b={"id":"gasoline92_price","value":2}
        with patch.object(p,"collect",side_effect=[([a],{"response_status":"incomplete"}),([b],{"response_status":"completed"}),RuntimeError("network")]), patch.object(p.time,"sleep"):
            result=p.execute(("price","2026-12-09","2026-12-09","diesel_price gasoline92_price"))
        self.assertEqual(result["status"],"retry")
        self.assertEqual(result["rows"],[a,b])
    def test_six_workers(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from unittest.mock import patch
        import history_parallel as p
        barrier=Barrier(6,timeout=10)
        def collect(*args):
            barrier.wait()
            return [{"id":"diesel_price","value":1}],{"response_status":"completed"}
        with patch.object(p,"collect",side_effect=collect), ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(p.execute,[("price","2026-12-09","2026-12-09","diesel_price")]*6))
        self.assertTrue(all(x["status"]=="complete" for x in results))
class CheckpointTests(unittest.TestCase):
    def test_checkpoint_schedule(self):
        from unittest.mock import patch, Mock
        import history_checkpoint as c
        with patch.dict(c.os.environ,{"V15_REMOTE_CHECKPOINT":"1"}), patch.object(c.subprocess,"run",return_value=Mock(returncode=1)) as run:
            c.checkpoint(9)
            self.assertEqual(run.call_count,0)
            c.checkpoint(10)
            self.assertEqual(run.call_count,4)
            self.assertEqual(run.call_args_list[-1].args[0],["git","push"])
    def test_resume_and_dedup(self):
        import os,json
        from unittest.mock import patch
        import history_parallel as p
        task=("price","2026-12-09","2026-12-09","diesel_price")
        row={"id":"diesel_price","value":7800}
        report={"gaps":[dict(group=task[0],start=task[1],end=task[2],id=task[3])]}
        with tempfile.TemporaryDirectory() as d:
            cwd=os.getcwd()
            try:
                os.chdir(d)
                Path("data/v15-checkpoints").mkdir(parents=True)
                p.atomic(Path("data/v15-checkpoints")/(p.token(task)+".json"),{"status":"complete","rows":[row]})
                pending={"records":[row.copy()]}
                with patch.object(p,"pending",pending),patch.object(p,"audit",return_value=report),patch.object(p,"execute") as execute,patch.object(p,"checkpoint"):
                    p.main()
                    execute.assert_not_called()
                    self.assertEqual(json.loads(Path("data/deepseek-candidate.json").read_text())["records"],[row])
            finally: os.chdir(cwd)
if __name__=="__main__": unittest.main()
