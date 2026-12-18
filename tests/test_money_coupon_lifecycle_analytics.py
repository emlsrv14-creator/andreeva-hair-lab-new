from pathlib import Path


def test_money_coupon_lifecycle_analytics_contract():
    source = Path("app/analytics.py").read_text(encoding="utf-8")

    assert "WITH coupon_lots AS" in source
    assert "coin_lot_consumptions" in source
    assert "ws.created_at >= %s AND ws.created_at < %s" in source
    assert 'AS fully_used_count' in source
    assert 'AS partially_used_count' in source
    assert 'AS available_count' in source
    assert 'AS expired_count' in source
    assert 'AS untracked_count' in source
    assert '"money_coupon_active_remaining_issued_in_period"' in source
    assert '"money_coupon_expired_remaining_issued_in_period"' in source
    assert '"money_coupon_redeemed_coins_issued_in_period"' in source


def test_admin_dashboard_displays_money_coupon_lifecycle():
    source = Path("static/admin.html").read_text(encoding="utf-8")

    assert "Полностью использовано купонов" in source
    assert "Частично использовано купонов" in source
    assert "Доступно купонов" in source
    assert "Истекло купонов с остатком" in source
    assert "Старых купонов без детализации" in source
    assert "Активный остаток купонов этого периода" in source
    assert "Истёкший остаток купонов этого периода" in source
