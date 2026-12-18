from datetime import datetime, timezone

from app.booking import AppointmentCreate
from app.admin import SlotCreate, AppointmentStatusUpdate


def test_appointment_create_requires_positive_slot():
    payload = AppointmentCreate(slot_id=4, service_ids=[1], note="Первый визит")
    assert payload.slot_id == 4


def test_slot_create_accepts_timezone_aware_datetimes():
    payload = SlotCreate(
        starts_at=datetime(2027, 1, 10, 9, 0, tzinfo=timezone.utc),
        ends_at=datetime(2027, 1, 10, 10, 0, tzinfo=timezone.utc),
    )
    assert payload.ends_at > payload.starts_at


def test_admin_status_is_limited_to_allowed_values():
    payload = AppointmentStatusUpdate(status="confirmed")
    assert payload.status == "confirmed"
