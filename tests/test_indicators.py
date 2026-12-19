import math, sys, unittest
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
import indicators as ind


def ref_ema(xs, n):  # independent pure-python reference
    out, k = [None] * len(xs), 2 / (n + 1)
    out[n - 1] = sum(xs[:n]) / n
    for i in range(n, len(xs)):
        out[i] = xs[i] * k + out[i - 1] * (1 - k)
    return out


class IndicatorTests(unittest.TestCase):
    def test_sma_by_hand(self):
        self.assertEqual(ind.sma([1, 2, 3, 4, 5], 5)[-1], 3.0)
        self.assertTrue(np.isnan(ind.sma([1, 2, 3, 4, 5], 5)[3]))

    def test_ema_by_hand(self):
        # n=3: seed (1+2+3)/3=2; k=0.5 -> 4*0.5+2*0.5=3 -> 5*0.5+3*0.5=4
        self.assertEqual(list(ind.ema([1, 2, 3, 4, 5], 3)[2:]), [2.0, 3.0, 4.0])

    def test_ema_matches_reference(self):
        xs = [100 + 7 * math.sin(i / 3) + i * 0.1 for i in range(120)]
        a, b = ind.ema(xs, 20), ref_ema(xs, 20)
        for i in range(19, 120):
            self.assertAlmostEqual(a[i], b[i], places=9)

    def test_rsi_extremes_and_flat(self):
        up = list(range(1, 40))
        self.assertEqual(ind.rsi(up)[-1], 100.0)
        down = list(range(40, 1, -1))
        self.assertAlmostEqual(ind.rsi(down)[-1], 0.0)

    def test_rsi_by_hand(self):
        # 14 changes: seven +2 and seven -1 -> avg gain 1.0, avg loss 0.5 -> RSI = 100-100/3
        c = [10]
        for i in range(14):
            c.append(c[-1] + (2 if i % 2 == 0 else -1))
        self.assertAlmostEqual(ind.rsi(c)[14], 100 - 100 / 3)

    def test_atr_constant_range(self):
        h, l, c = [11] * 30, [9] * 30, [10] * 30
        self.assertAlmostEqual(ind.atr(h, l, c)[-1], 2.0)

    def test_true_range_uses_gap(self):
        tr = ind.true_range([10, 15], [9, 14], [9.5, 14.5])
        self.assertEqual(tr[1], 5.5)  # |high - prev close|

    def test_macd_flat_is_zero_and_alignment(self):
        line, sig, hist = ind.macd([50.0] * 60)
        self.assertAlmostEqual(line[-1], 0.0); self.assertAlmostEqual(hist[-1], 0.0)
        self.assertTrue(np.isnan(line[24]) and not np.isnan(line[25]))

    def test_macd_matches_reference(self):
        xs = [100 + 5 * math.sin(i / 4) + i * 0.05 for i in range(100)]
        e12, e26 = ref_ema(xs, 12), ref_ema(xs, 26)
        self.assertAlmostEqual(ind.macd(xs)[0][-1], e12[-1] - e26[-1], places=9)


if __name__ == "__main__":
    unittest.main()
