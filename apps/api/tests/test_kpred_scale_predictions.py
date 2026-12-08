"""scale_predictions · K 线 OHLC 不变量回归用例(issue #56)。

Kronos 原始方向看空、因子合成方向看多时,blend_ratio 会小于 0,
每根 bar 相对基准价被整体翻到另一侧,导致 high < max(open, close) 之类的违例。
"""
from app.services.factor_engine import scale_predictions


def test_scale_predictions_keeps_ohlc_valid_when_directions_disagree():
    last_close = 10.0
    # Kronos 看空:终点 9.6,相对基准 -4%
    predictions = [
        {'open': 9.8, 'high': 9.9, 'low': 9.5, 'close': 9.6},
    ]
    # 因子看多 +3%:ratio = 0.03 / -0.04 = -0.75,blend = -0.05 < 0
    scaled = scale_predictions(predictions, last_close, factor_return=0.03)

    for bar in scaled:
        assert bar['high'] >= max(bar['open'], bar['close']), f"OHLC violated (high): {bar}"
        assert bar['low'] <= min(bar['open'], bar['close']), f"OHLC violated (low): {bar}"
