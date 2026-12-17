"""Multi-timescale memory for the scientific organism."""
from __future__ import annotations
from collections import defaultdict,deque
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class MemoryState:
    short_signal:float
    regime_signal:float
    long_signal:float
    short_samples:int
    regime_samples:int
    long_samples:int

class MultiTimescaleMemory:
    def __init__(self,*,short_window=8,regime_window=32,long_window=128,
                 short_decay=.65,regime_decay=.90,long_decay=.985):
        if not 0<=short_decay<1 or not 0<=regime_decay<1 or not 0<=long_decay<1:
            raise ValueError("decays must be in [0,1)")
        self.windows=(int(short_window),int(regime_window),int(long_window))
        self.decays=(float(short_decay),float(regime_decay),float(long_decay))
        self._short=defaultdict(self._new_short)
        self._regime=defaultdict(self._new_regime)
        self._long=defaultdict(self._new_long)

    # Bound methods are rebound to the copied instance by deepcopy.
    def _new_short(self):return deque(maxlen=self.windows[0])
    def _new_regime(self):return deque(maxlen=self.windows[1])
    def _new_long(self):return deque(maxlen=self.windows[2])

    @staticmethod
    def _finite(value):
        try:
            v=float(value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("invalid adaptive memory value") from exc
        if not isfinite(v):raise ValueError("non-finite adaptive memory")
        return v

    @staticmethod
    def _ewma(xs,decay):
        if not xs:return 0.0
        v=MultiTimescaleMemory._finite(xs[0])
        for x in list(xs)[1:]:
            v=MultiTimescaleMemory._finite(decay*v+(1-decay)*MultiTimescaleMemory._finite(x))
        return v

    def add(self,channel_id:str,score:float,regime:str):
        value=self._finite(score)
        self._short[channel_id].append(value)
        self._regime[(channel_id,regime)].append(value)
        self._long[channel_id].append(value)

    def state(self,channel_id:str,regime:str):
        s=self._short.get(channel_id,());r=self._regime.get((channel_id,regime),());l=self._long.get(channel_id,())
        return MemoryState(self._ewma(s,self.decays[0]),self._ewma(r,self.decays[1]),
                           self._ewma(l,self.decays[2]),len(s),len(r),len(l))

    def reactive_modifier(self,channel_id:str,regime:str,cap=.20):
        """Short/regime memory may modulate current sensitivity, never consolidate it."""
        x=self.state(channel_id,regime)
        raw=self._finite(.6*x.short_signal+.4*x.regime_signal)
        return max(-cap,min(cap,raw))

    def consolidation_candidate(self,channel_id:str,regime:str,min_long_samples=16,
                                agreement_tolerance=.35):
        x=self.state(channel_id,regime)
        if x.long_samples<min_long_samples:return None
        # Long-term learning is blocked when regime and lifetime memories disagree strongly.
        if abs(x.regime_signal-x.long_signal)>agreement_tolerance:return None
        return x.long_signal
