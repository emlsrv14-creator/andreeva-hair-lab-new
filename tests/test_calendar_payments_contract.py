from datetime import datetime, timedelta, timezone

from app.admin import SlotCreate, AppointmentStatusUpdate, AppointmentReschedule, router as admin_router
from app.bonuses import calculate_earned_coins
from app.client import router as client_router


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


def test_reschedule_payload_requires_positive_slot_id():
    assert AppointmentReschedule(new_slot_id=12).new_slot_id == 12


def test_reschedule_routes_are_registered():
    paths = {route.path for route in admin_router.routes}
    assert "/api/admin/appointments/{appointment_id}/reschedule" in paths
    assert "/api/admin/appointments/{appointment_id}/reschedule-slots" in paths


def test_admin_crm_routes_are_registered():
    paths = {route.path for route in client_router.routes}
    assert "/api/admin/clients/search" in paths
    assert "/api/admin/clients/{telegram_id}/summary" in paths
