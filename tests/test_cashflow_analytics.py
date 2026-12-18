from pathlib import Path


def test_analytics_returns_daily_cashflow_series():
    source = Path("app/analytics.py").read_text(encoding="utf-8")

    assert "WITH revenue_by_day AS" in source
    assert "expenses_by_day AS" in source
    assert "FULL OUTER JOIN expenses_by_day" in source
    assert 'AS revenue_rub' in source
    assert 'AS expenses_rub' in source
    assert 'AS net_profit_rub' in source
    assert '"cashflow_trend"' in source
    assert '"revenue_trend"' not in source


def test_admin_cashflow_chart_displays_revenue_and_expenses():
    source = Path("static/admin.html").read_text(encoding="utf-8")

    assert "data.cashflow_trend" in source
    assert "cashflow-revenue-bar" in source
    assert "cashflow-expenses-bar" in source
    assert "net_profit_rub" in source
    assert "Выручка" in source
    assert "Расходы" in source
