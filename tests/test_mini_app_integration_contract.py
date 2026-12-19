from pathlib import Path


def test_database_connection_is_an_async_context_manager():
    database = Path("app/database.py").read_text(encoding="utf-8")
    assert "@asynccontextmanager" in database
    assert "async def get_connection(" in database


def test_application_uses_connection_context_manager_without_awaiting_it():
    for path in Path("app").glob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "async with await get_connection()" not in source, path


def test_client_mini_app_calls_registered_backend_endpoints():
    script = Path("static/js/app.js").read_text(encoding="utf-8")
    required_endpoints = (
        "/api/services",
        "/api/booking/dates",
        "/api/booking/slots",
        "/api/booking/appointments",
        "/api/client/profile",
        "/api/client/marketing-consent",
        "/api/wheel/prizes",
        "/api/wheel/spins",
    )
    for endpoint in required_endpoints:
        assert endpoint in script, endpoint


def test_client_mini_app_has_dom_elements_required_by_script():
    html = Path("static/index.html").read_text(encoding="utf-8")
    required_ids = (
        "booking-services",
        "booking-date",
        "booking-slots",
        "booking-submit",
        "wheel-disc",
        "wheel-sectors",
        "spin-button",
        "wheel-result",
        "cabinet-content",
        "information-services",
    )
    for element_id in required_ids:
        assert f'id="{element_id}"' in html, element_id


def test_admin_coin_adjustment_rejects_zero_amount():
    import pytest
    from pydantic import ValidationError
    from app.client import AdminCoinAdjustment

    with pytest.raises(ValidationError):
        AdminCoinAdjustment(amount=0, description="Нулевая операция")

    assert AdminCoinAdjustment(amount=25, description="Начисление").amount == 25
    assert AdminCoinAdjustment(amount=-25, description="Списание").amount == -25

def test_admin_can_adjust_an_individual_appointment_duration():
    admin = Path("app/admin.py").read_text(encoding="utf-8")
    html = Path("static/admin.html").read_text(encoding="utf-8")
    assert '@router.patch("/appointments/{appointment_id}/duration")' in admin
    assert "AppointmentDurationUpdate" in admin
    assert "The adjusted duration exceeds the available calendar window" in admin
    assert "The adjusted duration overlaps another appointment" in admin
    assert 'data-duration="' in html
    assert '"/duration"' in html


def test_admin_can_update_default_service_durations():
    html = Path("static/admin.html").read_text(encoding="utf-8")
    assert 'id="service-duration-list"' in html
    assert 'data-save-service-duration="' in html
    assert '"/api/admin/services/"+id' in html
