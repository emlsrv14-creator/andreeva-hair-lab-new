(() => {
  const tg = window.Telegram?.WebApp;
  tg?.ready();
  tg?.expand();

  const home = document.getElementById("home-view");
  const booking = document.getElementById("booking-view");
  const wheel = document.getElementById("wheel-view");
  const cabinet = document.getElementById("cabinet-view");
  const coinInfo = document.getElementById("coin-info-view");
  const information = document.getElementById("information-view");
  const cabinetContent = document.getElementById("cabinet-content");
  const wheelResult = document.getElementById("wheel-result");
  const spinButton = document.getElementById("spin-button");
  const wheelDisc = document.getElementById("wheel-disc");
  const bookingServices = document.getElementById("booking-services");
  const bookingDate = document.getElementById("booking-date");
  const bookingSlots = document.getElementById("booking-slots");
  const bookingSubmit = document.getElementById("booking-submit");
  const bookingResult = document.getElementById("booking-result");
  let spinning = false;
  let pendingSpinRequestId = null;
  let wheelRotation = 0;
  let services = [];
  let selectedSlotId = null;
  let bookingBusy = false;
  let bookingMonth = new Date(new Date().getFullYear(), new Date().getMonth(), 1);
  let availableBookingDates = new Set();
  let bookingCalendarRequest = 0;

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
    const target = section === "prizes" ? "wheel" : section;
    home.hidden = target !== "home";
    booking.hidden = target !== "booking";
    wheel.hidden = target !== "wheel";
    cabinet.hidden = target !== "cabinet";
    coinInfo.hidden = target !== "coin-info";
    if (information) information.hidden = target !== "information";
    const navButtons = [...document.querySelectorAll(".bottom-nav [data-section]")];
    navButtons.forEach((button,index) => button.classList.toggle("active", button.dataset.section === section || (section === "coin-info" && button.dataset.section === "cabinet") || (section === "home" && index === 0)));
    const activeIndex = Math.max(0, navButtons.findIndex(button => button.classList.contains("active")));
    const indicator = document.getElementById("nav-wave-indicator");
    if (indicator) indicator.style.transform = "translateX(" + (activeIndex * 100) + "%)";
    window.scrollTo({top: 0, behavior: "smooth"});
  }

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, ch =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  }

  let wheelPrizesLoaded = false;
  let wheelPrizes = [];

  async function loadWheelPrizes() {
    if (wheelPrizesLoaded) return;
    const sectors = document.getElementById("wheel-sectors");
    if (!sectors || !wheelDisc) return;
    try {
      const data = await api("/api/wheel/prizes");
      const prizes = (data.prizes || []).filter(prize => prize && prize.title);
      wheelPrizes = prizes;
      if (!prizes.length) {
        sectors.innerHTML = "";
        wheelResult.textContent = "Сейчас нет доступных призов. Загляните позже.";
        return;
      }
      const step = 360 / prizes.length;
      const stops = [];
      prizes.forEach((prize, index) => {
        const start = index * step;
        const end = (index + 1) * step;
        const color = /^#[0-9a-f]{6}$/i.test(prize.color || "") ? prize.color : "#8e62aa";
        stops.push(color + " " + start + "deg " + end + "deg");
      });
      wheelDisc.style.setProperty("--wheel-sectors-gradient",
        "conic-gradient(from " + (-step / 2) + "deg," + stops.join(",") + ")");
      sectors.innerHTML = prizes.map((prize, index) => {
        const angle = index * step;
        const radius = prizes.length > 10 ? 34 : prizes.length > 7 ? 32 : 30;
        return '<span class="wheel-sector-label" style="--sector-angle:' + angle +
          'deg;--sector-radius:' + radius + '%">' + esc(prize.title) + '</span>';
      }).join("");
      wheelDisc.dataset.prizeCount = String(prizes.length);
      wheelDisc.classList.add("has-sectors");
      wheelPrizesLoaded = true;
    } catch (error) {
      wheelResult.textContent = "Не удалось загрузить призы: " + (error.message || "ошибка");
    }
  }

  function selectedServices() {
    return [...bookingServices.querySelectorAll("input[name=service]:checked")]
      .map(input => services.find(service => service.id === Number(input.value))).filter(Boolean);
  }

  function updateBookingTotal() {
    const chosen = selectedServices();
    const total = chosen.reduce((sum, item) => sum + item.price_rub, 0);
    const duration = chosen.reduce((sum, item) => sum + item.duration_minutes, 0);
    document.getElementById("booking-total").textContent = chosen.length
      ? chosen.length + " услуг · " + duration + " мин · ориентировочно " + total.toLocaleString("ru-RU") + " ₽"
      : "Выберите хотя бы одну услугу";
    selectedSlotId = null;
    bookingSubmit.disabled = true;
    if (chosen.length) {
      loadBookingCalendar();
      if (bookingDate.value) loadSlots();
    } else {
      bookingSlots.innerHTML = '<p class="muted">Выберите услуги и дату.</p>';
      selectedSlotId = null;
      bookingSubmit.disabled = true;
      renderBookingCalendar();
    }
  }

  async function loadServices() {
    bookingServices.innerHTML = '<p class="muted">Загружаем услуги…</p>';
    try {
      const data = await api("/api/services");
      services = data.services || [];
      bookingServices.innerHTML = services.length ? services.map(s =>
        '<label class="service-choice"><input type="checkbox" name="service" value="' + s.id + '">' +
        '<span><b>' + esc(s.name) + '</b><small>' + esc(s.description) + '</small></span>' +
        '<strong>' + Number(s.price_rub).toLocaleString("ru-RU") + ' ₽<small>' + s.duration_minutes + ' мин</small></strong></label>'
      ).join("") : '<p class="muted">Пока нет доступных услуг. Напишите мастеру.</p>';
      bookingServices.querySelectorAll("input").forEach(input => input.addEventListener("change", updateBookingTotal));
      updateBookingTotal();
    } catch (error) {
      bookingServices.innerHTML = '<p class="error">' + esc(error.message) + '</p>';
    }
  }

  async function loadSlots() {
    selectedSlotId = null;
    bookingSubmit.disabled = true;
    const chosen = selectedServices();
    if (!chosen.length || !bookingDate.value) return;
    bookingSlots.innerHTML = '<p class="muted">Ищем свободное время…</p>';
    const params = new URLSearchParams({ date: bookingDate.value });
    chosen.forEach(service => params.append("service_ids", service.id));
    try {
      const data = await api("/api/booking/slots?" + params.toString());
      const slots = data.slots || [];
      bookingSlots.innerHTML = slots.length ? slots.map(slot =>
        '<button type="button" class="slot-choice" data-slot="' + slot.id + '">' +
        new Date(slot.starts_at).toLocaleTimeString("ru-RU", {hour:"2-digit",minute:"2-digit"}) +
        '</button>'
      ).join("") : '<p class="muted">На эту дату нет подходящих свободных окон. Попробуйте другой день.</p>';
    } catch (error) {
      bookingSlots.innerHTML = '<p class="error">' + esc(error.message) + '</p>';
    }
  }

  async function openBooking() {
    show("booking");
    bookingResult.textContent = "";
    if (!tg?.initData) {
      bookingResult.textContent = "Откройте приложение через Telegram, чтобы записаться.";
    }
    await loadServices();
    const today = new Date();
    bookingMonth = new Date(today.getFullYear(), today.getMonth(), 1);
    bookingDate.value = "";
    selectedSlotId = null;
    bookingSubmit.disabled = true;
    bookingSlots.innerHTML = '<p class="muted">Выберите услугу и свободный день.</p>';
    await loadBookingCalendar();
  }


  function bookingMonthKey(value) {
    return value.getFullYear() + "-" + String(value.getMonth()+1).padStart(2,"0");
  }
  function renderBookingCalendar() {
    const daysRoot=document.getElementById("booking-calendar-days");
    const monthLabel=document.getElementById("booking-month-label");
    if(!daysRoot||!monthLabel)return;
    monthLabel.textContent=bookingMonth.toLocaleDateString("ru-RU",{month:"long",year:"numeric"});
    const year=bookingMonth.getFullYear(),month=bookingMonth.getMonth();
    const firstWeekday=(new Date(year,month,1).getDay()+6)%7;
    const daysInMonth=new Date(year,month+1,0).getDate();
    const today=new Date();today.setHours(0,0,0,0);
    const chosen=selectedServices().length>0;
    let markup="";
    for(let i=0;i<firstWeekday;i++)markup+='<span class="booking-calendar-empty"></span>';
    for(let day=1;day<=daysInMonth;day++){
      const key=year+"-"+String(month+1).padStart(2,"0")+"-"+String(day).padStart(2,"0");
      const dateObj=new Date(year,month,day);dateObj.setHours(0,0,0,0);
      const available=availableBookingDates.has(key)&&dateObj>=today&&chosen;
      const selected=bookingDate.value===key;
      markup+='<button type="button" class="booking-calendar-day'+(available?' available':'')+(selected?' selected':'')+'" data-booking-date="'+key+'" '+(!available?'disabled':'')+'>'+day+'</button>';
    }
    daysRoot.innerHTML=markup;
    const hint=document.getElementById("booking-calendar-hint");
    if(hint)hint.textContent=!chosen?"Сначала выберите одну или несколько услуг.":availableBookingDates.size?"Свободные дни отмечены сиреневым цветом.":"В этом месяце пока нет свободных дней.";
  }
  async function loadBookingCalendar(){
    const daysRoot=document.getElementById("booking-calendar-days");
    if(!selectedServices().length){availableBookingDates=new Set();renderBookingCalendar();return;}
    const requestId=++bookingCalendarRequest;
    if(daysRoot)daysRoot.innerHTML='<p class="muted">Загружаем свободные дни…</p>';
    try{
      const params=new URLSearchParams({month:bookingMonthKey(bookingMonth)});
      selectedServices().forEach(service=>params.append("service_ids",service.id));
      const data=await api("/api/booking/dates?"+params.toString());
      if(requestId!==bookingCalendarRequest)return;
      availableBookingDates=new Set(data.dates||[]);
      if(bookingDate.value&&!availableBookingDates.has(bookingDate.value)){
        bookingDate.value="";selectedSlotId=null;bookingSubmit.disabled=true;
        bookingSlots.innerHTML='<p class="muted">Выберите свободный день.</p>';
      }
      renderBookingCalendar();
    }catch(error){
      if(requestId!==bookingCalendarRequest)return;
      availableBookingDates=new Set();
      if(daysRoot)daysRoot.innerHTML='<p class="error">'+esc(error.message||"Не удалось загрузить календарь")+'</p>';
      const hint=document.getElementById("booking-calendar-hint");
      if(hint)hint.textContent="Не удалось получить свободные даты. Попробуйте обновить месяц.";
    }
  }
  document.getElementById("booking-month-prev")?.addEventListener("click",()=>{
    bookingMonth=new Date(bookingMonth.getFullYear(),bookingMonth.getMonth()-1,1);
    bookingDate.value="";selectedSlotId=null;bookingSubmit.disabled=true;
    bookingSlots.innerHTML='<p class="muted">Выберите свободный день.</p>';loadBookingCalendar();
  });
  document.getElementById("booking-month-next")?.addEventListener("click",()=>{
    bookingMonth=new Date(bookingMonth.getFullYear(),bookingMonth.getMonth()+1,1);
    bookingDate.value="";selectedSlotId=null;bookingSubmit.disabled=true;
    bookingSlots.innerHTML='<p class="muted">Выберите свободный день.</p>';loadBookingCalendar();
  });
  document.getElementById("booking-calendar-days")?.addEventListener("click",event=>{
    const button=event.target.closest("[data-booking-date]");
    if(!button||button.disabled)return;
    bookingDate.value=button.dataset.bookingDate;
    selectedSlotId=null;bookingSubmit.disabled=true;
    renderBookingCalendar();loadSlots();
  });

  bookingSlots.addEventListener("click", event => {
    const button = event.target.closest("[data-slot]");
    if (!button) return;
    bookingSlots.querySelectorAll(".slot-choice").forEach(item => item.classList.remove("selected"));
    button.classList.add("selected");
    selectedSlotId = Number(button.dataset.slot);
    bookingSubmit.disabled = false;
  });

  bookingSubmit.addEventListener("click", async () => {
    if (bookingBusy || !selectedSlotId || !selectedServices().length) return;
    if (!tg?.initData) {
      bookingResult.textContent = "Откройте приложение через Telegram.";
      return;
    }
    bookingBusy = true;
    bookingSubmit.disabled = true;
    bookingSubmit.textContent = "Создаём запись…";
    try {
      const data = await api("/api/booking/appointments", {
        method: "POST",
        body: JSON.stringify({
          slot_id: selectedSlotId,
          service_ids: selectedServices().map(service => service.id),
          note: document.getElementById("booking-note").value.trim()
        })
      });
      const appointment = data.appointment;
      bookingResult.innerHTML = '<strong>Запись создана!</strong><br>' +
        new Date(appointment.starts_at).toLocaleString("ru-RU") +
        '<br>Статус: ожидает подтверждения мастером.';
      bookingSubmit.textContent = "Запись создана";
      bookingSlots.innerHTML = '<p class="booking-success">Время забронировано. Информация появится в личном кабинете.</p>';
      tg?.HapticFeedback?.notificationOccurred("success");
    } catch (error) {
      bookingResult.textContent = error.message || "Не удалось создать запись.";
      bookingSubmit.disabled = false;
      tg?.HapticFeedback?.notificationOccurred("error");
    } finally {
      bookingBusy = false;
      if (bookingSubmit.textContent !== "Запись создана") bookingSubmit.textContent = "Подтвердить запись";
    }
  });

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
        '<section class="cabinet-card"><h3>Уведомления и предложения</h3>' +
        '<label class="marketing-consent"><input type="checkbox" id="marketing-consent" ' +
        (c.marketing_consent ? 'checked' : '') + '> Хочу получать новости, специальные предложения и акции ANDREEVA HAIR LAB в Telegram.</label>' +
        '<p class="muted">Согласие можно отключить в любой момент.</p><p id="marketing-consent-status" class="muted"></p></section>' +
        '<section class="cabinet-card"><h3>История коинов</h3>' + history + '</section>' +
        '<section class="cabinet-card"><h3>Мои записи и посещения</h3>' + visits + '</section>';
      const consentToggle = document.getElementById("marketing-consent");
      consentToggle?.addEventListener("change", async () => {
        const status = document.getElementById("marketing-consent-status");
        consentToggle.disabled = true;
        status.textContent = "Сохраняем…";
        try {
          const result = await api("/api/client/marketing-consent", {
            method: "POST", body: JSON.stringify({enabled: consentToggle.checked})
          });
          status.textContent = result.marketing_consent ? "Согласие на сообщения включено." : "Рассылка отключена.";
        } catch (error) {
          consentToggle.checked = !consentToggle.checked;
          status.textContent = error.message;
        } finally { consentToggle.disabled = false; }
      });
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
    spinButton.querySelector(".spin-center-label").textContent = "Колесо вращается…";
    wheelResult.textContent = "Определяем ваш приз…";
    try {
      if (!pendingSpinRequestId) pendingSpinRequestId = crypto.randomUUID();
      const data = await api("/api/wheel/spins", {
        method: "POST", body: JSON.stringify({ request_id: pendingSpinRequestId })
      });
      const prizeIndex = wheelPrizes.findIndex(item => Number(item.id) === Number(data.prize?.id));
      if (prizeIndex < 0 || !wheelPrizes.length) {
        throw new Error("Не удалось сопоставить выигрыш с сектором. Обновите приложение и попробуйте ещё раз.");
      }
      const sectorStep = 360 / wheelPrizes.length;
      const targetOffset = (360 - ((prizeIndex * sectorStep) % 360)) % 360;
      const currentNormalized = ((wheelRotation % 360) + 360) % 360;
      const alignment = (targetOffset - currentNormalized + 360) % 360;
      wheelRotation += 360 * (5 + Math.floor(Math.random() * 2)) + alignment;
      wheelDisc.style.transform = "rotate(" + wheelRotation + "deg)";
      await new Promise(resolve => {
        let settled = false;
        const finish = () => {
          if (settled) return;
          settled = true;
          wheelDisc.removeEventListener("transitionend", onTransitionEnd);
          clearTimeout(fallbackTimer);
          resolve();
        };
        const onTransitionEnd = event => {
          if (event.target === wheelDisc && event.propertyName === "transform") finish();
        };
        const fallbackTimer = setTimeout(finish, 5600);
        wheelDisc.addEventListener("transitionend", onTransitionEnd);
        if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
          wheelDisc.style.transition = "none";
          wheelDisc.style.transform = "rotate(" + wheelRotation + "deg)";
          requestAnimationFrame(() => {
            wheelDisc.style.transition = "";
            finish();
          });
        }
      });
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
      spinButton.querySelector(".spin-center-label").textContent = "Крутить колесо!";
    }
  }

  async function showInformation() {
    show("information");
    const target = document.getElementById("information-services");
    if (!target || target.dataset.loaded === "1") return;
    try {
      const data = await api("/api/services");
      target.innerHTML = (data.services || []).map(item =>
        "<article class=\"information-service\"><b>" + esc(item.name) + "</b><span>" +
        Number(item.price_rub).toLocaleString("ru-RU") + " ₽</span><small>" +
        esc(item.description || "") + " · " + Number(item.duration_minutes || 0) + " мин</small></article>"
      ).join("") || "<p class=\"muted\">Прайс пока не заполнен.</p>";
      target.dataset.loaded = "1";
    } catch (error) {
      target.innerHTML = "<p class=\"error\">" + esc(error.message) + "</p>";
    }
  }

  document.querySelectorAll(".bottom-nav [data-section]").forEach(button => {
    button.addEventListener("click", () => {
      const section = button.dataset.section;
      if (section === "cabinet") showCabinet();
      else if (section === "booking") openBooking();
      else if (section === "information") showInformation();
      else {
        show(section);
        wheelResult.textContent = "Каждый запуск — один розыгрыш";
      }
      tg?.HapticFeedback?.impactOccurred("light");
    });
  });
  document.querySelectorAll("[data-section]").forEach(button => { if (!button.closest(".bottom-nav")) button.addEventListener("click", () => { const section = button.dataset.section; if (section === "booking") openBooking(); else if (section === "cabinet") showCabinet(); else if (section === "information") showInformation(); else show(section); }); });
  document.querySelectorAll("[data-back]").forEach(button => button.addEventListener("click", () => show("home")));
  document.getElementById("cabinet-back")?.addEventListener("click", () => show("home"));
  spinButton?.addEventListener("click", spin);

  document.getElementById("share-wheel-button")?.addEventListener("click", async () => { const url="https://t.me/andreevawheelbot"; const shareText="Попробуй удачу в ANDREEVA HAIR LAB 💜 Крути колесо и получай приятные подарки!"; const shareUrl="https://t.me/share/url?url="+encodeURIComponent(url)+"&text="+encodeURIComponent(shareText); try { if(navigator.share) await navigator.share({title:"ANDREEVA HAIR LAB",text:shareText,url}); else if(tg?.openTelegramLink) tg.openTelegramLink(shareUrl); else if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(url);wheelResult.textContent="Ссылка на приложение скопирована 💜";} else window.open(shareUrl,"_blank","noopener"); } catch(error){if(error.name!=="AbortError")wheelResult.textContent="Не удалось открыть меню отправки. Попробуйте ещё раз.";} });
  show("prizes");
  loadWheelPrizes();
})();