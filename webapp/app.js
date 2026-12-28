(() => {
  const tg = window.Telegram?.WebApp;

  function isMobileWebApp() {
    const p = String(tg?.platform || "").toLowerCase();
    if (p === "ios" || p === "android") return true;
    if (p === "tdesktop" || p === "macos" || p === "web" || p === "weba") return false;
    if (typeof window.matchMedia === "function") {
      return window.matchMedia("(max-width: 519px)").matches;
    }
    return true;
  }

  function syncViewportMode() {
    const mobile = isMobileWebApp();
    document.documentElement.classList.toggle("app-mobile", mobile);
    document.documentElement.classList.toggle("app-desktop", !mobile);
    return mobile;
  }

  function applyTelegramChrome() {
    if (!tg) {
      syncViewportMode();
      return;
    }
    const mobile = syncViewportMode();
    try {
      tg.setHeaderColor("#FDFBF7");
      tg.setBackgroundColor("#F8F5EE");
      if (typeof tg.disableVerticalSwipes === "function") {
        tg.disableVerticalSwipes();
      }
      // expand only — requestFullscreen on boot blanks/breaks WebView on many clients
      if (mobile && typeof tg.expand === "function") {
        tg.expand();
      }
    } catch (_) {}
  }

  if (tg) {
    tg.ready();
    applyTelegramChrome();
  }

  const content = document.getElementById("content");
  const tabs = document.getElementById("tabs");

  function setTabsVisible(show) {
    if (!tabs) return;
    tabs.classList.toggle("tabs-hidden", !show);
    if (show) tabs.removeAttribute("hidden");
    else tabs.setAttribute("hidden", "");
  }
  let state = {
    tab: "card",
    me: null,
    questOpen: null,
    spots: null,
    menu: null,
    menuCategories: null,
    menuError: null,
    history: null,
  };
  const barcodeModal = document.getElementById("barcode-modal");
  const barcodeModalSvg = document.getElementById("barcode-modal-svg");
  const barcodeModalBackdrop = document.getElementById("barcode-modal-backdrop");
  const barcodeModalClose = document.getElementById("barcode-modal-close");
  const barcodeModalNumber = document.getElementById("barcode-modal-number");
  let menuScrollHandler = null;
  let menuNavLock = false;
  let menuNavLockTimer = null;
  let appReady = false;
  let menuLoading = false;
  let spotsLoading = false;
  let historyLoading = false;
  let appMeta = null;
  let lastVisibilityReload = 0;
  let loadAllInFlight = null;
  let loadAllSeq = 0;

  async function getAppMeta() {
    if (appMeta) return appMeta;
    try {
      const res = await fetch("/api/meta");
      appMeta = await res.json();
    } catch (_) {
      appMeta = {};
    }
    return appMeta;
  }

  function openBotUrl(url) {
    if (!url) return;
    try {
      if (tg?.openTelegramLink) tg.openTelegramLink(url);
      else if (tg?.openLink) tg.openLink(url);
      else window.open(url, "_blank", "noopener");
    } catch (_) {
      window.location.href = url;
    }
  }

  function bindBotLinkButton() {
    const btn = document.getElementById("open-bot-link");
    if (!btn) return;
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      openBotUrl(btn.getAttribute("data-bot-url") || btn.href);
    });
  }

  async function showLoadError({ kind, message }) {
    const meta = await getAppMeta();
    const botUrl = meta.start_url || meta.bot_url || "";
    const needsBot = kind === "session" || kind === "register" || kind === "auth";

    let title = "Щось пішло не так";
    let hint = "Спробуй ще раз або звернись у підтримку в боті.";
    let botLabel = "Відкрити бота Крафт Кава";

    if (kind === "session") {
      title = "Не вдалося увійти";
      hint = "Картку можна відкрити лише з Telegram — через кнопку «Картка» в боті, а не в браузері.";
      botLabel = "Перейти до бота";
    } else if (kind === "register") {
      title = "Картка ще не оформлена";
      hint = "Спочатку зареєструйся в боті — це займе хвилину.";
      botLabel = "Зареєструватися в боті";
    } else if (kind === "auth") {
      title = "Сесію не вдалося перевірити";
      hint = "Закрий мініап і відкрий знову з кнопки «Картка» в боті.";
      botLabel = "Відкрити бота";
    }

    const botBlock = needsBot && botUrl
      ? `<a href="${escapeHtml(botUrl)}" class="btn-bot-link" id="open-bot-link" data-bot-url="${escapeHtml(botUrl)}">${escapeHtml(botLabel)}</a>`
      : "";

    content.innerHTML = `<div class="empty">
      <div class="empty-ico">${icon("shield-alert")}</div>
      <p><strong>${escapeHtml(title)}</strong></p>
      <div class="error">${escapeHtml(message)}</div>
      <p class="muted">${escapeHtml(hint)}</p>
      ${botBlock}
      <button type="button" class="btn-retry" id="app-retry-btn">Спробувати знову</button>
    </div>`;
    paintIcons();
    bindBotLinkButton();
    const retryBtn = document.getElementById("app-retry-btn");
    if (retryBtn) {
      retryBtn.addEventListener("click", () => {
        resetInitDataCache();
        loadAll();
      });
    }
  }

  const fmtMoney = (n) => {
    const v = Number(n || 0);
    return v.toLocaleString("uk-UA", { minimumFractionDigits: 0, maximumFractionDigits: 2 }) + " грн";
  };

  /** Balance / rewards — no «грн»; rate is only «1 Крафтик = 1 грн знижки». */
  const fmtBonus = (n) => {
    const v = Number(n || 0);
    return v.toLocaleString("uk-UA", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
  };

  const craftikWord = (n) => {
    const abs = Math.abs(Math.floor(Number(n) || 0));
    const mod10 = abs % 10;
    const mod100 = abs % 100;
    if (mod10 === 1 && mod100 !== 11) return "Крафтик";
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "Крафтики";
    return "Крафтиків";
  };

  const hasBirthday = (raw) => Boolean(raw && raw !== "0000-00-00");

  const birthdayEditMsLeft = (me) => {
    const until = me?.quests?.birthday_editable_until;
    if (!until) return 0;
    const t = Date.parse(until);
    if (!Number.isFinite(t)) return 0;
    return Math.max(0, t - Date.now());
  };

  const fmtEditRemain = (ms) => {
    const totalSec = Math.max(1, Math.ceil(ms / 1000));
    const m = Math.floor(totalSec / 60);
    const s = totalSec % 60;
    if (m <= 0) return `${s} с`;
    return `${m} хв ${String(s).padStart(2, "0")} с`;
  };

  let birthdayHideTimer = null;
  const scheduleBirthdayHide = (me) => {
    if (birthdayHideTimer) {
      clearTimeout(birthdayHideTimer);
      birthdayHideTimer = null;
    }
    const ms = birthdayEditMsLeft(me);
    if (ms > 0 && ms < 24 * 60 * 60 * 1000) {
      birthdayHideTimer = setTimeout(() => {
        birthdayHideTimer = null;
        if (state.me?.quests) state.me.quests.birthday_editable_until = null;
        render();
      }, ms + 80);
    }
  };

  const fmtBirthday = (raw) => {
    if (!hasBirthday(raw)) return "не вказано";
    const m = String(raw).match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (m) return `${m[3]}.${m[2]}.${m[1]}`;
    const dmy = String(raw).match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
    if (dmy) return `${dmy[1]}.${dmy[2]}.${dmy[3]}`;
    return String(raw);
  };

  const cardIdHtml = (cardNumber, name, avatarHtml = "") => {
    const digits = String(cardNumber || "").replace(/\D/g, "");
    if (!digits) return "";
    const head = digits.length > 4 ? digits.slice(0, -4) : "";
    const tail = digits.slice(-4);
    const idLine = `<div class="card-id-line" aria-label="Номер картки">
      ${head ? `<span class="card-id-head">${escapeHtml(head)}</span>` : ""}
      <span class="card-id-tail" aria-label="Останні 4 цифри">${escapeHtml(tail)}</span>
      <span class="card-id-label">id</span>
    </div>`;
    const meta = (name || avatarHtml)
      ? `<div class="card-meta-row">
      ${avatarHtml || ""}
      ${name ? `<div class="card-holder-name">${escapeHtml(name)}</div>` : ""}
      ${idLine}
    </div>`
      : idLine;
    return `${meta}
    <p class="muted card-id-hint">Назви ці 4 цифри на касі, якщо не сканується штрихкод</p>`;
  };

  const fmtDateTime = (raw) => {
    if (!raw || raw === "—") return "—";
    const s = String(raw).trim().replace("T", " ");
    const m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ ](\d{2}):(\d{2}))?/);
    if (m) {
      const base = `${m[3]}.${m[2]}.${m[1]}`;
      if (m[4] != null) return `${base} ${m[4]}:${m[5]}`;
      return base;
    }
    const dmy = s.match(/^(\d{2})\.(\d{2})\.(\d{4})(?:[ ](\d{2}):(\d{2}))?/);
    if (dmy) {
      const base = `${dmy[1]}.${dmy[2]}.${dmy[3]}`;
      if (dmy[4] != null) return `${base} ${dmy[4]}:${dmy[5]}`;
      return base;
    }
    return s;
  };

  const escapeHtml = (s) => String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  const icon = (name) => `<i data-lucide="${name}"></i>`;

  /** Wikimedia Commons → developers.google.com/wallet (Google Wallet app icon, 2022+) */
  const WALLET_GOOGLE_ICON = "/static/assets/wallet-google.svg";
  /** Wikimedia Commons → Apple Pay wordmark (Adobe Illustrator export) */
  const WALLET_APPLE_PAY_ICON = "/static/assets/wallet-apple-pay.svg";

  const walletBrandIcon = (kind) => {
    if (kind === "google") {
      return `<img class="wallet-brand-icon wallet-brand-google" src="${WALLET_GOOGLE_ICON}" alt="" width="24" height="24" decoding="async" aria-hidden="true">`;
    }
    return `<img class="wallet-brand-icon wallet-brand-apple" src="${WALLET_APPLE_PAY_ICON}" alt="" width="88" height="22" decoding="async" aria-hidden="true">`;
  };

  function isAppleWalletPlatform() {
    const ua = typeof navigator !== "undefined" ? navigator.userAgent || "" : "";
    if (/iPhone|iPad|iPod/i.test(ua)) return true;
    const p = String(tg?.platform || "").toLowerCase();
    return p === "ios";
  }

  function isGoogleWalletPlatform() {
    const ua = typeof navigator !== "undefined" ? navigator.userAgent || "" : "";
    if (/Android/i.test(ua)) return true;
    const p = String(tg?.platform || "").toLowerCase();
    return p === "android";
  }

  /** Обидві кнопки на iOS і Android, якщо на сервері увімкнено хоча б один гаманець. */
  function anyWalletBackendReady(me) {
    return Boolean(me?.wallet?.configured || me?.google_wallet?.configured);
  }

  function shouldShowAppleWalletButton(me) {
    return Boolean(me?.card_number && anyWalletBackendReady(me));
  }

  function shouldShowGoogleWalletButton(me) {
    return Boolean(me?.card_number && anyWalletBackendReady(me));
  }

  const catIcon = (cat = "") => {
    const c = cat.toLowerCase();
    if (/кав|кофе|coffee|еспрес|латте|капуч|американо|раф/.test(c)) return "coffee";
    if (/чай|tea/.test(c)) return "cup-soda";
    if (/десерт|торт|тістеч|печив|солод/.test(c)) return "cake";
    if (/снідан|яєц|тост|омлет/.test(c)) return "egg";
    if (/смузі|фреш|сік|лимонад|напій/.test(c)) return "glass-water";
    if (/їжа|салат|суп|сендвіч|бургер/.test(c)) return "utensils-crossed";
    return "sparkles";
  };

  function paintIcons(root) {
    if (!window.lucide?.createIcons) return;
    const opts = { attrs: { "stroke-width": 2.2 } };
    if (root) {
      window.lucide.createIcons({ ...opts, root });
    } else {
      window.lucide.createIcons(opts);
    }
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let cachedInitData = null;
  let initDataPromise = null;

  function looksLikeInitData(raw) {
    const s = String(raw || "").trim();
    if (!s) return false;
    // Classic HMAC hash or Bot API 8+ signature field
    return s.includes("hash=") || s.includes("signature=") || s.includes("auth_date=");
  }

  function readInitDataFromHash() {
    const hash = (window.location.hash || "").replace(/^#/, "").trim();
    if (!hash) return "";
    if (looksLikeInitData(hash)) return hash;
    try {
      const params = new URLSearchParams(hash);
      const tgData = params.get("tgWebAppData");
      if (tgData) {
        // URLSearchParams already decodes; avoid double-decoding
        if (looksLikeInitData(tgData)) return tgData;
        try {
          const decoded = decodeURIComponent(tgData);
          if (looksLikeInitData(decoded)) return decoded;
        } catch (_) {}
      }
    } catch (_) {}
    return "";
  }

  function readInitDataRaw() {
    if (tg) {
      const direct = (tg.initData || "").trim();
      if (looksLikeInitData(direct)) return direct;
    }
    const fromHash = readInitDataFromHash();
    if (looksLikeInitData(fromHash)) return fromHash;
    try {
      const params = new URLSearchParams(window.location.search || "");
      const fromQuery = (params.get("tgWebAppData") || params.get("initData") || "").trim();
      if (looksLikeInitData(fromQuery)) return fromQuery;
    } catch (_) {}
    return tg ? (tg.initData || "").trim() : "";
  }

  function buildApiHeaders(initData) {
    const headers = { "ngrok-skip-browser-warning": "1" };
    if (initData) headers["X-Telegram-Init-Data"] = initData;
    return headers;
  }

  function resetInitDataCache() {
    cachedInitData = null;
    initDataPromise = null;
  }

  function devUserId() {
    try {
      return (new URLSearchParams(location.search).get("dev_user_id") || "").trim();
    } catch (_) {
      return "";
    }
  }

  function apiUrl(path) {
    const dev = devUserId();
    const base = `/api${path}`;
    if (!dev) return base;
    return base + (base.includes("?") ? "&" : "?") + "dev_user_id=" + encodeURIComponent(dev);
  }

  async function resolveInitData(force = false) {
    if (devUserId()) return "";
    if (!tg) return "";
    if (!force && cachedInitData) return cachedInitData;
    if (!force && initDataPromise) return initDataPromise;

    initDataPromise = (async () => {
      try {
        tg.ready();
      } catch (_) {}
      if (isMobileWebApp()) {
        try {
          tg.expand();
        } catch (_) {}
      }
      // ~1.2s max — fail fast rather than freeze on loader
      for (let i = 0; i < 24; i++) {
        const raw = readInitDataRaw();
        if (looksLikeInitData(raw)) {
          cachedInitData = raw;
          return raw;
        }
        await sleep(50);
      }
      const fallback = readInitDataRaw();
      if (fallback) cachedInitData = fallback;
      return fallback;
    })();

    try {
      return await initDataPromise;
    } finally {
      if (!cachedInitData) initDataPromise = null;
    }
  }

  async function fetchWithTimeout(url, options = {}, timeoutMs = 10000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      return await fetch(url, { ...options, signal: ctrl.signal });
    } catch (e) {
      if (e && (e.name === "AbortError" || e.code === 20)) {
        const err = new Error("Сервер не відповідає. Спробуй ще раз.");
        err.code = "timeout";
        throw err;
      }
      throw e;
    } finally {
      clearTimeout(timer);
    }
  }

  function apiTimeoutFor(path) {
    if (/^\/me(\?|$)/.test(path)) return 9000;
    if (/history\?sync=1/.test(path)) return 12000;
    if (/^\/menu/.test(path)) return 10000;
    return 10000;
  }

  async function api(path, attempt = 0, opts = {}) {
    const maxAttempts = 2;
    const initData = await resolveInitData(attempt > 0);
    const headers = buildApiHeaders(initData);
    if (opts.body) headers["Content-Type"] = "application/json";
    const res = await fetchWithTimeout(
      apiUrl(path),
      { method: opts.method || "GET", headers, body: opts.body },
      apiTimeoutFor(path)
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const errText = data.error || `HTTP ${res.status}`;
      // One quick auth retry only — avoid long hang loops
      if (res.status === 401 && attempt < maxAttempts - 1) {
        resetInitDataCache();
        await sleep(250);
        return api(path, attempt + 1, opts);
      }
      // Fresh registration race: one short retry for /me 404
      if (res.status === 404 && /\/me(\?|$)/.test(path) && attempt < 1) {
        await sleep(500);
        return api(path, attempt + 1, opts);
      }
      const err = new Error(errText);
      err.httpStatus = res.status;
      throw err;
    }
    return data;
  }

  async function apiPost(path, body, attempt = 0) {
    const maxAttempts = 2;
    const initData = await resolveInitData(attempt > 0);
    const headers = { ...buildApiHeaders(initData), "Content-Type": "application/json" };
    const res = await fetchWithTimeout(
      apiUrl(path),
      {
        method: "POST",
        headers,
        body: JSON.stringify(body),
      },
      12000
    );
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      if (res.status === 401 && attempt < maxAttempts - 1) {
        resetInitDataCache();
        await sleep(250);
        return apiPost(path, body, attempt + 1);
      }
      throw new Error(data.error || `HTTP ${res.status}`);
    }
    return data;
  }

  function cssEscape(value) {
    const s = String(value);
    if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
      return CSS.escape(s);
    }
    return s.replace(/[^a-zA-Z0-9_-]/g, "\\$&");
  }

  function lockAppScroll() {
    document.body.classList.add("barcode-modal-open");
    content.classList.add("scroll-locked");
  }

  function unlockAppScroll() {
    document.body.classList.remove("barcode-modal-open");
    content.classList.remove("scroll-locked");
  }

  function closeBarcodeModal() {
    if (!barcodeModal || barcodeModal.hidden) return;
    barcodeModal.hidden = true;
    barcodeModal.setAttribute("aria-hidden", "true");
    unlockAppScroll();
  }

  function openBarcodeModal(code) {
    if (!code || !barcodeModal || !barcodeModalSvg) return;
    closeReferralQrModal();
    paintBarcodeInto(barcodeModalSvg, code, true);
    if (barcodeModalNumber) {
      barcodeModalNumber.innerHTML = cardIdHtml(code);
    }
    barcodeModal.hidden = false;
    barcodeModal.setAttribute("aria-hidden", "false");
    lockAppScroll();
    barcodeModalClose?.focus();
  }

  const referralQrModal = document.getElementById("referral-qr-modal");
  const referralQrBox = document.getElementById("referral-qr-box");
  const referralQrBackdrop = document.getElementById("referral-qr-backdrop");
  const referralQrClose = document.getElementById("referral-qr-close");

  function closeReferralQrModal() {
    if (!referralQrModal || referralQrModal.hidden) return;
    referralQrModal.hidden = true;
    referralQrModal.setAttribute("aria-hidden", "true");
    unlockAppScroll();
  }

  function paintReferralQr(link) {
    if (!referralQrBox || !link) return;
    referralQrBox.innerHTML = "";
    // qrcodejs (CDN): `new QRCode(el, { text, width, height })`
    if (typeof window.QRCode === "function") {
      try {
        // eslint-disable-next-line no-new
        new window.QRCode(referralQrBox, {
          text: String(link),
          width: 220,
          height: 220,
          colorDark: "#35221A",
          colorLight: "#ffffff",
          correctLevel: window.QRCode.CorrectLevel?.M ?? 1,
        });
        return;
      } catch (err) {
        console.error("referral qr (qrcodejs)", err);
      }
    }
    // Fallback: public QR image API (works even if JS lib blocked)
    const img = document.createElement("img");
    img.width = 220;
    img.height = 220;
    img.alt = "QR-код запрошення";
    img.src = `https://api.qrserver.com/v1/create-qr-code/?size=220x220&margin=8&data=${encodeURIComponent(link)}`;
    referralQrBox.appendChild(img);
  }

  function openReferralQrModal(link) {
    if (!link || !referralQrModal || !referralQrBox) return;
    closeBarcodeModal();
    paintReferralQr(link);
    referralQrModal.hidden = false;
    referralQrModal.setAttribute("aria-hidden", "false");
    lockAppScroll();
    referralQrClose?.focus();
  }

  function paintBarcodeInto(el, code, large) {
    if (!el || !window.JsBarcode || !code) return;
    const format = code.length === 13 ? "EAN13" : "CODE128";
    const opts = {
      format,
      displayValue: false,
      margin: large ? 8 : 6,
      height: large ? 220 : 72,
      width: large ? 2.8 : 2,
      background: "#ffffff",
      lineColor: "#35221A",
    };
    try {
      JsBarcode(el, code, opts);
    } catch (_) {
      JsBarcode(el, code, { ...opts, format: "CODE128" });
    }
    if (large) {
      el.style.width = "100%";
      el.style.height = "auto";
      el.setAttribute("preserveAspectRatio", "xMidYMid meet");
    } else {
      el.style.width = "";
      el.style.height = "";
    }
  }

  function setTab(tab) {
    state.tab = tab;
    closeBarcodeModal();
    unlockAppScroll();
    const navTabs = new Set(["card", "quests", "menu", "spots", "history"]);
    [...tabs.querySelectorAll("button")].forEach((b) => {
      const on = navTabs.has(tab) && b.dataset.tab === tab;
      b.setAttribute("aria-current", on ? "page" : "false");
    });
    if (!appReady) return;
    if (tab === "menu" && (!state.menu || state.menu.length === 0) && !menuLoading) {
      loadMenu();
      return;
    }
    if (tab === "spots" && (!state.spots || state.spots.length === 0) && !spotsLoading) {
      loadSpots(true);
    }
    if (tab === "history" && !state.history && !historyLoading) {
      loadHistory(true);
    }
    render();
    content.scrollTop = 0;
    if (tab === "quests") refreshQuestProgress();
  }

  async function refreshQuestProgress() {
    if (!state.me) return;
    const active = document.activeElement;
    if (active && ["INPUT", "SELECT", "TEXTAREA"].includes(active.tagName)) return;
    try {
      const me = await api("/me");
      state.me = me;
      if (state.questOpen) {
        try { state.questOpen = await api(`/quests/${state.questOpen.id}`); } catch (_) {}
      }
      if (state.tab === "quests" || state.tab === "card") render();
    } catch (_) {}
  }

  function paintBarcode(code) {
    const el = document.getElementById("card-barcode");
    paintBarcodeInto(el, code, false);
  }

  function renderLoyaltyCharge(me) {
    const L = me.loyalty;
    if (!L) return "";
    const bonus = Number(me.bonus || 0);
    const pct = L.cashback_percent ?? 1;
    const next = L.next_percent ?? pct;
    const charge = Number(L.charge ?? 0);
    const goal = Number(L.charge_goal ?? 15);
    const floor = Number(L.charge_floor ?? 0);
    const rem = Number(L.charge_remaining ?? Math.max(0, goal - charge));
    const segment = Number(L.charge_segment ?? Math.max(1, goal - floor));
    const inSeg = Number(L.charge_in_segment ?? Math.max(0, charge - floor));
    const progress = segment > 0 ? Math.min(100, (inSeg / segment) * 100) : 0;
    const atMax = pct >= (L.max_tier ?? 10);
    const how = L.how_next;
    const howLine = how
      ? `<p class="muted">Щоб досягнути <strong>${how.target_percent}%</strong>, потрібно <strong>${how.need_charges}</strong> Зарядів. ${escapeHtml(how.per_check || "1 Заряд = чек від 50 грн")}.</p>`
      : `<p class="muted">Максимальний кешбек. Кожен чек від ${L.min_check_uah ?? 50} грн дає 1 Заряд.</p>`;
    const hintAmt = L.bonus_hint ? Number(L.bonus_hint.amount) : 0;
    const bonusLine = L.bonus_hint
      ? `<p class="loyalty-warn">До ${escapeHtml(L.bonus_hint.date)} використай <strong>${escapeHtml(String(L.bonus_hint.amount))}</strong> ${craftikWord(hintAmt)} — інакше вони згорять після ${L.bonus_hint.days_without_purchase} днів без покупок.</p>`
      : "";

    const bonusBanner = bonus > 0
      ? `<button type="button" class="loyalty-use-banner" id="go-spots-from-bonus">
          <span class="loyalty-use-banner-ico">${icon("gift")}</span>
          <span class="loyalty-use-banner-text">
            <strong>${L.bonus_hint
              ? `До ${escapeHtml(L.bonus_hint.date)} використай ${escapeHtml(String(L.bonus_hint.amount))} ${craftikWord(hintAmt)}`
              : `На балансі ${escapeHtml(String(Math.floor(bonus * 100) / 100))} — час скористатися`}</strong>
            <span class="muted">Відкрити заклади Крафт Кава</span>
          </span>
          <span class="loyalty-use-banner-arrow" aria-hidden="true">${icon("arrow-up-right")}</span>
        </button>`
      : "";

    return `
      <div class="panel loyalty-panel">
        <div class="loyalty-head">
          <div>
            <div class="loyalty-kicker">Кешбек</div>
            <div class="loyalty-percent">${pct}<span>%</span></div>
          </div>
          ${atMax ? `<div class="loyalty-badge">${icon("zap")} Макс. рівень</div>` : `
          <div class="loyalty-next">
            <div class="muted">До ${next}% — ще ${rem % 1 === 0 ? rem : rem.toFixed(0)} Заряду</div>
            <div class="charge-meta"><span>${icon("zap")}</span> ${charge % 1 === 0 ? charge : charge.toFixed(0)} / ${goal}</div>
          </div>`}
        </div>
        ${atMax ? "" : `<div class="charge-track" aria-hidden="true"><div class="charge-fill" style="width:${progress}%"></div></div>`}
        ${bonusBanner}
        <details class="loyalty-details">
          <summary>Як це працює ${icon("chevron-down")}</summary>
          <div class="loyalty-details-body">
            <h4>Наступний рівень</h4>
            ${howLine}
            ${bonusLine}
            <button type="button" class="btn-quest secondary legal-inline-btn" data-tab-go="rules">Повні правила програми</button>
          </div>
        </details>
      </div>`;
  }

  function renderBarcode(code) {
    return `<div class="barcode-wrap" id="barcode-btn" role="button" tabindex="0" aria-label="Збільшити штрихкод">
      <svg id="card-barcode" aria-hidden="true"></svg>
    </div>`;
  }

  function renderBirthdayHome(me) {
    const Q = me.quests || {};
    const bBonus = Q.birthday_bonus_uah ?? 20;
    const bDone = Boolean(Q.birthday_bonus_claimed);
    const has = hasBirthday(me.birthday);
    const msLeft = birthdayEditMsLeft(me);
    const editable = has && msLeft > 0;

    // After the 10-minute correction window the birthday block disappears.
    if (has && !editable) return "";

    const isEdit = editable;
    const saveLabel = isEdit
      ? "Зберегти нову дату"
      : `Зберегти та отримати ${craftikWord(bBonus)}`;
    const hint = isEdit
      ? `Можна виправити дату ще <strong>${escapeHtml(fmtEditRemain(msLeft))}</strong>. Після цього блок зникне.`
      : `Вкажи день народження — нарахуємо ${craftikWord(bBonus)} одразу.`;

    return `
      <div class="panel birthday-home${isEdit ? " editing" : ""}">
        <div class="quest-reward">${icon("cake")} +${escapeHtml(String(bBonus))} ${craftikWord(bBonus)}</div>
        <h3>${isEdit ? "Перевір дату народження" : "Поділись датою народження"}</h3>
        <p class="muted">${hint}${bDone && isEdit ? ` Нараховано +${escapeHtml(String(bBonus))}.` : ""}</p>
        <div class="birthday-profile-picker" id="profile-birthday-root" data-birthday-iso="${escapeHtml(me.birthday || "")}">
          <div class="birthday-picker-preview" data-bd-preview>ДД.ММ.РРРР</div>
          <div class="date-fields">
            <label class="date-field"><span>День</span><select data-bd-day></select></label>
            <label class="date-field"><span>Місяць</span><select data-bd-month></select></label>
            <label class="date-field"><span>Рік</span><select data-bd-year></select></label>
          </div>
          <div class="quest-actions">
            <button type="button" class="btn-quest" id="save-birthday-btn">${saveLabel}</button>
          </div>
        </div>
        <p class="birthday-add-error hidden" id="birthday-error" role="alert"></p>
      </div>`;
  }

  function renderReferralBlock(me, { asPanel = true } = {}) {
    const Q = me.quests || {};
    const rBonus = Q.referral_bonus_uah ?? 10;
    const refLink = Q.referral_link || "";
    const canInvite = Boolean(Q.referral_can_invite);
    const minCash = Q.referral_min_cash_uah ?? 50;
    const windowDays = Q.referral_window_days ?? 30;
    const refReg = Number(Q.referrals_registered ?? 0);
    const refOk = Number(Q.referrals_successful ?? Q.referrals_count ?? 0);
    const refEarned = Number(Q.referrals_earned_uah ?? 0);
    const refReview = Number(Q.referrals_owner_review ?? 0);
    const wrapOpen = asPanel ? `<div class="panel referral-home">` : `<div class="quest-card">`;
    const wrapClose = `</div>`;
    return `
      ${wrapOpen}
        <div class="quest-reward">${icon("users")} +${escapeHtml(String(rBonus))} ${craftikWord(rBonus)} за друга</div>
        <h3>Приведи друга</h3>
        <button type="button" class="referral-rules-toggle" id="referral-rules-toggle" aria-expanded="false">
          Правила <span class="referral-rules-chevron" aria-hidden="true">▾</span>
        </button>
        <ol class="referral-steps muted" id="referral-steps" hidden>
          <li>Поділись своїм посиланням або QR-кодом</li>
          <li>Друг реєструється за ним у боті</li>
          <li>Друг робить покупку від <strong>${escapeHtml(String(minCash))} грн</strong> (протягом ${escapeHtml(String(windowDays))} днів)</li>
          <li>Тобі нараховуємо <strong>+${escapeHtml(String(rBonus))} ${craftikWord(rBonus)}</strong> — на балансі з наступного дня о 00:00 (Київ)</li>
        </ol>
        <p class="muted">Зареєстровано: <strong>${refReg}</strong> · успішних: <strong>${refOk}</strong> · отримано: <strong>${escapeHtml(String(refEarned))}</strong>${refReview ? ` · на перевірці: <strong>${refReview}</strong>` : ""}</p>
        <div class="quest-actions">
          <button type="button" class="btn-quest" id="show-referral-qr" ${refLink && canInvite ? "" : "disabled"}>QR-код</button>
          <button type="button" class="btn-quest secondary" id="share-referral-link" ${refLink && canInvite ? "" : "disabled"}>Поділитись</button>
        </div>
      ${wrapClose}`;
  }

  function renderReferralHome(me) {
    return renderReferralBlock(me, { asPanel: true });
  }

  function setWalletLoading(on, label = "Apple Wallet") {
    let el = document.getElementById("wallet-loading");
    if (!el) {
      el = document.createElement("div");
      el.id = "wallet-loading";
      el.className = "wallet-loading";
      el.hidden = true;
      el.innerHTML = `
        <div class="wallet-loading-sheet" role="status" aria-live="polite" aria-busy="true">
          <img class="wallet-loading-logo" src="/static/assets/brand-logo.png" alt="Крафт Кава" width="148" height="48" decoding="async">
          <div class="wallet-loading-spinner" aria-hidden="true"></div>
          <p class="wallet-loading-text" id="wallet-loading-text">Готуємо картку…</p>
        </div>`;
      (document.querySelector(".surface") || document.body).appendChild(el);
    }
    const textEl = el.querySelector("#wallet-loading-text");
    if (textEl) {
      textEl.textContent = on ? `Готуємо картку для ${label}…` : "Готуємо картку…";
    }
    el.hidden = !on;
    el.setAttribute("aria-hidden", on ? "false" : "true");
    document.body.classList.toggle("wallet-loading-open", on);
  }

  function renderAppleWalletButton(me) {
    if (!shouldShowAppleWalletButton(me)) return "";
    return `
      <button type="button" class="wallet-btn" id="add-apple-wallet-btn">
        <span class="wallet-btn-content">
          ${walletBrandIcon("apple")}
          <span class="wallet-btn-label">Додати в Apple Wallet</span>
        </span>
        <span class="wallet-btn-loading hidden" aria-hidden="true">
          <span class="wallet-btn-spinner"></span>
          <span>Завантаження…</span>
        </span>
      </button>
      <p class="wallet-hint muted hidden" id="wallet-hint-apple" role="status"></p>`;
  }

  function renderGoogleWalletButton(me) {
    if (!shouldShowGoogleWalletButton(me)) return "";
    return `
      <button type="button" class="wallet-btn wallet-btn-google" id="add-google-wallet-btn">
        <span class="wallet-btn-content">
          ${walletBrandIcon("google")}
          <span class="wallet-btn-label">Додати в Google Wallet</span>
        </span>
        <span class="wallet-btn-loading hidden" aria-hidden="true">
          <span class="wallet-btn-spinner"></span>
          <span>Завантаження…</span>
        </span>
      </button>
      <p class="wallet-hint muted hidden" id="wallet-hint-google" role="status"></p>`;
  }

  function renderWalletButtons(me) {
    const apple = renderAppleWalletButton(me);
    const google = renderGoogleWalletButton(me);
    if (!apple && !google) return "";
    const androidFirst = isGoogleWalletPlatform() && !isAppleWalletPlatform();
    const inner = androidFirst ? `${google}${apple}` : `${apple}${google}`;
    return `<div class="wallet-buttons">${inner}</div>`;
  }

  function renderCard() {
    const me = state.me;
    if (!me) {
      return `<div class="empty">
        <div class="empty-ico">${icon("credit-card")}</div>
        <p><strong>Картку не знайдено</strong></p>
        <p class="muted">Заверши реєстрацію в боті командою /start</p>
      </div>`;
    }
    const code = me.card_number || "";
    const name = me.name || "";
    const initial = (name || "?").trim().charAt(0).toUpperCase();
    const avatar = me.photo_url
      ? `<img class="avatar avatar-sm" src="${escapeHtml(me.photo_url)}" alt="" width="40" height="40">`
      : `<div class="avatar avatar-sm avatar-fallback" aria-hidden="true">${escapeHtml(initial)}</div>`;
    return `
      <div class="panel panel-hero">
        ${code ? renderBarcode(code) : `<div class="empty"><p class="muted">Номер картки ще не сформовано</p></div>`}
        ${code ? `<div class="tap-hint">
          ${icon("maximize-2")}
          Натисни, щоб збільшити штрихкод
        </div>
        ${cardIdHtml(code, name, avatar)}` : `
        <div class="card-meta-row">
          ${avatar}
          ${name ? `<div class="card-holder-name">${escapeHtml(name)}</div>` : ""}
        </div>`}
      </div>

      <div class="panel panel-balance">
        <div class="balance-label">${icon("gift")} Доступні Крафтики</div>
        <div class="big">${me.bonus_unavailable && me.bonus == null ? "—" : fmtBonus(me.bonus)}</div>
        <div class="balance-note">${me.bonuses_blocked
          ? "Нарахування тимчасово призупинено — звернись у підтримку"
          : me.bonus_unavailable && me.bonus == null
            ? "Баланс тимчасово недоступний"
            : me.bonus_stale
              ? "Останній підтверджений баланс (касу тимчасово не вдалося оновити)"
              : "1 Крафтик = 1 грн знижки"}</div>
      </div>

      ${renderWalletButtons(me)}

      ${renderLoyaltyCharge(me)}

      ${renderBirthdayHome(me)}

      ${renderReferralHome(me)}

      ${renderFeaturedQuests(me)}
    `;
  }

  function renderRules() {
    if (window.CraftLegal?.rulesHtml) return window.CraftLegal.rulesHtml();
    return `<div class="empty"><p class="muted">Правила тимчасово недоступні</p></div>`;
  }

  function renderPrivacy() {
    if (window.CraftLegal?.privacyHtml) return window.CraftLegal.privacyHtml();
    return `<div class="empty"><p class="muted">Політика тимчасово недоступна</p></div>`;
  }

  function renderFeaturedQuests(me) {
    const featured = (((me || {}).quests || {}).constructor || {}).featured || [];
    if (!featured.length) return "";
    return `<div class="quest-section-title">Активні пропозиції</div>` +
      featured.map((q) => renderConstructorCard(q, { compact: true })).join("");
  }

  function renderConstructorCard(q, opts = {}) {
    const fmtQuestNum = (n) => {
      const v = Number(n || 0);
      return Number.isInteger(v) ? String(v) : v.toFixed(1);
    };
    const pctParts = (q.progress || []).map((p) => {
      const target = Number(p.target || 1);
      const progress = Math.min(Number(p.progress || 0), target);
      const pct = target > 0 ? Math.min(100, (progress / target) * 100) : 0;
      return `<div class="quest-progress-meta">${escapeHtml(p.label || "Прогрес")}: ${fmtQuestNum(progress)} / ${fmtQuestNum(target)}</div>
        <div class="charge-track" aria-hidden="true"><div class="charge-fill" style="width:${pct}%"></div></div>`;
    }).join("");
    const doneNow = Number(q.completions || 0) > 0;
    const inactive = q.hours_active === false && q.status === "active";
    const next = q.next_activation ? ` Наступна активація: ${escapeHtml(q.next_activation)}` : "";
    const paused = q.status === "paused" ? `<p class="muted">Квест тимчасово на паузі. Прогрес збережено.</p>` : "";
    const limit = q.limit_exhausted ? `<p class="muted">Ліміт акції вичерпано.</p>` : "";
    const activate = q.needs_activation
      ? `<div class="quest-actions"><button type="button" class="btn-quest" data-quest-activate="${escapeHtml(String(q.id))}">Активувати</button></div>`
      : "";
    const targets = (q.targets || []).slice(0, opts.compact ? 4 : 8);
    const goods = targets.length
      ? `<div class="quest-goods">${targets.map((t) => `<div class="quest-good">
          ${t.photo_url ? `<img src="${escapeHtml(t.photo_url)}" alt="" loading="lazy" decoding="async">` : `<span class="quest-good-ph">☕</span>`}
          <span>${escapeHtml(t.name || "")}</span>
        </div>`).join("")}</div>`
      : "";
    return `<div class="quest-card ${opts.done || doneNow ? "done" : ""}" data-quest-open="${escapeHtml(String(q.id))}">
      ${q.image_path ? `<img class="quest-card-img" src="${escapeHtml(q.image_path)}" alt="">` : ""}
      <div class="quest-reward">${escapeHtml(q.emoji || "☕")} ${escapeHtml(q.reward_label || "")}</div>
      <h3>${escapeHtml(q.title || "Квест")}</h3>
      ${doneNow ? `<span class="quest-status">${icon("check")} Виконано</span>` : ""}
      <p class="muted">${escapeHtml(q.short_description || "")}</p>
      ${goods}
      ${opts.compact ? "" : `<p>${escapeHtml(q.rules_text || "")}</p>`}
      ${pctParts}
      ${inactive ? `<p class="muted">Зараз неактивний.${next}</p>` : ""}
      ${paused}
      ${q.personal_ends_at ? `<p class="muted">Ваш термін до ${escapeHtml(q.personal_ends_at)}</p>` : ""}
      ${q.ends_at ? `<p class="muted">Діє до ${escapeHtml(q.ends_at)}</p>` : ""}
      ${limit}
      ${activate}
    </div>`;
  }

  function renderQuestDetail(q) {
    const history = (q.history || []).map((h) => `<div class="quest-history-row">
      <span>${escapeHtml(h.closed_at || "—")}</span>
      <span>${escapeHtml(h.spot_name || (h.spot_id ? `Кавʼярня ${h.spot_id}` : "Чек"))}</span>
      <span>${escapeHtml(h.payed_sum_uah != null ? `${h.payed_sum_uah} грн` : "")}</span>
      ${(h.products || []).length ? `<span class="quest-history-goods">${escapeHtml((h.products || []).join(", "))}</span>` : ""}
    </div>`).join("") || `<p class="muted">Зарахованих покупок ще немає.</p>`;
    return `<button type="button" class="legal-home-link" data-quest-back>← До списку квестів</button>
      ${renderConstructorCard(q)}
      <div class="quest-card">
        <h3>Історія покупок</h3>
        ${history}
        ${q.completions ? `<p class="muted">Виконань: <strong>${escapeHtml(String(q.completions))}</strong> · Крафтиків: <strong>${escapeHtml(String(q.reward_sum || 0))}</strong></p>` : ""}
        <p class="muted">${escapeHtml(q.sync_note || "Чек із Poster може зʼявитися з невеликою затримкою.")}</p>
      </div>`;
  }

  function renderQuestProgressBar(q) {
    const target = Number(q.target || 1);
    const progress = Math.min(Number(q.progress || 0), target);
    const pct = target > 0 ? Math.min(100, (progress / target) * 100) : 0;
    return `<div class="quest-progress-meta">${progress % 1 === 0 ? progress : progress.toFixed(1)} / ${target % 1 === 0 ? target : target.toFixed(1)}</div>
      <div class="charge-track" aria-hidden="true"><div class="charge-fill" style="width:${pct}%"></div></div>`;
  }

  function renderQuests() {
    const me = state.me;
    if (!me) return renderCard();
    const Q = me.quests || {};
    const bBonus = Q.birthday_bonus_uah ?? 20;
    const bDone = Boolean(Q.birthday_bonus_claimed);
    const doneBadge = `<span class="quest-status">${icon("check")} Виконано</span>`;
    const bdayDisplay = hasBirthday(me.birthday) ? fmtBirthday(me.birthday) : "";
    const cycleEnds = Q.cycle_ends ? ` · до ${escapeHtml(Q.cycle_ends)}` : "";
    const rBonus = Q.referral_bonus_uah ?? 10;
    const refOk = Number(Q.referrals_successful ?? Q.referrals_count ?? 0);
    const refEarned = Number(Q.referrals_earned_uah ?? 0);

    let html = `<div class="section-title"><div class="title-ico">${icon("sparkles")}</div><h2>Квести</h2></div>
      <p class="muted" style="margin-top:-6px">Завдання з Крафтиками на баланс${cycleEnds}</p>`;

    const activeParts = [];
    const doneParts = [];
    const msLeft = birthdayEditMsLeft(me);
    const bdayEditable = hasBirthday(me.birthday) && msLeft > 0;

    if (!hasBirthday(me.birthday) || bdayEditable) {
      const isEdit = bdayEditable;
      const saveLabel = isEdit
        ? "Зберегти нову дату"
        : `Зберегти та отримати ${craftikWord(bBonus)}`;
      const hint = isEdit
        ? `Можна виправити дату ще <strong>${escapeHtml(fmtEditRemain(msLeft))}</strong>.`
        : `Вкажи день народження — нарахуємо ${craftikWord(bBonus)} одразу.`;
      activeParts.push(`
      <div class="quest-card">
        <div class="quest-reward">${icon("cake")} +${escapeHtml(String(bBonus))} ${craftikWord(bBonus)}</div>
        <h3>${isEdit ? "Перевір дату народження" : "Поділись датою народження"}</h3>
        <p class="muted">${hint}${bDone && isEdit ? ` Нараховано +${escapeHtml(String(bBonus))}.` : ""}</p>
        <div class="birthday-profile-picker" id="profile-birthday-root" data-birthday-iso="${escapeHtml(me.birthday || "")}">
          <div class="birthday-picker-preview" data-bd-preview>ДД.ММ.РРРР</div>
          <div class="date-fields">
            <label class="date-field"><span>День</span><select data-bd-day></select></label>
            <label class="date-field"><span>Місяць</span><select data-bd-month></select></label>
            <label class="date-field"><span>Рік</span><select data-bd-year></select></label>
          </div>
          <div class="quest-actions">
            <button type="button" class="btn-quest" id="save-birthday-btn">${saveLabel}</button>
          </div>
        </div>
        <p class="birthday-add-error hidden" id="birthday-error" role="alert"></p>
      </div>`);
    } else if (bDone) {
      doneParts.push(`
      <div class="quest-card done">
        <div class="quest-card-head">
          <h3>Поділись датою народження</h3>
          ${doneBadge}
        </div>
        <div class="quest-reward">${icon("cake")} +${escapeHtml(String(bBonus))} ${craftikWord(bBonus)}</div>
        <p class="muted">${craftikWord(bBonus)} нараховано.${bdayDisplay ? ` Дата: <strong>${escapeHtml(bdayDisplay)}</strong>.` : ""}</p>
      </div>`);
    }

    activeParts.push(renderReferralBlock(me, { asPanel: false }));

    const ctor = Q.constructor || {};
    const ctorCards = ctor.constructor || [];
    if (ctor.unseen) {
      html += `<p class="muted">Нових пропозицій: <strong>${escapeHtml(String(ctor.unseen))}</strong></p>`;
    }
    if (ctor.stats) {
      html += `<p class="muted">Виконано квестів: <strong>${escapeHtml(String(ctor.stats.completions || 0))}</strong> · зароблено <strong>${escapeHtml(String(ctor.stats.kraftyky || 0))}</strong> Крафтиків</p>`;
    }
    if (state.questOpen) {
      return html + renderQuestDetail(state.questOpen);
    }
    html += `<div class="quest-toolbar">
      <button type="button" class="btn-quest secondary" id="quest-refresh-btn">${icon("refresh-cw")} Оновити прогрес</button>
    </div>
    <div class="quest-tabs">
      <button type="button" class="quest-tab ${state.questTab === "quest" || !state.questTab ? "on" : ""}" data-quest-tab="quest">Квести</button>
      <button type="button" class="quest-tab ${state.questTab === "promo" ? "on" : ""}" data-quest-tab="promo">Акції</button>
      <button type="button" class="quest-tab ${state.questTab === "personal" ? "on" : ""}" data-quest-tab="personal">Персональні</button>
    </div>`;
    const tab = state.questTab || "quest";
    const list = ((ctor.by_category || {})[tab]) || ctorCards.filter((c) => (c.category || "quest") === tab);
    if (!list.length) {
      html += `<div class="empty"><p class="muted">У цій вкладці поки немає пропозицій</p></div>`;
    }
    for (const q of list) {
      html += renderConstructorCard(q);
    }
    if (ctor.sync_note) {
      html += `<p class="muted quest-sync-note">${escapeHtml(ctor.sync_note)}</p>`;
    }
    if ((ctor.history || []).length) {
      html += `<div class="quest-section-title">Історія квестів</div>`;
      for (const q of ctor.history) {
        html += renderConstructorCard(q, { done: true });
      }
    }

    html += `<div class="quest-section-title">Базові завдання</div>`;

    for (const q of Q.active || []) {
      const reward = Number(q.reward_uah || 0);
      const rewardLine = q.symbolic
        ? `<div class="quest-reward">${icon("award")} Відзнака</div>`
        : `<div class="quest-reward">${icon("sparkles")} +${escapeHtml(String(reward))}</div>`;
      activeParts.push(`
        <div class="quest-card">
          ${rewardLine}
          <h3>${escapeHtml(q.title || "Квест")}</h3>
          <p class="muted">${escapeHtml(q.hint || "")}</p>
          ${renderQuestProgressBar(q)}
        </div>`);
    }

    for (const q of Q.done || []) {
      const reward = Number(q.reward_uah || 0);
      doneParts.push(`
        <div class="quest-card done">
          <div class="quest-card-head">
            <h3>${escapeHtml(q.title || "Квест")}</h3>
            ${doneBadge}
          </div>
          <div class="quest-reward">${q.symbolic ? `${icon("award")} Відзнака` : `${icon("sparkles")} +${escapeHtml(String(reward))}`}</div>
          <p class="muted">${escapeHtml(q.hint || "Виконано")}</p>
        </div>`);
    }

    if (refEarned > 0 || refOk > 0) {
      doneParts.push(`
      <div class="quest-card done">
        <div class="quest-card-head">
          <h3>Винагороди за друзів</h3>
          ${doneBadge}
        </div>
        <div class="quest-reward">${icon("users")} +${escapeHtml(String(refEarned))}</div>
        <p class="muted">Успішних запрошень: <strong>${refOk}</strong> · по <strong>${escapeHtml(String(rBonus))}</strong> (нарахування наступного дня о 00:00)</p>
      </div>`);
    }

    if (activeParts.length) {
      html += `<div class="quest-section-title">Активні</div>${activeParts.join("")}`;
    }
    if (doneParts.length) {
      html += `<div class="quest-section-title">Виконані</div>${doneParts.join("")}`;
    }
    if (!activeParts.length && !doneParts.length) {
      html += `<div class="empty"><p class="muted">Квести скоро з’являться</p></div>`;
    }

    return html;
  }

  function renderSpots() {
    const spots = state.spots || [];
    const ig = state.spotsInstagram || appMeta?.instagram_url || "";
    let html = `<div class="section-title"><div class="title-ico">${icon("map-pin")}</div><h2>Наші точки</h2></div>`;
    if (ig) {
      html += `<a class="spots-instagram" href="${escapeHtml(ig)}" target="_blank" rel="noopener">
        ${icon("instagram")} Шукай нас в Instagram
      </a>`;
    }
    if (spotsLoading && !spots.length) {
      return html + `<div class="loader"><div class="loader-icon">${icon("map-pin")}</div><p>Завантажуємо заклади…</p></div>`;
    }
    if (!spots.length) {
      return html + `<div class="empty"><div class="empty-ico">${icon("map")}</div><p class="muted">Адреси скоро з’являться</p>
        <button type="button" class="btn-retry" id="spots-retry-btn">${icon("refresh-cw")} Оновити</button></div>`;
    }
    html += spots.map((s, i) => {
      const maps = s.maps_url ? ` data-maps-url="${escapeHtml(s.maps_url)}"` : "";
      const photo = s.photo_url ? escapeHtml(s.photo_url) : "";
      const tag = s.maps_url ? "button" : "div";
      return `
      <${tag} type="button" class="spot-card-photo spot-card-action" style="animation-delay:${i * 0.05}s"${maps}>
        ${photo ? `<img src="${photo}" alt="" loading="lazy" decoding="async">` : ""}
        <div class="spot-card-photo-body">
          <h3>${escapeHtml(s.name)}</h3>
          <div class="muted">${escapeHtml(s.address || "—")}</div>
          ${s.maps_url ? `<span class="spot-open-map">${icon("navigation")} Маршрут до цієї кавʼярні</span>` : ""}
        </div>
      </${tag}>`;
    }).join("");
    return html;
  }

  function menuCatDomId(key) {
    return `menu-cat-${String(key).replace(/[^a-zA-Z0-9_-]/g, "_")}`;
  }

  function renderMenu() {
    const items = state.menu || [];
    const catsMeta = state.menuCategories || [];
    let html = `<div class="menu-page">
      <div class="menu-page-head">
        <div class="section-title"><div class="title-ico">${icon("utensils")}</div><h2>Меню</h2></div>
        <p class="muted menu-sub">Сезонні та акційні напої${items.length ? ` · ${items.length}` : ""}</p>
      </div>`;
    if (menuLoading) {
      return html + `<div class="loader menu-loader"><div class="loader-icon">${icon("utensils")}</div><p>Завантажуємо меню…</p></div></div>`;
    }
    if (!items.length) {
      return html + `<div class="empty">
        <div class="empty-ico">${icon("coffee")}</div>
        <p class="muted">Сезонні напої зʼявляться незабаром</p>
        <button type="button" class="menu-retry-btn" id="menu-retry-btn">${icon("refresh-cw")} Оновити</button>
      </div></div>`;
    }
    const byCat = {};
    for (const p of items) {
      const key = p.category_id || p.category || "Інше";
      (byCat[key] ||= { name: p.category || "Інше", items: [] }).items.push(p);
    }
    const catOrder = catsMeta.length
      ? catsMeta.map((c) => c.id)
      : Object.keys(byCat);
    const catPhoto = Object.fromEntries(
      catsMeta.filter((c) => c.photo_url).map((c) => [c.id, c.photo_url])
    );
    const orderedKeys = [
      ...catOrder.filter((k) => byCat[k]),
      ...Object.keys(byCat).filter((k) => !catOrder.includes(k)),
    ];

    html += `<div class="menu-cat-nav" id="menu-cat-nav" role="tablist" aria-label="Категорії меню">`;
    for (const key of orderedKeys) {
      const block = byCat[key];
      if (!block) continue;
      html += `<button type="button" class="menu-cat-chip" role="tab" data-cat-jump="${escapeHtml(key)}" aria-selected="false">${escapeHtml(block.name)}</button>`;
    }
    html += `</div><div class="menu-sections">`;

    let delay = 0;
    for (const key of orderedKeys) {
      const block = byCat[key];
      if (!block) continue;
      const catName = block.name;
      const list = block.items;
      const catImg = catPhoto[key];
      const catVisual = catImg
        ? `<img class="cat-photo" src="${escapeHtml(catImg)}" alt="" loading="lazy" width="40" height="40">`
        : `<div class="cat-ico">${icon(catIcon(catName))}</div>`;
      const sectionId = menuCatDomId(key);
      html += `<section class="menu-card" id="${sectionId}" data-cat-section="${escapeHtml(key)}" style="animation-delay:${delay}s">
        <div class="cat-head">
          ${catVisual}
          <h3>${escapeHtml(catName)}</h3>
        </div>`;
      for (const p of list.slice(0, 80)) {
        const thumb = p.photo_url
          ? `<img class="menu-thumb" src="${escapeHtml(p.photo_url)}" alt="" loading="lazy" width="52" height="52">`
          : `<div class="menu-thumb menu-thumb-fallback">${icon("coffee")}</div>`;
        html += `<div class="menu-row">
          ${thumb}
          <span class="name">${escapeHtml(p.name)}</span>
          <span class="price">${p.price != null ? fmtMoney(p.price) : "—"}</span>
        </div>`;
      }
      html += `</section>`;
      delay += 0.05;
    }
    html += `</div></div>`;
    return html;
  }

  function menuNavHeight() {
    const nav = document.getElementById("menu-cat-nav");
    return (nav?.offsetHeight || 48) + 6;
  }

  function sectionScrollTop(sec) {
    const cr = content.getBoundingClientRect();
    const sr = sec.getBoundingClientRect();
    return content.scrollTop + (sr.top - cr.top);
  }

  function setMenuCatActive(catKey, scrollChipIntoView = false) {
    const nav = document.getElementById("menu-cat-nav");
    if (!nav || catKey == null) return;
    const key = String(catKey);
    nav.querySelectorAll("[data-cat-jump]").forEach((btn) => {
      const on = btn.dataset.catJump === key;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
    });
    if (!scrollChipIntoView) return;
    const activeBtn = nav.querySelector(`[data-cat-jump="${cssEscape(key)}"]`);
    if (activeBtn) {
      activeBtn.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    }
  }

  function updateMenuCatFromScroll(sections) {
    if (menuNavLock || !sections.length) return;
    const anchor = content.scrollTop + menuNavHeight() + 10;
    let current = sections[0].dataset.catSection;
    for (const sec of sections) {
      if (sectionScrollTop(sec) <= anchor) {
        current = sec.dataset.catSection;
      }
    }
    setMenuCatActive(current, true);
  }

  function teardownMenuCategoryNav() {
    if (menuScrollHandler) {
      content.removeEventListener("scroll", menuScrollHandler);
      menuScrollHandler = null;
    }
    if (menuNavLockTimer) {
      clearTimeout(menuNavLockTimer);
      menuNavLockTimer = null;
    }
    menuNavLock = false;
  }

  function setupMenuCategoryNav() {
    teardownMenuCategoryNav();
    const nav = document.getElementById("menu-cat-nav");
    if (!nav) return;

    const sections = [...content.querySelectorAll("[data-cat-section]")];
    if (!sections.length) return;

    const jumpTo = (key) => {
      const el = document.getElementById(menuCatDomId(key));
      if (!el) return;
      menuNavLock = true;
      clearTimeout(menuNavLockTimer);
      setMenuCatActive(key, true);
      const top = Math.max(0, sectionScrollTop(el) - menuNavHeight());
      content.scrollTo({ top, behavior: "smooth" });
      menuNavLockTimer = setTimeout(() => {
        menuNavLock = false;
        updateMenuCatFromScroll(sections);
      }, 450);
    };

    nav.querySelectorAll("[data-cat-jump]").forEach((btn) => {
      btn.addEventListener("click", () => jumpTo(btn.dataset.catJump));
    });

    const navH = nav.offsetHeight;
    document.documentElement.style.setProperty("--menu-nav-h", `${navH}px`);

    setMenuCatActive(sections[0].dataset.catSection, false);

    let scrollRaf = 0;
    menuScrollHandler = () => {
      if (scrollRaf) return;
      scrollRaf = requestAnimationFrame(() => {
        scrollRaf = 0;
        updateMenuCatFromScroll(sections);
      });
    };
    content.addEventListener("scroll", menuScrollHandler, { passive: true });
    updateMenuCatFromScroll(sections);
  }

  function historySortKey(raw) {
    const m = String(raw || "").match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?/);
    if (!m) return "00000000000000";
    return `${m[1]}${m[2]}${m[3]}${m[4] || "00"}${m[5] || "00"}${m[6] || "00"}`;
  }

  function buildHistoryTimeline(hist) {
    const rows = [];
    for (const p of hist.purchases || []) {
      rows.push({ kind: "purchase", date: p.date, purchase: p });
    }
    for (const b of hist.bonuses || []) {
      rows.push({ kind: "bonus", date: b.date, bonus: b });
    }
    rows.sort((a, b) => historySortKey(b.date).localeCompare(historySortKey(a.date)));
    return rows;
  }

  function renderHistBonusRow(title, amount) {
    const positive = Number(amount) >= 0;
    return `
      <div class="hist-bonus-row">
        <span class="hist-bonus-title">${escapeHtml(title)}</span>
        <span class="price ${positive ? "plus" : "minus"}">${positive ? "+" : ""}${fmtBonus(amount)}</span>
      </div>`;
  }

  function renderHistBonusCard(b) {
    const positive = Number(b.amount) >= 0;
    return `
      <div class="hist-card">
        <div class="ico">${icon(positive ? "gift" : "banknote")}</div>
        <div style="flex:1;min-width:0">
          <div class="muted">${escapeHtml(fmtDateTime(b.date))}</div>
          <h3>${escapeHtml(b.title)}</h3>
        </div>
        <span class="price ${positive ? "plus" : "minus"}">${positive ? "+" : ""}${fmtBonus(b.amount)}</span>
      </div>`;
  }

  function renderHistory() {
    let html = `<div class="section-title"><div class="title-ico">${icon("history")}</div><h2>Історія</h2></div>
      <p class="muted" style="margin-top:-6px">Покупки та нарахування в одному списку</p>`;

    if (!state.history) {
      html += `<div class="empty">
        <div class="empty-ico">${icon("loader-circle")}</div>
        <p><strong>${historyLoading ? "Завантажуємо історію…" : "Оновіть вкладку"}</strong></p>
        <p class="muted">Чеки з карткою лояльності з’являться тут</p>
      </div>`;
      return html;
    }

    const hist = state.history;
    const blocks = [];
    for (const row of buildHistoryTimeline(hist)) {
      if (row.kind === "purchase") {
        const p = row.purchase;
        const cashback = Number(p.cashback_uah || 0);
        const spent = Number(p.bonus_spent || 0);
        const items = Array.isArray(p.items) ? p.items : [];
        const itemsHtml = items.length
          ? `<ul class="hist-items">${items
              .map((it) => {
                const qty = Number(it.count || 1);
                const qtyLabel = qty > 1 ? `${qty % 1 ? qty : qty}× ` : "";
                const sum =
                  it.sum_uah != null && Number(it.sum_uah) > 0
                    ? `<span class="hist-item-sum">${fmtMoney(it.sum_uah)}</span>`
                    : "";
                return `<li><span class="hist-item-name">${escapeHtml(qtyLabel)}${escapeHtml(
                  it.name || "Товар"
                )}</span>${sum}</li>`;
              })
              .join("")}</ul>`
          : "";
        let bonusRows = "";
        if (cashback > 0) bonusRows += renderHistBonusRow("Кешбек з покупки", cashback);
        if (spent > 0) bonusRows += renderHistBonusRow("Списано на покупку", -spent);
        const bonusBlock = bonusRows
          ? `<div class="hist-card-bonuses">${bonusRows}</div>`
          : "";
        blocks.push(`
          <div class="hist-card hist-card-combined">
            <div class="ico">${icon("shopping-bag")}</div>
            <div class="hist-card-body">
              <div class="muted">${escapeHtml(fmtDateTime(p.date))} · ${escapeHtml(p.spot || "Крафт Кава")}</div>
              <h3>Покупка · ${fmtMoney(p.sum)}</h3>
              ${itemsHtml}
              <div class="muted" style="margin-top:4px">Сплачено ${fmtMoney(p.payed)}</div>
              ${bonusBlock}
            </div>
          </div>`);
      } else {
        blocks.push(renderHistBonusCard(row.bonus));
      }
    }
    if (!blocks.length) {
      html += `<div class="empty">
        <div class="empty-ico">${icon("sprout")}</div>
        <p><strong>Поки тихо</strong></p>
        <p class="muted">Зроби першу покупку з карткою — і історія з’явиться тут</p>
      </div>`;
    } else {
      html += blocks.join("");
    }
    return html;
  }

  function render() {
    closeBarcodeModal();
    closeReferralQrModal();
    let html = "";
    try {
      if (state.tab === "card") html = renderCard();
      else if (state.tab === "quests") html = renderQuests();
      else if (state.tab === "spots") html = renderSpots();
      else if (state.tab === "menu") html = renderMenu();
      else if (state.tab === "history") html = renderHistory();
      else if (state.tab === "rules") html = renderRules();
      else if (state.tab === "privacy") html = renderPrivacy();
      else html = renderCard();
    } catch (err) {
      console.error("render", state.tab, err);
      html = `<div class="empty">
        <div class="empty-ico">${icon("alert-circle")}</div>
        <p><strong>Не вдалося показати розділ</strong></p>
        <p class="muted">${escapeHtml(err.message || String(err))}</p>
      </div>`;
    }
    content.innerHTML = html;
    paintIcons();
    scheduleBirthdayHide(state.me);

    if (state.tab === "menu") {
      try {
        setupMenuCategoryNav();
      } catch (err) {
        console.error("menu nav", err);
      }
      const retry = document.getElementById("menu-retry-btn");
      if (retry) retry.addEventListener("click", () => loadMenu(true));
    } else {
      teardownMenuCategoryNav();
    }

    if (state.tab === "card" && state.me?.card_number) {
      requestAnimationFrame(() => paintBarcode(state.me.card_number));
    }
    const barcode = document.getElementById("barcode-btn");
    if (barcode) {
      const open = (e) => {
        e.preventDefault();
        openBarcodeModal(state.me?.card_number);
      };
      barcode.addEventListener("click", open);
      barcode.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") open(e);
      });
    }
    const openExternal = (url) => {
      if (!url) return;
      try {
        if (tg?.openLink) tg.openLink(url);
        else window.open(url, "_blank", "noopener");
      } catch (_) {
        window.location.href = url;
      }
    };

    content.querySelectorAll("[data-maps-url]").forEach((btn) => {
      btn.addEventListener("click", () => openExternal(btn.getAttribute("data-maps-url")));
    });

    content.querySelectorAll(".spots-instagram").forEach((link) => {
      link.addEventListener("click", (e) => {
        e.preventDefault();
        openExternal(link.getAttribute("href"));
      });
    });

    const spotsRetry = document.getElementById("spots-retry-btn");
    if (spotsRetry) {
      spotsRetry.addEventListener("click", () => loadSpots(true));
    }

    const goSpots = document.getElementById("go-spots-from-bonus");
    if (goSpots) {
      goSpots.addEventListener("click", () => setTab("spots"));
    }

    const bindWalletBtn = (btnId, hintId, apiPath, loadingLabel, errFallback) => {
      const walletBtn = document.getElementById(btnId);
      const walletHint = document.getElementById(hintId);
      if (!walletBtn) return;
      walletBtn.addEventListener("click", async () => {
        if (walletBtn.classList.contains("loading")) return;
        walletBtn.classList.add("loading");
        walletBtn.disabled = true;
        setWalletLoading(true, loadingLabel);
        if (walletHint) {
          walletHint.textContent = "";
          walletHint.classList.add("hidden");
        }
        try {
          const data = await api(apiPath);
          const url = data?.url;
          if (!url) throw new Error("Не вдалося отримати картку для Wallet");
          if (tg?.openLink) tg.openLink(url);
          else window.location.href = url;
        } catch (err) {
          if (walletHint) {
            walletHint.textContent = err.message || errFallback;
            walletHint.classList.remove("hidden");
          }
        } finally {
          walletBtn.classList.remove("loading");
          walletBtn.disabled = false;
          setWalletLoading(false, loadingLabel);
        }
      });
    };
    bindWalletBtn(
      "add-apple-wallet-btn",
      "wallet-hint-apple",
      "/wallet/link",
      "Apple Wallet",
      "Не вдалося відкрити Apple Wallet"
    );
    bindWalletBtn(
      "add-google-wallet-btn",
      "wallet-hint-google",
      "/wallet/google/link",
      "Google Wallet",
      "Не вдалося відкрити Google Wallet"
    );

    content.querySelectorAll("[data-tab-go]").forEach((btn) => {
      btn.addEventListener("click", () => setTab(btn.getAttribute("data-tab-go")));
    });
    content.querySelectorAll("[data-quest-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.questTab = btn.getAttribute("data-quest-tab");
        render();
      });
    });
    const questRefresh = document.getElementById("quest-refresh-btn");
    if (questRefresh) {
      questRefresh.addEventListener("click", async () => {
        questRefresh.disabled = true;
        await refreshQuestProgress();
      });
    }
    content.querySelectorAll("[data-quest-activate]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const id = btn.getAttribute("data-quest-activate");
        try {
          await api(`/quests/${id}/activate`, { method: "POST", body: "{}" });
          const me = await api("/me");
          state.me = me;
          if (state.questOpen && String(state.questOpen.id) === String(id)) {
            state.questOpen = await api(`/quests/${id}`);
          }
          render();
        } catch (err) {
          btn.textContent = err.message || "Не вдалося активувати";
        }
      });
    });
    content.querySelectorAll("[data-quest-open]").forEach((card) => {
      card.addEventListener("click", async (e) => {
        if (e.target.closest("[data-quest-activate]")) return;
        const id = card.getAttribute("data-quest-open");
        try {
          state.questOpen = await api(`/quests/${id}`);
          if (state.tab !== "quests") setTab("quests");
          else render();
        } catch (err) {
          card.insertAdjacentHTML("beforeend", `<p class="muted">${escapeHtml(err.message || "Не вдалося відкрити квест")}</p>`);
        }
      });
    });
    content.querySelectorAll("[data-quest-back]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.questOpen = null;
        render();
      });
    });
    content.querySelectorAll("[data-legal-back]").forEach((btn) => {
      btn.addEventListener("click", () => setTab("card"));
    });

    const birthdayRoot = document.getElementById("profile-birthday-root");
    const saveBirthdayBtn = document.getElementById("save-birthday-btn");
    const birthdayError = document.getElementById("birthday-error");
    if (birthdayRoot && saveBirthdayBtn && window.CraftDateFields) {
      const picker = window.CraftDateFields.mount(birthdayRoot);
      const prefIso = birthdayRoot.getAttribute("data-birthday-iso") || "";
      if (prefIso) picker.setIso(prefIso);
      saveBirthdayBtn.addEventListener("click", async () => {
        const iso = picker.isoValue();
        if (!iso) {
          if (birthdayError) {
            birthdayError.textContent = "Обери день, місяць і рік";
            birthdayError.classList.remove("hidden");
          }
          return;
        }
        saveBirthdayBtn.disabled = true;
        if (birthdayError) birthdayError.classList.add("hidden");
        try {
          const res = await apiPost("/me/birthday", { birthday: iso });
          if (state.me) {
            state.me.birthday = res.birthday;
            if (res.quests) state.me.quests = res.quests;
            if (res.bonus_added) {
              state.me.bonus = Number(state.me.bonus || 0) + Number(res.bonus_added);
            }
          }
          render();
        } catch (err) {
          saveBirthdayBtn.disabled = false;
          if (birthdayError) {
            birthdayError.textContent = err.message || "Не вдалося зберегти";
            birthdayError.classList.remove("hidden");
          }
        }
      });
    }

    const rulesToggle = document.getElementById("referral-rules-toggle");
    const rulesList = document.getElementById("referral-steps");
    if (rulesToggle && rulesList) {
      rulesToggle.addEventListener("click", () => {
        const open = rulesToggle.getAttribute("aria-expanded") === "true";
        const next = !open;
        rulesToggle.setAttribute("aria-expanded", next ? "true" : "false");
        rulesList.hidden = !next;
        rulesToggle.classList.toggle("open", next);
      });
    }

    const refLink = state.me?.quests?.referral_link || "";
    const showQr = document.getElementById("show-referral-qr");
    if (showQr && refLink) {
      showQr.addEventListener("click", () => openReferralQrModal(refLink));
    }
    const shareRef = document.getElementById("share-referral-link");
    if (shareRef && refLink) {
      shareRef.addEventListener("click", () => {
        const text = "Оформи картку Крафт Кава — Крафтики на баланс за каву ☕";
        if (navigator.share) {
          navigator.share({ title: "Крафт Кава", text, url: refLink }).catch(() => {});
        } else if (tg?.openTelegramLink) {
          tg.openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(refLink)}&text=${encodeURIComponent(text)}`);
        } else {
          openExternal(refLink);
        }
      });
    }
  }

  async function loadMenu(force = false) {
    if (menuLoading && !force) return;
    menuLoading = true;
    state.menuError = null;
    if (state.tab === "menu") render();
    try {
      const menu = await api(force ? "/menu?refresh=1" : "/menu");
      if (!menu || !Array.isArray(menu.items)) {
        throw new Error("Некоректна відповідь сервера (меню)");
      }
      state.menu = menu.items;
      state.menuCategories = menu.categories || [];
      if (!state.menu.length) {
        state.menuError = null;
      }
    } catch (e) {
      state.menuError = e.message || "Помилка завантаження меню";
      if (!state.menu) state.menu = [];
    } finally {
      menuLoading = false;
      if (appReady) render();
    }
  }

  async function loadSpots(force = false) {
    if (spotsLoading && !force) return;
    spotsLoading = true;
    if (state.tab === "spots" && appReady) render();
    try {
      const spots = await api("/spots");
      state.spots = Array.isArray(spots?.items) ? spots.items : [];
      state.spotsInstagram = spots?.instagram_url || "";
    } catch (e) {
      console.warn("spots load", e);
      if (!Array.isArray(state.spots)) state.spots = [];
    } finally {
      spotsLoading = false;
      if (appReady && state.tab === "spots") render();
    }
  }

  async function loadHistory(force = false) {
    if (historyLoading && !force) return;
    historyLoading = true;
    if (appReady && state.tab === "history") render();
    try {
      // 1) Instant: local DB only (no Poster wait)
      const history = await api("/history");
      state.history = history || { purchases: [], bonuses: [] };
      historyLoading = false;
      if (appReady && state.tab === "history") render();

      // 2) Background: short Poster sync + product names, then refresh UI
      try {
        const synced = await api("/history?sync=1");
        if (synced && typeof synced === "object") {
          const prevN = (state.history.purchases || []).length;
          const nextN = (synced.purchases || []).length;
          const prevItems = (state.history.purchases || []).reduce(
            (n, p) => n + ((p.items && p.items.length) || 0),
            0
          );
          const nextItems = (synced.purchases || []).reduce(
            (n, p) => n + ((p.items && p.items.length) || 0),
            0
          );
          if (nextN !== prevN || nextItems !== prevItems || synced.synced) {
            state.history = synced;
            if (appReady && state.tab === "history") render();
          }
        }
      } catch (e2) {
        console.warn("history sync", e2);
      }
    } catch (e) {
      console.warn("history load", e);
      if (!state.history) state.history = { purchases: [], bonuses: [] };
      historyLoading = false;
      if (appReady && state.tab === "history") render();
    } finally {
      historyLoading = false;
    }
  }

  function loadSecondaryData() {
    // Load independently so a slow/broken Poster history never blocks venues.
    loadSpots();
    loadHistory();
  }

  function setLoaderMessage(text) {
    const p = content.querySelector(".loader p");
    if (p) p.textContent = text;
  }

  function isRetriableLoadError(e) {
    const msg = String(e.message || "");
    if (e.code === "timeout") return true;
    if (e.code === "session" || /сесію Telegram/i.test(msg)) return true;
    if (/перевірити сесію|401/i.test(msg)) return true;
    if (e.httpStatus === 401) return true;
    // Fresh signup race only — do not loop forever on "not registered"
    if (e.httpStatus === 404 && /Не зареєстровано/i.test(msg)) return true;
    return false;
  }

  async function loadAll(attempt = 0) {
    const maxAttempts = 3;
    if (attempt === 0) {
      if (loadAllInFlight) return loadAllInFlight;
      loadAllSeq += 1;
      loadAllInFlight = loadAllWork(0, loadAllSeq, maxAttempts).finally(() => {
        loadAllInFlight = null;
      });
      return loadAllInFlight;
    }
    return loadAllWork(attempt, loadAllSeq, maxAttempts);
  }

  async function loadAllWork(attempt, seq, maxAttempts) {
    if (attempt === 0) {
      appReady = false;
      setTabsVisible(false);
      tabs.setAttribute("aria-busy", "true");
      content.innerHTML = `<div class="loader"><div class="loader-icon">${icon("coffee")}</div><p>Завантаження…</p></div>`;
      paintIcons();
    } else {
      setLoaderMessage(`З’єднуємо картку… (${attempt + 1}/${maxAttempts})`);
    }
    try {
      const initData = await resolveInitData(attempt > 0);
      if (seq !== loadAllSeq) return;
      if (tg && !initData && !devUserId()) {
        const err = new Error("Не вдалося отримати сесію Telegram.");
        err.code = "session";
        throw err;
      }
      const me = await api("/me");
      if (seq !== loadAllSeq) return;
      state.me = me;
      state.spots = [];
      state.history = { purchases: [], bonuses: [] };
      appReady = true;
      tabs.removeAttribute("aria-busy");
      setTabsVisible(true);
      try {
        if (typeof tg?.disableClosingConfirmation === "function") {
          tg.disableClosingConfirmation();
        }
      } catch (_) {}
      if (location.pathname.replace(/\/$/, "") === "/quests") {
        state.tab = "quests";
      }
      render();
      loadSecondaryData();
      loadMenu();
    } catch (e) {
      if (seq !== loadAllSeq) return;
      if (isRetriableLoadError(e) && attempt < maxAttempts - 1) {
        resetInitDataCache();
        await sleep(280 + attempt * 220);
        return loadAllWork(attempt + 1, seq, maxAttempts);
      }
      appReady = true;
      tabs.removeAttribute("aria-busy");
      setTabsVisible(false);
      const msg = String(e.message || "");
      let kind = "generic";
      if (e.code === "session" || /сесію Telegram/i.test(msg)) kind = "session";
      else if (/Не зареєстровано/i.test(msg)) kind = "register";
      else if (/перевірити сесію|401/i.test(msg)) kind = "auth";
      await showLoadError({ kind, message: msg || "Не вдалося відкрити картку" });
    }
  }

  tabs.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-tab]");
    if (btn && btn.dataset.tab === "quests") state.questOpen = null;
    if (!btn) return;
    setTab(btn.dataset.tab);
  });

  if (barcodeModalBackdrop) {
    barcodeModalBackdrop.addEventListener("click", closeBarcodeModal);
  }
  if (barcodeModalClose) {
    barcodeModalClose.addEventListener("click", closeBarcodeModal);
  }
  if (referralQrBackdrop) {
    referralQrBackdrop.addEventListener("click", closeReferralQrModal);
  }
  if (referralQrClose) {
    referralQrClose.addEventListener("click", closeReferralQrModal);
  }
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (barcodeModal && !barcodeModal.hidden) closeBarcodeModal();
    if (referralQrModal && !referralQrModal.hidden) closeReferralQrModal();
  });

  paintIcons(tabs);
  paintIcons();
  async function boot() {
    if (tg) {
      tg.ready();
      applyTelegramChrome();
      await sleep(80);
      applyTelegramChrome();
    }
    await loadAll();
  }

  if (tg) {
    const kickInit = () => {
      // Do not wipe a good session on every viewport tick (expand fires often).
      if (state.me || cachedInitData) return;
      resolveInitData(true).then((raw) => {
        if (looksLikeInitData(raw) && !state.me && appReady) {
          loadAll();
        }
      });
    };
    try {
      tg.onEvent("viewportChanged", () => {
        applyTelegramChrome();
      });
      tg.onEvent("themeChanged", applyTelegramChrome);
      tg.onEvent("webAppReady", kickInit);
    } catch (_) {}
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState !== "visible") return;
      const now = Date.now();
      if (now - lastVisibilityReload < 2500) return;
      lastVisibilityReload = now;
      if (!state.me) {
        resetInitDataCache();
        loadAll();
        return;
      }
      refreshQuestProgress();
    });
  }
  boot();
})();
