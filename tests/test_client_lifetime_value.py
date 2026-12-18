from pathlib import Path


def test_client_summary_exposes_lifetime_financial_metrics():
    source = Path("app/client.py").read_text(encoding="utf-8")

    assert '"paid_visits_count"' in source
    assert '"average_check_rub"' in source
    assert '"appointment_discount_coins"' in source
    assert '"coin_discounted_visits"' in source
    assert '"issued_count": coupon_totals["issued_count"]' in source
    assert '"nominal_value_rub": coupon_totals["nominal_value_rub"]' in source
    assert "WITH coupon_lots AS" in source
    assert "WHERE ws.client_id = %s AND COALESCE(ws.coins_awarded, 0) > 0" in source


def test_crm_displays_customer_lifetime_value_metrics():
    source = Path("static/admin.html").read_text(encoding="utf-8")

    assert "s.average_check_rub" in source
    assert "s.appointment_discount_coins" in source
    assert "s.coin_discounted_visits" in source
    assert "data.coupon_stats.issued_count" in source
    assert "data.coupon_stats.nominal_value_rub" in source
    assert "crm-stat-primary" in source
    assert "Фактически оплачено" in source
