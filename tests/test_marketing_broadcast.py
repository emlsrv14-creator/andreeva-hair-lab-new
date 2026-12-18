from pathlib import Path


def test_marketing_broadcast_requires_opt_in_and_admin_preview():
    client = Path("app/client.py").read_text(encoding="utf-8")
    assert "marketing_consent=TRUE" in client
    assert '"/api/client/marketing-consent"' in client
    assert '"/api/admin/marketing/preview"' in client
    assert '"/api/admin/marketing/send"' in client
    assert "admin_audit_log" in client


def test_marketing_consent_is_visible_in_client_cabinet():
    source = Path("static/js/app.js").read_text(encoding="utf-8")
    assert 'id="marketing-consent"' in source
    assert '"/api/client/marketing-consent"' in source


def test_admin_broadcast_has_preview_and_explicit_confirmation():
    source = Path("static/admin.html").read_text(encoding="utf-8")
    assert 'id="marketing-preview"' in source
    assert 'id="marketing-send"' in source
    assert "confirm(" in source
    assert '"/api/admin/marketing/preview"' in source
    assert '"/api/admin/marketing/send"' in source
