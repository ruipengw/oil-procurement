"""Soft token budget: provider-side tool usage can exceed reservations."""
from threading import Lock
class Budget:
    def __init__(self,limit,reserve):
        if limit<=0 or reserve<=0 or reserve>limit: raise ValueError("invalid budget")
        self.limit=limit; self.reserve=reserve; self.used=0; self.pending=0
        self.stopped=None; self.lock=Lock()
    def acquire(self):
        with self.lock:
            if self.stopped or self.used+self.pending+self.reserve>self.limit: return False
            self.pending+=self.reserve
            return True
    def finish(self,usage=None,http_status=None):
        with self.lock:
            if self.pending<self.reserve: raise RuntimeError("no reservation")
            self.pending-=self.reserve
            n=(usage or {}).get("total_tokens")
            if type(n) is not int or n<0:
                self.used+=self.reserve
                self.stopped=self.stopped or "unknown_usage"
            else: self.used+=n
            if http_status in (401,402,403,429): self.stopped="http_"+str(http_status)
            if self.used>=self.limit: self.stopped=self.stopped or "budget"
    def snapshot(self):
        with self.lock:
            return {"limit":self.limit,"used_or_reserved_for_unknown":self.used,"inflight_reservation":self.pending,"stopped":self.stopped}
