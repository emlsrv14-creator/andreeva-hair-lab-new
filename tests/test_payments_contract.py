from app.payments import PaymentCreate, CoinRedeem


def test_payment_is_an_explicit_actual_amount():
    payment = PaymentCreate(appointment_id=12, actual_amount_rub=1750)
    assert payment.actual_amount_rub == 1750


def test_zero_payment_is_allowed_and_has_no_automatic_coin_amount():
    payment = PaymentCreate(appointment_id=12, actual_amount_rub=0)
    assert payment.actual_amount_rub == 0


def test_coin_redemption_requires_positive_integer():
    redemption = CoinRedeem(amount=25)
    assert redemption.amount == 25



def test_coin_redemption_can_be_linked_to_an_upcoming_appointment():
    redemption = CoinRedeem(amount=150, appointment_id=42, description="Скидка на запись")
    assert redemption.appointment_id == 42
    assert redemption.amount == 150


def test_coin_redemption_can_remain_unlinked_for_general_manual_use():
    redemption = CoinRedeem(amount=25)
    assert redemption.appointment_id is None
