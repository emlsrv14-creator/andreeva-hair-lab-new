from uuid import uuid4

from app.client import WheelSpinRequest, is_500_rub_coupon


def test_wheel_request_requires_uuid():
    request_id = uuid4()
    payload = WheelSpinRequest(request_id=request_id)
    assert payload.request_id == request_id


def test_500_ruble_coupon_is_recognized():
    assert is_500_rub_coupon("Купон 500 ₽", "")
    assert is_500_rub_coupon("Подарок", "Скидка 500 рублей")
    assert not is_500_rub_coupon("Бесплатная укладка", "")
