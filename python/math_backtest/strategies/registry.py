"""Strategy registry for backtests: Math's single registry (``math_paper.contracts``).

Relocated from Grid ``grid/backtest/strategies/registry.py``, which duplicated
``math_paper.contracts.StrategyRegistry`` (same register/discover/set_enabled
semantics; Math's additionally type-checks its inputs).
"""
from math_paper.contracts import StrategyRegistry

__all__ = ['StrategyRegistry']
