"""Conservative credit assignment for scientific channels."""
from __future__ import annotations
from dataclasses import dataclass
from collections import defaultdict
from math import isfinite
from fractions import Fraction
from decimal import Decimal, localcontext
from typing import Sequence
from .decision_memory import LearningSignal

@dataclass(frozen=True)
class CreditReport:
    channel_id:str
    samples:int
    mean_score:float
    standard_error:float
    confidence_margin:float
    verdict:str
    modulation:float

class CreditNumericRefusal(ValueError):
    """Credit score or statistic cannot be safely represented."""

def _finite(value):
    try:
        v=float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise CreditNumericRefusal("invalid credit number") from exc
    if not isfinite(v):
        raise CreditNumericRefusal("non-finite credit number")
    return v

def _represented(value):
    v=_finite(value)
    if value and not v:
        raise CreditNumericRefusal("credit statistic underflow")
    return v

class CreditAssigner:
    def __init__(self,*,min_samples=8,z=1.96,max_modulation=.15):
        self.min_samples=int(min_samples);self.z=float(z)
        self.max_modulation=float(max_modulation)
        self._scores=defaultdict(list)

    @staticmethod
    def score(signal:LearningSignal,attribution:float=1.0):
        a=_finite(attribution)
        score=_finite(_finite(signal.realized_utility)*a)
        if signal.regret is not None:
            score=_finite(score-_finite(_finite(signal.regret)*_finite(signal.counterfactual_confidence)*.25*abs(a)))
        return score

    def preview(self,channel_id:str,signal:LearningSignal,attribution:float=1.0):
        if type(channel_id) is not str:
            raise ValueError("invalid credit channel identity")
        score=self.score(signal,attribution)
        return score,self._assess(channel_id,(*self._scores.get(channel_id,()),score))

    def add(self,channel_id:str,signal:LearningSignal,attribution:float=1.0):
        score,_=self.preview(channel_id,signal,attribution)
        self._scores[channel_id].append(score)

    def assess(self,channel_id:str):
        return self._assess(channel_id,self._scores.get(channel_id,()))

    def _assess(self,channel_id,xs):
        n=len(xs)
        if not n:
            return CreditReport(channel_id,0,0,float("inf"),float("inf"),"INSUFFICIENT",0)
        z=_finite(self.z)
        cap=_finite(self.max_modulation)
        if z<0 or cap<0:
            raise CreditNumericRefusal("negative credit policy")
        # Exact represented-input accumulation avoids square underflow and
        # intermediate overflow. Only the public report is rounded to binary64.
        values=[Fraction.from_float(_finite(x)) for x in xs]
        mean_exact=sum(values,Fraction())/n
        mean=_represented(mean_exact)
        if n<2:
            return CreditReport(channel_id,n,mean,float("inf"),float("inf"),"INSUFFICIENT",0)
        se2=sum(((x-mean_exact)**2 for x in values),Fraction())/(n*(n-1))
        margin2=Fraction.from_float(z)**2*se2
        with localcontext() as ctx:
            ctx.prec=80
            def root(q):
                return (Decimal(q.numerator)/Decimal(q.denominator)).sqrt()
            se=_represented(root(se2))
            margin=_represented(root(margin2))
        if n<self.min_samples:
            return CreditReport(channel_id,n,mean,se,margin,"INSUFFICIENT",0)
        # One-way safety guard: do not promote rounded uncertain results.
        verdict="UNCERTAIN"
        modulation=0.0
        if mean_exact*mean_exact>margin2:
            if mean-margin>0 and mean_exact>0:
                verdict="BENEFICIAL"
                modulation=min(cap,max(0,mean-margin))
            elif mean+margin<0 and mean_exact<0:
                verdict="HARMFUL"
                modulation=max(-cap,min(0,mean+margin))
        return CreditReport(channel_id,n,mean,se,margin,verdict,modulation)
