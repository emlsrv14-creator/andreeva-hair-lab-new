from datetime import datetime, timedelta, timezone

from app.admin import SlotCreate, AppointmentStatusUpdate
from app.bonuses import calculate_earned_coins


def test_admin_slot_requires_timezone_aware_datetimes():
    start = datetime.now(timezone.utc) + timedelta(days=1)
    slot = SlotCreate(starts_at=start, ends_at=start + timedelta(hours=2))
    assert slot.ends_at > slot.starts_at


def test_completed_visit_status_is_supported():
    update = AppointmentStatusUpdate(status="completed")
    assert update.status == "completed"


def test_payment_coin_rule_is_based_on_full_500_ruble_steps():
    assert calculate_earned_coins(499) == 0
    assert calculate_earned_coins(500) == 25
    assert calculate_earned_coins(1499) == 50
    assert calculate_earned_coins(1500) == 75
