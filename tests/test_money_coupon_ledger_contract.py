from pathlib import Path


def test_global_money_coupon_ledger_api_contract():
    source = Path("app/client.py").read_text(encoding="utf-8")
    start = source.index('@router.get("/api/admin/money-coupons")')
    end = source.index('@router.get("/api/admin/clients/{telegram_id}/summary")', start)
    endpoint = source[start:end]

    assert "Depends(require_admin)" in endpoint
    assert "FROM wheel_spins ws" in endpoint
    assert "JOIN clients c ON c.id=ws.client_id" in endpoint
    assert "coin_lot_consumptions" in endpoint
    assert "calculate_coupon_coin_balance" in endpoint
    assert '"available"' in endpoint
    assert '"partially_used"' in endpoint
    assert '"untracked"' in endpoint
    assert '"telegram_id"' in endpoint
    assert '"coins_remaining"' in endpoint
    assert "LIMIT 5000" in endpoint


def test_admin_money_coupon_ledger_ui_contract():
    source = Path("static/admin.html").read_text(encoding="utf-8")

    assert 'id="money-coupons-query"' in source
    assert 'id="money-coupons-status"' in source
    assert 'id="money-coupons-results"' in source
    assert 'data-money-coupon-client' in source
    assert '/api/admin/money-coupons?' in source
    assert 'loadMoneyCoupons();' in source
    assert 'Открыть клиента' in source
