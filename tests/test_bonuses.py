from datetime import datetime, timezone

import pytest

from app.bonuses import calculate_coupon_coin_balance, calculate_earned_coins, coin_expiry_date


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


@pytest.mark.parametrize(
    ("awarded", "spent", "expires", "expected"),
    [
        (500, 0, datetime(2027, 6, 18, tzinfo=timezone.utc), (500, "available")),
        (500, 125, datetime(2027, 6, 18, tzinfo=timezone.utc), (375, "partially_used")),
        (500, 500, datetime(2027, 6, 18, tzinfo=timezone.utc), (0, "used")),
        (500, 100, datetime(2026, 12, 17, tzinfo=timezone.utc), (0, "expired")),
        (None, 0, datetime(2027, 6, 18, tzinfo=timezone.utc), (None, "untracked")),
        (None, 0, datetime(2026, 12, 17, tzinfo=timezone.utc), (0, "expired")),
    ],
)
def test_money_coupon_remaining_balance_and_status(awarded, spent, expires, expected):
    now = datetime(2026, 12, 18, tzinfo=timezone.utc)
    assert calculate_coupon_coin_balance(awarded, spent, expires, now) == expected


def test_coupon_balance_rejects_negative_consumption():
    with pytest.raises(ValueError):
        calculate_coupon_coin_balance(100, -1, None)
