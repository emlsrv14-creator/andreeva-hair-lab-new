from pathlib import Path


def test_client_search_supports_crm_segments():
    source = Path("app/client.py").read_text(encoding="utf-8")

    assert 'allowed_segments = {"all", "new", "regular", "vip", "return"}' in source
    assert "recent_visits_count" in source
    assert "interval '90 days'" in source
    assert "interval '60 days'" in source
    assert "COALESCE(p.total_spent_rub, 0) >= 30000" in source
    assert '"segments": segments' in source


def test_crm_ui_has_segment_filter_and_client_tags():
    source = Path("static/admin.html").read_text(encoding="utf-8")

    assert 'id="crm-segment"' in source
    assert 'value="regular"' in source
    assert 'value="vip"' in source
    assert 'value="return"' in source
    assert 'segment="+encodeURIComponent(segment)' in source
    assert "crm-segment-tags" in source


def test_client_summary_includes_coin_transaction_history():
    backend = Path("app/client.py").read_text(encoding="utf-8")
    admin = Path("static/admin.html").read_text(encoding="utf-8")

    assert '"coin_history": [{' in backend
    assert "FROM coin_transactions" in backend
    assert '"expires_at": row["expires_at"].isoformat()' in backend
    assert "'<h4>История коинов</h4>'" in admin
    assert "data.coin_history.map" in admin
