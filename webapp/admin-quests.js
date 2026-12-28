(() => {
  const tg = window.Telegram?.WebApp;
  if (tg) { tg.ready(); tg.expand(); }
  const state = {
    boot: null,
    current: null,
    step: 0,
    catalog: { products: [], categories: [], spots: [] },
    stats: null,
    audit: [],
    lastSave: null,
    dash: null,
    showDash: true,
    dirty: false,
    saveNote: "",
    focusTitle: false,
  };
  const STEPS = ["Загальне", "Умови", "Винагорода", "Ліміти", "Графік", "Аудиторія", "Сумісність", "Сповіщення", "Перегляд"];
  const STATUS = {
    draft: "Чернетка", testing: "Тестування", pending_approval: "Очікує погодження",
    scheduled: "Запланований", active: "Активний", paused: "Призупинений",
    limit_exhausted: "Ліміт вичерпано", ended: "Завершений", archived: "Архівний",
  };
  const CATEGORY = { quest: "Квест", promo: "Товарна акція", personal: "Персональна" };
  const MECHANICS = [
    ["product_qty", "Конкретні товари", "Купи N одиниць капучино, американо чи інших позицій"],
    ["receipt_count", "Кількість покупок", "N окремих чеків. Можна обмежити конкретними товарами"],
    ["min_receipt_sum", "Мінімальна сума чека", "Чек від суми. Можна вимагати обрані товари"],
    ["spend_sum", "Накопичена сума", "Витрать суму за період. Можна рахувати лише обрані товари"],
    ["combo", "Комбо в одному чеку", "Кілька груп товарів разом"],
    ["unique_spots", "Різні кавʼярні", "Покупки у N різних локаціях"],
    ["specific_spots", "Обрані кавʼярні", "Покупки лише в зазначених кавʼярнях"],
    ["streak_days", "Дні поспіль", "Календарна серія"],
    ["repeat_same_day", "Покупки за день", "Кілька окремих чеків в один день"],
    ["referrals", "Запрошені друзі", "Підтверджені реферали"],
    ["unique_products", "Різні товари", "N різних позицій з меню Poster"],
    ["drink_size", "Напої обраного розміру", "Розмір / модифікація з Poster"],
  ];
  const PRODUCT_MECHANICS = new Set([
    "product_qty", "unique_products", "drink_size", "receipt_count", "min_receipt_sum",
    "spend_sum", "streak_days", "repeat_same_day", "unique_spots", "specific_spots",
  ]);
  const FILTERS = [
    ["all", "Усі клієнти"],
    ["registered_from", "Реєстрація від"],
    ["registered_to", "Реєстрація до"],
    ["age_min", "Вік від"],
    ["age_max", "Вік до"],
    ["gender", "Стать"],
    ["birthday_month", "Місяць дня народження"],
    ["cashback_tier", "Рівень кешбеку"],
    ["charges_min", "Заряди від"],
    ["charges_max", "Заряди до"],
    ["bonus_min", "Баланс від"],
    ["bonus_max", "Баланс до"],
    ["purchases_min", "Покупок від"],
    ["purchases_max", "Покупок до"],
    ["no_purchases", "Без покупок"],
    ["last_purchase_before_days", "Не купували N днів"],
    ["last_purchase_after_days", "Купували протягом N днів"],
    ["spent_min", "Витрати від"],
    ["spent_max", "Витрати до"],
    ["avg_check_min", "Середній чек від"],
    ["avg_check_max", "Середній чек до"],
    ["visited_spot", "Відвідували кавʼярню"],
    ["not_visited_spot", "Не відвідували кавʼярню"],
    ["bought_product", "Купували товар"],
    ["invited_min", "Запрошених друзів від"],
    ["quest_completed", "Виконали квест"],
    ["manual_ids", "Ручний список клієнтів"],
  ];
  const NOTIFY = {
    launch: "Запуск", personal: "Персональна пропозиція", one_step: "Залишився один крок",
    completed: "Виконано", ending_soon: "Скоро завершення", streak_risk: "Ризик втратити серію",
  };
  const DEFAULT_TEXTS = {
    launch: "{name}, новий квест «{title}» уже в Mini App.",
    personal: "{name}, для тебе персональна пропозиція «{title}».",
    one_step: "{name}, до «{title}» лишився один крок. Винагорода: {reward}.",
    completed: "{name}, «{title}» виконано. +{reward} Крафтиків уже на балансі.",
    ending_soon: "{name}, «{title}» завершується {ends_at}.",
    streak_risk: "{name}, сьогодні варто зайти — інакше серія в «{title}» обірветься.",
  };
  const WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"];
  const LIVE = new Set(["active", "paused", "scheduled", "limit_exhausted"]);
  const METRICS = [
    ["audience_size", "Аудиторія"], ["unique_views", "Перегляди"], ["participants", "Учасники"],
    ["unique_finishers", "Завершили"], ["completions", "Виконання"], ["conversion", "Конверсія"],
    ["kraftyky_issued", "Нараховано"], ["kraftyky_spent", "Витрачено"], ["kraftyky_burned", "Згоріло"],
    ["kraftyky_left", "Залишок"], ["purchases", "Покупки"], ["purchase_sum", "Сума покупок"],
    ["cash_sum", "Грошова оплата"], ["avg_check", "Середній чек"], ["visit_frequency", "Частота"],
    ["new_clients", "Нові клієнти"], ["returned_clients", "Повернуті"], ["cogs", "Собівартість"],
    ["gross_profit", "Валовий прибуток"], ["budget_spent", "Бюджет витрачено"], ["budget_uah", "Бюджет"],
  ];

  function initData() { return tg?.initData || ""; }
  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
  }
  function qsDev(path) {
    const dev = new URLSearchParams(location.search).get("dev_user_id");
    return `/api${path}${dev ? (path.includes("?") ? "&" : "?") + "dev_user_id=" + dev : ""}`;
  }
  async function api(path, opts = {}) {
    const headers = { Authorization: `tma ${initData()}` };
    if (opts.body) headers["Content-Type"] = "application/json";
    const res = await fetch(qsDev(path), { method: opts.method || "GET", headers, body: opts.body });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }
  function cfg() { return (state.current && state.current.config) || {}; }
  function isLive() { return LIVE.has(state.current && state.current.status); }
  function canOwner() { return !!(state.boot && state.boot.can_publish); }
  function canFinance() { return !!(state.boot && state.boot.can_finance); }
  function field(label, html, hint) { return `<div class="field"><label>${label}</label>${html}${hint ? `<p class="hint">${hint}</p>` : ""}</div>`; }
  function ids(raw) { return String(raw || "").split(/[,\s]+/).map((x) => x.trim()).filter(Boolean); }
  function num(v) { return v === "" || v == null ? null : Number(v); }
  function toLocal(v) {
    const s = String(v || "").replace(" ", "T").slice(0, 16);
    return s;
  }
  function fromLocal(v) {
    if (!v) return null;
    const s = String(v).replace("T", " ");
    return s.length === 16 ? `${s}:00` : s;
  }
  function isGroup(node) {
    if (!node) return false;
    if (node.type && MECHANICS.some((m) => m[0] === node.type)) return false;
    return !!(node.op || node.items);
  }
  function defaultLeaf(type = "product_qty") {
    const leaf = { type, product_ids: [], category_ids: [], mod_ids: [], spot_ids: [], count_mode: "any_receipts" };
    if (type === "product_qty" || type === "drink_size") leaf.qty = 1;
    else if (type === "min_receipt_sum" || type === "spend_sum") leaf.amount = 100;
    else if (type === "streak_days") leaf.days = 3;
    else leaf.count = 1;
    if (type === "combo") leaf.groups = [{ product_ids: [], category_ids: [] }, { product_ids: [], category_ids: [] }];
    return leaf;
  }
  function treeOf(c) {
    const t = c.conditions;
    if (!t) return { op: "and", items: [defaultLeaf()] };
    if (isGroup(t)) return t;
    return { op: "and", items: [t] };
  }
  function leafNumber(leaf) {
    return leaf.qty ?? leaf.count ?? leaf.amount ?? leaf.days ?? 1;
  }
  function productById(id) {
    return (state.catalog.products || []).find((x) => String(x.product_id) === String(id)) || null;
  }
  function productName(id) {
    const p = productById(id);
    return p ? (p.name || id) : id;
  }
  function productPhoto(id) {
    const p = productById(id);
    return p && p.photo_url ? p.photo_url : "";
  }
  function catById(id) {
    return (state.catalog.categories || []).find((x) => String(x.category_id) === String(id)) || null;
  }
  function productMeta(p) {
    const price = p.price != null && p.price !== "" ? `${p.price} грн` : "";
    return [p.category_name, price, p.hidden ? "прихований" : ""].filter(Boolean).join(" · ");
  }
  function normSearch(v) {
    return String(v || "")
      .toLowerCase()
      .replace(/[’'`ʼ]/g, "")
      .replace(/[ії]/g, "и")
      .replace(/є/g, "е")
      .replace(/\s+/g, " ")
      .trim();
  }
  function photoThumb(src, alt) {
    return src
      ? `<img class="prod-photo" src="${esc(src)}" alt="${esc(alt || "")}" loading="lazy" decoding="async">`
      : `<span class="prod-photo ph" aria-hidden="true">☕</span>`;
  }
  function catName(id) {
    const p = (state.catalog.categories || []).find((x) => String(x.category_id) === String(id));
    return p ? p.name : id;
  }
  function spotName(id) {
    const p = (state.catalog.spots || []).find((x) => String(x.spot_id) === String(id));
    return p ? p.name : id;
  }
  function toast(text, kind) {
    const el = document.getElementById("toast");
    if (!el || !text) return;
    el.textContent = text;
    el.className = `toast ${kind || ""}`.trim();
    clearTimeout(toast._t);
    toast._t = setTimeout(() => el.classList.add("hidden"), 2800);
  }
  function markDirty() {
    state.dirty = true;
    const el = document.getElementById("save-status");
    if (el) {
      el.textContent = "Є незбережені зміни";
      el.className = "save-status dirty";
    }
  }
  function setSaveStatus(text, kind) {
    state.saveNote = text || "";
    const el = document.getElementById("save-status");
    if (el) {
      el.textContent = text || "";
      el.className = `save-status ${kind || ""}`.trim();
    }
  }
  function captureEditorUi() {
    return {
      y: window.scrollY,
      searches: [...document.querySelectorAll("#editor [data-search]")].map((el) => el.value),
      cats: [...document.querySelectorAll("#editor .product-picker")].map((el) => el.dataset.cat || ""),
      modes: [...document.querySelectorAll("#editor .product-picker")].map((el) => el.dataset.mode || "all"),
      lists: [...document.querySelectorAll("#editor .product-list")].map((el) => el.scrollTop || 0),
    };
  }
  function restoreEditorUi(snap) {
    if (!snap) return;
    document.querySelectorAll("#editor .product-picker").forEach((el, i) => {
      const cat = (snap.cats || [])[i] || "";
      const mode = (snap.modes || [])[i] || "all";
      el.dataset.cat = cat;
      el.dataset.mode = mode;
      el.querySelectorAll("[data-cat]").forEach((btn) => btn.classList.toggle("on", (btn.dataset.cat || "") === cat));
      el.querySelectorAll("[data-mode]").forEach((btn) => btn.classList.toggle("on", (btn.dataset.mode || "") === mode));
    });
    document.querySelectorAll("#editor [data-search]").forEach((el, i) => {
      if (snap.searches[i]) el.value = snap.searches[i];
      el.dispatchEvent(new Event("input"));
    });
    document.querySelectorAll("#editor .product-list").forEach((el, i) => {
      el.scrollTop = (snap.lists || [])[i] || 0;
    });
    window.scrollTo(0, snap.y || 0);
  }
  function chips(kind, values, locked) {
    const labels = { product_ids: productName, category_ids: catName, spot_ids: spotName, mod_ids: (x) => x };
    const fn = labels[kind] || ((x) => x);
    const empty = kind === "product_ids" ? "Ще не обрано жодного товару" : "Ще нічого не обрано";
    return `<div class="chips" data-chips="${esc(kind)}">${(values || []).map((id) => {
      const photo = kind === "product_ids" ? productPhoto(id) : (kind === "category_ids" ? ((catById(id) || {}).photo_url || "") : "");
      return `<button type="button" class="chip on chip-media" data-rm="${esc(kind)}" data-id="${esc(id)}" ${locked ? "disabled" : ""}>${photo ? `<img src="${esc(photo)}" alt="">` : ""}<span>${esc(fn(id))}</span> ×</button>`;
    }).join("") || `<span class="muted">${empty}</span>`}</div>`;
  }
  function catalogButtons(kind, items, selected) {
    const picked = new Set((selected || []).map(String));
    if (!items.length) return `<span class="muted">Нічого не знайдено</span>`;
    return items.map((item) => {
      const id = item.id;
      const on = picked.has(String(id));
      return `<button type="button" class="${on ? "on" : ""}" data-add="${kind}" data-id="${esc(id)}">${esc(item.label)}${on ? " · додано" : ""}</button>`;
    }).join("");
  }
  function productItems(query, selected, categoryId, mode) {
    const q = normSearch(query);
    const cat = String(categoryId || "");
    const picked = new Set((selected || []).map(String));
    return (state.catalog.products || [])
      .filter((p) => {
        if (mode === "picked" && !picked.has(String(p.product_id))) return false;
        if (cat && String(p.category_id || "") !== cat) return false;
        if (!q) return true;
        return normSearch(`${p.product_id} ${p.name || ""} ${p.category_name || ""}`).includes(q);
      })
      .sort((a, b) => {
        const as = picked.has(String(a.product_id)) ? 0 : 1;
        const bs = picked.has(String(b.product_id)) ? 0 : 1;
        if (as !== bs) return as - bs;
        return String(a.name || "").localeCompare(String(b.name || ""), "uk");
      })
      .map((p) => ({
        id: p.product_id,
        label: p.name || "Без назви",
        meta: productMeta(p),
        photo: p.photo_url || "",
      }));
  }
  function productRows(kind, items, selected) {
    const picked = new Set((selected || []).map(String));
    if (!(state.catalog.products || []).length) return `<span class="muted">Каталог Poster зараз недоступний</span>`;
    if (!items.length) return `<span class="muted">Нічого не знайдено. Спробуй іншу назву або категорію.</span>`;
    return items.map((item) => {
      const on = picked.has(String(item.id));
      return `<button type="button" class="prod-row ${on ? "on" : ""}" data-add="${kind}" data-id="${esc(item.id)}">
        <span class="prod-main">${photoThumb(item.photo, item.label)}<span class="prod-copy"><strong>${esc(item.label)}</strong><span>${esc(item.meta || "")}</span></span></span>
        <span class="prod-act">${on ? "Обрано" : "Додати"}</span>
      </button>`;
    }).join("");
  }
  function pickedTray(selected) {
    const ids = selected || [];
    if (!ids.length) return `<div class="picked-tray empty"><span class="muted">Обери напої зі списку нижче</span></div>`;
    return `<div class="picked-tray">${ids.map((id) => `<button type="button" class="picked-card" data-rm="product_ids" data-id="${esc(id)}">
      ${photoThumb(productPhoto(id), productName(id))}
      <span>${esc(productName(id))}</span>
    </button>`).join("")}</div>`;
  }
  function categoryFilterButtons(active) {
    const cats = state.catalog.categories || [];
    return `<div class="cat-filters">
      <button type="button" class="chip ${active ? "" : "on"}" data-cat="">Усі</button>
      ${cats.map((c) => `<button type="button" class="chip chip-media ${String(active) === String(c.category_id) ? "on" : ""}" data-cat="${esc(c.category_id)}">${c.photo_url ? `<img src="${esc(c.photo_url)}" alt="">` : ""}${esc(c.name || c.category_id)}</button>`).join("")}
    </div>`;
  }
  function picker(kind, locked, selected) {
    if (locked) return "";
    if (kind === "product_ids") {
      const items = productItems("", selected, "");
      const n = (state.catalog.products || []).length;
      return `<div class="product-picker" data-picker="product_ids" data-cat="" data-mode="all">
        <div class="picker-head">
          <p class="picker-label">Товари з Poster</p>
          <span class="muted" data-pick-count>${(selected || []).length ? `Обрано ${(selected || []).length}` : `${n} позицій`}</span>
        </div>
        ${pickedTray(selected)}
        <input data-search="product_ids" type="search" placeholder="Пошук: капучино, американо, лате…" autocomplete="off">
        ${categoryFilterButtons("")}
        <div class="picker-tools">
          <button type="button" class="chip ${(selected || []).length ? "" : "on"}" data-mode="all">Усі</button>
          <button type="button" class="chip" data-mode="picked">Лише обрані</button>
          <button type="button" class="chip" data-add-cat>Додати всю категорію</button>
          ${(selected || []).length ? `<button type="button" class="chip" data-clear-products>Очистити</button>` : ""}
        </div>
        <div class="catalog-scroll catalog catalog-list product-list">${productRows(kind, items, selected)}</div>
        <p class="hint">Тапни фото або назву, щоб додати. Enter додає перший збіг. Для «кількості покупок» порожній список означає будь-який чек.</p>
        <details class="manual-ids"><summary>Додати за ID</summary>${field("ID товарів", `<input data-manual="${kind}" placeholder="12, 45">`)}</details>
      </div>`;
    }
    if (kind === "category_ids") {
      const items = (state.catalog.categories || []).map((p) => ({ id: p.category_id, label: p.name || String(p.category_id), photo: p.photo_url || "" }));
      return `<p class="picker-label">Категорії</p>
        <input data-search="${kind}" placeholder="Пошук категорії">
        <div class="catalog-scroll catalog catalog-list">${items.map((item) => {
          const on = (selected || []).map(String).includes(String(item.id));
          return `<button type="button" class="prod-row ${on ? "on" : ""}" data-add="${kind}" data-id="${esc(item.id)}">
            <span class="prod-main">${photoThumb(item.photo, item.label)}<span class="prod-copy"><strong>${esc(item.label)}</strong></span></span>
            <span class="prod-act">${on ? "Обрано" : "Додати"}</span>
          </button>`;
        }).join("") || `<span class="muted">Категорій немає</span>`}</div>`;
    }
    if (kind === "spot_ids") {
      const items = (state.catalog.spots || []).map((p) => ({ id: p.spot_id, label: p.name || String(p.spot_id) }));
      return `<p class="picker-label">Кавʼярні</p>
        <div class="catalog-scroll catalog catalog-list">${catalogButtons(kind, items, selected)}</div>
        <p class="hint">Порожній список означає всі кавʼярні.</p>`;
    }
    return field("ID модифікацій / розмірів", `<input data-manual="${kind}" placeholder="через кому">`);
  }
  function modPicker(leaf, locked) {
    if (locked) return picker("mod_ids", true);
    const selected = new Set((leaf.product_ids || []).map(String));
    const mods = [];
    (state.catalog.products || []).forEach((p) => {
      if (!selected.size || !selected.has(String(p.product_id))) return;
      (p.modifications || []).forEach((m) => {
        const id = m.modificator_id || m.modification_id || m.id;
        if (!id) return;
        mods.push({ id, name: `${p.name || p.product_id}: ${m.modificator_name || m.name || id}` });
      });
    });
    const items = mods.slice(0, 80).map((m) => ({ id: m.id, label: m.name }));
    return `<p class="picker-label">Розміри / модифікації</p>
      ${items.length ? `<div class="catalog-scroll catalog catalog-list">${catalogButtons("mod_ids", items, leaf.mod_ids)}</div>` : `<p class="hint">Спочатку обери напої, тоді зʼявляться розміри.</p>`}
      ${field("ID модифікацій / розмірів", `<input data-manual="mod_ids" placeholder="через кому">`)}`;
  }

  function questSpots(q) {
    const out = new Set();
    const walk = (n) => {
      if (!n) return;
      (n.spot_ids || []).forEach((x) => out.add(String(x)));
      (n.items || []).forEach(walk);
    };
    walk((q.config || {}).conditions);
    return out;
  }

  function renderDash() {
    const box = document.getElementById("dash");
    if (!state.showDash) { box.classList.add("hidden"); return; }
    box.classList.remove("hidden");
    const quests = state.boot.quests || [];
    const by = {};
    quests.forEach((q) => { by[q.status] = (by[q.status] || 0) + 1; });
    const issued = quests.reduce((s, q) => s + Number(q.budget_spent || 0), 0);
    const completions = quests.reduce((s, q) => s + Number(q.completions_total || 0), 0);
    const d = state.dash || {};
    const suspicions = (state.boot.suspicions || []).slice(0, 8);
    const rank = (d.quests || []).slice(0, 5);
    box.innerHTML = `
      <div class="dash-head">
        <h2>Огляд</h2>
        <span class="badge">${canOwner() ? "Власник" : "Адмін"}</span>
      </div>
      <div class="dash-grid">
        <div class="stat"><span>Активні</span><strong>${by.active || 0}</strong></div>
        <div class="stat"><span>Заплановані</span><strong>${by.scheduled || 0}</strong></div>
        <div class="stat"><span>Чернетки</span><strong>${(by.draft || 0) + (by.testing || 0) + (by.pending_approval || 0)}</strong></div>
        <div class="stat"><span>Виконання</span><strong>${completions}</strong></div>
        <div class="stat"><span>Витрачено Крафтиків</span><strong>${issued}</strong></div>
        <div class="stat"><span>Оборот чеків</span><strong>${esc(d.unique_receipts_turnover_count ?? "—")}</strong></div>
        <div class="stat"><span>Нараховано всього</span><strong>${esc(d.kraftyky_issued_total ?? "—")}</strong></div>
        <div class="stat"><span>Усього квестів</span><strong>${quests.length}</strong></div>
      </div>
      ${rank.length ? `<p class="hint">Рейтинг: ${rank.map((x) => `${esc(x.title)} (${esc(x.conversion)})`).join(" · ")}</p>` : ""}
      ${suspicions.length ? `<p class="warn">Підозри на ручну перевірку: ${suspicions.length}. ${suspicions.map((s) => `#${esc(s.id)} ${esc(s.reason || s.kind || "")}`).join("; ")}</p>` : `<p class="muted">Підозрілих операцій немає.</p>`}
    `;
  }

  function fillSpotFilter() {
    const sel = document.getElementById("filter-spot");
    const cur = sel.value;
    sel.innerHTML = `<option value="">Усі кавʼярні</option>` + (state.catalog.spots || []).map((s) =>
      `<option value="${esc(s.spot_id)}">${esc(s.name || s.spot_id)}</option>`).join("");
    sel.value = cur;
  }

  function renderList() {
    const q = (document.getElementById("search").value || "").toLowerCase();
    const st = document.getElementById("filter-status").value;
    const cat = document.getElementById("filter-cat").value;
    const spot = document.getElementById("filter-spot").value;
    const from = document.getElementById("filter-date").value;
    const list = (state.boot.quests || []).filter((x) => {
      if (st && x.status !== st) return false;
      if (cat && (x.category || (x.config || {}).category) !== cat) return false;
      if (q && !(`${x.title} ${x.public_id}`.toLowerCase().includes(q))) return false;
      if (from && String(x.created_at || "").slice(0, 10) < from) return false;
      if (spot) {
        const spots = questSpots(x);
        if (spots.size && !spots.has(String(spot))) return false;
      }
      return true;
    });
    const countEl = document.getElementById("list-count");
    if (countEl) countEl.textContent = `${list.length} з ${(state.boot.quests || []).length}`;
    document.querySelectorAll("#quick-status [data-status]").forEach((btn) => {
      btn.classList.toggle("on", (btn.dataset.status || "") === st);
    });
    document.getElementById("quest-list").innerHTML = list.map((x) => {
      const budget = (x.config || {}).budget_uah;
      return `<div class="qitem ${state.current && state.current.id === x.id ? "active" : ""}" data-id="${x.id}">
        <strong>${esc(x.title || "Без назви")}</strong>
        <div class="muted">${esc(x.public_id)} · ${esc(CATEGORY[x.category] || x.category)}</div>
        <div class="qmeta">
          <span class="badge ${esc(x.status)}">${esc(STATUS[x.status] || x.status)}</span>
          <span class="badge">${esc(x.completions_total || 0)} вик.</span>
          <span class="badge">${esc(x.budget_spent || 0)}${budget ? " / " + esc(budget) : ""} Крафтиків</span>
        </div>
      </div>`;
    }).join("") || `<div class="empty"><p>Немає квестів за цими фільтрами</p><p class="muted">Скинь пошук або створи новий.</p></div>`;
    document.querySelectorAll(".qitem").forEach((el) => { el.onclick = () => openQuest(Number(el.dataset.id)); });
    const tpls = state.boot.templates || [];
    document.getElementById("template-list").innerHTML = tpls.map((t) =>
      `<div class="tpl" data-tid="${t.id}"><strong>${esc(t.name)}</strong>${t.builtin ? `<span class="muted">Шаблон ТЗ</span>` : ""}</div>`).join("") || `<p class="muted">Немає шаблонів</p>`;
    document.querySelectorAll(".tpl").forEach((el) => { el.onclick = () => createFromTemplate(Number(el.dataset.tid)); });
  }

  async function openQuest(id) {
    if (state.current && state.current.id !== id) {
      try { await save(); } catch (_) { collect(); }
    } else {
      collect();
    }
    state.current = (state.boot.quests || []).find((x) => x.id === id) || null;
    state.step = 0;
    state.stats = null;
    state.audit = [];
    state.lastSave = null;
    state.dirty = false;
    state.saveNote = "";
    localStorage.setItem("kraft_quest_id", String(id));
    document.body.classList.add("editing");
    renderList();
    renderEditor();
    if (window.matchMedia("(max-width: 899px)").matches) {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }

  function mechanicOptions(selected) {
    return MECHANICS.map(([v, l]) => `<option value="${v}" ${v === selected ? "selected" : ""}>${l}</option>`).join("");
  }
  function mechanicGrid(selected, locked) {
    return `<div class="mech-grid">${MECHANICS.map(([v, l, h]) =>
      `<button type="button" class="mech ${v === selected ? "on" : ""}" data-mech="${esc(v)}" ${locked ? "disabled" : ""}>
        <strong>${esc(l)}</strong><span>${esc(h)}</span>
      </button>`).join("")}</div>`;
  }
  function coffeeProductIds() {
    return (state.catalog.products || [])
      .filter((p) => /капуч|америк|латте|лате|еспрес|флет|раф|мокко|какао|кава/.test(normSearch(p.name)))
      .map((p) => String(p.product_id));
  }

  function renderLeaf(leaf, locked) {
    const type = leaf.type || "product_qty";
    const groups = leaf.groups && leaf.groups.length ? leaf.groups : [{ product_ids: [] }, { product_ids: [] }];
    const showProducts = PRODUCT_MECHANICS.has(type);
    const showSpots = ["unique_spots", "specific_spots", "receipt_count", "min_receipt_sum", "spend_sum", "product_qty"].includes(type) || type === "specific_spots";
    const hint = (MECHANICS.find((m) => m[0] === type) || [])[2] || "";
    const needGoods = ["product_qty", "drink_size"].includes(type) && !(leaf.product_ids || []).length && !(leaf.category_ids || []).length;
    return `<div class="cond-card">
      <div class="cond-head"><strong>${esc((MECHANICS.find((m) => m[0] === type) || [type, type])[1])}</strong>
        ${locked ? "" : `<button type="button" class="secondary" data-del-leaf>Прибрати</button>`}
      </div>
      <p class="hint">${esc(hint)}</p>
      ${locked ? "" : `<div class="recipe-row">
        <button type="button" class="chip" data-recipe="coffee">Кавові напої</button>
        <button type="button" class="chip" data-recipe="any">Будь-які покупки</button>
        <button type="button" class="chip" data-recipe="streak">3 дні поспіль</button>
      </div>`}
      <select data-cond="type" class="sr-only" ${locked ? "disabled" : ""}>${mechanicOptions(type)}</select>
      ${mechanicGrid(type, locked)}
      ${needGoods ? `<p class="warn">Обери конкретні товари: капучино, американо або цілу категорію.</p>` : ""}
      ${type === "combo" ? "" : field(type === "min_receipt_sum" || type === "spend_sum" ? "Сума, грн" : (type === "streak_days" ? "Днів" : "Ціль"), `<input data-cond="n" type="number" min="1" value="${esc(leafNumber(leaf))}" ${locked ? "disabled" : ""}>`)}
      ${["product_qty", "drink_size"].includes(type) ? field("Одиниці в чеках", `<select data-cond="count_mode" ${locked ? "disabled" : ""}>
        <option value="any_receipts" ${leaf.count_mode !== "same_receipt" ? "selected" : ""}>Можна в різних чеках</option>
        <option value="same_receipt" ${leaf.count_mode === "same_receipt" ? "selected" : ""}>Усі одиниці в одному чеку</option>
      </select>`) : ""}
      ${["min_receipt_sum", "spend_sum"].includes(type) ? field("Яку суму рахувати", `<select data-cond="sum_mode" ${locked ? "disabled" : ""}>
        <option value="cash" ${leaf.sum_mode !== "full" ? "selected" : ""}>Грошова оплата</option>
        <option value="full" ${leaf.sum_mode === "full" ? "selected" : ""}>Повна сума чека</option>
      </select>`) : ""}
      ${showProducts && type !== "combo" ? `${chips("product_ids", leaf.product_ids, locked)}${picker("product_ids", locked, leaf.product_ids)}
        ${chips("category_ids", leaf.category_ids, locked)}${picker("category_ids", locked, leaf.category_ids)}` : ""}
      ${locked && showProducts && type !== "combo" ? `<p class="hint">Обрані товари: ${esc((leaf.product_ids || []).map(productName).join(", ") || "будь-які")}</p>` : ""}
      ${type === "drink_size" ? `${chips("mod_ids", leaf.mod_ids, locked)}${modPicker(leaf, locked)}
        <p class="hint">Обери розмір із модифікацій Poster або введи ID вручну.</p>` : ""}
      ${type === "combo" ? groups.map((g, i) => `<div class="window-card" data-combo="${i}">
        <strong>Група ${i + 1}</strong>
        ${chips("product_ids", g.product_ids, locked)}${picker("product_ids", locked, g.product_ids)}
        ${chips("category_ids", g.category_ids, locked)}${picker("category_ids", locked, g.category_ids)}
      </div>`).join("") + (locked ? "" : `<button type="button" class="secondary" data-add-combo>Додати групу комбо</button>`) : ""}
      ${showSpots || type === "specific_spots" ? `${chips("spot_ids", leaf.spot_ids, locked)}${picker("spot_ids", locked, leaf.spot_ids)}` : ""}
    </div>`;
  }

  function renderGroup(node, locked, path) {
    const items = node.items || [];
    return `<div class="group" data-path="${esc(path)}">
      <div class="group-bar">
        <strong>Група</strong>
        <select data-group-op ${locked ? "disabled" : ""}>
          <option value="and" ${(node.op || "and") === "and" ? "selected" : ""}>Усі умови (І)</option>
          <option value="or" ${node.op === "or" ? "selected" : ""}>Будь-яка умова (АБО)</option>
        </select>
        ${locked ? "" : `<button type="button" class="secondary" data-add-leaf>Додати умову</button>
          <button type="button" class="secondary" data-add-group>Додати вкладену групу</button>
          ${path === "root" ? "" : `<button type="button" class="secondary" data-del-group>Прибрати групу</button>`}`}
      </div>
      ${items.map((it) => isGroup(it) ? renderGroup(it, locked, path + ".g") : renderLeaf(it, locked)).join("") || `<p class="muted">Додай умову</p>`}
    </div>`;
  }

  function collectLeaf(card) {
    const type = card.querySelector('[data-cond="type"]').value;
    const nEl = card.querySelector('[data-cond="n"]');
    const n = nEl ? Number(nEl.value || 1) : 1;
    const leaf = {
      type,
      product_ids: [...card.querySelectorAll(':scope > .chips [data-rm="product_ids"]')].map((el) => el.dataset.id),
      category_ids: [...card.querySelectorAll(':scope > .chips [data-rm="category_ids"]')].map((el) => el.dataset.id),
      mod_ids: [...card.querySelectorAll(':scope > .chips [data-rm="mod_ids"]')].map((el) => el.dataset.id),
      spot_ids: [...card.querySelectorAll(':scope > .chips [data-rm="spot_ids"]')].map((el) => el.dataset.id),
    };
    const mode = card.querySelector('[data-cond="count_mode"]');
    if (mode) leaf.count_mode = mode.value;
    const sm = card.querySelector('[data-cond="sum_mode"]');
    if (sm) leaf.sum_mode = sm.value;
    if (["product_qty", "drink_size"].includes(type)) leaf.qty = n;
    else if (["min_receipt_sum", "spend_sum"].includes(type)) leaf.amount = n;
    else if (type === "streak_days") leaf.days = n;
    else leaf.count = n;
    if (type === "combo") {
      leaf.groups = [...card.querySelectorAll("[data-combo]")].map((g) => ({
        product_ids: [...new Set([...g.querySelectorAll('[data-chips="product_ids"] [data-rm="product_ids"]')].map((el) => el.dataset.id))],
        category_ids: [...new Set([...g.querySelectorAll('[data-chips="category_ids"] [data-rm="category_ids"]')].map((el) => el.dataset.id))],
      }));
    }
    const man = card.querySelector('[data-manual="mod_ids"]');
    if (man && man.value) leaf.mod_ids = [...new Set([...(leaf.mod_ids || []), ...ids(man.value)])];
    [...card.querySelectorAll(':scope > .product-picker [data-manual="product_ids"]')].forEach((inp) => {
      if (inp.value) leaf.product_ids = [...new Set([...(leaf.product_ids || []), ...ids(inp.value)])];
    });
    return leaf;
  }

  function collectGroup(el) {
    const op = (el.querySelector(":scope > .group-bar [data-group-op]") || {}).value || "and";
    const items = [];
    [...el.children].forEach((ch) => {
      if (ch.classList.contains("cond-card")) items.push(collectLeaf(ch));
      if (ch.classList.contains("group")) items.push(collectGroup(ch));
    });
    return { op, items };
  }

  function filterValueField(leaf, locked) {
    const t = leaf.type;
    if (t === "all" || t === "no_purchases") return "";
    if (t === "gender") return field("Стать", `<select data-f="value" ${locked ? "disabled" : ""}>
      <option value="male" ${leaf.value === "male" ? "selected" : ""}>Чоловіча</option>
      <option value="female" ${leaf.value === "female" ? "selected" : ""}>Жіноча</option>
    </select>`, "Невідома стать не підставляється.");
    if (t === "birthday_month") return field("Місяць", `<input data-f="value" type="number" min="1" max="12" value="${esc(leaf.value || 1)}" ${locked ? "disabled" : ""}>`);
    if (t === "registered_from" || t === "registered_to") return field("Дата", `<input data-f="value" type="date" value="${esc(String(leaf.value || leaf.date || "").slice(0, 10))}" ${locked ? "disabled" : ""}>`);
    if (t === "visited_spot" || t === "not_visited_spot") {
      const spots = leaf.spot_ids || (leaf.value ? [leaf.value] : []);
      return `${chips("spot_ids", spots, locked)}${picker("spot_ids", locked, spots)}`;
    }
    if (t === "bought_product") return `${chips("product_ids", leaf.product_ids || [], locked)}${picker("product_ids", locked, leaf.product_ids)}`;
    if (t === "quest_completed") return field("ID квесту", `<input data-f="quest_id" value="${esc(leaf.quest_id || leaf.value || "")}" ${locked ? "disabled" : ""}>`);
    if (t === "manual_ids") return field("Telegram ID клієнтів", `<input data-f="user_ids" value="${esc((leaf.user_ids || []).join(","))}" ${locked ? "disabled" : ""}>`);
    if (t === "last_purchase_before_days" || t === "last_purchase_after_days") {
      return field("Днів", `<input data-f="days" type="number" value="${esc(leaf.days ?? leaf.value ?? 30)}" ${locked ? "disabled" : ""}>`);
    }
    return field("Значення", `<input data-f="value" value="${esc(leaf.value ?? "")}" ${locked ? "disabled" : ""}>`);
  }

  function renderFilter(leaf, locked) {
    const t = leaf.type || "all";
    return `<div class="filter-card">
      <div class="cond-head"><strong>Фільтр</strong>${locked ? "" : `<button type="button" class="secondary" data-del-filter>Прибрати</button>`}</div>
      ${field("Тип", `<select data-f="type" ${locked ? "disabled" : ""}>${FILTERS.map(([v, l]) => `<option value="${v}" ${v === t ? "selected" : ""}>${l}</option>`).join("")}</select>`)}
      <label class="check"><input type="checkbox" data-f="exclude" ${leaf.exclude ? "checked" : ""} ${locked ? "disabled" : ""}> Виключити тих, хто підходить</label>
      ${filterValueField(leaf, locked)}
    </div>`;
  }

  function collectFilter(card) {
    const type = card.querySelector('[data-f="type"]').value;
    const leaf = { type, exclude: card.querySelector('[data-f="exclude"]').checked };
    const val = card.querySelector('[data-f="value"]');
    if (val) leaf.value = val.type === "number" ? Number(val.value || 0) : val.value;
    const days = card.querySelector('[data-f="days"]');
    if (days) leaf.days = Number(days.value || 0);
    const qid = card.querySelector('[data-f="quest_id"]');
    if (qid) leaf.quest_id = Number(qid.value || 0);
    const uids = card.querySelector('[data-f="user_ids"]');
    if (uids) leaf.user_ids = ids(uids.value).map(Number);
    const spots = [...card.querySelectorAll('[data-rm="spot_ids"]')].map((el) => el.dataset.id);
    if (spots.length) leaf.spot_ids = spots;
    const pids = [...card.querySelectorAll('[data-chips="product_ids"] [data-rm="product_ids"]')].map((el) => el.dataset.id);
    const man = card.querySelector('[data-manual="product_ids"]');
    if (man && man.value) pids.push(...ids(man.value));
    if (pids.length) leaf.product_ids = [...new Set(pids)];
    return leaf;
  }

  function renderWindowList(windows, locked) {
    const list = windows && windows.length ? windows : [{ start: "08:00", end: "10:00" }];
    return list.map((w, i) => `<div class="window-card" data-win="${i}">
      <div class="row">
        ${field("З (включно)", `<input data-w="start" value="${esc(w.start || "08:00")}" ${locked ? "disabled" : ""}>`)}
        ${field("До (виключно)", `<input data-w="end" value="${esc(w.end || "10:00")}" ${locked ? "disabled" : ""}>`)}
      </div>
      ${locked ? "" : `<button type="button" class="secondary" data-del-win>Прибрати вікно</button>`}
    </div>`).join("");
  }

  function rewardText(c) {
    const r = c.reward || {};
    return r.type === "percent" ? `${r.percent || 0}% Крафтиків` : `${r.amount || 0} Крафтиків`;
  }

  function describeTree(node) {
    if (!node) return "";
    if (isGroup(node)) {
      const join = node.op === "or" ? " АБО " : " І ";
      return `(${(node.items || []).map(describeTree).filter(Boolean).join(join)})`;
    }
    const name = (MECHANICS.find((m) => m[0] === node.type) || [node.type, node.type])[1];
    const goods = [...(node.product_ids || []).map(productName), ...(node.category_ids || []).map(catName)].filter(Boolean);
    return `${name}: ${leafNumber(node)}${goods.length ? " · " + goods.join(", ") : ""}`;
  }

  function renderEditor(opts = {}) {
    const q = state.current;
    const ed = document.getElementById("editor");
    const snap = opts.keepUi ? captureEditorUi() : null;
    if (!q) {
      ed.innerHTML = `<div class="empty-state"><p>Обери квест зі списку або створи новий.</p><p class="muted">Чернетки зберігаються автоматично.</p></div>`;
      return;
    }
    const c = cfg();
    const locked = isLive();
    const owner = canOwner();
    const liveNote = locked
      ? `<p class="live-note">Опублікований квест: назву, опис, зображення і правила можна змінювати завжди. Умови фіксовані. Винагороду, бюджет, графік і розширення аудиторії змінює власник. Для іншої механіки — дублюй квест.</p>`
      : "";
    let body = "";
    if (state.step === 0) {
      body = `
        ${field("Назва", `<input data-k="title" value="${esc(c.title || "")}">`)}
        <div class="row">
          ${field("Емодзі", `<input data-k="emoji" value="${esc(c.emoji || "☕")}">`)}
          ${field("Пріоритет у Mini App", `<input data-k="sort_priority" type="number" value="${esc(c.sort_priority || 100)}">`, "Менше число — вище в списку")}
        </div>
        ${field("Зображення картки", `<input id="img-file" type="file" accept="image/jpeg,image/png,image/webp">`)}
        ${c.image_path ? `<img class="img-preview" src="${esc(c.image_path)}" alt=""><button type="button" class="secondary" id="btn-img-clear">Прибрати зображення</button>` : `<p class="hint">Можна лишити емодзі або завантажити JPG/PNG/WEBP до 2.5 МБ.</p>`}
        ${field("Короткий опис", `<input data-k="short_description" value="${esc(c.short_description || "")}">`)}
        ${field("Тип", `<select data-k="category" ${locked ? "disabled" : ""}><option value="quest">Квест</option><option value="promo">Товарна акція</option><option value="personal">Персональна</option></select>`)}
        ${field("Участь", `<select data-k="participation_mode" ${locked ? "disabled" : ""}><option value="auto">Автоматична</option><option value="manual">Ручна активація клієнтом</option></select>`)}
        ${field("Внутрішня примітка", `<textarea data-k="internal_note">${esc(c.internal_note || "")}</textarea>`, "Клієнт примітку не бачить")}
        <label class="check"><input type="checkbox" id="rules-auto" ${c.rules_manual ? "" : "checked"}> Оновлювати правила автоматично</label>
        ${field("Правила", `<textarea data-k="rules_text" data-orig="${esc(c.rules_text || "")}">${esc(c.rules_text || "")}</textarea>`, "Текст формується з умов. Редагування тексту не змінює механіку; якщо немає слова «Крафтики», публікацію буде зупинено.")}
      `;
    } else if (state.step === 1) {
      body = `<p class="hint">Обери конкретні товари з Poster за назвою: капучино, американо, десерт. Пошук і категорії нижче. Для «лате АБО капучино» додай вкладену групу АБО.</p>
        ${renderGroup(treeOf(c), locked, "root")}`;
    } else if (state.step === 2) {
      const r = c.reward || {};
      const d = c.discounts || {};
      body = `
        ${field("Тип", `<select id="rew-type" ${locked && !owner ? "disabled" : ""}><option value="fixed" ${r.type !== "percent" ? "selected" : ""}>Фіксована</option><option value="percent" ${r.type === "percent" ? "selected" : ""}>Відсоток</option></select>`)}
        <div id="rew-fixed">${field("Кількість Крафтиків", `<input id="rew-amt" type="number" value="${esc(r.amount ?? 10)}" ${locked && !owner ? "disabled" : ""}>`)}</div>
        <div id="rew-percent">
          ${field("Відсоток", `<input id="rew-pct" type="number" value="${esc(r.percent ?? 5)}" ${locked && !owner ? "disabled" : ""}>`)}
          ${field("База відсотка", `<select id="rew-scope" ${locked && !owner ? "disabled" : ""}><option value="matching" ${r.percent_scope !== "receipt" ? "selected" : ""}>Відповідні товари</option><option value="receipt" ${r.percent_scope === "receipt" ? "selected" : ""}>Увесь чек</option></select>`)}
        </div>
        ${field("Сума для грошових умов", `<select data-k="sum_mode" ${locked ? "disabled" : ""}><option value="cash" ${c.sum_mode !== "full" ? "selected" : ""}>Грошова оплата без Крафтиків</option><option value="full" ${c.sum_mode === "full" ? "selected" : ""}>Повна сума чека</option></select>`)}
        <label class="check"><input type="checkbox" id="disc-promo" ${d.allow_promo_items !== false ? "checked" : ""} ${locked ? "disabled" : ""}> Враховувати акційні товари</label>
        ${field("Дозволені типи знижок", `<input id="disc-types" value="${esc((d.allowed_types || []).join(", "))}" placeholder="порожньо = усі, або military, promo" ${locked ? "disabled" : ""}>`, "Можна дозволити або заборонити військову знижку.")}
      `;
    } else if (state.step === 3) {
      const pl = c.period_limits || {};
      body = `
        ${field("Повторюваність", `<select data-k="repeat_mode" ${locked ? "disabled" : ""}>
          <option value="once">Разовий</option><option value="unlimited">Необмежений</option>
          <option value="daily">Щоденний</option><option value="weekly">Щотижневий</option>
          <option value="monthly">Щомісячний</option><option value="capped">Встановлений ліміт</option>
        </select>`)}
        <div id="repeat-cap-wrap">${field("Ліміт виконань клієнтом", `<input data-k="repeat_cap" type="number" value="${esc(c.repeat_cap || 1)}" ${locked ? "disabled" : ""}>`)}</div>
        ${field("Режим одиниць", `<select data-k="unit_mode" ${locked ? "disabled" : ""}><option value="once_per_receipt">Раз за чек</option><option value="per_unit_or_cycle">За одиницю / цикл</option></select>`)}
        <label class="check"><input type="checkbox" id="carry" ${c.carry_progress !== false ? "checked" : ""} ${locked ? "disabled" : ""}> Зберігати залишок прогресу в багаторазових квестах</label>
        <label class="check"><input type="checkbox" id="period-carry" ${c.period_progress_carry !== false ? "checked" : ""} ${locked ? "disabled" : ""}> Переносити незавершений прогрес на новий період</label>
        ${field("Бюджет Крафтиків", `<input data-k="budget_uah" type="number" value="${c.budget_uah ?? ""}" ${locked && !owner ? "disabled" : ""}>`)}
        ${field("Ліміт виконань усім", `<input data-k="global_completions_limit" type="number" value="${c.global_completions_limit ?? ""}" ${locked && !owner ? "disabled" : ""}>`)}
        ${field("Макс. Крафтиків клієнту", `<input data-k="per_user_reward_cap" type="number" value="${c.per_user_reward_cap ?? ""}" ${locked ? "disabled" : ""}>`)}
        <div class="row row-4">
          ${field("Ліміт на день", `<input id="pl-day" type="number" value="${esc(pl.day || "")}" ${locked ? "disabled" : ""}>`)}
          ${field("Ліміт на тиждень", `<input id="pl-week" type="number" value="${esc(pl.week || pl.weekly || "")}" ${locked ? "disabled" : ""}>`)}
          ${field("Ліміт на місяць", `<input id="pl-month" type="number" value="${esc(pl.month || pl.monthly || "")}" ${locked ? "disabled" : ""}>`)}
          ${field("Загальний періодний ліміт", `<input id="pl-total" type="number" value="${esc(pl.total || "")}" ${locked ? "disabled" : ""}>`)}
        </div>
      `;
    } else if (state.step === 4) {
      const s = c.schedule || {};
      const days = new Set((s.weekdays || [0, 1, 2, 3, 4, 5, 6]).map(Number));
      const dh = s.day_hours || {};
      body = `
        ${field("Старт", `<input id="sch-start" type="datetime-local" value="${esc(toLocal(s.starts_at))}" ${locked && !owner ? "disabled" : ""}>`, "Порожньо = одразу після публікації. Час Europe/Kyiv")}
        ${field("Завершення", `<input id="sch-end" type="datetime-local" value="${esc(toLocal(s.ends_at))}" ${locked && !owner ? "disabled" : ""}>`, "Порожньо = безстроково. Кінець виключний")}
        ${field("Цілодобово", `<select id="sch-all" ${locked && !owner ? "disabled" : ""}><option value="1" ${s.all_day !== false ? "selected" : ""}>Так</option><option value="0" ${s.all_day === false ? "selected" : ""}>Ні</option></select>`)}
        <div id="sch-windows">${renderWindowList(s.windows, locked && !owner)}</div>
        ${locked && !owner ? "" : `<button type="button" class="secondary" id="btn-add-win">Додати інтервал</button>`}
        ${field("Показувати до старту", `<select id="sch-show" ${locked && !owner ? "disabled" : ""}><option value="1" ${s.show_before_start !== false ? "selected" : ""}>Так</option><option value="0" ${s.show_before_start === false ? "selected" : ""}>Ні</option></select>`)}
        ${field("Персональний термін, днів", `<input id="sch-pd" type="number" value="${esc(s.personal_days || "")}" ${locked && !owner ? "disabled" : ""}>`)}
        <label>Дні тижня</label>
        <div class="days">
          <button type="button" class="secondary" data-days="all">Усі</button>
          <button type="button" class="secondary" data-days="weekdays">Будні</button>
          <button type="button" class="secondary" data-days="weekend">Вихідні</button>
        </div>
        <div class="days">${WEEKDAYS.map((name, i) => `<label><input type="checkbox" data-day="${i}" ${days.has(i) ? "checked" : ""} ${locked && !owner ? "disabled" : ""}> ${name}</label>`).join("")}</div>
        <label class="check"><input type="checkbox" id="sch-perday" ${Object.keys(dh).length ? "checked" : ""} ${locked && !owner ? "disabled" : ""}> Окремі години для днів</label>
        <div id="day-hours">${WEEKDAYS.map((name, i) => {
          const spec = dh[String(i)] || {};
          const win = (spec.windows || [])[0] || {};
          return `<div class="window-card" data-dh="${i}">
            <strong>${name}</strong>
            <div class="row">
              ${field("З", `<input data-dh-start value="${esc(win.start || "08:00")}" ${locked && !owner ? "disabled" : ""}>`)}
              ${field("До", `<input data-dh-end value="${esc(win.end || "10:00")}" ${locked && !owner ? "disabled" : ""}>`)}
            </div>
          </div>`;
        }).join("")}</div>
      `;
    } else if (state.step === 5) {
      const a = c.audience || {};
      const filters = a.filters || { op: "and", items: [{ type: "all" }] };
      const audLocked = locked && !owner;
      const segs = state.boot.segments || [];
      body = `
        ${field("Режим", `<select id="aud-mode" ${audLocked ? "disabled" : ""}><option value="dynamic" ${a.mode !== "snapshot" ? "selected" : ""}>Динамічна</option><option value="snapshot" ${a.mode === "snapshot" ? "selected" : ""}>Знімок на старті</option></select>`)}
        ${field("Додавати нових після запуску", `<select id="aud-new" ${audLocked ? "disabled" : ""}><option value="1" ${a.include_new_after_start !== false ? "selected" : ""}>Так</option><option value="0" ${a.include_new_after_start === false ? "selected" : ""}>Ні</option></select>`)}
        ${field("Поєднувати фільтри", `<select id="aud-op" ${audLocked ? "disabled" : ""}><option value="and" ${(filters.op || "and") === "and" ? "selected" : ""}>Усі (І)</option><option value="or" ${filters.op === "or" ? "selected" : ""}>Будь-який (АБО)</option></select>`)}
        <div id="aud-filters">${(filters.items || [{ type: "all" }]).map((lf) => renderFilter(lf, audLocked)).join("")}</div>
        ${audLocked ? "" : `<button type="button" class="secondary" id="btn-add-filter">Додати фільтр</button>`}
        ${field("Виключити клієнтів (Telegram ID)", `<input id="aud-ex" value="${esc((a.exclude_user_ids || []).join(","))}" ${audLocked ? "disabled" : ""}>`)}
        <label class="check"><input type="checkbox" id="aud-staff" ${a.allow_staff ? "checked" : ""} ${audLocked ? "disabled" : ""}> Дозволити працівників</label>
        <label class="check"><input type="checkbox" id="aud-test" ${a.include_test ? "checked" : ""} ${audLocked ? "disabled" : ""}> Включити тестові акаунти</label>
        ${field("Збережений сегмент", `<select id="aud-seg"><option value="">Застосувати сегмент</option>${segs.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("")}</select>`)}
        ${audLocked ? "" : `<button type="button" class="secondary" id="btn-save-seg">Зберегти поточні фільтри як сегмент</button>`}
        <p class="hint">Перед запуском покажемо кількість і список клієнтів без телефонів. Невідомий вік/стать не вгадуємо.</p>
        <button type="button" class="secondary" id="btn-aud-preview">Порахувати аудиторію</button>
        <div id="aud-preview"></div>
      `;
    } else if (state.step === 6) {
      const others = (state.boot.quests || []).filter((x) => x.id !== q.id);
      const picked = new Set(((c.compatibility || {}).incompatible_quest_ids || []).map(Number));
      body = `
        <p class="hint">Несумісні квести на одному чеку: лишається більша винагорода. Рівність — менший ID.</p>
        <div class="pick-list">${others.map((x) => `<button type="button" class="${picked.has(x.id) ? "on" : ""}" data-inc="${x.id}" ${locked ? "disabled" : ""}>${esc(x.public_id)} ${esc(x.title)}</button>`).join("") || `<span class="muted">Інших квестів ще немає</span>`}</div>
        ${field("Мін. пауза між чеками, хв", `<input id="anti-gap" type="number" value="${esc((c.antifraud || {}).min_gap_minutes || "")}" ${locked ? "disabled" : ""}>`)}
        ${field("Макс. чеків на день", `<input id="anti-max" type="number" value="${esc((c.antifraud || {}).max_receipts_per_day || "")}" ${locked ? "disabled" : ""}>`)}
        <label class="check"><input type="checkbox" id="ab-on" ${(c.ab_test || {}).enabled ? "checked" : ""} ${locked ? "disabled" : ""}> Контрольна група A/B</label>
        ${field("Частка контрольної групи, %", `<input id="ab-pct" type="number" value="${esc((c.ab_test || {}).control_percent || 50)}" ${locked ? "disabled" : ""}>`)}
      `;
    } else if (state.step === 7) {
      const n = c.notifications || {};
      const texts = n.texts || DEFAULT_TEXTS;
      body = Object.keys(NOTIFY).map((k) => `
        <div class="cond-card">
          ${field(NOTIFY[k], `<select data-n="${k}" ${locked && !owner ? "disabled" : ""}><option value="1" ${n[k] !== false ? "selected" : ""}>Увімкнено</option><option value="0" ${n[k] === false ? "selected" : ""}>Вимкнено</option></select>`)}
          ${field("Текст", `<textarea data-nt="${k}" ${locked && !owner ? "disabled" : ""}>${esc(texts[k] || DEFAULT_TEXTS[k])}</textarea>`, "Змінні: {name} {title} {reward} {ends_at}")}
        </div>`).join("")
        + field("Нагадування за, годин", `<input id="n-hours" type="number" value="${esc(n.ending_soon_hours || 24)}" ${locked && !owner ? "disabled" : ""}>`)
        + `<p class="hint">Маркетинг: ${esc((state.boot.settings || {}).notify_window_start || "09:00")}–${esc((state.boot.settings || {}).notify_window_end || "20:00")}, ліміт ${esc((state.boot.settings || {}).notify_daily_limit || "2")} на день. Винагорода — службова, одразу. Зміна текстів після запуску — лише власник.</p>`;
    } else {
      const st = state.stats;
      const save = state.lastSave || {};
      const aud = save.audience || [];
      const pay = save.payout || {};
      body = `<div class="preview">
        ${c.image_path ? `<img src="${esc(c.image_path)}" alt="">` : ""}
        <div class="reward">${esc(c.emoji || "☕")} ${esc(rewardText(c))}</div>
        <h2>${esc(c.title || "Квест")}</h2>
        <p class="muted">${esc(c.short_description || "")}</p>
        <p>${esc(c.rules_text || "")}</p>
        <p>Умови: ${esc(describeTree(treeOf(c)))}</p>
        ${(() => {
          const goods = [];
          const walk = (n) => { if (!n) return; (n.product_ids || []).forEach((id) => goods.push(id)); (n.items || []).forEach(walk); (n.groups || []).forEach(walk); };
          walk(treeOf(c));
          const uniq = [...new Set(goods.map(String))];
          return uniq.length ? `<div class="preview-goods">${uniq.map((id) => `<span class="picked-card static">${photoThumb(productPhoto(id), productName(id))}<span>${esc(productName(id))}</span></span>`).join("")}</div>` : "";
        })()}
      </div>
      <p class="muted">Внутрішня примітка клієнту не показується.</p>
      ${(save.errors || []).length ? `<p class="warn">${save.errors.map(esc).join("<br>")}</p>` : `<p class="ok">Перевірка пройдена або ще не запускалась — збережи квест.</p>`}
      <div class="stats">
        <div class="stat"><span class="muted">Аудиторія</span><strong>${esc(save.audience_size ?? "—")}</strong></div>
        <div class="stat"><span class="muted">Оцінка нарахувань</span><strong>${esc(pay.estimate_uah ?? "—")}</strong></div>
        <div class="stat"><span class="muted">Бюджет</span><strong>${esc(pay.unlimited_or_unknown ? "необмежений / невизначений" : (pay.budget_uah ?? "не задано"))}</strong></div>
      </div>
      ${aud.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>ID</th><th>Імʼя</th></tr></thead><tbody>
        ${aud.map((u) => `<tr><td>${esc(u.user_id)}</td><td>${esc(u.name)}</td></tr>`).join("")}
      </tbody></table></div>` : ""}
      <button type="button" class="secondary" id="btn-stats">Оновити статистику</button>
      ${st ? `<div class="stats">${METRICS.map(([k, l]) => `<div class="stat"><span class="muted">${l}</span><strong>${esc(typeof st[k] === "object" ? JSON.stringify(st[k]) : st[k])}</strong></div>`).join("")}
        <div class="stat"><span class="muted">Цільові товари</span><strong>${esc((st.target_products || {}).qty)} / ${esc((st.target_products || {}).sum)}</strong></div>
        <div class="stat"><span class="muted">Кавʼярні</span><strong>${esc(JSON.stringify(st.by_spot || {}))}</strong></div>
      </div>
      <div class="table-wrap"><table class="table"><thead><tr><th>Клієнт</th><th>Виконання</th><th>Крафтики</th><th>Останній чек</th><th></th></tr></thead>
      <tbody>${(st.participants || []).map((p) => `<tr>
        <td>${esc(p.user_id)}</td><td>${esc(p.completions || 0)}</td><td>${esc(p.reward_sum || 0)}</td>
        <td>${esc(p.last_receipt_at || "—")}</td>
        <td><button type="button" class="secondary" data-part="${esc(p.user_id)}">Картка</button></td>
      </tr>`).join("") || `<tr><td colspan="5" class="muted">Учасників ще немає</td></tr>`}</tbody></table></div>
      <div id="part-card" class="muted"></div>` : ""}
      ${canFinance() ? `<button type="button" class="secondary" id="btn-csv">Експорт CSV</button>` : `<p class="muted">Фінансова аналітика доступна власникам і уповноваженим адмінам.</p>`}
      <h2 class="section-title">Привʼязати чек / коригування</h2>
      <div class="row">
        ${field("ID чека Poster", `<input id="bind-tx">`)}
        ${field("Клієнт Telegram ID", `<input id="bind-uid">`)}
      </div>
      <button type="button" class="secondary" id="btn-bind">Привʼязати чек</button>
      <div class="row">
        ${field("Клієнт для коригування", `<input id="adj-uid">`)}
        ${field("Сума Крафтиків", `<input id="adj-rew" type="number">`)}
      </div>
      ${field("Причина (обовʼязково)", `<input id="adj-reason">`)}
      <button type="button" class="secondary" id="btn-adj">Застосувати коригування</button>
      <h2 class="section-title">Журнал змін</h2>
      <button type="button" class="secondary" id="btn-audit">Показати історію</button>
      <div id="audit-box">${(state.audit || []).map((a) => `<p class="muted">${esc(a.created_at)} · ${esc(a.action)} · ${esc(a.actor_user_id || "")} ${esc(a.reason || "")}</p>`).join("")}</div>
    `;
    }

    ed.innerHTML = `
      <div class="editor-head">
        <button type="button" class="secondary back-list" id="btn-back-list">До списку</button>
        <div class="steps">${STEPS.map((s, i) => `<button type="button" class="${i === state.step ? "on" : ""}" data-step="${i}" aria-label="${esc(s)}"><span class="step-num">${i + 1}</span><span class="step-name">${esc(s)}</span></button>`).join("")}</div>
        <div class="step-progress" aria-hidden="true"><span style="width:${((state.step + 1) / STEPS.length) * 100}%"></span></div>
        <p class="step-caption">Крок ${state.step + 1} з ${STEPS.length}: ${esc(STEPS[state.step])}</p>
        <div class="editor-meta">
          <span class="badge">${esc(q.public_id)}</span>
          <span class="badge ${esc(q.status)}">${esc(STATUS[q.status] || q.status)}</span>
          <span class="badge">v${esc(q.version || 1)}</span>
          <span class="save-status ${state.dirty ? "dirty" : (state.saveNote ? "ok" : "")}" id="save-status">${esc(state.dirty ? "Є незбережені зміни" : (state.saveNote || "Чернетка зберігається автоматично"))}</span>
        </div>
      </div>
      ${liveNote}
      ${body}
      <div class="step-nav">
        <button type="button" class="secondary" id="btn-prev" ${state.step === 0 ? "disabled" : ""}>Назад</button>
        <button type="button" id="btn-next">${state.step === STEPS.length - 1 ? "Перевірити" : "Далі"}</button>
      </div>
      <div class="editor-foot">
        <div class="actions">
          <button type="button" id="btn-save">Зберегти</button>
          ${owner ? `<button type="button" id="btn-pub">Опублікувати</button>` : `<button type="button" class="secondary" id="btn-submit">На погодження</button>`}
        </div>
        <details class="more-actions">
          <summary>Ще дії</summary>
          <div class="more-grid">
            <button type="button" class="secondary" id="btn-dup">Дублювати</button>
            <button type="button" class="secondary" id="btn-tpl">Як шаблон</button>
            <button type="button" class="secondary" id="btn-test">Тест</button>
            ${owner ? `<button type="button" class="secondary" id="btn-submit">На погодження</button>` : ""}
            ${q.status === "draft" ? `<button type="button" class="secondary" id="btn-del">Видалити чернетку</button>` : ""}
            ${owner ? `<select id="pause-extend"><option value="1">Пауза: продовжити термін</option><option value="0">Пауза: лишити дату</option></select>
              <button type="button" class="secondary" id="btn-pause">Пауза</button>
              <button type="button" class="secondary" id="btn-resume">Відновити</button>
              <button type="button" class="secondary" id="btn-extend">Продовжити термін</button>
              <button type="button" class="secondary" id="btn-budget">Збільшити бюджет</button>
              <button type="button" class="secondary" id="btn-end">Завершити</button>
              <button type="button" class="secondary" id="btn-arch">Архів</button>` : `<span class="warn">Публікує і змінює активний квест лише Олександр або Роксолана. Адмін готує чернетку.</span>`}
          </div>
        </details>
        <pre id="msg" class="muted"></pre>
      </div>
    `;
    bindEditor();
    ed.querySelectorAll("[data-k]").forEach((el) => {
      const k = el.dataset.k;
      if (c[k] != null && el.tagName === "SELECT") el.value = String(c[k]);
    });
    syncConditionalFields();
    const onStep = ed.querySelector(".steps button.on");
    if (onStep) onStep.scrollIntoView({ inline: "center", block: "nearest", behavior: "auto" });
    if (snap) restoreEditorUi(snap);
    else if (!opts.keepUi) {
      const title = ed.querySelector('[data-k="title"]');
      if (state.focusTitle && title) {
        title.focus();
        title.select();
        state.focusTitle = false;
      } else if (!opts.keepScroll) {
        window.scrollTo({ top: 0, behavior: "auto" });
      }
    }
  }

  function syncConditionalFields() {
    const rew = document.getElementById("rew-type");
    if (rew) {
      const percent = rew.value === "percent";
      document.getElementById("rew-fixed")?.classList.toggle("hidden", percent);
      document.getElementById("rew-percent")?.classList.toggle("hidden", !percent);
    }
    const repeat = document.querySelector('[data-k="repeat_mode"]');
    const cap = document.getElementById("repeat-cap-wrap");
    if (repeat && cap) cap.classList.toggle("hidden", repeat.value !== "capped");
    const allDay = document.getElementById("sch-all");
    if (allDay) {
      const hide = allDay.value === "1";
      document.getElementById("sch-windows")?.classList.toggle("hidden", hide);
      document.getElementById("btn-add-win")?.classList.toggle("hidden", hide);
    }
    const per = document.getElementById("sch-perday");
    const hours = document.getElementById("day-hours");
    if (per && hours) hours.classList.toggle("hidden", !per.checked);
    const auto = document.getElementById("rules-auto");
    const rules = document.querySelector('[data-k="rules_text"]');
    if (auto && rules) rules.closest(".field")?.classList.toggle("hidden", auto.checked);
  }

  function bindEditor() {
    const ed = document.getElementById("editor");
    ed.querySelectorAll("[data-step]").forEach((b) => b.onclick = () => { collect(); state.step = Number(b.dataset.step); renderEditor(); });
    document.getElementById("btn-prev").onclick = () => { collect(); state.step = Math.max(0, state.step - 1); renderEditor(); };
    document.getElementById("btn-next").onclick = async () => {
      collect();
      if (state.step < STEPS.length - 1) { state.step += 1; renderEditor(); return; }
      await save({ preview: true });
      renderEditor();
    };
    ed.querySelectorAll("input, select, textarea").forEach((el) => {
      el.addEventListener("input", markDirty);
      el.addEventListener("change", markDirty);
    });
    ["rew-type", "sch-all", "sch-perday", "rules-auto"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("change", () => { collect(); syncConditionalFields(); });
    });
    const repeat = document.querySelector('[data-k="repeat_mode"]');
    if (repeat) repeat.addEventListener("change", () => { collect(); syncConditionalFields(); });
    const audPrev = document.getElementById("btn-aud-preview");
    if (audPrev) audPrev.onclick = async () => {
      try {
        const res = await save({ preview: true });
        const box = document.getElementById("aud-preview");
        const list = (res.audience || []).slice(0, 30);
        if (box) box.innerHTML = `<p>Аудиторія: <strong>${esc(res.audience_size)}</strong></p>` +
          (list.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>ID</th><th>Імʼя</th></tr></thead><tbody>${list.map((u) => `<tr><td>${esc(u.user_id)}</td><td>${esc(u.name)}</td></tr>`).join("")}</tbody></table></div>` : "");
      } catch (_) {}
    };
    document.getElementById("btn-save").onclick = save;
    document.getElementById("btn-dup").onclick = () => act("duplicate");
    document.getElementById("btn-test").onclick = () => act("testing");
    document.getElementById("btn-submit").onclick = () => act("submit");
    const back = document.getElementById("btn-back-list");
    if (back) back.onclick = () => {
      collect();
      document.body.classList.remove("editing");
      window.scrollTo({ top: 0, behavior: "smooth" });
    };
    const del = document.getElementById("btn-del");
    if (del) del.onclick = () => { if (confirm("Видалити чернетку?")) act("delete"); };
    const pub = document.getElementById("btn-pub");
    if (pub) pub.onclick = () => { if (confirm("Опублікувати квест для клієнтів?")) act("publish"); };
    const pause = document.getElementById("btn-pause");
    if (pause) pause.onclick = () => act("pause", { extend_end: document.getElementById("pause-extend").value === "1" });
    const resume = document.getElementById("btn-resume");
    if (resume) resume.onclick = () => act("resume");
    const end = document.getElementById("btn-end");
    if (end) end.onclick = () => { if (confirm("Завершити квест? Винагороди лишаються, запізнілі чеки ще обробляться.")) act("end"); };
    const arch = document.getElementById("btn-arch");
    if (arch) arch.onclick = () => { if (confirm("Перенести квест в архів?")) act("archive"); };
    const ext = document.getElementById("btn-extend");
    if (ext) ext.onclick = () => {
      const v = prompt("Нова дата завершення (YYYY-MM-DD HH:MM:SS)", (cfg().schedule || {}).ends_at || "");
      if (v) act("extend", { ends_at: v });
    };
    const bud = document.getElementById("btn-budget");
    if (bud) bud.onclick = () => {
      const v = prompt("Новий бюджет у Крафтиках", cfg().budget_uah || "");
      if (v) act("budget", { budget_uah: Number(v) });
    };
    const tpl = document.getElementById("btn-tpl");
    if (tpl) tpl.onclick = async () => {
      collect();
      const name = prompt("Назва шаблону", cfg().title || "Шаблон");
      if (!name) return;
      await api(`/admin/quests/${state.current.id}/action`, { method: "POST", body: JSON.stringify({ action: "save_template", name, config: cfg() }) });
      await boot();
      renderEditor();
    };
    bindConditionUi();
    bindCatalogSearch();
    const img = document.getElementById("img-file");
    if (img) img.onchange = () => uploadImage(img.files && img.files[0]);
    const imgc = document.getElementById("btn-img-clear");
    if (imgc) imgc.onclick = () => { cfg().image_path = ""; renderEditor(); };
    const addWin = document.getElementById("btn-add-win");
    if (addWin) addWin.onclick = () => { collect(); cfg().schedule.windows = [...(cfg().schedule.windows || []), { start: "08:00", end: "10:00" }]; renderEditor(); };
    ed.querySelectorAll("[data-del-win]").forEach((b) => b.onclick = () => {
      collect();
      const i = Number(b.parentElement.dataset.win);
      cfg().schedule.windows.splice(i, 1);
      renderEditor();
    });
    ed.querySelectorAll("[data-days]").forEach((b) => b.onclick = () => {
      collect();
      const map = { all: [0, 1, 2, 3, 4, 5, 6], weekdays: [0, 1, 2, 3, 4], weekend: [5, 6] };
      cfg().schedule.weekdays = map[b.dataset.days];
      renderEditor();
    });
    const addF = document.getElementById("btn-add-filter");
    if (addF) addF.onclick = () => { collect(); cfg().audience.filters.items.push({ type: "purchases_min", value: 1 }); renderEditor(); };
    ed.querySelectorAll("[data-del-filter]").forEach((b) => b.onclick = () => {
      collect();
      const card = b.closest(".filter-card");
      const idx = [...document.querySelectorAll(".filter-card")].indexOf(card);
      cfg().audience.filters.items.splice(idx, 1);
      if (!cfg().audience.filters.items.length) cfg().audience.filters.items = [{ type: "all" }];
      renderEditor();
    });
    ed.querySelectorAll('[data-f="type"]').forEach((el) => { el.onchange = () => { collect(); renderEditor(); }; });
    const seg = document.getElementById("aud-seg");
    if (seg) seg.onchange = () => {
      const s = (state.boot.segments || []).find((x) => String(x.id) === seg.value);
      if (!s) return;
      let filters = {};
      try { filters = typeof s.filters_json === "string" ? JSON.parse(s.filters_json) : (s.filters || {}); } catch (_) { filters = s.filters || {}; }
      cfg().audience.filters = filters.items ? filters : { op: "and", items: [filters] };
      renderEditor();
    };
    const saveSeg = document.getElementById("btn-save-seg");
    if (saveSeg) saveSeg.onclick = async () => {
      collect();
      const name = prompt("Назва сегмента", "Сегмент");
      if (!name) return;
      await api(`/admin/quests/${state.current.id}/action`, { method: "POST", body: JSON.stringify({ action: "save_segment", name, filters: cfg().audience.filters }) });
      await boot();
      renderEditor();
    };
    ed.querySelectorAll("[data-inc]").forEach((b) => b.onclick = () => {
      collect();
      const id = Number(b.dataset.inc);
      const set = new Set((cfg().compatibility || {}).incompatible_quest_ids || []);
      if (set.has(id)) set.delete(id); else set.add(id);
      cfg().compatibility = { incompatible_quest_ids: [...set] };
      renderEditor();
    });
    const statsBtn = document.getElementById("btn-stats");
    if (statsBtn) statsBtn.onclick = loadStats;
    const csv = document.getElementById("btn-csv");
    if (csv) csv.onclick = downloadCsv;
    const bind = document.getElementById("btn-bind");
    if (bind) bind.onclick = () => act("bind", { transaction_id: document.getElementById("bind-tx").value, user_id: Number(document.getElementById("bind-uid").value) });
    const adj = document.getElementById("btn-adj");
    if (adj) adj.onclick = () => act("adjust", {
      user_id: Number(document.getElementById("adj-uid").value),
      reward_uah: Number(document.getElementById("adj-rew").value || 0),
      reason: document.getElementById("adj-reason").value,
    });
    const auditBtn = document.getElementById("btn-audit");
    if (auditBtn) auditBtn.onclick = loadAudit;
    ed.querySelectorAll("[data-part]").forEach((b) => b.onclick = () => {
      const p = ((state.stats || {}).participants || []).find((x) => String(x.user_id) === b.dataset.part);
      const box = document.getElementById("part-card");
      if (box && p) box.textContent = `Клієнт ${p.user_id}: виконань ${p.completions || 0}, Крафтиків ${p.reward_sum || 0}, активація ${p.activated_at || "—"}, прогрес ${JSON.stringify(p.progress || {})}`;
    });
  }

  function selectedIds(card, kind) {
    if (!card) return [];
    const chips = [...card.querySelectorAll(`[data-chips="${kind}"] [data-rm="${kind}"]`)].map((el) => el.dataset.id);
    if (chips.length) return [...new Set(chips)];
    return [...new Set([...card.querySelectorAll(`[data-rm="${kind}"]`)].map((el) => el.dataset.id))];
  }
  function hostIds(card) {
    if (!card) return { product_ids: [], category_ids: [], spot_ids: [], mod_ids: [] };
    if (card.classList.contains("filter-card")) {
      const idx = [...document.querySelectorAll(".filter-card")].indexOf(card);
      const leaf = (((cfg().audience || {}).filters || {}).items || [])[idx] || {};
      return {
        product_ids: leaf.product_ids || [],
        category_ids: leaf.category_ids || [],
        spot_ids: leaf.spot_ids || (leaf.value ? [leaf.value] : []),
        mod_ids: leaf.mod_ids || [],
      };
    }
    const treeItems = [];
    const walk = (n) => { if (isGroup(n)) (n.items || []).forEach(walk); else treeItems.push(n); };
    walk(treeOf(cfg()));
    const leaf = treeItems[leafIndex(card)] || {};
    if (card.dataset && card.dataset.combo != null) {
      const group = (leaf.groups || [])[Number(card.dataset.combo)] || {};
      return {
        product_ids: group.product_ids || [],
        category_ids: group.category_ids || [],
        spot_ids: [],
        mod_ids: [],
      };
    }
    return {
      product_ids: leaf.product_ids || [],
      category_ids: leaf.category_ids || [],
      spot_ids: leaf.spot_ids || [],
      mod_ids: leaf.mod_ids || [],
    };
  }
  function refreshProductPicker(picker) {
    if (!picker) return;
    const card = picker.closest("[data-combo]") || picker.closest(".cond-card") || picker.closest(".filter-card");
    const selected = hostIds(card).product_ids;
    const search = picker.querySelector('[data-search="product_ids"]');
    const box = picker.querySelector(".product-list");
    const tray = picker.querySelector(".picked-tray");
    const count = picker.querySelector("[data-pick-count]");
    const top = box ? box.scrollTop : 0;
    if (tray) tray.outerHTML = pickedTray(selected);
    if (count) count.textContent = selected.length ? `Обрано ${selected.length}` : `${(state.catalog.products || []).length} позицій`;
    if (box) {
      box.innerHTML = productRows("product_ids", productItems(search ? search.value : "", selected, picker.dataset.cat || "", picker.dataset.mode || "all"), selected);
      box.scrollTop = top;
    }
    const tools = picker.querySelector(".picker-tools");
    if (tools) {
      const mode = picker.dataset.mode || "all";
      tools.querySelectorAll("[data-mode]").forEach((btn) => btn.classList.toggle("on", (btn.dataset.mode || "") === mode));
    }
    bindAddButtons();
  }
  function syncCatalogUi(card) {
    if (!card) return;
    const vals = hostIds(card);
    ["product_ids", "category_ids", "spot_ids", "mod_ids"].forEach((kind) => {
      const el = card.querySelector(`:scope > [data-chips="${kind}"]`);
      if (el) el.outerHTML = chips(kind, vals[kind], false);
    });
    card.querySelectorAll(".product-picker").forEach((picker) => refreshProductPicker(picker));
    const catBox = card.querySelector('[data-search="category_ids"]');
    if (catBox) catBox.dispatchEvent(new Event("input"));
    const need = card.querySelector(".warn");
    const type = (card.querySelector('[data-cond="type"]') || {}).value;
    if (need && ["product_qty", "drink_size"].includes(type)) {
      need.classList.toggle("hidden", !!(vals.product_ids.length || vals.category_ids.length));
    }
    bindAddButtons();
  }
  function bindCatalogSearch() {
    document.querySelectorAll("[data-search]").forEach((inp) => {
      inp.oninput = () => {
        const q = normSearch(inp.value);
        const kind = inp.dataset.search;
        if (kind === "product_ids") {
          refreshProductPicker(inp.closest(".product-picker"));
          return;
        }
        let box = inp.nextElementSibling;
        while (box && !box.classList.contains("catalog")) box = box.nextElementSibling;
        if (!box) return;
        if (kind === "category_ids") {
          const card = inp.closest("[data-combo]") || inp.closest(".cond-card") || inp.closest(".filter-card");
          const selected = hostIds(card).category_ids;
          box.innerHTML = (state.catalog.categories || [])
            .filter((p) => !q || normSearch(`${p.category_id} ${p.name || ""}`).includes(q))
            .map((item) => {
              const on = selected.map(String).includes(String(item.category_id));
              return `<button type="button" class="prod-row ${on ? "on" : ""}" data-add="category_ids" data-id="${esc(item.category_id)}">
                <span class="prod-main">${photoThumb(item.photo_url, item.name)}<span class="prod-copy"><strong>${esc(item.name || item.category_id)}</strong></span></span>
                <span class="prod-act">${on ? "Обрано" : "Додати"}</span>
              </button>`;
            }).join("") || `<span class="muted">Нічого не знайдено</span>`;
        }
        bindAddButtons();
      };
      inp.onkeydown = (e) => {
        if (e.key !== "Enter" || inp.dataset.search !== "product_ids") return;
        e.preventDefault();
        const first = inp.closest(".product-picker")?.querySelector(".prod-row:not(.on)");
        if (first) first.click();
      };
    });
    document.querySelectorAll(".product-picker [data-cat]").forEach((btn) => {
      btn.onclick = () => {
        const picker = btn.closest(".product-picker");
        if (!picker) return;
        picker.dataset.cat = btn.dataset.cat || "";
        picker.querySelectorAll("[data-cat]").forEach((el) => el.classList.toggle("on", el === btn));
        refreshProductPicker(picker);
      };
    });
    document.querySelectorAll(".product-picker [data-mode]").forEach((btn) => {
      btn.onclick = () => {
        const picker = btn.closest(".product-picker");
        if (!picker) return;
        picker.dataset.mode = btn.dataset.mode || "all";
        refreshProductPicker(picker);
      };
    });
    document.querySelectorAll("[data-add-cat]").forEach((btn) => {
      btn.onclick = () => {
        const picker = btn.closest(".product-picker");
        const card = btn.closest("[data-combo]") || btn.closest(".cond-card") || btn.closest(".filter-card");
        const cat = picker && picker.dataset.cat;
        if (!card) return;
        if (!cat) { toast("Спочатку обери категорію", "warn"); return; }
        collect();
        (state.catalog.products || [])
          .filter((p) => String(p.category_id || "") === String(cat))
          .forEach((p) => applyAdd(card, "product_ids", p.product_id, true));
        markDirty();
        syncCatalogUi(card.closest(".cond-card") && card.dataset.combo != null ? card : card);
      };
    });
    document.querySelectorAll("[data-clear-products]").forEach((btn) => {
      btn.onclick = () => {
        const card = btn.closest("[data-combo]") || btn.closest(".cond-card") || btn.closest(".filter-card");
        if (!card) return;
        collect();
        hostIds(card).product_ids.forEach((id) => applyRemove(card, "product_ids", id));
        markDirty();
        syncCatalogUi(card);
      };
    });
  }

  function bindAddButtons() {
    document.querySelectorAll("[data-add]").forEach((b) => b.onclick = () => {
      collect();
      const card = b.closest("[data-combo]") || b.closest(".cond-card") || b.closest(".filter-card");
      if (!card) return;
      if (b.classList.contains("on")) applyRemove(card, b.dataset.add, b.dataset.id);
      else applyAdd(card, b.dataset.add, b.dataset.id);
      markDirty();
      const type = ((card.closest(".cond-card") || card).querySelector('[data-cond="type"]') || {}).value;
      if (b.dataset.add === "mod_ids" || type === "drink_size") renderEditor({ keepUi: true });
      else syncCatalogUi(card);
    });
    document.querySelectorAll("[data-rm]").forEach((b) => b.onclick = () => {
      collect();
      const card = b.closest("[data-combo]") || b.closest(".cond-card") || b.closest(".filter-card");
      if (!card) return;
      applyRemove(card, b.dataset.rm, b.dataset.id);
      markDirty();
      const type = ((card.closest(".cond-card") || card).querySelector('[data-cond="type"]') || {}).value;
      if (b.dataset.rm === "mod_ids" || type === "drink_size") renderEditor({ keepUi: true });
      else syncCatalogUi(card);
    });
    document.querySelectorAll("[data-manual]").forEach((inp) => {
      inp.onchange = () => {
        collect();
        const card = inp.closest("[data-combo]") || inp.closest(".cond-card") || inp.closest(".filter-card");
        if (!card) return;
        ids(inp.value).forEach((id) => applyAdd(card, inp.dataset.manual, id, true));
        markDirty();
        syncCatalogUi(card);
      };
    });
  }

  function leafIndex(card) {
    return [...document.querySelectorAll(".cond-card")].indexOf(card.closest(".cond-card") || card);
  }

  function applyAdd(card, kind, id, silent) {
    const treeItems = [];
    const walk = (n) => { if (isGroup(n)) (n.items || []).forEach(walk); else treeItems.push(n); };
    walk(treeOf(cfg()));
    if (card.classList.contains("filter-card")) {
      const idx = [...document.querySelectorAll(".filter-card")].indexOf(card);
      const leaf = cfg().audience.filters.items[idx];
      leaf[kind] = [...new Set([...(leaf[kind] || []), String(id)])];
      return;
    }
    const combo = card.dataset && card.dataset.combo != null ? Number(card.dataset.combo) : null;
    const idx = leafIndex(card);
    const leaf = treeItems[idx];
    if (!leaf) return;
    if (combo != null) {
      leaf.groups = leaf.groups || [];
      leaf.groups[combo] = leaf.groups[combo] || { product_ids: [], category_ids: [] };
      leaf.groups[combo][kind] = [...new Set([...(leaf.groups[combo][kind] || []), String(id)])];
    } else {
      leaf[kind] = [...new Set([...(leaf[kind] || []), String(id)])];
    }
    cfg().conditions = treeOf(cfg());
    if (silent) return;
  }

  function applyRemove(card, kind, id) {
    if (card.classList.contains("filter-card")) {
      const idx = [...document.querySelectorAll(".filter-card")].indexOf(card);
      const leaf = cfg().audience.filters.items[idx];
      leaf[kind] = (leaf[kind] || []).filter((x) => String(x) !== String(id));
      return;
    }
    const treeItems = [];
    const walk = (n) => { if (isGroup(n)) (n.items || []).forEach(walk); else treeItems.push(n); };
    walk(treeOf(cfg()));
    const combo = card.dataset && card.dataset.combo != null ? Number(card.dataset.combo) : null;
    const idx = leafIndex(card);
    const leaf = treeItems[idx];
    if (!leaf) return;
    if (combo != null && leaf.groups && leaf.groups[combo]) {
      leaf.groups[combo][kind] = (leaf.groups[combo][kind] || []).filter((x) => String(x) !== String(id));
    } else {
      leaf[kind] = (leaf[kind] || []).filter((x) => String(x) !== String(id));
    }
    cfg().conditions = treeOf(cfg());
  }

  function bindConditionUi() {
    const ed = document.getElementById("editor");
    ed.querySelectorAll("[data-add-leaf]").forEach((b) => b.onclick = () => {
      collect();
      const groupEl = b.closest(".group");
      mutateGroup(groupEl, (g) => g.items.push(defaultLeaf()));
      renderEditor();
    });
    ed.querySelectorAll("[data-add-group]").forEach((b) => b.onclick = () => {
      collect();
      mutateGroup(b.closest(".group"), (g) => g.items.push({ op: "or", items: [defaultLeaf("product_qty")] }));
      renderEditor();
    });
    ed.querySelectorAll("[data-del-group]").forEach((b) => b.onclick = () => {
      collect();
      const groupEl = b.closest(".group");
      const parent = groupEl.parentElement.closest(".group");
      if (!parent) return;
      const idx = [...parent.children].filter((ch) => ch.classList.contains("group") || ch.classList.contains("cond-card")).indexOf(groupEl);
      mutateGroup(parent, (g) => g.items.splice(idx, 1));
      renderEditor();
    });
    ed.querySelectorAll("[data-del-leaf]").forEach((b) => b.onclick = () => {
      collect();
      const card = b.closest(".cond-card");
      const parent = card.parentElement.closest(".group") || card.parentElement;
      const kids = [...parent.children].filter((ch) => ch.classList.contains("group") || ch.classList.contains("cond-card"));
      const idx = kids.indexOf(card);
      mutateGroup(parent, (g) => { g.items.splice(idx, 1); if (!g.items.length) g.items.push(defaultLeaf()); });
      renderEditor();
    });
    ed.querySelectorAll('[data-cond="type"]').forEach((el) => { el.onchange = () => { collect(); const card = el.closest(".cond-card"); resetLeafType(card, el.value); renderEditor(); }; });
    ed.querySelectorAll("[data-mech]").forEach((b) => b.onclick = () => {
      const card = b.closest(".cond-card");
      const sel = card && card.querySelector('[data-cond="type"]');
      if (!sel || sel.disabled) return;
      sel.value = b.dataset.mech;
      sel.dispatchEvent(new Event("change"));
    });
    ed.querySelectorAll("[data-recipe]").forEach((b) => b.onclick = () => {
      const card = b.closest(".cond-card");
      if (!card) return;
      collect();
      const recipe = b.dataset.recipe;
      if (recipe === "any") {
        resetLeafType(card, "receipt_count");
        const treeItems = [];
        const walk = (n) => { if (isGroup(n)) (n.items || []).forEach(walk); else treeItems.push(n); };
        walk(treeOf(cfg()));
        const leaf = treeItems[leafIndex(card)];
        if (leaf) { leaf.count = 3; leaf.product_ids = []; leaf.category_ids = []; }
      } else if (recipe === "streak") {
        resetLeafType(card, "streak_days");
      } else {
        resetLeafType(card, "product_qty");
        const idsFound = coffeeProductIds();
        const treeItems = [];
        const walk = (n) => { if (isGroup(n)) (n.items || []).forEach(walk); else treeItems.push(n); };
        walk(treeOf(cfg()));
        const leaf = treeItems[leafIndex(card)];
        if (leaf) {
          leaf.qty = 1;
          leaf.product_ids = idsFound;
        }
        if (!idsFound.length) toast("У меню не знайшов кавові назви — обери вручну", "warn");
      }
      cfg().conditions = treeOf(cfg());
      markDirty();
      renderEditor({ keepUi: true });
    });
    ed.querySelectorAll("[data-add-combo]").forEach((b) => b.onclick = () => {
      collect();
      const treeItems = [];
      const walk = (n) => { if (isGroup(n)) (n.items || []).forEach(walk); else treeItems.push(n); };
      walk(treeOf(cfg()));
      const leaf = treeItems[leafIndex(b.closest(".cond-card"))];
      if (leaf) { leaf.groups = leaf.groups || []; leaf.groups.push({ product_ids: [], category_ids: [] }); }
      renderEditor();
    });
    bindAddButtons();
  }

  function mutateGroup(groupEl, fn) {
    const root = treeOf(cfg());
    if (!groupEl || groupEl.dataset.path === "root") { fn(root); cfg().conditions = root; return; }
    const groups = [...document.querySelectorAll(".group")];
    const targetIndex = groups.indexOf(groupEl);
    let i = 0;
    const walk = (n) => {
      if (!isGroup(n)) return false;
      if (i === targetIndex) { fn(n); return true; }
      i += 1;
      for (const it of n.items || []) if (walk(it)) return true;
      return false;
    };
    walk(root);
    cfg().conditions = root;
  }

  function resetLeafType(card, type) {
    const treeItems = [];
    const walk = (n) => { if (isGroup(n)) (n.items || []).forEach(walk); else treeItems.push(n); };
    walk(treeOf(cfg()));
    const leaf = treeItems[leafIndex(card)];
    if (!leaf) return;
    const next = defaultLeaf(type);
    next.product_ids = leaf.product_ids || [];
    next.category_ids = leaf.category_ids || [];
    next.spot_ids = leaf.spot_ids || [];
    Object.keys(leaf).forEach((k) => delete leaf[k]);
    Object.assign(leaf, next);
    cfg().conditions = treeOf(cfg());
  }

  function collect() {
    if (!state.current) return;
    const c = cfg();
    document.querySelectorAll("#editor [data-k]").forEach((el) => {
      const k = el.dataset.k;
      let v = el.value;
      if (el.type === "number") v = v === "" ? null : Number(v);
      c[k] = v;
    });
    const rulesEl = document.querySelector('#editor [data-k="rules_text"]');
    const auto = document.getElementById("rules-auto");
    if (auto) c.rules_manual = !auto.checked;
    else if (rulesEl && rulesEl.dataset.orig != null && rulesEl.value !== rulesEl.getAttribute("data-orig")) c.rules_manual = true;
    const root = document.querySelector('#editor .group[data-path="root"]');
    if (root && !isLive()) c.conditions = collectGroup(root);
    if (document.getElementById("rew-type")) {
      c.reward = {
        type: document.getElementById("rew-type").value,
        amount: Number(document.getElementById("rew-amt").value || 0),
        percent: Number(document.getElementById("rew-pct").value || 0),
        percent_scope: document.getElementById("rew-scope").value,
        sum_mode: c.sum_mode || "cash",
      };
      c.discounts = {
        allow_promo_items: document.getElementById("disc-promo").checked,
        allowed_types: ids(document.getElementById("disc-types").value).length ? ids(document.getElementById("disc-types").value) : null,
      };
    }
    if (document.getElementById("carry")) {
      c.carry_progress = document.getElementById("carry").checked;
      c.period_progress_carry = document.getElementById("period-carry").checked;
      c.period_limits = {
        day: num(document.getElementById("pl-day").value),
        week: num(document.getElementById("pl-week").value),
        month: num(document.getElementById("pl-month").value),
        total: num(document.getElementById("pl-total").value),
      };
    }
    if (document.getElementById("sch-start")) {
      const days = [...document.querySelectorAll("[data-day]")].filter((el) => el.checked).map((el) => Number(el.dataset.day));
      const windows = [...document.querySelectorAll("[data-win]")].map((el) => ({
        start: el.querySelector('[data-w="start"]').value,
        end: el.querySelector('[data-w="end"]').value,
      }));
      const day_hours = {};
      if (document.getElementById("sch-perday") && document.getElementById("sch-perday").checked) {
        document.querySelectorAll("[data-dh]").forEach((el) => {
          day_hours[el.dataset.dh] = { all_day: false, windows: [{ start: el.querySelector("[data-dh-start]").value, end: el.querySelector("[data-dh-end]").value }] };
        });
      }
      c.schedule = {
        ...(c.schedule || {}),
        starts_at: fromLocal(document.getElementById("sch-start").value),
        ends_at: fromLocal(document.getElementById("sch-end").value),
        all_day: document.getElementById("sch-all").value === "1",
        windows,
        day_hours,
        show_before_start: document.getElementById("sch-show").value === "1",
        personal_days: document.getElementById("sch-pd").value ? Number(document.getElementById("sch-pd").value) : null,
        weekdays: days.length ? days : [0, 1, 2, 3, 4, 5, 6],
      };
    }
    if (document.getElementById("aud-mode")) {
      c.audience = {
        ...(c.audience || {}),
        mode: document.getElementById("aud-mode").value,
        include_new_after_start: document.getElementById("aud-new").value === "1",
        exclude_user_ids: ids(document.getElementById("aud-ex").value).map(Number),
        allow_staff: document.getElementById("aud-staff").checked,
        exclude_staff: !document.getElementById("aud-staff").checked,
        include_test: document.getElementById("aud-test").checked,
        filters: {
          op: document.getElementById("aud-op").value,
          items: [...document.querySelectorAll(".filter-card")].map(collectFilter),
        },
      };
    }
    if (document.getElementById("anti-gap")) {
      c.compatibility = c.compatibility || { incompatible_quest_ids: [] };
      c.antifraud = {
        min_gap_minutes: document.getElementById("anti-gap").value ? Number(document.getElementById("anti-gap").value) : null,
        max_receipts_per_day: document.getElementById("anti-max").value ? Number(document.getElementById("anti-max").value) : null,
      };
      c.ab_test = { enabled: document.getElementById("ab-on").checked, control_percent: Number(document.getElementById("ab-pct").value || 50) };
    }
    if (document.querySelector("[data-n]")) {
      c.notifications = { ...(c.notifications || {}), texts: { ...((c.notifications || {}).texts || {}) } };
      document.querySelectorAll("[data-n]").forEach((el) => { c.notifications[el.dataset.n] = el.value === "1"; });
      document.querySelectorAll("[data-nt]").forEach((el) => { c.notifications.texts[el.dataset.nt] = el.value; });
      c.notifications.ending_soon_hours = Number(document.getElementById("n-hours").value || 24);
    }
    state.current.config = c;
  }

  async function save(opts = {}) {
    collect();
    try {
      const preview = opts.preview !== false && (state.step === 5 || state.step === 8);
      const res = await api(`/admin/quests/${state.current.id}`, { method: "POST", body: JSON.stringify({ config: state.current.config, preview }) });
      state.current = res.quest;
      state.lastSave = res;
      const idx = state.boot.quests.findIndex((x) => x.id === res.quest.id);
      if (idx >= 0) state.boot.quests[idx] = res.quest;
      const msg = document.getElementById("msg");
      const text = (res.errors || []).join("\n") || "Збережено";
      if (msg) msg.textContent = text;
      state.dirty = false;
      setSaveStatus((res.errors || []).length ? "Є помилки перевірки" : "Збережено", (res.errors || []).length ? "dirty" : "ok");
      if (!opts.silent) toast((res.errors || []).length ? "Збережено з помилками перевірки" : "Збережено", (res.errors || []).length ? "warn" : "ok");
      const prev = document.getElementById("aud-preview");
      if (prev && res.audience_size != null) prev.innerHTML = `Аудиторія: <strong>${esc(res.audience_size)}</strong>`;
      renderList();
      return res;
    } catch (e) {
      const msg = document.getElementById("msg");
      if (msg) msg.textContent = e.message;
      toast(e.message, "warn");
      throw e;
    }
  }

  async function uploadImage(file) {
    if (!file || !state.current) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await fetch(qsDev(`/admin/quests/${state.current.id}/image`), {
        method: "POST",
        headers: { Authorization: `tma ${initData()}` },
        body: fd,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
      state.current = data.quest || state.current;
      if (state.current.config) state.current.config.image_path = data.image_path;
      renderEditor();
      toast("Зображення оновлено", "ok");
    } catch (e) {
      const msg = document.getElementById("msg");
      if (msg) msg.textContent = e.message;
      toast(e.message, "warn");
    }
  }

  async function act(action, extra = {}) {
    if (action !== "delete") await save({ preview: true }).catch(() => {});
    try {
      const res = await api(`/admin/quests/${state.current.id}/action`, { method: "POST", body: JSON.stringify({ action, ...extra }) });
      if (action === "delete") {
        state.current = null;
        localStorage.removeItem("kraft_quest_id");
        document.body.classList.remove("editing");
        await boot();
        document.getElementById("editor").innerHTML = `<div class="empty-state"><p>Чернетку видалено.</p></div>`;
        return;
      }
      if (action === "duplicate" && res.id) {
        await boot();
        openQuest(res.id);
        return;
      }
      const msg = document.getElementById("msg");
      const nextStatus = (res.quest && res.quest.status) || res.status;
      const done = Array.isArray(res.errors) ? res.errors.join("\n") : (STATUS[nextStatus] || res.status || "Готово");
      if (msg) msg.textContent = done;
      toast(done, Array.isArray(res.errors) && res.errors.length ? "warn" : "ok");
      const keep = state.current.id;
      await boot();
      await openQuest(keep);
    } catch (e) {
      const msg = document.getElementById("msg");
      if (msg) msg.textContent = e.message;
    }
  }

  async function loadStats() {
    try {
      state.stats = await api(`/admin/quests-stats?quest_id=${state.current.id}`);
      renderEditor();
    } catch (e) {
      const msg = document.getElementById("msg");
      if (msg) msg.textContent = e.message;
    }
  }

  async function loadAudit() {
    try {
      const res = await api(`/admin/quests/${state.current.id}/audit`);
      state.audit = res.items || [];
      renderEditor();
    } catch (e) {
      const msg = document.getElementById("msg");
      if (msg) msg.textContent = e.message;
    }
  }

  async function downloadCsv() {
    try {
      const res = await fetch(qsDev(`/admin/quests-stats?quest_id=${state.current.id}&format=csv`), {
        headers: { Authorization: `tma ${initData()}` },
      });
      if (!res.ok) throw new Error("Немає доступу до експорту");
      const blob = await res.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `quest-${state.current.public_id || state.current.id}.csv`;
      a.click();
    } catch (e) {
      const msg = document.getElementById("msg");
      if (msg) msg.textContent = e.message;
    }
  }

  async function createFromTemplate(tid) {
    const tpl = (state.boot.templates || []).find((t) => t.id === tid);
    if (!tpl) return;
    let config = {};
    try { config = typeof tpl.config_json === "string" ? JSON.parse(tpl.config_json) : (tpl.config || {}); } catch (_) { config = tpl.config || {}; }
    if (!confirm(`Створити квест із шаблону «${tpl.name}»?`)) return;
    const q = await api("/admin/quests", { method: "POST", body: JSON.stringify({ config }) });
    await boot();
    state.focusTitle = true;
    openQuest(q.id);
  }

  function isWide() { return window.matchMedia("(min-width: 900px)").matches; }

  async function boot() {
    state.boot = await api("/admin/quests");
    try { state.catalog = await api("/admin/poster-catalog"); } catch (_) {}
    try { state.dash = await api("/admin/quests-stats"); } catch (_) { state.dash = null; }
    fillSpotFilter();
    renderDash();
    renderList();
  }

  document.getElementById("btn-new").onclick = async () => {
    const q = await api("/admin/quests", { method: "POST", body: JSON.stringify({ config: { title: "Новий квест", short_description: "Купи обрані позиції з меню і отримай Крафтики", conditions: { op: "and", items: [defaultLeaf("product_qty")] } } }) });
    await boot();
    state.focusTitle = true;
    openQuest(q.id);
  };
  document.getElementById("btn-dash").onclick = () => {
    if (!isWide() && document.body.classList.contains("editing")) {
      collect();
      document.body.classList.remove("editing");
      state.showDash = true;
    } else {
      state.showDash = !state.showDash;
    }
    renderDash();
    window.scrollTo({ top: 0, behavior: "smooth" });
  };
  const templates = document.querySelector(".templates");
  if (templates) templates.open = isWide();
  if (!isWide()) state.showDash = false;
  const filtersBtn = document.getElementById("btn-filters");
  if (filtersBtn) filtersBtn.onclick = () => {
    const open = document.body.classList.toggle("filters-open");
    filtersBtn.setAttribute("aria-expanded", open ? "true" : "false");
    filtersBtn.textContent = open ? "Сховати" : "Фільтри";
  };
  document.getElementById("search").oninput = renderList;
  document.getElementById("filter-status").onchange = renderList;
  document.getElementById("filter-cat").onchange = renderList;
  document.getElementById("filter-spot").onchange = renderList;
  document.getElementById("filter-date").onchange = renderList;
  document.querySelectorAll("#quick-status [data-status]").forEach((btn) => {
    btn.onclick = () => {
      document.getElementById("filter-status").value = btn.dataset.status || "";
      renderList();
    };
  });
  const resetFilters = document.getElementById("btn-reset-filters");
  if (resetFilters) resetFilters.onclick = () => {
    document.getElementById("search").value = "";
    document.getElementById("filter-status").value = "";
    document.getElementById("filter-cat").value = "";
    document.getElementById("filter-spot").value = "";
    document.getElementById("filter-date").value = "";
    renderList();
  };
  boot().then(() => {
    renderDash();
    const last = Number(localStorage.getItem("kraft_quest_id") || 0);
    if (isWide() && last && (state.boot.quests || []).some((q) => q.id === last)) openQuest(last);
  }).catch((e) => { document.getElementById("editor").innerHTML = `<p>${esc(e.message)}</p>`; });

  setInterval(() => {
    if (state.current && ["draft", "testing", "pending_approval"].includes(state.current.status)) save({ preview: false, silent: true }).catch(() => {});
  }, 20000);
})();
