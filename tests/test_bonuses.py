from datetime import datetime, timezone

import pytest

from app.bonuses import calculate_earned_coins, coin_expiry_date


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(0, 0), (499, 0), (500, 25), (999, 25), (1000, 50), (1250, 50)],
)
def test_actual_payment_coin_calculation(amount, expected):
    assert calculate_earned_coins(amount) == expected


def test_negative_payment_is_rejected():
    with pytest.raises(ValueError):
        calculate_earned_coins(-1)


def test_expiry_is_six_calendar_months():
    earned = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)
    assert coin_expiry_date(earned) == datetime(2027, 6, 18, 10, 0, tzinfo=timezone.utc)
