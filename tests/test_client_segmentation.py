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


def test_admin_client_notes_are_private_and_auditable():
    backend = Path("app/client.py").read_text(encoding="utf-8")
    admin = Path("static/admin.html").read_text(encoding="utf-8")

    assert 'CREATE TABLE IF NOT EXISTS client_admin_notes' in Path(
        "database/012_client_admin_notes.sql"
    ).read_text(encoding="utf-8")
    assert '@router.post("/api/admin/clients/{telegram_id}/notes")' in backend
    assert "Depends(require_admin)" in backend
    assert "FROM client_admin_notes" in backend
    assert '"admin_notes": [{' in backend
    assert "Заметки администратора" in admin
    assert "data-crm-note-save" in admin
    assert "crm-admin-note-input" in admin


def test_admin_client_notes_can_be_edited_and_deleted_by_admin():
    backend = Path("app/client.py").read_text(encoding="utf-8")
    admin = Path("static/admin.html").read_text(encoding="utf-8")

    assert '@router.put("/api/admin/clients/{telegram_id}/notes/{note_id}")' in backend
    assert '@router.delete("/api/admin/clients/{telegram_id}/notes/{note_id}")' in backend
    assert "Depends(require_admin)" in backend
    assert "UPDATE client_admin_notes n" in backend
    assert "DELETE FROM client_admin_notes n" in backend
    assert "client_note_updated" in backend
    assert "client_note_deleted" in backend
    assert "data-crm-note-edit" in admin
    assert "data-crm-note-delete" in admin
    assert 'method:"PUT"' in admin
    assert 'method:"DELETE"' in admin
