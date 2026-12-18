(() => {
  const tg = window.Telegram?.WebApp;
  tg?.ready();
  tg?.expand();

  const home = document.getElementById("home-view");
  const wheel = document.getElementById("wheel-view");
  const cabinet = document.getElementById("cabinet-view");
  const cabinetContent = document.getElementById("cabinet-content");
  const wheelResult = document.getElementById("wheel-result");
  const spinButton = document.getElementById("spin-button");
  const wheelDisc = document.getElementById("wheel-disc");
  let spinning = false;
  let pendingSpinRequestId = null;
  let wheelRotation = 0;

  async function api(path, options = {}) {
    const response = await fetch(path, {
      ...options,
      headers: {
        "X-Telegram-Init-Data": tg?.initData || "",
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {})
      }
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Ошибка запроса");
    return data;
  }

  function show(section) {
    home.hidden = section !== "home";
    wheel.hidden = section !== "wheel";
    cabinet.hidden = section !== "cabinet";
  }

  async function showCabinet() {
    show("cabinet");
    cabinetContent.innerHTML = '<p class="muted">Загружаем личный кабинет…</p>';
    try {
      const data = await api("/api/client/profile");
      if (!data.client) {
        cabinetContent.innerHTML = '<section class="cabinet-card"><p>Доступно коинов: <b>0</b></p><p class="muted">Профиль появится после первого входа или записи.</p></section>';
        return;
      }
      const c = data.client;
      const history = data.coin_history.length
        ? data.coin_history.map(x => '<article class="history-row"><b>' +
          (x.amount > 0 ? '+' : '') + x.amount + ' коинов</b><span>' +
          esc(x.description) + '</span><small>' + new Date(x.created_at).toLocaleString('ru-RU') + '</small></article>').join("")
        : '<p class="muted">Операций пока нет.</p>';
      const visits = data.appointments.length
        ? data.appointments.map(x => '<article class="history-row"><b>Запись №' + x.id +
          ' · ' + new Date(x.starts_at).toLocaleString('ru-RU') + '</b><span>' +
          x.services.map(s => esc(s.name)).join(", ") +
          '</span><small>Статус: ' + esc(x.status) +
          (x.actual_amount_rub !== null ? ' · Оплачено: ' + x.actual_amount_rub + ' ₽' : '') +
          '</small></article>').join("")
        : '<p class="muted">Посещений пока нет.</p>';
      cabinetContent.innerHTML =
        '<section class="cabinet-card"><p class="muted">Личный кабинет</p><h2>' +
        esc([c.first_name, c.last_name].filter(Boolean).join(" ") || c.username || "Клиент") +
        '</h2><p class="muted">Ваш баланс</p><div class="coin-balance">' +
        data.coin_balance + ' <span>коинов</span></div><p class="muted">1 коин = 1 ₽</p></section>' +
        '<section class="cabinet-card"><h3>История коинов</h3>' + history + '</section>' +
        '<section class="cabinet-card"><h3>Мои записи и посещения</h3>' + visits + '</section>';
    } catch (error) {
      cabinetContent.innerHTML = '<p class="error">' + esc(error.message) +
        '</p><p class="muted">Откройте приложение через Telegram.</p>';
    }
  }

  async function spin() {
    if (spinning) return;
    if (!tg?.initData) {
      wheelResult.textContent = "Откройте приложение через Telegram, чтобы участвовать.";
      return;
    }
    spinning = true;
    spinButton.disabled = true;
    spinButton.textContent = "Колесо вращается…";
    wheelResult.textContent = "Определяем ваш приз…";
    try {
      // One UUID is generated per user click. Reusing it for a retry returns the same prize.
      if (!pendingSpinRequestId) pendingSpinRequestId = crypto.randomUUID();
      const requestId = pendingSpinRequestId;
      const data = await api("/api/wheel/spins", {
        method: "POST",
        body: JSON.stringify({ request_id: requestId })
      });
      wheelRotation += 1440 + Math.floor(Math.random() * 720);
      wheelDisc.style.transform = "rotate(" + wheelRotation + "deg)";
      await new Promise(resolve => wheelDisc.addEventListener("transitionend", resolve, { once: true }));
      pendingSpinRequestId = null;
      wheelResult.innerHTML = '<strong>Ваш приз: ' + esc(data.prize.title) + '</strong>' +
        (data.prize.description ? '<br>' + esc(data.prize.description) : '') +
        (data.coins_awarded ? '<br><span class="prize-coins">+' + data.coins_awarded +
          ' коинов уже начислено в личный кабинет!</span>' : '');
      tg?.HapticFeedback?.notificationOccurred("success");
    } catch (error) {
      wheelResult.textContent = error.message || "Не удалось выполнить розыгрыш. Попробуйте ещё раз.";
      tg?.HapticFeedback?.notificationOccurred("error");
    } finally {
      spinning = false;
      spinButton.disabled = false;
      spinButton.textContent = "Крутить колесо";
    }
  }

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, ch =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  }

  document.querySelectorAll("[data-section]").forEach(button => {
    button.addEventListener("click", () => {
      if (button.dataset.section === "cabinet") showCabinet();
      else if (button.dataset.section === "wheel") {
        show("wheel");
        wheelResult.textContent = "Каждый запуск — один розыгрыш";
      } else {
        document.getElementById("app-status").textContent = "Форма записи подключается следующим этапом.";
      }
      tg?.HapticFeedback?.impactOccurred("light");
    });
  });
  document.querySelectorAll("[data-back]").forEach(button => button.addEventListener("click", () => show("home")));
  document.getElementById("cabinet-back")?.addEventListener("click", () => show("home"));
  spinButton?.addEventListener("click", spin);
})();