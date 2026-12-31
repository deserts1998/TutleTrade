from dataclasses import dataclass
from datetime import date, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from .market import SHANGHAI, Adjustment, BarSnapshot, MarketError, MarketService
from .planning_types import Profile
from .risk import RiskConfig, ZERO, atr, initial_stop


@dataclass(frozen=True)
class Inputs:
    snapshot: BarSnapshot | None
    expected_day: date | None
    trading_day: bool
    error: str | None = None
    calendar_days: tuple[date, ...] = ()


def market_inputs(market: MarketService, symbol: str, trade_day: date) -> Inputs:
    now = market.clock().astimezone(SHANGHAI)
    try:
        calendar = market.calendar()
        complete = now.date() if now.time() >= time(15) else now.date() - timedelta(days=1)
        expected = max((day for day in calendar.dates if day <= complete), default=None)
        return Inputs(
            snapshot=market.daily_bars(symbol, now.date() - timedelta(days=550), now.date(), Adjustment.RAW),
            expected_day=expected, trading_day=trade_day in calendar.dates, calendar_days=tuple(calendar.dates),
        )
    except (MarketError, ValueError) as exc:
        return Inputs(None, None, False, f"无法验证行情或交易日历（{type(exc).__name__}）")


def automatic_entry_risk(market: MarketService | None, symbol: str, price: Decimal, profile: Profile):
    if market is None:
        return None
    try:
        now = market.clock().astimezone(SHANGHAI)
        inputs = market_inputs(market, symbol, now.date())
        if inputs.snapshot is None:
            return None
        metrics = indicators(inputs.snapshot, profile.atr_period, inputs.calendar_days)
        n = metrics.get("atr")
        if not n or n <= ZERO:
            return None
        stop = initial_stop(price, n, RiskConfig(stop_multiple=profile.stop_multiple))
        return stop, n.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
    except (ValueError, ArithmeticError):
        return None


def indicators(snapshot: BarSnapshot, period: int, calendar_days: tuple[date, ...] = ()) -> dict:
    bars = snapshot.bars
    last = bars[-1]
    result = {
        "date": last.day, "price": last.close,
        "change": last.close / bars[-2].close - 1 if len(bars) > 1 else None,
        "ma20": None, "ma60": None, "prior_high20": None, "prior_low20": None,
        "atr": None, "atr_ratio": None, "atr_period": period,
    }
    for window in (20, 60):
        if len(bars) >= window:
            result[f"ma{window}"] = sum((bar.close for bar in bars[-window:]), Decimal(0)) / window
    if len(bars) >= 21:
        result["prior_high20"] = max(bar.high for bar in bars[-21:-1])
        result["prior_low20"] = min(bar.low for bar in bars[-21:-1])
    if calendar_days:
        window_start = bars[max(0, len(bars) - 251)].day
        supplied = {bar.day for bar in bars if bar.day >= window_start}
        calendar_start = calendar_days[0]
        expected = {day for day in calendar_days if max(calendar_start, window_start) <= day <= last.day}
        if (not expected.issubset(supplied)
                or not {day for day in supplied if day >= calendar_start}.issubset(expected)
                or len(bars) <= period or bars[-period - 1].day < calendar_start):
            return result
    try:
        n = atr(bars, completed_through=last.day, period=period)
    except ValueError:
        return result
    result["atr"] = n
    result["atr_ratio"] = n / last.close
    return result
