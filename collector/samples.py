"""Chronological, single-writer resource reconciliation (Qt thread)."""
import json,time
from datetime import datetime
from .state import Value
from .log_tail import AP_MAX, ApLogCheck
from typing import NamedTuple, Optional

AP_CAP = 200
AP_INTERVAL = 600
RESTING = frozenset(("已停止", "已暂停", "待机", "计划等待"))


class ApView(NamedTuple):
    current: Optional[int]
    total: Optional[int]
    projected: bool
    total_estimated: bool
    full_at: Optional[float]




LIMIT=dict(ap=AP_MAX,ap_total=1000000,oil=99999,coin=9999999,yellow=99999999,purple=9999999,pt=99999999,pt_hold=99999999)
class Samples:
    def __init__(self,state,append):
        self.s=state
        self.append=append
        self.votes={}
        self.last={}
        self.until=0
        self.event_id=None
        self.pt_history=None
        self.pt_check=None
        self.ap_basis = None
        self.ap_check = ApLogCheck()
        self.ap_suspect = None

    def remember_ap(self, current, total, t):
        # Only derive inventory from a single observation, never across sources.
        if not t or type(current) is not int or type(total) is not int:
            return
        if self.ap_basis and t < self.ap_basis[0]:
            return
        reserve = total - current
        if not 0 <= current <= LIMIT["ap"] or not 0 <= reserve <= LIMIT["ap_total"] or reserve % 10:
            return
        self.ap_basis = (t, current, reserve)

    def seed_ap(self, line):
        from .live_state import stamp
        from .log_tail import parse_line
        t = stamp(line)
        data = dict(parse_line(line))
        if not t or t > time.time():
            return
        current, total = data.get("ap"), data.get("ap_total")
        if current is None or total is None or not self.ap_check.accept(current, total, t):
            return
        self.remember_ap(current, total, t)
        # ALAS can write while the tray is offline. Never append replayed values.
        if t >= self.last.get("ap", 0) and t >= self.last.get("ap_total", 0):
            for key, value in (("ap",current),("ap_total",total)):
                self.s.items[key] = Value(value, datetime.fromtimestamp(t), "log")
                self.last[key] = t

    def ap_projection(self, now, status):
        """Pure display value. Neither timer ticks nor restarts advance the measured baseline."""
        current = self.s.get("ap")
        measured = self.last.get("ap")
        if current is None or measured is None or measured <= 0 or measured > now:
            return ApView(current, None, False, False, None)
        resting = status in RESTING
        total, estimated = self.ap_display(now, resting=resting)
        if current >= AP_CAP or not resting:
            return ApView(current, total, False, estimated, None)

        points = min(AP_CAP-current, int((now-measured)//AP_INTERVAL))
        full_at = measured + (AP_CAP-current)*AP_INTERVAL
        if total is not None:
            total += points
        return ApView(current+points, total, points > 0, estimated or points > 0, full_at)

    def ap_display(self, now, *, resting=False):
        """Return total and estimate flag. Estimates never enter the history or thresholds."""
        current = self.s.get("ap")
        if current is None or not self.ap_basis:
            return None, False
        at, observed, reserve = self.ap_basis
        t = self.last.get("ap", 0)
        # During offline recovery, freeze the inventory that was valid at the
        # last real AP reading. Never revive inventory already stale at that time.
        cutoff = t if resting else now
        if t > now or not 0 <= cutoff - at <= 12*3600:
            return None, False
        if datetime.fromtimestamp(at).strftime("%Y%m") != datetime.fromtimestamp(now).strftime("%Y%m"):
            return None, False
        if current == observed and self.s.get("ap_total") == current+reserve and t-at < 2:
            return current+reserve, now-at > 12*3600
        # A jump larger than natural recovery may have spent boxes.
        if current > observed and (current > AP_CAP or current-observed > 1+int((t-at)/AP_INTERVAL)):
            return None, False
        return current+reserve, True

    def event(self,identity):
        if self.event_id!=identity:
            for k in ("pt","pt_hold"):
                self.s.items[k]=Value()
                self.votes.pop(k,None)
                self.last.pop(k,None)
            self.pt_check=None
            self.event_id=identity

    def warm(self,path):
        latest={}
        try:
            with path.open(encoding='utf8',errors='ignore') as f:
                for line in f:
                    try:
                        d=json.loads(line)
                        k,t,v=d["k"],d["t"],d["v"]
                        if (k=="pt" and "event" in d and type(v)==int and 0<=v<=9999999
                                and isinstance(t,str) and (not self.pt_history or t>=self.pt_history["t"])):
                            self.pt_history=d
                        if k not in LIMIT or k.startswith("pt") or type(v)!=int or not 0<=v<=LIMIT[k]:continue
                        if t>=latest.get(k,("",0))[0] and datetime.fromisoformat(t)<=datetime.now():
                            latest[k]=(t,v)
                            if k=="ap_total" and "current_ap" in d:
                                self.remember_ap(d["current_ap"],v,datetime.fromisoformat(t).timestamp())
                    except (TypeError,ValueError,KeyError):pass
        except OSError:return
        for k,(t,v) in latest.items():
            if k=="ap_total" and (latest.get("ap",("",0))[0]!=t or latest["ap"][1]>v):continue
            when=datetime.fromisoformat(t)
            self.s.items[k]=Value(v,when,"history")
            self.last[k]=when.timestamp()

    def record(self,k,v,t,src,save=True):
        when=datetime.fromtimestamp(t)
        if k=="pt" and self.s.get("pt")!=v and self.s.get("pt") is not None:
            self.s.items["pt_hold"]=Value()
            self.votes.pop("pt_hold",None)
            self.last["pt_hold"]=t
        self.s.items[k]=Value(v,when,src)
        self.last[k]=t
        self.votes.pop(k,None)
        if v is not None and save:
            try:
                if k=="ap_total":
                    current = self.s.get("ap")
                    self.remember_ap(current, v, t)
                    self.append(when,k,v,current_ap=current)
                elif k in ("pt","pt_hold"):
                    self.append(when,k,v,event=self.event_id)
                else:
                    self.append(when,k,v)
            except OSError:pass

    def pt_log(self,v,t,bootstrap=False):
        # Only called for a named, currently running campaign, never for limits.
        if type(v)!=int or not 0<=v<=9999999 or t<=self.last.get("pt",0):
            return "ignored"
        prev=self.s.get("pt")
        unusual = (prev is None and v>=200000) or (prev is not None and (v<prev or v-prev>5000))
        if unusual:
            # Repetition in one OCR source does not independently confirm a conflict.
            self.pt_check=(v,t)
            return "pending"
        self.pt_check=None
        self.record("pt",v,t,"log",save=not bootstrap)
        return "accepted"

    def log(self,data,t):
        current, total = data.get("ap"), data.get("ap_total")
        if (type(current) is int and type(total) is int
            and self.ap_check.accept(current, total, t)
            and t >= max(self.last.get("ap",0), self.last.get("ap_total",0))):
            self.record("ap", current, t, "log")
            self.record("ap_total", total, t, "log")
        for k,v in data.items():
            if k in ("ap","ap_total","pt","pt_hold") or k not in LIMIT or not 0<=v<=LIMIT[k] or t<self.last.get(k,0):continue
            self.record(k,v,t,"log")

    def pending(self,k):
        if k=="pt" and self.pt_check and time.time()-self.pt_check[1]<300:return True
        return k in self.votes and time.time()-self.votes[k][1]<8

    def confirming(self):return time.time()<self.until

    def frame(self,t,vals,keys,page,event):
        if event!=self.event_id or not 0<=time.time()-t<=8:return
        for k in keys-vals.keys():
            if self.votes.get(k,(None,0))[1]<t:self.votes.pop(k,None)
        for k,item in vals.items():
            if k not in keys or k not in LIMIT or k=="ap_total" or t<=self.last.get(k,0):continue
            if not isinstance(item,tuple) or len(item)<2 or not .8<=item[1]<=1:continue
            v=item[0]
            if type(v)!=int or not 0<=v<=LIMIT[k]:continue
            prev=self.s.get(k)
            if k=="pt":
                confirmed=bool(self.pt_check and self.pt_check[0]==v and 0<=t-self.pt_check[1]<=300)
                if prev is not None and v<prev and not confirmed:continue
            if prev is not None:
                if k in ("yellow","coin","oil") and 0<v<prev and str(prev).endswith(str(v)):continue
            if k=="pt_hold" and self.s.get("pt") is not None and v>self.s.get("pt"):continue
            box=item[2] if k=="ap" and len(item)>2 else None
            if box is not None and (type(box) is not int or not 0<=box<=LIMIT["ap_total"]-v or box%10):continue
            vote=(page,v,box)
            old,at,count=self.votes.get(k,(None,0,0))
            if t<=at:continue
            count=count+1 if vote==old and t-at<=8 else 1
            large=prev is not None and (max(v,prev)>max(100,min(v,prev)*3) or (k=="pt" and v-prev>5000))
            if k=="pt":
                if v>9999999:continue
                if ((prev is not None and v-prev>5000 and t-self.last.get(k,0)<600)
                        or (prev is None and v>=200000)) and not confirmed:
                    continue
            need=3 if large else (1 if v==prev and box is None else 2)
            waiting_for_ap = False
            if k=="ap":
                if v>600 and v!=prev and box is None:
                    need=max(need,3)
                # Top-bar OCR can drop or invent a digit for several adjacent
                # frames. Keep the confirmed pair intact until the jump persists.
                age = t-self.last.get("ap",0)
                suspect = (prev is not None and box is None and
                           (v-prev > 1+int(age/AP_INTERVAL) or
                            (age < 30 and prev-v >= 40)))
                if not suspect:
                    self.ap_suspect = None
                else:
                    if count==1 or not self.ap_suspect or self.ap_suspect[0]!=vote:
                        self.ap_suspect=(vote,t)
                    waiting_for_ap = t-self.ap_suspect[1] < 5
            if count<need or waiting_for_ap:
                self.votes[k]=(vote,t,count)
                self.until=time.time()+3
                continue
            prior_time=self.last.get(k,0)
            if k=="pt":
                if confirmed:self.pt_check=None
                if prev==v and t-self.last.get(k,0)<30:continue
            self.record(k,v,t,"screen")
            if k=="ap":
                if box is not None:
                    self.record("ap_total", v+box, t, "screen")
                elif v!=prev:
                    if prev is not None and self.ap_basis and v-prev > 1+int((t-prior_time)/AP_INTERVAL):
                        self.ap_basis = None
                    self.record("ap_total", None, t, "screen")

