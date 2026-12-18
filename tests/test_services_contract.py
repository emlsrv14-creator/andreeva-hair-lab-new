from app.services import ServiceInput


def test_service_duration_and_price_are_validated():
    service = ServiceInput(name="Keratin", duration_minutes=120, price_rub=5000)
    assert service.duration_minutes == 120
    assert service.price_rub == 5000
