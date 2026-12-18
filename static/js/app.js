(() => {
  const tg = window.Telegram?.WebApp;
  if (tg) {
    tg.ready();
    tg.expand();
  }

  const status = document.getElementById("app-status");
  document.querySelectorAll("[data-section]").forEach((button) => {
    button.addEventListener("click", () => {
      const section = button.dataset.section;
      if (status) status.textContent = "Раздел «" + button.textContent.trim() + "» будет подключён следующим этапом.";
      tg?.HapticFeedback?.impactOccurred("light");
    });
  });
})();
