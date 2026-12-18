from pathlib import Path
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


def test_wheel_animation_has_timeout_fallback_and_reduced_motion_support():
    script = Path("static/js/app.js").read_text(encoding="utf-8")
    styles = Path("static/css/client.css").read_text(encoding="utf-8")

    assert "setTimeout(finish, 5600)" in script
    assert "removeEventListener(\"transitionend\", onTransitionEnd)" in script
    assert "prefers-reduced-motion: reduce" in script
    assert "@media (prefers-reduced-motion: reduce)" in styles
    assert ".wheel-spark" in styles
    assert ".wheel-stage" in styles
