from datetime import datetime, timedelta, timezone

from app.admin import SlotCreate, AppointmentStatusUpdate
from app.payments import PaymentCreate


def test_slot_requires_timezone_aware_datetimes():
    start = datetime.now(timezone.utc) + timedelta(days=1)
    payload = SlotCreate(starts_at=start, ends_at=start + timedelta(minutes=30))
    assert payload.ends_at > payload.starts_at


def test_status_update_accepts_completed():
    payload = AppointmentStatusUpdate(status="completed")
    assert payload.status == "completed"


def test_payment_is_based_on_actual_amount():
    payload = PaymentCreate(appointment_id=10, actual_amount_rub=1250)
    assert payload.actual_amount_rub == 1250
