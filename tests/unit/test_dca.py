"""synthetic 人工算例，无真实投资数据。"""

from datetime import date
from decimal import Decimal as D

import pytest

from fundpilot.research.dca import Nav, simulate_dca


def test_manual_synthetic_case() -> None:
    navs = [Nav(date(2025, 1, 2), D("2")), Nav(date(2025, 2, 3), D("4"))]
    result = simulate_dca(navs, [date(2025, 1, 1), date(2025, 2, 1)])
    assert result[0].shares == D("50")
    assert result[0].assets == D("1000")
    assert result[-1].cash == D("800")
    assert result[-1].shares == D("75")
    assert result[-1].assets == D("1100")
    assert result[-1].profit == D("100")


def test_fee_and_future_nav_independence() -> None:
    first = Nav(date(2025, 1, 2), D("2"))
    schedule = [date(2025, 1, 1)]
    result = simulate_dca([first], schedule, fee_rate=D(".01"))[0]
    assert result.fees == D(".99")
    assert result.shares == D("49.51")
    assert (
        simulate_dca([first, Nav(date(2025, 1, 3), D("8"))], schedule, fee_rate=D(".01"))[0]
        == result
    )


@pytest.mark.parametrize("value", ["0", "-1", "NaN", "Infinity"])
def test_invalid_nav(value: str) -> None:
    with pytest.raises(ValueError):
        simulate_dca([Nav(date(2025, 1, 1), D(value))], [])


def test_duplicates_unsorted_and_insufficient_cash() -> None:
    nav = Nav(date(2025, 1, 2), D("1"))
    with pytest.raises(ValueError, match="现金不足"):
        simulate_dca([nav], [nav.day], capital=D("99"))
    with pytest.raises(ValueError, match="净值日期"):
        simulate_dca([nav, nav], [])
    with pytest.raises(ValueError, match="申购日期"):
        simulate_dca([nav], [nav.day, nav.day])
    with pytest.raises(ValueError, match="未覆盖"):
        simulate_dca([nav], [date(2025, 2, 1)])
