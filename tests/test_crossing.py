import unittest
from decimal import Decimal as D
from dataclasses import FrozenInstanceError
from market_math_crossing import CrossingObservation, crossed_prices

class CrossingTests(unittest.TestCase):
    def crossing(self, previous, current, level, contiguous=True, source='exchange_execution'):
        return crossed_prices(CrossingObservation(D(previous), D(current), contiguous, source), D(level))
    def test_up(self): self.assertTrue(self.crossing('99','101','100'))
    def test_down(self): self.assertTrue(self.crossing('101','99','100'))
    def test_lower_endpoint(self): self.assertTrue(self.crossing('99','101','99'))
    def test_upper_endpoint(self): self.assertTrue(self.crossing('99','101','101'))
    def test_stationary(self): self.assertTrue(self.crossing('100','100','100'))
    def test_outside(self): self.assertFalse(self.crossing('99','101','102'))
    def test_gap(self): self.assertFalse(self.crossing('99','101','100',False))
    def test_wrong_source(self): self.assertFalse(self.crossing('99','101','100',source='orderbook'))
    def test_nonpositive(self):
        for a,b,c in [('0','101','100'),('99','0','100'),('99','101','0'),('-1','101','100')]:
            with self.subTest(a=a,b=b,c=c): self.assertFalse(self.crossing(a,b,c))
    def test_exact_decimal(self):
        self.assertFalse(self.crossing('1.00000000000000000000000000001','1.00000000000000000000000000002','1'))
    def test_frozen(self):
        item=CrossingObservation(D(1),D(2),True,'exchange_execution')
        with self.assertRaises(FrozenInstanceError): item.current=D(3)
