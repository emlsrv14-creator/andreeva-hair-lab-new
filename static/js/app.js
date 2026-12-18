(() => {
  const tg = window.Telegram?.WebApp;
  tg?.ready();
  tg?.expand();

  const status = document.getElementById("app-status");
  const home = document.getElementById("home-view");
  const cabinet = document.getElementById("cabinet-view");
  const cabinetContent = document.getElementById("cabinet-content");
  const back = document.getElementById("cabinet-back");

  async function api(path) {
    const initData = tg?.initData || "";
    const response = await fetch(path, {
      headers: { "X-Telegram-Init-Data": initData }
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Ошибка запроса");
    return data;
  }

  function showHome() {
    home.hidden = false;
    cabinet.hidden = true;
  }

  async function showCabinet() {
    home.hidden = true;
    cabinet.hidden = false;
    cabinetContent.innerHTML = '<p class="muted">Загружаем личный кабинет…</p>';
    try {
      const data = await api("/api/client/profile");
      if (!data.client) {
        cabinetContent.innerHTML = '<p class="muted">Профиль появится после первого входа или записи.</p><p>Доступно коинов: <strong>0</strong></p>';
        return;
      }
      const c = data.client;
      const history = data.coin_history.length
        ? data.coin_history.map(x => '<article class="history-row"><b>' +
          (x.amount > 0 ? '+' : '') + x.amount + ' коинов</b><span>' +
          escapeHtml(x.description) + '</span><small>' + new Date(x.created_at).toLocaleString('ru-RU') + '</small></article>').join("")
        : '<p class="muted">Операций пока нет.</p>';
      const visits = data.appointments.length
        ? data.appointments.map(x => '<article class="history-row"><b>Запись №' + x.id +
          ' · ' + new Date(x.starts_at).toLocaleString('ru-RU') + '</b><span>' +
          x.services.map(s => escapeHtml(s.name)).join(", ") +
          '</span><small>Статус: ' + escapeHtml(x.status) +
          (x.actual_amount_rub !== null ? ' · Оплачено: ' + x.actual_amount_rub + ' ₽' : '') +
          '</small></article>').join("")
        : '<p class="muted">Посещений пока нет.</p>';
      cabinetContent.innerHTML =
        '<section class="cabinet-card"><p class="muted">Личный кабинет</p><h2>' +
        escapeHtml([c.first_name, c.last_name].filter(Boolean).join(" ") || c.username || "Клиент") +
        '</h2><p class="muted">Ваш баланс</p><div class="coin-balance">' +
        data.coin_balance + ' <span>коинов</span></div><p class="muted">1 коин = 1 ₽</p></section>' +
        '<section class="cabinet-card"><h3>История коинов</h3>' + history + '</section>' +
        '<section class="cabinet-card"><h3>Мои записи и посещения</h3>' + visits + '</section>';
    } catch (error) {
      cabinetContent.innerHTML = '<p class="error">' + escapeHtml(error.message) +
        '</p><p class="muted">Откройте приложение через Telegram.</p>';
    }
  }

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>"']/g, ch =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  }

  document.querySelectorAll("[data-section]").forEach(button => {
    button.addEventListener("click", () => {
      if (button.dataset.section === "cabinet") showCabinet();
      else if (status) status.textContent =
        button.dataset.section === "wheel" ? "Колесо удачи подключим следующим этапом." :
        "Форма записи подключается следующим этапом.";
      tg?.HapticFeedback?.impactOccurred("light");
    });
  });
  back?.addEventListener("click", showHome);
})();
