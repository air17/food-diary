const root = document.querySelector("#root"),
  modal = document.querySelector("#modal"),
  box = document.querySelector("#modalbody");
const S = {
  csrf: "",
  page: "diary",
  date: "",
  profile: null,
  d: null,
  week: [],
  foods: [],
  job: null,
  history: [],
  cursor: null,
  draft: "",
  requestKey: null,
  activeJobId: null,
  days: 7,
  queries: new Map(),
  serial: 0,
  reply: null,
};
const labels = {
  kcal: "Энергия",
  protein: "Белки",
  fat: "Жиры",
  carbs: "Углеводы",
  sat_fat: "Насыщенные жиры",
  fiber: "Клетчатка",
  sugar: "Сахар",
  salt: "Соль",
};
const units = { g: "г", ml: "мл", pc: "шт." };
const navs = [
  ["diary", "Дневник", "book"],
  ["catalog", "Каталог", "grid"],
  ["history", "История", "calendar"],
  ["overview", "Обзор", "chart"],
  ["settings", "Настройки", "settings"],
];
const glyph = {
  book: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 4v16m3-11h5m-5 4h4"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  calendar:
    '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4m8-4v4"/>',
  chart: '<path d="M3 21h18M7 17v-6m5 6V4m5 13V9"/>',
  settings:
    '<path d="M2 7h20M2 17h20"/><circle cx="8" cy="7" r="2.7" fill="white"/><circle cx="15" cy="17" r="2.7" fill="white"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  send: '<path d="m3 11 17-8-6 18-3-7-8-3Zm8 3 9-11"/>',
  food: '<path d="M4 13h16a8 8 0 0 1-16 0Zm6 8h4M8 8l2-3m3 3 2-3"/>',
  cup: '<path d="M3 8h13v6a5 5 0 0 1-5 5H8a5 5 0 0 1-5-5V8Zm13 1h2a3 3 0 0 1 0 6h-2M4 22h13M6 3l1 2m4-3 1 2"/>',
  apple:
    '<path d="M12 7c-5-4-10 .7-8 7 1.1 3.8 4 7 6.8 5.5a3 3 0 0 1 2.4 0C16 21 19 18 20 14c2-6.3-3-11-8-7Z"/><path d="M12 7c0-3 1-4 4-5"/>',
  edit: '<path d="m4 15 11-11 5 5L9 20l-6 1 1-6Zm8-8 5 5"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  dot: '<circle cx="12" cy="12" r="7"/>',
};
const ic = (k = "food", n = 20) =>
  `<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${glyph[k] ?? glyph.food}</svg>`;
const h = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const nf = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const fmt = (n) => (n === null || n === undefined ? "—" : nf.format(n));
const unit = (k) => (k === "kcal" ? "ккал" : "г");
const key = () =>
  crypto.randomUUID?.() ??
  String(Date.now()) + Math.random().toString(36).slice(2);
const iso = (d) => new Date(d + "T12:00:00Z");
function longDate(d) {
  return new Intl.DateTimeFormat("ru-RU", {
    weekday: "long",
    day: "numeric",
    month: "long",
    timeZone: "UTC",
  }).format(iso(d));
}
function shortDate(d) {
  return new Intl.DateTimeFormat("ru-RU", {
    day: "numeric",
    month: "short",
    timeZone: "UTC",
  }).format(iso(d));
}
const foodIcon = (f) =>
  /кофе|молоко|чай|café|leche/i.test(f)
    ? "cup"
    : /яблок|груш|банан|apple|pera/i.test(f)
      ? "apple"
      : "food";
const btn = (a, t, cls = "btn", attrs = "") =>
  `<button type="button" class="${cls}" data-action="${a}" ${attrs}>${t}</button>`;
const idAttr = (k, id) => `data-${k}="${h(id)}"`;
const bgs = ["a", "b", "c"];
let timer = 0,
  toastTimer = 0,
  searchTimer = 0;
function toast(t) {
  const v = document.querySelector("#toast");
  v.textContent = t;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (v.textContent = ""), 3600);
}
async function api(url, method = "GET", data) {
  const opts = { method, credentials: "same-origin", headers: {} };
  if (method !== "GET") {
    opts.headers["X-CSRF-Token"] = S.csrf;
    if (data !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(data);
    }
  }
  const res = await fetch(url, opts);
  let obj;
  try {
    obj = await res.json();
  } catch {
    throw Error("Сервер не ответил в формате дневника.");
  }
  if (!res.ok) {
    if (res.status === 401 && url != "/api/login" && url != "/api/device") {
      S.csrf = "";
      login();
    }
    throw Error(
      typeof obj.detail === "string"
        ? obj.detail
        : "Не удалось выполнить запрос.",
    );
  }
  return obj;
}
function isMobile() {
  return window.matchMedia("(max-width: 800px)").matches;
}
function navLinks() {
  return navs
    .map(
      ([p, t, k]) =>
        `<button type="button" class="navlink ${S.page === p ? "active" : ""} ${p === "settings" ? "last" : ""}" data-action="nav" data-page="${p}" aria-current="${S.page === p ? "page" : "false"}">${ic(k)}<span>${t}</span></button>`,
    )
    .join("");
}
function brand(mob = false) {
  return `<span class="brand ${mob ? "mobbrand" : ""}"><img src="/assets/mark.svg" alt="" width="34" height="34"><span>Порция</span></span>`;
}
function shell(s) {
  root.removeAttribute("aria-busy");
  root.innerHTML = `<div class="layout"><aside class="side" aria-label="Разделы">${brand()}${navLinks()}</aside><div class="main"><div class="topbar"><span class="eyebrow">Личный дневник питания</span>${brand(true)}<span class="badge">${ic("lock", 13)}&nbsp; Только для меня</span></div>${s}</div><nav class="bottomnav" aria-label="Мобильная навигация">${navLinks()}</nav></div>`;
}
let passwordEnabled = false;
function login(code = "") {
  clearTimeout(timer);
  root.removeAttribute("aria-busy");
  if (code || !passwordEnabled) {
    root.innerHTML = `<div class="login"><div class="loginbox">${brand()}<div><h1>Твой дневник</h1><p class="muted small">${code ? "Сохрани ключ только в своём браузере. Он откроет доступ ко всему дневнику на год. В приватном режиме ключ не сохранится." : "Для входа открой одноразовую ссылку в этом браузере."}</p></div>${code ? '<button class="primary" id="claim">Сохранить ключ</button>' : ''}<p class="errorline" role="alert"></p></div></div>`;
    if (code) document.querySelector("#claim").onclick = async (e) => {
      const button = e.currentTarget;
      button.disabled = true;
      try {
        await api("/api/device", "POST", { code });
        location.reload();
      } catch (err) {
        root.querySelector(".errorline").textContent = err.message;
        button.disabled = false;
      }
    };
    return;
  }
  root.innerHTML = `<div class="login"><div class="loginbox">${brand()}<div><h1>Твой дневник</h1><p class="muted small">Войди, чтобы добавить еду и открыть историю.</p></div><form id="loginForm" class="form"><label>Пароль<input required type="password" autocomplete="current-password" name="password" maxlength="512"></label><button class="primary" type="submit">Войти</button><p class="errorline" role="alert"></p></form></div></div>`;
}
function agg(d, k) {
  if (!d) return null;
  const t = d.confirmed?.[k];
  if (t?.value != null) return t;
  if (d.count === 0 && d.reference?.nutrients?.[k] != null)
    return {
      value: d.reference.nutrients[k],
      estimated: d.reference.estimated?.includes(k),
      missing: 0,
    };
  return null;
}
function nt(d, k) {
  const v = agg(d, k);
  return v
    ? (v.estimated ? "≈" : "") + fmt(v.value) + (v.missing ? " + ?" : "")
    : "—";
}
function amt(e, k) {
  const n = e.nutrients[k];
  return n == null
    ? "нет данных"
    : (e.estimated?.includes(k) ? "≈" : "") + fmt(n) + " " + unit(k);
}
function totalsNote(d) {
  const found = ["kcal", "protein", "fat", "carbs", "sat_fat", "fiber"].some(
    (k) => d.confirmed?.[k]?.missing > 0 && d.confirmed[k].value != null,
  );
  return found
    ? '<p class="statsnote">«+ ?» означает, что у части продуктов нет данных.</p>'
    : "";
}
const plate =
  '<svg class="plate" viewBox="0 0 100 100" aria-hidden="true"><circle cx="50" cy="50" r="49" fill="#285342"/><circle cx="50" cy="50" r="40" fill="none" stroke="#719174"/><circle cx="50" cy="50" r="27" fill="none" stroke="#719174"/><path d="M50 50 68 14a40 40 0 0 1 17 56z" fill="#d9f785"/><path d="m18 72 12-24m-5 27 12-24m-5 27 12-24" stroke="#a4bd91" stroke-width="2"/></svg>';
function hero(d) {
  const val = agg(d, "kcal")?.value,
    g = S.profile.kcal_goal,
    rem = g - (val ?? 0);
  const partial = agg(d, "kcal")?.missing > 0;
  return `<section class="hero" aria-label="Калории за день">${plate}<p>Энергия за день</p><p class="value"><b>${h(nt(d, "kcal"))}</b><small>ккал</small></p><progress class="progress" max="${g}" value="${Math.max(0, Math.min(val ?? 0, g))}" aria-label="Достигнутая часть дневной цели"></progress><div class="herofoot"><strong>${val == null ? "Пока без данных" : partial ? "Неполный итог" : rem >= 0 ? "Осталось " + fmt(rem) + " ккал" : "Сверх цели " + fmt(-rem) + " ккал"}</strong><span>Цель ${fmt(g)}</span></div></section>`;
}
function macros(d) {
  return `<section class="card"><div class="stats">${["protein", "fat", "carbs"].map((k) => `<div class="stat"><div class="lbl">${labels[k]}</div><div class="n">${h(nt(d, k))} г</div></div>`).join("")}</div><p class="statsnote">${S.profile.protein_max ? "Цель по белку: " + fmt(S.profile.protein_min) + "–" + fmt(S.profile.protein_max) + " г" : "Цель по белку не задана"}</p><div class="secondary"><span>Насыщ. жиры&nbsp; ${h(nt(d, "sat_fat"))} г</span><span>Клетчатка&nbsp; ${h(nt(d, "fiber"))} г</span></div>${totalsNote(d)}</section>`;
}
function chart(data) {
  let vals = data.map((d) => agg(d, "kcal")?.value ?? null),
    w = 300,
    step = w / Math.max(1, vals.length),
    mx = Math.max(...vals.map((v) => v ?? 0), S.profile.kcal_goal, 1);
  let bars = vals
    .map((v, i) => {
      const hh = v === null ? 1 : Math.max(2, Math.round((v / mx) * 66));
      const xx = i * step + step * 0.23;
      const label =
        data.length <= 10
          ? new Intl.DateTimeFormat("ru-RU", {
              weekday: "short",
              timeZone: "UTC",
            }).format(iso(data[i].day))
          : i % 7 === 0
            ? data[i].day.slice(8)
            : "";
      return `<g><title>${shortDate(data[i].day)}: ${v === null ? "нет записи" : fmt(v) + " ккал"}</title><rect x="${xx}" y="${76 - hh}" width="${Math.max(1, step * 0.54)}" height="${hh}" fill="${v === null ? "#bbc7b8" : data[i].day === S.date ? "#355c46" : "#a9c2a2"}" rx="${Math.min(3, hh / 2)}"/><text x="${i * step + step / 2}" y="96" text-anchor="middle" fill="#4a6251" font-size="11">${h(label)}</text></g>`;
    })
    .join("");
  return `<svg class="bars" viewBox="0 0 300 102" role="img" aria-label="Энергия по дням; без записи показан прочерк">${bars}</svg>`;
}
function weekCard() {
  let n = S.week.filter((x) => agg(x, "kcal") != null).length;
  return `<section class="card weekcard"><h2>Неделя</h2><p class="miniText">Энергия по дням</p>${chart(S.week)}<small class="miniText">Дней с данными: ${n} из ${S.week.length}</small></section>`;
}
function shortcuts() {
  const list = S.foods.slice(0, 4);
  return `<section class="card shortcuts desktopshort"><h2>Часто добавляю</h2>${
    list
      .map((f, i) => {
        const s = f.servings?.[0],
          qty = s?.quantity ?? f.base_qty;
        return `<div class="quick"><span class="tile ${bgs[i % 3]}">${ic(foodIcon(f.name))}</span><div class="grow"><strong>${h(f.name)}</strong><div class="miniText">${fmt(qty)} ${h(units[f.unit])} · ${fmt(f.nutrients.kcal == null ? null : (f.nutrients.kcal * qty) / f.base_qty)} ккал</div></div>${btn("pick", ic("plus", 18), "mini", idAttr("id", f.id) + ' aria-label="Выбрать порцию"')}</div>`;
      })
      .join("") || '<p class="miniText">Добавь первое блюдо в каталог.</p>'
  }${btn("nav", "Открыть каталог", "plainlink", 'data-page="catalog"')}</section>`;
}
function composer() {
  return `<section class="card composer"><div class="between"><h2>Что добавить?</h2><span class="pill">Codex</span></div><form id="inputForm"><label for="phrase" class="sr">Запись или вопрос о питании</label><textarea id="phrase" required maxlength="3000" rows="2" placeholder="Например: кофе и четыре сырника. Или: сколько белка осталось?">${h(S.draft)}</textarea><div class="between">${btn("manual", "Вручную", "quiet")}<button class="primary" type="submit">${ic("send", 17)} Отправить</button></div></form><div id="jobarea" class="statusarea" aria-live="polite">${jobView(S.job)}</div></section>`;
}
const stlabel = {
  queued: "В очереди",
  working: "Codex разбирает запись…",
  review: "Проверь перед записью",
  applied: "Записано",
  answer: "Ответ",
  clarify: "Нужно уточнение",
  failed: "Не записано",
  discarded: "Отменено",
  undone: "Запись отменена",
};
function jobView(j) {
  if (!j) return "";
  let status = j.state;
  const opts = idAttr("id", j.id);
  const lines = (j.actions ?? [])
    .map(
      (a) =>
        `<li>${(status === "review" ? { add: "Добавить", update: "Изменить", remove: "Удалить" } : { add: "Добавлено", update: "Изменено", remove: "Удалено" })[a.kind]}: ${h(a.name)}${a.quantity != null ? " · " + fmt(a.quantity) + " " + h(units[a.unit] ?? a.unit) : ""} · ${shortDate(a.day)}${a.estimated_new ? " · оценка" : ""}</li>`,
    )
    .join("");
  return `<div class="notice ${status === "failed" ? "err" : ""}"><strong>${h(stlabel[status] ?? status)}</strong>${j.error ? "<p>" + h(j.error) + "</p>" : ""}${["answer", "clarify", "review"].includes(status) && j.message ? "<p>" + h(j.message) + "</p>" : ""}${lines ? '<ul class="reviewlist">' + lines + "</ul>" : ""}<div class="row">${status === "review" ? btn("confirmjob", "Записать", "primary", opts) + btn("discardjob", "Не записывать", "quiet", opts) : ""}${status === "queued" ? btn("discardjob", "Отменить", "quiet", opts) : ""}${status === "applied" ? btn("undojob", "Отменить запись", "quiet", opts) : ""}${status === "clarify" ? btn("clarify", "Ответить на уточнение", "btn", opts) : ""}</div></div>`;
}
function entryDetails(e) {
  return `<div class="detail"><dl>${Object.keys(labels)
    .filter(
      (k) =>
        ["kcal", "protein", "fat", "carbs", "sat_fat", "fiber"].includes(k) ||
        e.nutrients[k] != null,
    )
    .map((k) => `<dt>${labels[k]}</dt><dd>${h(amt(e, k))}</dd>`)
    .join(
      "",
    )}</dl>${e.note ? '<p class="miniText">' + h(e.note) + "</p>" : ""}${e.source ? '<p class="miniText">Источник: ' + h(e.source) + "</p>" : ""}<div class="row">${btn("editentry", "Исправить", "btn", idAttr("id", e.external_id))}</div></div>`;
}
function meals(d) {
  if (!d.entries.length)
    return d.reference
      ? ""
      : '<div class="card empty">Записей пока нет. Введи блюдо обычными словами или выбери его из каталога.</div>';
  const groups = new Map();
  for (const e of d.entries) {
    let m = e.meal || "Без приёма";
    if (!groups.has(m)) groups.set(m, []);
    groups.get(m).push(e);
  }
  let i = 0;
  return [...groups]
    .map(([m, es]) => {
      const confirmed = es.filter((e) => e.status === "confirmed"),
        known = confirmed.filter((e) => e.nutrients.kcal != null);
      let sum = known.reduce((a, e) => a + e.nutrients.kcal, 0);
      return `<section class="card"><div class="between mealtitle"><h3>${h(m)}</h3><span class="miniText">${known.length ? fmt(sum) + (confirmed.length > known.length ? " + ?" : "") : "—"} ккал</span></div>${es.map((e) => `<details class="entryline"><summary class="foodrow"><span class="tile ${bgs[i++ % 3]}">${ic(foodIcon(e.name))}</span><div class="grow"><strong>${h(e.name)}</strong><div class="miniText">${e.local_time ? h(e.local_time) + " · " : ""}${fmt(e.quantity)} ${h(units[e.unit])} ${e.status === "assumed" ? '<span class="badge amber">предположение</span>' : ""}</div></div><span class="cal">${e.estimated?.includes("kcal") ? "≈" : ""}${fmt(e.nutrients.kcal)}</span></summary>${entryDetails(e)}</details>`).join("")}</section>`;
    })
    .join("");
}
function refNote(d) {
  return d.reference
    ? `<div class="ref"><strong>Сохранённый итог из истории: ${fmt(d.reference.nutrients.kcal)} ккал</strong><p class="miniText">${d.count ? "Показан для сверки и не прибавляется к записям." : "Отдельных записей за этот день пока нет."}</p></div>`
    : "";
}
function titleDate() {
  return `<div class="heading"><div><h1>${S.date === S.profile.today ? "Сегодня" : "Дневник"}</h1><p class="date">${h(longDate(S.date))}</p></div><div class="datepick"><label class="sr" for="selectdate">День дневника</label><input id="selectdate" type="date" value="${h(S.date)}"></div></div>`;
}
function diary() {
  const d = S.d,
    assume = d.entries.filter((e) => e.status === "assumed").length;
  shell(
    titleDate() +
      `<div class="deck"><div class="stack">${composer()}${hero(d)}${macros(d)}${assume ? '<p class="miniText">Предположения: ' + assume + ". Не включены в подтверждённые итоги.</p>" : ""}${refNote(d)}<div class="between sectionheading"><h2>Приёмы пищи</h2>${btn("manual", ic("plus", 17) + " Добавить", "quiet")}</div>${meals(d)}</div><aside class="stack">${shortcuts()}${weekCard()}<details class="card"><summary>Как работает ввод</summary><p class="miniText">Твой сервер отправляет введённый текст, правила и релевантные порции в Codex, который использует твою подписку ChatGPT. Приложение само проверяет и сохраняет строки. Новые оценки и исправления сначала показываются тебе.</p></details></aside></div>`,
  );
}
function listFoods(items) {
  return (
    items
      .map((f, i) => {
        const n = f.nutrients;
        return `<article class="card catalog-card"><div class="row"><span class="tile ${bgs[i % 3]}">${ic(foodIcon(f.name))}</span><h2 class="grow">${h(f.name)}</h2></div><p class="miniText">За ${fmt(f.base_qty)} ${h(units[f.unit])} · ${fmt(n.kcal)} ккал</p><div class="secondary"><span>Б ${fmt(n.protein)}</span><span>Ж ${fmt(n.fat)}</span><span>У ${fmt(n.carbs)}</span></div><div class="row">${btn("pick", "Добавить порцию", "btn", idAttr("id", f.id))}${btn("foodsettings", ic("edit", 17), "quiet", idAttr("id", f.id) + ' aria-label="Изменить карточку"')}</div></article>`;
      })
      .join("") || '<div class="empty">Ничего не найдено.</div>'
  );
}
function catalog() {
  shell(
    `<div class="heading"><div><h1>Каталог</h1><p class="date">Знакомые продукты, блюда и порции</p></div></div><div class="catalog-tools"><label class="sr" for="searchfood">Найти продукт</label><input class="search" id="searchfood" type="search" placeholder="Название или синоним">${btn("newfood", ic("plus", 16) + " Новый продукт", "primary")}${btn("recipe", "Составить блюдо", "btn")}</div><div class="gridcards" id="foodlist">${listFoods(S.foods)}</div><div id="foodmore"></div>`,
  );
}
function history() {
  shell(
    `<div class="heading"><div><h1>История</h1><p class="date">Выбери день, чтобы посмотреть или исправить записи.</p></div></div><div class="list">${S.history.map((d) => `<button class="historyrow between" data-action="date" data-day="${h(d.day)}"><span><strong>${h(shortDate(d.day))}</strong><span class="miniText"> · ${h(d.day.slice(0, 4))} · ${d.count ? d.count + " записей" : "итог из истории"}</span></span><span>${h(nt(d, "kcal"))} ккал</span></button>`).join("") || '<p class="empty">Пока нет записанных дней.</p>'}</div>${S.cursor ? btn("morehistory", "Более ранние дни", "btn") : ""}${reviewCard()}<section class="card list"><h2>Последние запросы к Codex</h2><div class="jobs">${(S.recent || []).map((j) => `<details><summary class="between"><span class="grow">${h(j.text)}</span><span class="badge">${h(stlabel[j.state] ?? j.state)}</span></summary>${jobView(j)}</details>`).join("") || '<p class="miniText">Запросов ещё нет.</p>'}</div></section>`,
  );
}
function reviewCard() {
  const items = S.review || [];
  if (!items.length) return "";
  const remaining = items.filter((x) => !x.checked).length;
  return (
    '<details class="card list"><summary><strong>Сверка импорта · ' +
    remaining +
    ' не разобрано</strong></summary><p class="miniText">Неуверенные фрагменты не включены в рацион. Найди нужный день и исправь запись при необходимости.</p>' +
    items
      .map(
        (x) =>
          '<div class="detail"><p>' +
          h(x.text) +
          '</p><p class="miniText">' +
          h(x.source) +
          "</p>" +
          (x.checked
            ? '<span class="badge">Проверено</span>'
            : btn(
                "reviewcheck",
                "Пометить проверенным",
                "btn",
                idAttr("id", x.id),
              )) +
          "</div>",
      )
      .join("") +
    "</details>"
  );
}
function overview() {
  let ds = S.week.filter((d) => agg(d, "kcal") != null);
  let protein = S.week.filter((d) => agg(d, "protein") != null);
  const mean = (arr, k) =>
    arr.length
      ? arr.reduce((a, d) => a + agg(d, k).value, 0) / arr.length
      : null;
  shell(
    `<div class="heading"><div><h1>Обзор</h1><p class="date">До ${h(shortDate(S.date))} включительно</p></div></div><div class="tabs">${[7, 30].map((n) => btn("span", n + " дней", "btn", `data-days="${n}" aria-pressed="${S.days === n}"`)).join("")}</div><div class="deck"><section class="card"><h2>Энергия по дням</h2>${chart(S.week)}<p class="miniText">Нет записи ≠ ноль. Средние считаются только по дням с данными; неполные дни могут влиять на результат.</p></section><section class="card"><h2>Среднее за день</h2><div class="list"><div class="between"><span>Калории</span><strong>${fmt(mean(ds, "kcal"))} ккал</strong></div><div class="between"><span>Белок</span><strong>${fmt(mean(protein, "protein"))} г</strong></div><p class="miniText">Дней с калориями: ${ds.length} из ${S.week.length}</p></div></section></div>`,
  );
}
function settings() {
  const p = S.profile;
  shell(
    `<div class="heading"><h1>Настройки</h1></div><div class="pageform spaced"><form id="profile" class="card form"><h2>Дневные ориентиры</h2><label>Калории, ккал<input name="kcal_goal" type="number" step=".1" min="1" required value="${p.kcal_goal}"></label><div class="grid"><label>Белок от, г<input name="protein_min" type="number" step=".1" min="0" required value="${p.protein_min}"></label><label>Белок до, г<input name="protein_max" type="number" step=".1" min="0" required value="${p.protein_max}"></label></div><label>Часовой пояс<input name="timezone" required value="${h(p.timezone)}"></label><label>Правила для Codex, по одному на строку<textarea name="rules" rows="6">${h(p.rules.join("\n"))}</textarea></label><div class="actions"><button class="primary">Сохранить</button></div></form><section class="card spaced"><h2>Android · Health Connect</h2><p class="small">Компаньон передаёт подтверждённую еду из этого дневника в Health Connect. Отдельный ключ разрешает только чтение экспорта питания.</p><div class="row">${btn("bridgekey", p.bridge_enabled ? "Заменить ключ" : "Создать ключ", "btn")}${p.bridge_enabled ? btn("bridgerevoke", "Отозвать", "quiet") : ""}</div></section><section class="card spaced"><h2>Мои данные</h2><p class="miniText">Экспорт содержит продукты, правила, записи и контрольные итоги. Храни файл приватно. Резервная копия сервера дополнительно сохраняет журнал изменений.</p><div class="row"><a class="btn" href="/api/export" download>Скачать JSON</a>${btn("logout", "Выйти", "quiet")}</div></section></div>`,
  );
}
async function show(page = S.page) {
  const seq = ++S.serial;
  S.page = page;
  clearTimeout(timer);
  if (!S.profile) {
    S.profile = await api("/api/profile");
    S.date = S.profile.today;
  }
  if (page === "diary") {
    const [d, w, f, j] = await Promise.all([
      api("/api/days/" + S.date),
      api("/api/series?end=" + S.date + "&days=7"),
      api("/api/foods?limit=6"),
      api("/api/commands?limit=1"),
    ]);
    if (seq !== S.serial) return;
    S.d = d;
    S.week = w.items;
    S.foods = f.items;
    S.job =
      j.items[0]?.day === S.date &&
      (j.items[0].id === S.activeJobId ||
        ["queued", "working", "review", "clarify"].includes(j.items[0].state))
        ? j.items[0]
        : null;
    diary();
    if (S.job && ["queued", "working"].includes(S.job.state)) poll(S.job.id);
  } else if (page === "catalog") {
    let r = await api("/api/foods?limit=60");
    if (seq !== S.serial) return;
    S.foods = r.items;
    S.catOffset = r.items.length;
    S.catTotal = r.total;
    catalog();
    catMore();
  } else if (page === "history") {
    let [r, c, v] = await Promise.all([
      api("/api/history"),
      api("/api/commands?limit=16"),
      api("/api/import-review"),
    ]);
    if (seq !== S.serial) return;
    S.review = v.items;
    S.history = r.items;
    S.cursor = r.next;
    S.recent = c.items;
    history();
  } else if (page === "overview") {
    let r = await api("/api/series?end=" + S.date + "&days=" + S.days);
    if (seq !== S.serial) return;
    S.week = r.items;
    overview();
  } else {
    S.profile = await api("/api/profile");
    if (seq === S.serial) settings();
  }
}
function historyDate(day) {
  S.activeJobId = null;
  S.date = day;
  S.reply = null;
  S.requestKey = null;
  return show("diary");
}
async function poll(id) {
  if (S.page !== "diary") return;
  try {
    let j = await api("/api/commands/" + id);
    if (S.page !== "diary") return;
    S.job = j;
    let ar = document.querySelector("#jobarea");
    if (ar) ar.innerHTML = jobView(j);
    if (["queued", "working"].includes(j.state))
      timer = setTimeout(() => poll(id), 850);
    else if (j.state === "applied") {
      const f = document.querySelector("#phrase");
      if (f) S.draft = f.value;
      await show("diary");
    }
  } catch (e) {
    toast(e.message);
  }
}
function modalOpen(html) {
  box.innerHTML = html;
  if (!modal.open) modal.showModal();
  const focus = box.querySelector("input:not([type=hidden]),textarea,select");
  if (focus) focus.focus();
}
const field = (name, title, value, type = "text", extra = "") =>
  `<label>${title}<input type="${type}" name="${name}" value="${h(value)}" ${extra}></label>`;
const formend = (submit = "Сохранить", extra = "") =>
  `<p class="errorline" role="alert"></p><div class="actions">${extra}${btn("close", "Отмена", "quiet")}<button class="primary" type="submit">${submit}</button></div>`;
let selected = null,
  edit = null,
  recipeRows = [];
function mealField(v = "") {
  return `<label>Приём пищи<input name="meal" list="meals" maxlength="100" value="${h(v === "Без приёма" ? "" : v)}" placeholder="Необязательно"></label><datalist id="meals"><option>Завтрак</option><option>Обед</option><option>Ужин</option><option>Перекус</option></datalist>`;
}
async function pick(id) {
  let f = await api("/api/food/" + encodeURIComponent(id));
  selected = f;
  edit = null;
  const s = f.servings ?? [];
  modalOpen(
    `<form id="portionForm" class="form"><h2>${h(f.name)}</h2><p class="miniText">${fmt(f.nutrients.kcal)} ккал за ${fmt(f.base_qty)} ${units[f.unit]}</p>${s.length ? '<div class="row">' + s.map((v) => btn("serving", h(v.name), "btn", idAttr("qty", v.quantity))).join("") + "</div>" : ""}${field("quantity", "Количество, " + units[f.unit], s[0]?.quantity ?? f.base_qty, "number", 'min="0.001" step="any" required')}<div class="grid">${field("day", "День", S.date, "date", "required")}${field("local_time", "Время · необязательно", "", "time")}</div>${mealField()}<label><span><input type="checkbox" name="assumed"> Только предположение</span></label>${formend("Добавить")}</form>`,
  );
}
function editEntry(id) {
  edit = S.d.entries.find((e) => e.external_id === id);
  if (!edit) return;
  const e = edit;
  modalOpen(
    `<form id="editForm" class="form"><h2>${h(e.name)}</h2>${field("quantity", "Количество, " + units[e.unit], e.quantity, "number", 'min="0.001" step="any" required')}<div class="grid">${field("day", "День", e.day, "date", "required")}${field("local_time", "Время", e.local_time ?? "", "time")}</div>${mealField(e.meal)}<label><span><input type="checkbox" name="assumed" ${e.status === "assumed" ? "checked" : ""}> Предположение</span></label><label>Заметка<textarea name="note">${h(e.note)}</textarea></label>${formend("Сохранить", btn("removeentry", "Удалить", "danger"))}</form>`,
  );
}
async function manual() {
  modalOpen(
    `<div class="form"><h2>Выбрать блюдо</h2><input class="search" id="picksearch" type="search" placeholder="Найти в каталоге" aria-label="Найти в каталоге"><div id="pickerList" class="list"></div><div class="actions">${btn("newfood", "Новый продукт", "btn")}${btn("close", "Закрыть", "quiet")}</div></div>`,
  );
  await pickerSearch("");
}
let searchGeneration = 0;
async function pickerSearch(q) {
  const g = ++searchGeneration;
  const r = await api("/api/foods?q=" + encodeURIComponent(q) + "&limit=35");
  const el = document.querySelector("#pickerList");
  if (!el || g !== searchGeneration) return;
  el.innerHTML =
    r.items
      .map(
        (f) =>
          `<button class="historyrow between" data-action="pick" data-id="${h(f.id)}"><span>${h(f.name)}</span><small>${fmt(f.nutrients.kcal)} ккал / ${fmt(f.base_qty)} ${units[f.unit]}</small></button>`,
      )
      .join("") ||
    '<p class="miniText">Продукт не найден. Можно создать карточку ниже.</p>';
}
function catMore() {
  const el = document.querySelector("#foodmore");
  if (el)
    el.innerHTML =
      S.catOffset < S.catTotal ? btn("catmore", "Ещё продукты", "btn") : "";
}
async function catSearch(q, more = false) {
  const gen = ++searchGeneration,
    offset = more ? S.catOffset : 0;
  const r = await api(
    "/api/foods?limit=60&offset=" + offset + "&q=" + encodeURIComponent(q),
  );
  if (gen !== searchGeneration || S.page !== "catalog") return;
  S.foods = more ? S.foods.concat(r.items) : r.items;
  S.catOffset = S.foods.length;
  S.catTotal = r.total;
  document.querySelector("#foodlist").innerHTML = listFoods(S.foods);
  catMore();
}
function foodForm(f = null) {
  selected = f;
  const unitOpts = Object.entries(units)
    .map(
      ([v, n]) =>
        `<option value="${v}" ${f?.unit === v ? "selected" : ""}>${n}</option>`,
    )
    .join("");
  modalOpen(
    `<form id="foodForm" class="form"><h2>${f ? "Карточка продукта" : "Новый продукт"}</h2>${field("name", "Название", f?.name ?? "", "text", 'required maxlength="180"')}<div class="grid">${field("base_qty", "Значения за", f?.base_qty ?? 100, "number", 'step="any" min="0.001" required')}<label>Единица<select name="unit">${unitOpts}</select></label></div><div class="grid">${Object.keys(
      labels,
    )
      .map((k) =>
        field(
          k,
          labels[k] + ", " + unit(k),
          f?.nutrients?.[k] ?? "",
          "number",
          'min="0" step="any"',
        ),
      )
      .join(
        "",
      )}</div><p class="miniText">Неизвестно? Оставь пустым. Ноль означает, что нутриента нет.</p><fieldset><legend>Какие значения примерные?</legend>${Object.keys(
      labels,
    )
      .map(
        (k) =>
          `<label><span><input type="checkbox" name="est" value="${k}" ${f?.estimated?.includes(k) ? "checked" : ""}> ${labels[k]}</span></label>`,
      )
      .join(
        "",
      )}</fieldset>${field("source", "Источник", f?.source ?? "", "text", 'placeholder="Например: этикетка"')}${field("aliases", "Синонимы через запятую", f?.aliases?.join(", ") ?? "")}<label>Обычные порции, каждая с новой строки<textarea name="servings" placeholder="чашка = 250">${h((f?.servings ?? []).map((s) => s.name + " = " + s.quantity).join("\n"))}</textarea></label>${formend()}</form>`,
  );
}
function openRecipe() {
  recipeRows = [];
  const opts = S.foods
    .map(
      (f) =>
        `<option value="${h(f.id)}">${h(f.name)} (${units[f.unit]})</option>`,
    )
    .join("");
  modalOpen(
    `<form id="recipeForm" class="form"><h2>Составить блюдо</h2>${field("name", "Название", "", "text", "required")}<label>Найти ингредиент<input id="ingsearch" type="search" placeholder="По всему каталогу"></label><label>Ингредиент<select id="ing">${opts}</select></label>${field("ingredient_qty", "Количество ингредиента в его единицах", 100, "number", 'step="any" min="0.001"')}${btn("adding", "Включить ингредиент", "btn")}<ul class="reviewlist" id="ingrows"></ul><div class="grid">${field("yield_qty", "Готовый выход", 100, "number", 'min=".001" step="any" required')}<label>Единица выхода<select name="unit"><option value="g">г</option><option value="ml">мл</option><option value="pc">шт.</option></select></label></div>${formend("Создать блюдо")}</form>`,
  );
}
async function handleAct(b) {
  const a = b.dataset.action,
    id = b.dataset.id;
  if (a === "close") {
    modal.close();
    return;
  }
  if (a === "nav") {
    window.scrollTo(0, 0);
    await show(b.dataset.page);
    return;
  }
  if (a === "date") {
    await historyDate(b.dataset.day);
    window.scrollTo(0, 0);
    return;
  }
  if (a === "pick") return pick(id);
  if (a === "manual") return manual();
  if (a === "editentry") return editEntry(id);
  if (a === "serving") {
    let el = box.querySelector("[name=quantity]");
    el.value = b.dataset.qty;
    return;
  }
  if (a === "newfood") {
    foodForm();
    return;
  }
  if (a === "foodsettings") {
    foodForm(await api("/api/food/" + encodeURIComponent(id)));
    return;
  }
  if (a === "recipe") {
    if (S.foods.length < 1) {
      toast("Сначала создай карточку ингредиента.");
      return;
    }
    openRecipe();
    return;
  }
  if (a === "adding") {
    const el = box.querySelector("#ing"),
      qty = Number(box.querySelector("[name=ingredient_qty]").value);
    if (!el.value || !Number.isFinite(qty) || qty <= 0) return;
    recipeRows.push({
      food_id: el.value,
      quantity: qty,
      display: el.selectedOptions[0].textContent,
    });
    box.querySelector("#ingrows").innerHTML = recipeRows
      .map(
        (r, i) =>
          `<li>${h(r.display)} · ${fmt(r.quantity)} ${btn("droping", "×", "quiet", idAttr("idx", i) + ' aria-label="Убрать ингредиент"')}</li>`,
      )
      .join("");
    return;
  }
  if (a === "droping") {
    recipeRows.splice(Number(b.dataset.idx), 1);
    b.closest("li").remove();
    box
      .querySelectorAll("[data-action=droping]")
      .forEach((el, i) => (el.dataset.idx = i));
    return;
  }
  if (a === "span") {
    S.days = Number(b.dataset.days);
    return show("overview");
  }
  if (a === "reviewcheck") {
    await api(
      "/api/import-review/" + encodeURIComponent(id) + "/check",
      "POST",
    );
    let row = S.review.find((x) => x.id === id);
    if (row) row.checked = true;
    history();
    toast("Проверено");
    return;
  }
  if (a === "morehistory") {
    const r = await api("/api/history?before=" + encodeURIComponent(S.cursor));
    S.history = S.history.concat(r.items);
    S.cursor = r.next;
    history();
    return;
  }
  if (a === "catmore")
    return catSearch(document.querySelector("#searchfood").value, true);
  if (a === "removeentry") {
    if (!window.confirm("Удалить эту запись из дневника?")) return;
    await api(
      "/api/entries/" + encodeURIComponent(edit.external_id) + "/remove",
      "POST",
      { revision: edit.revision },
    );
    modal.close();
    toast("Запись удалена");
    return show("diary");
  }
  if (["confirmjob", "discardjob", "undojob"].includes(a)) {
    await api(
      "/api/commands/" +
        id +
        "/" +
        { confirmjob: "apply", discardjob: "discard", undojob: "undo" }[a],
      "POST",
    );
    toast(a === "confirmjob" ? "Записано" : "Отменено");
    return show(S.page);
  }
  if (a === "clarify") {
    const j = await api("/api/commands/" + id);
    S.date = j.day;
    S.reply = j;
    S.draft = "";
    await show("diary");
    const el = document.querySelector("#phrase");
    el.placeholder = "Ответ на уточнение: " + j.message;
    el.focus();
    return;
  }
  if (a === "bridgekey") {
    if (
      S.profile.bridge_enabled &&
      !confirm("Заменить ключ? На телефоне придётся ввести новый.")
    )
      return;
    const r = await api("/api/settings/bridge-token", "POST");
    S.profile.bridge_enabled = true;
    settings();
    modalOpen(
      `<div class="form"><h2>Подключить телефон</h2><label>Адрес дневника<input readonly value="${h(location.origin)}"></label><p class="miniText">Ключ показывается один раз. Введи его только в своём Android-компаньоне.</p><code class="secret" id="bridgeSecret">${h(r.token)}</code><div class="actions">${btn("copytoken", "Скопировать", "btn")}${btn("close", "Готово", "primary")}</div></div>`,
    );
    return;
  }
  if (a === "copytoken") {
    try {
      await navigator.clipboard.writeText(
        document.querySelector("#bridgeSecret").textContent,
      );
      toast("Скопировано");
    } catch {
      toast("Выдели ключ и скопируй вручную");
    }
    return;
  }
  if (a === "bridgerevoke") {
    if (!confirm("Отключить экспорт для телефона?")) return;
    await api("/api/settings/bridge-token", "DELETE");
    return show("settings");
  }
  if (a === "logout") {
    if (!confirm("Выйти и удалить ключ этого браузера? Для повторного входа понадобится новая ссылка или настроенный пароль.")) return;
    await api("/api/logout", "POST");
    Object.assign(S, {
      csrf: "",
      profile: null,
      draft: "",
      job: null,
      d: null,
      foods: [],
      history: [],
      recent: [],
      reply: null,
      week: [],
    });
    login();
  }
}
root.addEventListener("click", click);
box.addEventListener("click", click);
async function click(e) {
  const b = e.target.closest("button[data-action]");
  if (!b) return;
  e.preventDefault();
  try {
    await handleAct(b);
  } catch (err) {
    toast(err.message);
  }
}
function formError(form, e) {
  const el = form.querySelector(".errorline");
  if (el) el.textContent = e.message;
  else toast(e.message);
}
async function submitForm(ev) {
  ev.preventDefault();
  const form = ev.target,
    f = new FormData(form),
    get = (k) => String(f.get(k) ?? "").trim();
  const submit = form.querySelector("button[type=submit],button:not([type])");
  if (submit) submit.disabled = true;
  try {
    if (form.id === "loginForm") {
      let r = await api("/api/login", "POST", {
        password: String(f.get("password")),
      });
      S.csrf = r.csrf;
      S.profile = null;
      return await show("diary");
    }
    if (form.id === "inputForm") {
      const el = document.querySelector("#phrase"),
        text = el.value.trim();
      if (!text) return;
      const fingerprint = [S.date, S.reply?.id ?? "", text].join("|");
      if (S.requestKey?.fingerprint !== fingerprint)
        S.requestKey = { fingerprint, key: key() };
      const j = await api("/api/commands", "POST", {
        text,
        day: S.date,
        key: S.requestKey.key,
        reply_to: S.reply?.id ?? null,
      });
      S.job = j;
      S.activeJobId = j.id;
      S.draft = "";
      S.reply = null;
      S.requestKey = null;
      el.value = "";
      document.querySelector("#jobarea").innerHTML = jobView(j);
      clearTimeout(timer);
      await poll(j.id);
      return;
    }
    if (form.id === "portionForm" || form.id === "editForm") {
      const data = {
        day: get("day"),
        local_time: get("local_time") || null,
        meal: get("meal") || "Без приёма",
        quantity: Number(get("quantity")),
        status: f.has("assumed") ? "assumed" : "confirmed",
        note: get("note"),
      };
      if (form.id === "portionForm") {
        let ek = form.dataset.entrykey;
        if (!ek) {
          ek = key();
          form.dataset.entrykey = ek;
        }
        await api("/api/entries", "POST", {
          ...data,
          external_id: ek,
          food_id: selected.id,
          source: "Ручной ввод",
        });
      } else
        await api(
          "/api/entries/" + encodeURIComponent(edit.external_id),
          "PUT",
          { ...data, revision: edit.revision },
        );
      modal.close();
      toast("Сохранено");
      return await historyDate(data.day);
    }
    if (form.id === "foodForm") {
      const nu = {};
      for (const k of Object.keys(labels))
        nu[k] = get(k) === "" ? null : Number(get(k));
      const servings = get("servings")
        .split("\n")
        .filter(Boolean)
        .map((line) => {
          const m = line.match(/^(.+?)\s*=\s*(\d+(?:[.,]\d+)?)$/);
          if (!m) throw Error("Порция записывается так: чашка = 250");
          return {
            name: m[1].trim(),
            quantity: Number(m[2].replace(",", ".")),
          };
        });
      const food = {
        id: selected?.id ?? "food-" + key(),
        name: get("name"),
        unit: get("unit"),
        base_qty: Number(get("base_qty")),
        nutrients: nu,
        estimated: f.getAll("est"),
        source: get("source"),
        aliases: get("aliases")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        servings,
        recipe: selected?.recipe ?? [],
      };
      if (selected)
        await api("/api/foods/" + encodeURIComponent(selected.id), "PUT", {
          previous: selected.etag,
          food,
        });
      else await api("/api/foods", "POST", food);
      modal.close();
      toast("Карточка сохранена");
      return await show("catalog");
    }
    if (form.id === "recipeForm") {
      if (!recipeRows.length) throw Error("Добавь хотя бы один ингредиент");
      await api("/api/recipes", "POST", {
        id: "dish-" + key(),
        name: get("name"),
        base_qty: Number(get("yield_qty")),
        unit: get("unit"),
        recipe: recipeRows.map(({ food_id, quantity }) => ({
          food_id,
          quantity,
        })),
      });
      modal.close();
      toast("Блюдо добавлено");
      return await show("catalog");
    }
    if (form.id === "profile") {
      await api("/api/profile", "PUT", {
        timezone: get("timezone"),
        kcal_goal: Number(get("kcal_goal")),
        protein_min: Number(get("protein_min")),
        protein_max: Number(get("protein_max")),
        rules: get("rules")
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
      });
      toast("Сохранено");
      return await show("settings");
    }
  } catch (e) {
    formError(form, e);
  } finally {
    if (submit && submit.isConnected) submit.disabled = false;
  }
}
root.addEventListener("submit", submitForm);
box.addEventListener("submit", submitForm);
document.addEventListener("input", (e) => {
  if (e.target.id === "phrase") {
    S.draft = e.target.value;
    return;
  }
  if (e.target.id === "ingsearch") {
    clearTimeout(searchTimer);
    let q = e.target.value;
    searchTimer = setTimeout(async () => {
      try {
        const list = await api(
          "/api/foods?q=" + encodeURIComponent(q) + "&limit=80",
        );
        const el = document.querySelector("#ing");
        if (el && document.querySelector("#ingsearch")?.value === q)
          el.innerHTML = list.items
            .map(
              (f) =>
                '<option value="' +
                h(f.id) +
                '">' +
                h(f.name) +
                " (" +
                h(units[f.unit]) +
                ")</option>",
            )
            .join("");
      } catch (err) {
        toast(err.message);
      }
    }, 160);
    return;
  }
  if (e.target.id === "picksearch" || e.target.id === "searchfood") {
    clearTimeout(searchTimer);
    let id = e.target.id,
      q = e.target.value;
    searchTimer = setTimeout(() => {
      (id === "picksearch" ? pickerSearch(q) : catSearch(q)).catch((e) =>
        toast(e.message),
      );
    }, 160);
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "selectdate" && e.target.value)
    historyDate(e.target.value).catch((err) => toast(err.message));
});
document.addEventListener("keydown", (e) => {
  if (
    e.target.id === "phrase" &&
    e.key === "Enter" &&
    (e.ctrlKey || e.metaKey)
  ) {
    e.preventDefault();
    e.target.form.requestSubmit();
  }
});
modal.addEventListener("close", () => {
  box.replaceChildren();
  selected = null;
  edit = null;
  recipeRows = [];
});
(async () => {
  try {
    const match = /^#device=([a-zA-Z0-9_-]{43})$/.exec(location.hash);
    if (match) {
      window.history.replaceState(null, "", "/");
      return login(match[1]);
    }
    let r = await api("/api/session");
    passwordEnabled = r.password_enabled;
    if (!r.authenticated) return login();
    S.csrf = r.csrf;
    await show("diary");
  } catch (e) {
    root.removeAttribute("aria-busy");
    root.innerHTML = '<p class="loading errorline">' + h(e.message) + "</p>";
  }
})();