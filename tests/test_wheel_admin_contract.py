from app.wheel_admin import PrizeInput


def test_prize_input_defaults_and_validation():
    prize = PrizeInput(title="Купон 500 ₽")
    assert prize.weight == 1
    assert prize.is_active is True
    assert prize.color == "#8edcff"


def test_prize_color_must_be_hex():
    try:
        PrizeInput(title="Подарок", color="blue")
    except Exception:
        return
    raise AssertionError("Invalid color should be rejected")
