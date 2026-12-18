from datetime import datetime, timedelta, timezone

from app.admin import SlotCreate, AppointmentStatusUpdate, AppointmentReschedule, router as admin_router
from app.bonuses import calculate_earned_coins
from app.client import router as client_router, normalize_client_search_query
from app.analytics import analytics_period_range, router as analytics_router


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


def test_client_search_accepts_username_with_at_prefix():
    assert normalize_client_search_query("  @HairLab  ") == "HairLab"


def test_client_search_keeps_name_and_telegram_id_queries():
    assert normalize_client_search_query("  Иван  ") == "Иван"
    assert normalize_client_search_query("123456789") == "123456789"


def test_analytics_period_range_uses_moscow_business_dates():
    from datetime import date
    start, end = analytics_period_range("week", date(2026, 12, 18))
    assert start.date().isoformat() == "2026-12-14"
    assert end.date().isoformat() == "2026-12-19"


def test_analytics_previous_period_has_equal_duration_and_is_adjacent():
    from app.analytics import analytics_previous_period_range
    start, end = analytics_period_range("week", __import__("datetime").date(2026, 12, 18))
    previous_start, previous_end = analytics_previous_period_range(start, end)
    assert previous_end == start
    assert previous_end - previous_start == end - start


def test_analytics_service_summary_reports_count_and_average_listed_price():
    from app.analytics import serialize_service_analytics
    result = serialize_service_analytics({
        "name": "Кератин",
        "procedure_count": 3,
        "visits": 2,
        "listed_value_rub": 9000,
    })
    assert result["procedure_count"] == 3
    assert result["visits"] == 2
    assert result["average_listed_price_rub"] == 3000
    assert result["listed_value_rub"] == 9000


def test_analytics_service_summary_handles_zero_procedures():
    from app.analytics import serialize_service_analytics
    result = serialize_service_analytics({
        "name": "Консультация",
        "procedure_count": 0,
        "visits": 0,
        "listed_value_rub": 0,
    })
    assert result["average_listed_price_rub"] == 0


def test_analytics_route_is_registered():
    assert any(route.path == "/api/admin/analytics" for route in analytics_router.routes)

 
def test_money_coupon_awards_coins_equal_to_any_face_value():
    from app.client import money_coupon_amount
    assert money_coupon_amount("Купон 500 ₽", "") == 500
    assert money_coupon_amount("Скидка", "Денежный купон 1 000 руб.") == 1000
    assert money_coupon_amount("Купон на 250р", "") == 250


def test_non_cash_wheel_prizes_do_not_award_money_coins():
    from app.client import money_coupon_amount
    assert money_coupon_amount("Бесплатная SPA-процедура", "") == 0
    assert money_coupon_amount("Скидка 10%", "") == 0
    assert money_coupon_amount("Кератин 500 мл", "") == 0



def test_money_coupon_analytics_counts_all_face_values():
    from app.analytics import serialize_money_coupon_analytics
    result = serialize_money_coupon_analytics({
        "money_coupons_issued": 4,
        "money_coupon_value_rub": 2250,
        "average_money_coupon_rub": 562.5,
    })
    assert result["money_coupons_issued"] == 4
    assert result["money_coupon_value_rub"] == 2250
    assert result["average_money_coupon_rub"] == 562.5


def test_money_coupon_analytics_handles_empty_period():
    from app.analytics import serialize_money_coupon_analytics
    result = serialize_money_coupon_analytics({
        "money_coupons_issued": 0,
        "money_coupon_value_rub": 0,
        "average_money_coupon_rub": 0,
    })
    assert result["money_coupons_issued"] == 0
    assert result["money_coupon_value_rub"] == 0
    assert result["average_money_coupon_rub"] == 0



def test_expense_payload_requires_positive_amount_and_category():
    from datetime import date
    from pydantic import ValidationError
    from app.analytics import ExpenseCreate
    payload = ExpenseCreate(
        amount_rub=25000, category="Аренда",
        description="Аренда за декабрь", expense_date=date(2026, 12, 1),
    )
    assert payload.amount_rub == 25000
    assert payload.category == "Аренда"
    try:
        ExpenseCreate(amount_rub=0, category="Аренда", expense_date=date(2026, 12, 1))
    except ValidationError:
        pass
    else:
        raise AssertionError("Zero-value expense must be rejected")


def test_cash_based_net_profit_subtracts_only_recorded_expenses():
    from app.analytics import calculate_net_profit
    assert calculate_net_profit(100000, 25000) == 75000
    assert calculate_net_profit(10000, 15000) == -5000
    assert calculate_net_profit(0, 0) == 0


def test_expense_management_routes_are_registered():
    paths = {route.path for route in analytics_router.routes}
    assert "/api/admin/analytics/expenses" in paths
    assert "/api/admin/analytics/expenses/{expense_id}" in paths



def test_money_coupon_usage_serializer_reports_used_and_remaining_coins():
    from app.analytics import serialize_money_coupon_usage
    result = serialize_money_coupon_usage({
        "money_coupons_used": 3,
        "money_coupon_coins_redeemed": 750,
        "money_coupon_coins_remaining": 1250,
        "money_coupon_redemption_transactions": 4,
        "money_coupon_clients_used": 3,
    })
    assert result["money_coupons_used"] == 3
    assert result["money_coupon_coins_redeemed"] == 750
    assert result["money_coupon_coins_remaining"] == 1250
    assert result["money_coupon_redemption_transactions"] == 4
    assert result["money_coupon_clients_used"] == 3


def test_money_coupon_usage_serializer_handles_empty_values():
    from app.analytics import serialize_money_coupon_usage
    result = serialize_money_coupon_usage({
        "money_coupons_used": 0,
        "money_coupon_coins_redeemed": 0,
        "money_coupon_coins_remaining": 0,
        "money_coupon_redemption_transactions": 0,
        "money_coupon_clients_used": 0,
    })
    assert all(value == 0 for value in result.values())
