import { reminderUI } from "./reminders.js";
import { calendarFor, clockSnapshot, deviceZone, diaryMinute } from "./diary-clock.js";
import { assessGoal, defaultReviewTime, goalSymbols, goalSummary, localMinute, reviewMinute } from "./goals.js";
import { fiberText, fiberInput, fiberSettings } from "./fiber.js";
import { makePlanner } from "./planner.js";
import { openLabel } from "./labels.js";
const root = document.querySelector("#root"),
  modal = document.querySelector("#modal"),
  box = document.querySelector("#modalbody");
const S = {
  csrf: "",
  page: "diary",
  date: "",
  profile: null,
  followToday: true,
  pendingToday: false,
  fiberRoutine: null,
  d: null,
  week: [],
  foods: [],
  catalogScope: "active",
  job: null,
  history: [],
  cursor: null,
  draft: "",
  requestKey: null,
  activeJobId: null,
  days: 7,
  metric: "kcal",
  trendDay: null,
  queries: new Map(),
  serial: 0,
  reply: null,
  submittingCommand: false,
  resettingCommand: false,
};
const labels = {
  kcal: "Энергия",
  protein: "Белки",
  fat: "Жиры",
  carbs: "Углеводы",
  sat_fat: "Насыщенные жиры",
  fiber: "Клетчатка",
};
const units = { g: "г", ml: "мл", pc: "шт." };
const navs = [
  ["diary", "Дневник", "book"],
  ["catalog", "Каталог", "grid"],
  ["planner", "План", "food"],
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
let commandWatch = null;
let toastTimer = 0,
  searchTimer = 0;
function toast(t) {
  const v = document.querySelector("#toast");
  v.textContent = t;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (v.textContent = ""), 3600);
}
async function api(url, method = "GET", data, signal) {
  const opts = { method, signal, credentials: "same-origin", headers: {"X-Device-Timezone": deviceZone()} };
  if (method !== "GET") {
    opts.headers["X-CSRF-Token"] = S.csrf;
    if (data !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(data);
    }
  }
  const res = await fetch(url, opts);
  if (res.status === 401 && url !== "/api/login" && url !== "/api/device") {
    S.csrf = "";
    login();
  }
  let obj;
  try {
    obj = await res.json();
  } catch {
    throw Object.assign(Error("Сервер не ответил в формате дневника."), {status: res.status});
  }
  if (!res.ok) {
    throw Object.assign(Error(
      typeof obj.detail === "string"
        ? obj.detail
        : "Не удалось выполнить запрос.",
    ), {status: res.status});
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
  const quickEntry = S.page === "diary" ? btn("focusentry", ic("plus", 16) + " Записать еду", "quick-entry") : "";
  root.innerHTML = `<div class="layout"><aside class="side" aria-label="Разделы">${brand()}${navLinks()}</aside><div class="main"><div class="topbar"><span class="eyebrow">Личный дневник питания</span>${brand(true)}${quickEntry}</div>${s}</div><nav class="bottomnav" aria-label="Мобильная навигация">${navLinks()}</nav></div>`;
}
let passwordEnabled = false;
function login(code = "") {
  stopCommandWatch();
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
  const t = d?.totals?.[k];
  return t?.value != null ? t : null;
}
function nt(d, k) {
  const v = agg(d, k);
  return v
    ? (v.estimated ? "≈" : "") + fmt(v.value) + (v.missing ? " + ?" : v.uncertain ? " (?)" : "")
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
    (k) => agg(d,k)?.missing > 0 || agg(d,k)?.uncertain,
  );
  return found
    ? '<p class="statsnote">«+ ?» — известная часть суммы. «(?)» — итог требует сверки.</p>'
    : "";
}
const goalFields = ["kcal_goal", "protein_min", "protein_max", "fat_min", "fat_max", "carbs_min", "carbs_max", "sat_fat_max", "fiber_min"];
const goalKeys = ["kcal", "protein", "fat", "carbs", "sat_fat", "fiber"];
const goal = (d, key) => assessGoal(d, key, S.profile);
const goalTone = g => "tone-" + (g?.tone ?? "plain");
function caption(g) {
  if (!g) return "";
  return '<span class="goal-caption"><span class="status-symbol" aria-hidden="true">' +
    goalSymbols[g.tone] + '</span>' + h(g.note) + '</span>';
}
function goalLine(d, key, g = goal(d, key)) {
  if (!g) return "";
  const progress = g.tone === "unknown" ? "" :
    '<progress aria-hidden="true" max="' + g.limit + '" value="' +
    Math.max(0, Math.min(g.value, g.limit)) + '"></progress>';
  const context = g.qualifier ? '<span class="goal-quality' + (g.partial ? '' : ' sr') + '">' + h(g.qualifier) + '</span>' : "";
  return '<div class="goal-line goal-' + g.tone + '" data-goal="' + key + '">' + progress +
    '<div class="goal-copy">' + caption(g) + '<span class="goal-target">' + h(g.target) + '</span></div>' + context + '</div>';
}
const energyGlyph = '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m13.5 2-9 12H11l-.5 8 9-12H13z"/></svg>';
function hero(d) {
  const g = goal(d, "kcal");
  return '<section class="hero goal-surface ' + goalTone(g) + '" aria-label="Калории за день">' +
    '<div class="energy-heading"><span>Энергия за день</span>' + energyGlyph + '</div>' +
    '<p class="value"><b>' + h(nt(d,"kcal")) + '</b><small>ккал</small></p>' + goalLine(d, "kcal", g) + '</section>';
}
function dailyBalance(d) {
  const goals = goalKeys.map(k => goal(d, k));
  const metrics = d.count || d.reference ? goalKeys.slice(1) : d.fiber_adjustment?.added_grams ? ["fiber"] : [];
  const configured = metrics.filter(k => goal(d,k));
  const untracked = metrics.filter(k => !goal(d,k));
  const summary = goalSummary(goals);
  const allMet = summary && goals.filter(Boolean).every(g => g.within);
  const rows = configured.map(k => {
    const g = goal(d, k);
    return '<div class="nutrient-row goal-surface ' + goalTone(g) + '"><div class="nutrient-reading"><span>' + labels[k] +
      '</span><strong>' + h(nt(d,k)) + ' <small>г</small></strong></div>' + goalLine(d,k,g) + '</div>';
  }).join("");
  const approximate = goalKeys.some(k => agg(d, k)?.estimated);
  const partial = d.reference && d.reference.completeness !== "final";
  const raw = untracked.map(k => '<div><dt>' + labels[k] + '</dt><dd>' + h(nt(d,k)) + ' г</dd></div>').join("");
  return '<section class="card balance-card' + (partial ? ' balance-partial' : '') + '"><header class="balance-heading"><h2>Баланс дня</h2>' +
    (summary ? '<span class="balance-score' + (allMet ? ' all-met' : '') + '">' + (allMet ? '✓ ' : '') + h(summary) + '</span>' : '') + '</header>' +
    hero(d) + (rows ? '<div class="nutrient-lines">' + rows + '</div>' : '') +
    (raw ? '<dl class="untargeted">' + raw + '</dl>' : '') +
    '<div class="fiber-allowance"><span>' + h(fiberText(d.fiber_adjustment)) + '</span>' +
    btn("editfiber", "Поправка на клетчатку", "quiet", idAttr("day", d.day)) + '</div>' +
    ((approximate || partial) ? '<p class="balance-footnote">' + [partial && "День записан не полностью", approximate && "≈ Приблизительные значения"].filter(Boolean).join(" · ") + '</p>' : '') + totalsNote(d) + '</section>';
}
function goalSettings(p) {
  const input = (key, label) => '<label>' + h(label) + '<input type="number" step="any" min="0.00001" name="' +
    key + '" placeholder="Не задано" value="' + h(p[key] ?? "") + '"></label>';
  return '<p class="miniText">Пустое поле отключает ориентир. В дневнике останется только съеденное количество без цветной шкалы.</p>' +
    input("kcal_goal", "Энергия, ккал") +
    ["protein","fat","carbs"].map(k => '<fieldset class="goal-fields"><legend>' + labels[k] + ', г</legend><div class="grid">' +
      input(k+"_min","От") + input(k+"_max", ["protein","carbs"].includes(k) ? "Верхний ориентир" : "До") + '</div></fieldset>').join("") +
    '<div class="grid">' + input("sat_fat_max","Насыщенные жиры: не более, г") + input("fiber_min","Клетчатка: не менее, г") + '</div>' +
    '<label for="goal-review-time">Оценивать недобор после<input type="time" step="60" required id="goal-review-time" name="goal_review_time" ' +
    'aria-describedby="review-time-help" value="' + h(p.goal_review_time ?? defaultReviewTime) +
    '"></label><p class="miniText" id="review-time-help">По местному времени устройства</p>';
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
      const g = goal(data[i], "kcal");
      return `<g class="week-day ${goalTone(g)}"><title>${shortDate(data[i].day)}: ${v === null ? "нет записи" : fmt(v) + " ккал"}${g ? " · " + h(g.note) : ""}</title><rect x="${xx}" y="${76 - hh}" width="${Math.max(1, step * 0.54)}" height="${hh}" rx="${Math.min(3, hh / 2)}"/><text x="${i * step + step / 2}" y="96" text-anchor="middle" fill="#4a6251" font-size="11">${h(label)}</text></g>`;
    })
    .join("");
  return `<svg class="bars" viewBox="0 0 300 102" role="img" aria-label="Энергия по дням; без записи показан прочерк">${bars}</svg>`;
}
function goalLegend(d, key) {
  if (!goal(d, key)) return "";
  return '<div class="goal-legend" aria-label="Цвета графика"><span class="tone-met">В норме</span>' +
    '<span class="tone-progress">День идёт</span><span class="tone-working">Стоит обратить внимание</span>' +
    '<span class="tone-over">Вне цели</span></div>';
}
function weekCard() {
  let n = S.week.filter((x) => agg(x, "kcal") != null).length;
  return `<section class="card weekcard"><h2>Неделя</h2><p class="miniText">Энергия по дням</p>${chart(S.week)}${goalLegend(S.d, "kcal")}<small class="miniText">Дней с данными: ${n} из ${S.week.length}</small></section>`;
}
function shortcuts() {
  const list = S.foods.slice(0, 4);
  return `<section class="card shortcuts desktopshort"><h2>Часто добавляю</h2>${
    list
      .map((f, i) => {
        return `<div class="quick"><span class="tile ${bgs[i % 3]}">${ic(foodIcon(f.name))}</span><div class="grow"><strong>${h(f.name)}</strong><div class="miniText">${portionSummary(f)}</div></div>${btn("pick", ic("plus", 18), "mini", idAttr("id", f.id) + ' aria-label="Выбрать порцию"')}</div>`;
      })
      .join("") || '<p class="miniText">Добавь первое блюдо в каталог.</p>'
  }${btn("nav", "Открыть каталог", "plainlink", 'data-page="catalog"')}</section>`;
}
const continuationStates = ["clarify", "answer", "review", "failed"];
const unfinishedStates = ["queued", "working", ...continuationStates];
const continuation = () => continuationStates.includes(S.job?.state) ? S.job : null;
const commandPending = () => S.submittingCommand || S.resettingCommand || ["queued", "working"].includes(S.job?.state);
const phrasePlaceholder = () => S.job?.state === "clarify" ? "Ответь на уточнение…" :
  continuation() ? "Продолжи вопрос или уточни запись…" :
  "Например: кофе и четыре сырника. Или: сколько белка осталось?";
function syncComposerControls() {
  const phrase = root.querySelector("#phrase");
  if (phrase) phrase.placeholder = phrasePlaceholder();
  const send = root.querySelector('#inputForm [type="submit"]');
  if (send) send.disabled = commandPending();
  const reset = root.querySelector('[data-action="newquestion"]');
  if (reset) reset.disabled = S.submittingCommand || S.resettingCommand;
}
function composer() {
  return `<section class="card composer"><div class="between composer-head"><h2>Что добавить?</h2><div class="row"><span class="pill">Codex</span>${btn("newquestion", "Новый вопрос", "quiet", 'aria-label="Новый вопрос"')}</div></div><form id="inputForm"><label for="phrase" class="sr">Запись или вопрос о питании</label><textarea id="phrase" required maxlength="3000" rows="2" placeholder="${h(phrasePlaceholder())}">${h(S.draft)}</textarea><div class="between"><div class="row">${btn("manual", "Из списка", "quiet")}${btn("labelphoto", "Фото этикетки", "quiet")}</div><button class="primary" type="submit" ${commandPending() ? "disabled" : ""}>${ic("send", 17)} Отправить</button></div></form><div id="jobarea" class="statusarea" aria-live="polite">${jobView(S.job)}</div></section>`;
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
  continued: "Продолжено",
  undone: "Запись отменена",
};
function jobView(j) {
  if (!j) return "";
  let status = j.state;
  const opts = idAttr("id", j.id);
  const history = j.conversation?.length
    ? '<details class="dialogue-history"><summary>Предыдущие сообщения (' + j.conversation.length + ')</summary>' +
      j.conversation.map(turn => '<div class="dialogue-turn"><p><b>Ты:</b> ' + h(turn.request) + '</p><p><b>Codex:</b> ' + h(turn.response) + '</p></div>').join("") + '</details>'
    : "";
  const lines = (j.actions ?? [])
    .map(
      (a) =>
        `<li>${(["review","continued","discarded"].includes(status) ? { add: "Добавить", update: "Изменить", remove: "Удалить" } : { add: "Добавлено", update: "Изменено", remove: "Удалено" })[a.kind]}: ${h(a.name)}${a.quantity != null ? " · " + fmt(a.quantity) + " " + h(units[a.unit] ?? a.unit) : ""} · ${shortDate(a.day)}${a.estimated_new ? " · оценка" : ""}${a.archive_name ? `<br><b>${status==="applied"?"Возвращена":"Вернуть из архива"}: ${h(a.archive_name)}</b>${Object.keys(a.archive_added??{}).length ? `<br>Дополнения за ${fmt(a.archive_base)} ${h(units[a.unit])}: ${Object.entries(a.archive_added).map(([k,v])=>h(labels[k])+" ≈"+fmt(v)+" "+unit(k)).join(" · ")}` : ""}` : ""}</li>`,
    )
    .join("");
  return `<div class="notice ${status === "failed" ? "err" : ""}"><strong>${h(stlabel[status] ?? status)}</strong>${history}${j.error ? "<p>" + h(j.error) + "</p>" : ""}${["answer", "clarify", "review", "continued", "applied"].includes(status) && j.message ? "<p>" + h(j.message) + "</p>" : ""}${lines ? '<ul class="reviewlist">' + lines + "</ul>" : ""}<div class="row">${status === "review" ? btn("confirmjob", "Записать", "primary", opts) + btn("discardjob", "Не записывать", "quiet", opts) : ""}${["queued","working"].includes(status) ? btn("discardjob", "Отменить", "quiet", opts) : ""}${status === "applied" ? btn("undojob", "Отменить запись", "quiet", opts) : ""}${status === "clarify" ? btn("clarify", "Ответить на уточнение", "btn", opts) : ""}</div></div>`;
}
function entryDetails(e, editable = true) {
  return `<div class="detail"><dl>${Object.keys(labels)
    .map((k) => `<dt>${labels[k]}</dt><dd>${h(amt(e, k))}</dd>`)
    .join(
      "",
    )}</dl>${e.note ? '<p class="miniText">' + h(e.note) + "</p>" : ""}${e.source ? '<p class="miniText">Источник: ' + h(e.source) + "</p>" : ""}<div class="row">${editable ? btn("editentry", "Исправить", "btn", idAttr("id", e.external_id)) : ""}</div></div>`;
}
function meals(d, editable = true) {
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
      return `<section class="card"><div class="between mealtitle"><h3>${h(m)}</h3><span class="miniText">${known.length ? fmt(sum) + (confirmed.length > known.length ? " + ?" : "") : "—"} ккал</span></div>${es.map((e) => `<details class="entryline"><summary class="foodrow"><span class="tile ${bgs[i++ % 3]}">${ic(foodIcon(e.name))}</span><div class="grow"><strong>${h(e.name)}</strong><div class="miniText">${e.local_time ? h(e.local_time) + (e.calendar_day && e.calendar_day !== e.day ? " (+1 день)" : "") + " · " : ""}${fmt(e.quantity)} ${h(units[e.unit])} ${e.status === "assumed" ? '<span class="badge amber">предположение</span>' : ""}</div></div><span class="cal">${e.estimated?.includes("kcal") ? "≈" : ""}${fmt(e.nutrients.kcal)}</span></summary>${entryDetails(e, editable)}</details>`).join("")}</section>`;
    })
    .join("");
}
function refNote(d) {
  return archiveNote(d);
}
function overnightNote() {
  return S.date === S.profile.today && clockSnapshot().clock < "03:00" ? "До 03:00 продолжается этот день" : "";
}
function titleDate() {
  return `<div class="heading" id="diary-heading"><div><h1>${S.date === S.profile.today ? "Сегодня" : "Дневник"}</h1><p class="date">${h(longDate(S.date))}</p><small class="miniText" id="overnight-note">${overnightNote()}</small></div><div class="datepick"><label class="sr" for="selectdate">День дневника</label><input id="selectdate" type="date" value="${h(S.date)}"></div></div>`;
}
function daySections(d) {
  const assume = d.entries.filter(e => e.status === "assumed").length;
  return `${assume ? '<p class="miniText">Предположения: ' + assume + ". Не включены в подтверждённые итоги.</p>" : ""}${refNote(d)}<div class="between sectionheading"><h2>Приёмы пищи</h2>${btn("manual", ic("plus", 17) + " Добавить", "quiet")}</div>${meals(d)}`;
}
function refreshHeading() {
  const header = root.querySelector("#diary-heading");
  if (!header) return;
  header.querySelector("h1").textContent = S.date === S.profile.today ? "Сегодня" : "Дневник";
  header.querySelector(".date").textContent = longDate(S.date);
  header.querySelector("#overnight-note").textContent = overnightNote();
  header.querySelector("input").value = S.date;
}
function diary() {
  shell(titleDate() +
    `<div class="deck"><div class="stack">${dailyBalance(S.d)}${composer()}<div class="stack" id="day-sections">${daySections(S.d)}</div></div><aside class="stack">${shortcuts()}${weekCard()}</aside></div>`);
}
const requiredCard = ["kcal", "protein", "fat", "carbs", "sat_fat"];
function foodNumber(f, k, scale = 1) {
  const v = f.nutrients[k];
  return v == null ? "—" : (f.estimated?.includes(k) ? "≈" : "") + fmt(v * scale);
}
function catalogQuality(f) {
  const unknown = requiredCard.filter((k) => f.nutrients[k] == null);
  const approx = (f.estimated ?? []).filter((k) => Object.hasOwn(labels, k) && f.nutrients[k] != null);
  const details = [];
  if (f.archived) details.push("Карточка в архиве");
  if (unknown.length) details.push("Уточнить: " + unknown.map(k => labels[k].toLowerCase()).join(", "));
  if (approx.length) details.push("Оценка: " + approx.map(k => labels[k].toLowerCase()).join(", "));
  return details.length ? '<p class="miniText">' + h(details.join(" · ")) + '</p>' : "";
}
function listFoods(items) {
  return (
    items
      .map((f, i) => {
        const qty = initialQuantity(f), scale = qty / f.base_qty;
        const numbers = Object.keys(labels)
          .map(k => `<dt>${h(labels[k])}</dt><dd>${foodNumber(f,k)}${f.nutrients[k] == null ? "" : " " + unit(k)}</dd>`).join("");
        return `<article class="card catalog-card"><div class="row"><span class="tile ${bgs[i % 3]}">${ic(foodIcon(f.name))}</span><h2 class="grow">${h(f.name)}</h2></div><p class="catalog-portion">${portionSummary(f)}</p>${otherPortions(f)}<div class="secondary"><span>Б ${foodNumber(f,"protein",scale)}</span><span>Ж ${foodNumber(f,"fat",scale)}</span><span>У ${foodNumber(f,"carbs",scale)}</span><span>НЖ ${foodNumber(f,"sat_fat",scale)}</span></div>${catalogQuality(f)}<details class="catalog-details"><summary>Все показатели за ${fmt(f.base_qty)} ${h(units[f.unit])}</summary><div class="detail"><dl>${numbers}</dl></div></details><div class="row">${f.archived ? "" : btn("pick", "Добавить порцию", "btn", idAttr("id", f.id))}${btn("foodsettings", f.archived ? "Уточнить карточку" : ic("edit", 17), "quiet", idAttr("id", f.id) + ' aria-label="Изменить карточку"')}</div></article>`;
      })
      .join("") || '<div class="empty">Ничего не найдено.</div>'
  );
}
function catalog() {
  shell(
    `<div class="heading"><div><h1>Каталог</h1><p class="date">Знакомые продукты, блюда и порции</p></div></div><div class="catalog-tools"><label class="sr" for="searchfood">Найти продукт</label><input class="search" id="searchfood" type="search" placeholder="Название или синоним"><label>Показать<select id="catalogscope">${[["active","В каталоге"],["review","Требуют уточнения"],["archived","В архиве"]].map(([v,n]) => `<option value="${v}" ${S.catalogScope === v ? "selected" : ""}>${n}</option>`).join("")}</select></label>${btn("newfood", ic("plus", 16) + " Новый продукт", "primary")}${btn("recipe", "Составить блюдо", "btn")}</div><div class="gridcards" id="foodlist">${listFoods(S.foods)}</div><div id="foodmore"></div>`,
  );
}
function historyRows() {
  return S.history.map(d => '<button class="historyrow between" data-action="archive-day" data-day="'+h(d.day)+'"><span>'+h(longDate(d.day))+' · '+h(d.day.slice(0,4))+'</span><strong>'+h(nt(d,"kcal"))+' ккал</strong></button>').join("") || '<p class="miniText">Записанных дней пока нет.</p>';
}
function archive() {
  return '<div class="stack overview-archive"><details class="card"><summary>Все записанные дни</summary><div id="archive-list">'+historyRows()+'</div><div id="archive-more">'+(S.cursor ? btn("morehistory","Более ранние дни") : "")+'</div></details>'+
    '<div id="review-archive">'+reviewCard()+'</div><details class="card"><summary>Последние запросы к Codex</summary><div class="jobs">'+(S.recent||[]).map(j=>'<details><summary class="between"><span>'+h(j.text)+'</span><span class="badge">'+h(stlabel[j.state]??j.state)+'</span></summary>'+jobView(j)+'</details>').join("")+
    (!(S.recent||[]).length ? '<p class="miniText">Запросов ещё нет.</p>' : '')+'</div></details></div>';
}
let mealRead=0;
async function selectedMeals(dt) {
  const n=++mealRead, area=root.querySelector("#overview-meals");
  if(!area)return;
  area.textContent="Загружаем записи…";
  try {
    const d=await api("/api/days/"+dt);
    if(n!==mealRead||!area.isConnected||S.trendDay!==dt)return;
    area.innerHTML=d.entries.length ? meals(d,false) : '<p class="miniText">За этот день нет отдельных записей.</p>';
  } catch(e){if(n===mealRead && area.isConnected)area.textContent=e.message;}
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
const quality = (d) => {
  if (!d.reference) return d.count ? "По записям" : d.fiber_adjustment?.added_grams ? "Внесена поправка на клетчатку" : "Нет записей";
  return ({final: "Итог из дневника", partial: "Неполный день", unknown: "По дневнику · полнота не подтверждена"})[d.reference.completeness ?? "unknown"];
};
function archiveNote(d, metric = "kcal") {
  if (!d.reference) return "";
  const a = d.reference.nutrients[metric], t = agg(d, metric);
  const items = d.confirmed?.[metric];
  const val = (n, approx) => (approx ? "≈" : "") + fmt(n) + " " + unit(metric);
  let lines = [];
  if (a != null) {
    lines.push("В исходном дневнике: " + val(a, d.reference.estimated?.includes(metric)) + ".");
    if (t?.source === "archive" && t.adjustment)
      lines.push("Изменения после переноса: " + (t.adjustment > 0 ? "+" : "") + val(t.adjustment, false) + ".");
  }
  if (items?.value != null)
    lines.push("По отдельным записям: " + val(items.value, items.estimated) + (items.missing ? " (не все значения известны)." : "."));
  else lines.push("Подробных значений по продуктам нет.");
  if (t?.uncertain)
    lines.push("Эту сумму нужно сверить: по сохранившимся записям часть значений не восстановить.");
  return '<div class="ref"><strong>' + h(quality(d)) + '</strong><p class="miniText">' + h(lines.join(" ")) + '</p></div>';
}
function trendLabel(d, metric, g) {
  return shortDate(d.day) + ": " + (agg(d, metric) == null ? "нет данных" : nt(d, metric) + " " + unit(metric)) + (g ? " · " + g.note : "");
}
function trendBar(d, max, selected, metric) {
  const t = agg(d, metric), value = t?.value;
  const height = value == null ? 0 : Math.max(2, 88 * value / max);
  const g = goal(d, metric);
  const tip = trendLabel(d, metric, g);
  return '<button type="button" class="trend-day ' + goalTone(g) + '" data-action="trendday" data-day="' + d.day + '" aria-pressed="' + selected + '" tabindex="' + (selected ? 0 : -1) + '" aria-label="' + h(tip) + '">' +
    '<svg viewBox="0 0 24 96" preserveAspectRatio="none" aria-hidden="true">' +
    (height ? '<rect class="bar-value" x="2" width="20" rx="3" height="' + height + '" y="' + (94 - height) + '"/>' : '<path d="M7 92H17" class="bar-absent"/>') +
    '</svg><span>' + d.day.slice(8) + '</span></button>';
}
function trendDetail(d, metric) {
  const g = goal(d, metric);
  const other = Object.keys(labels).filter(k => k !== metric && agg(d,k)).map(k => {
    const point = goal(d,k);
    return '<div class="' + goalTone(point) + '"><dt>' + labels[k] + '</dt><dd>' + h(nt(d,k)) + ' ' + unit(k) +
      '</dd>' + (point ? '<small>' + caption(point) + '</small>' : '') + '</div>';
  }).join("");
  return '<header><p class="eyebrow">Выбранный день</p><h2>' + h(longDate(d.day)) + '</h2></header>' +
    '<div class="trend-metric goal-surface ' + goalTone(g) + '"><span>' + h(labels[metric]) + '</span><p class="trend-reading">' +
    h(nt(d, metric)) + ' <small>' + unit(metric) + '</small></p>' + goalLine(d,metric,g) + '</div>' +
    (metric === "fiber" && fiberText(d.fiber_adjustment) ? '<p class="miniText">' + h(fiberText(d.fiber_adjustment)) + '</p>' : '') +
    (d.reference ? archiveNote(d,metric) : '<p class="miniText">' + h(quality(d)) + '</p>') +
    '<dl class="trend-macros">' + other + '</dl>' +
    btn("date", d.count ? "Открыть записи за день →" : "Открыть день в дневнике →", "btn", idAttr("day", d.day));
}
function updateTrend(date, focus = false) {
  const d = S.week.find(day => day.day === date);
  if (!d) return;
  S.trendDay = date;
  for (const b of root.querySelectorAll(".trend-day")) {
    const active = b.dataset.day === date;
    b.setAttribute("aria-pressed", String(active));
    b.tabIndex = active ? 0 : -1;
    if (active) {
      // Only scroll the chart; don't pull the page away from its heading or detail panel.
      const rail = b.parentElement, left = b.offsetLeft;
      if (left < rail.scrollLeft) rail.scrollLeft = left;
      if (left + b.offsetWidth > rail.scrollLeft + rail.clientWidth)
        rail.scrollLeft = left + b.offsetWidth - rail.clientWidth;
      if (focus) b.focus({preventScroll: true});
    }
  }
  document.querySelector("#trend-detail").innerHTML = trendDetail(d, S.metric);
  selectedMeals(date);
}
function overview() {
  const metric = S.metric, periods = S.week;
  const selected = periods.find(x => x.day === S.trendDay) ??
        [...periods].reverse().find(x => agg(x, metric)?.value != null) ?? periods.at(-1);
  if (!selected) return;
  const max = Math.max(1, ...periods.map(x => agg(x, metric)?.value ?? 0));
  const usable = periods.map(x => [x, agg(x, metric)])
    .filter(([d,t]) => t?.value != null && !t.missing && !t.uncertain && d.reference?.completeness !== "partial");
  const mean = usable.length ? usable.reduce((a,[,t])=>a+t.value,0)/usable.length : null;
  const approx = usable.some(([,t]) => t.estimated) ? "≈" : "";
  shell('<div class="heading"><div><h1>Обзор</h1><p class="date">' + h(shortDate(periods[0].day)) + ' – ' + h(shortDate(periods.at(-1).day)) + '</p></div><label class="datepick"><span class="sr">Конец периода</span><input id="trend-end" type="date" value="' + h(S.date) + '"></label></div>' +
    '<div class="tabs" role="group" aria-label="Период">' + [7,30,90].map(n=>btn("span",n+" дней","btn",'data-days="'+n+'" aria-pressed="'+(n===S.days)+'"')).join("")+'</div>' +
    '<div class="overview-grid"><section class="card trend-detail" id="trend-detail" aria-live="polite"></section>' +
    '<section class="card trend-card"><div class="between"><h2>По дням</h2><label><span class="sr">Показатель графика</span><select id="trend-metric">' +
    Object.entries(labels).map(([k,label])=>'<option value="'+k+'" '+(metric===k?"selected":"")+'>'+h(label)+'</option>').join("") +
    '</select></label></div><div class="trend-rail bars" role="group" aria-label="Дни периода. Стрелки вправо и влево выбирают день.">'+
    periods.map(d=>trendBar(d,max,d.day===selected.day,metric)).join("")+'</div>'+goalLegend(selected,metric)+
    '<p class="miniText trend-hint">Нажми на столбик, чтобы увидеть день. Прочерк означает, что данных нет.</p></section>'+
    '<section class="card overview-foods"><h2>Приёмы пищи за выбранный день</h2><div id="overview-meals"></div></section>'+
    '<section class="card trend-stat" id="trend-average"><h2>Среднее за день</h2><strong>'+(mean==null?"—":approx+fmt(mean))+
    ' <small>'+unit(metric)+'</small></strong><p class="miniText">'+h(labels[metric])+' · Дней с данными: '+usable.length+' из '+periods.length+
    '. Неполные дни не включены.</p></section></div>'+archive());
  updateTrend(selected.day);
}

const reminders = reminderUI(api, toast, async () => {
  if (S.page !== "diary" && !modal.open) await show("diary");
});
window.addEventListener("hashchange",()=>{if(S.csrf)reminders.activate().catch(err=>toast(err.message));});
document.addEventListener('visibilitychange',()=>{if(!document.hidden && S.csrf)reminders.syncZone().catch(()=>{});});
function settings() {
  const p = S.profile;
  shell(
    `<div class="heading"><h1>Настройки</h1></div><div class="pageform spaced"><form id="profile" class="card form"><h2>Дневные ориентиры</h2>${goalSettings(p)}<label>Правила для Codex, по одному на строку<textarea name="rules" rows="6">${h(p.rules.join("\n"))}</textarea></label><div class="actions"><button class="primary" type="submit">Сохранить</button><span class="errorline" role="alert"></span></div></form>${fiberSettings(S.fiberRoutine)}<section id="reminder-settings" class="card spaced"></section><portion-install class="card spaced"></portion-install><section class="card spaced"><h2>Android · Health Connect</h2><p class="small">Компаньон передаёт подтверждённую еду из этого дневника в Health Connect. Отдельный ключ разрешает только чтение экспорта питания.</p><div class="row">${btn("bridgekey", p.bridge_enabled ? "Заменить ключ" : "Создать ключ", "btn")}${p.bridge_enabled ? btn("bridgerevoke", "Отозвать", "quiet") : ""}</div></section><section class="card spaced"><h2>Мои данные</h2><p class="miniText">Экспорт содержит продукты, правила, записи и контрольные итоги. Храни файл приватно. Резервная копия сервера дополнительно сохраняет журнал изменений.</p><div class="row"><a class="btn" href="/api/export" download>Скачать JSON</a>${btn("logout", "Выйти", "quiet")}</div></section></div>`,
  );
  reminders.settings(root.querySelector("#reminder-settings"));
}
// A phone may cross the configured review time while the owner is typing. Refresh only derived
// feedback: never rebuild the input form, change the selected date, or move focus.
function refreshGoalSurfaces() {
  if (!S.profile) return;
  if (S.page === "diary" && S.d) {
    const balance = root.querySelector(".balance-card"), week = root.querySelector(".weekcard");
    if (balance) balance.outerHTML = dailyBalance(S.d);
    if (week) week.outerHTML = weekCard();
  } else if (S.page === "overview") {
    const points = new Map(S.week.map(d => [d.day, d]));
    for (const b of root.querySelectorAll(".trend-day")) {
      const d = points.get(b.dataset.day);
      if (!d) continue;
      const g = goal(d, S.metric);
      b.className = "trend-day " + goalTone(g);
      b.setAttribute("aria-label", trendLabel(d, S.metric, g));
    }
    const detail = root.querySelector("#trend-detail"), day = points.get(S.trendDay);
    if (detail && day) {
      const fresh = document.createElement("template");
      fresh.innerHTML = trendDetail(day, S.metric);
      for (const sel of [".trend-metric", ".trend-macros"])
        detail.querySelector(sel)?.replaceWith(fresh.content.querySelector(sel));
    }
  }
}
let lastGoalPhase, goalClock;
function busyWithDay() {
  return modal.open || Boolean(S.draft.trim() || unfinishedStates.includes(S.job?.state)) ||
    Boolean(root.querySelector('#inputForm [type="submit"]:disabled'));
}
function watchGoalClock() {
  clearTimeout(goalClock);
  if (document.hidden) return;
  const now = new Date(), seen = clockSnapshot(now);
  if (S.profile) {
    const changedDay = S.profile.today !== seen.day;
    const zoneChanged = S.profile.timezone !== seen.zone;
    S.profile.timezone = seen.zone;
    S.profile.today = seen.day;
    if (zoneChanged) refreshFormZone(seen);
    if (changedDay && S.followToday) S.pendingToday = true;
    const cutoff = reviewMinute(S.profile);
    const late = diaryMinute(localMinute(now)) >= diaryMinute(cutoff);
    const phase = [seen.day, seen.calendar, seen.zone, cutoff, late].join("|");
    if (S.pendingToday && S.followToday && !busyWithDay()) {
      S.pendingToday = false; S.date = seen.day; S.requestKey = null; S.activeJobId = null; S.job = null;
      if (S.page === "diary" || S.page === "overview")
        show(S.page, true).catch(err => { S.pendingToday = true; toast(err.message); });
    } else if (lastGoalPhase !== undefined && phase !== lastGoalPhase) {
      refreshHeading();
      refreshGoalSurfaces();
    }
    if(S.page === "planner" && phase !== lastGoalPhase) planner.clock();
    lastGoalPhase = phase;
  }
  // Also detects a zone change on an already-open device. No polling of any API:
  // fetch the new view only when the logical day actually changes.
  goalClock = setTimeout(watchGoalClock, 60000 - now.getSeconds()*1000 - now.getMilliseconds());
}
function adoptProfile(profile) {
  const seen = clockSnapshot();
  S.profile = {...profile, today: S.profile?.today ?? seen.day, timezone: S.profile?.timezone ?? seen.zone};
  if (!S.date) S.date = seen.day;
  watchGoalClock();
}
document.addEventListener("visibilitychange", watchGoalClock);
window.addEventListener("focus", watchGoalClock);
watchGoalClock();

const planner=makePlanner({api,h,fmt,nt,unit,units,labels,goal,goalLine,goalTone,shortDate,longDate,
  field:(...args)=>field(...args),quantityField:(...args)=>quantityField(...args),portionFields,portionSummary,initialQuantity,validQuantity,readQuantity,formend:(...args)=>formend(...args),
  modalOpen,box,modal,shell,btn,key,active:()=>S.page==="planner" && !!S.csrf,toast});
let pendingProfileWrite = null, pendingFiberWrite = null;
async function show(page = S.page, rollover = false) {
  const seq = ++S.serial;
  S.page = page;
  stopCommandWatch();
  if (pendingProfileWrite || pendingFiberWrite) {
    // Navigation owns the destination. A pending save only updates the shared data.
    await Promise.allSettled([pendingProfileWrite, pendingFiberWrite]); // The submit handlers report failures.
    if (seq !== S.serial) return;
  }
  if (!S.profile) {
    const [profile, routine] = await Promise.all([api("/api/profile"), api("/api/fiber/routine/start", "POST")]);
    if (seq !== S.serial) return;
    adoptProfile(profile);
    S.fiberRoutine = routine;
  }
  if (page === "diary") {
    const [d, w, f, j] = await Promise.all([
      api("/api/days/" + S.date),
      api("/api/series?end=" + S.date + "&days=7"),
      api("/api/foods?limit=6"),
      api("/api/commands?limit=1&day=" + encodeURIComponent(S.date)),
    ]);
    if (seq !== S.serial) return;
    S.d = d;
    S.week = w.items;
    S.foods = f.items;
    S.job =
      j.items[0]?.day === S.date &&
      (j.items[0].id === S.activeJobId ||
        unfinishedStates.includes(j.items[0].state))
        ? j.items[0]
        : null;
    S.activeJobId = S.job?.id ?? null;
    if (rollover && root.querySelector("#day-sections")) {
      // Preserve the actual input node, draft, focus and caret.
      refreshHeading(); refreshGoalSurfaces();
      root.querySelector("#day-sections").innerHTML = daySections(S.d);
      root.querySelector("#jobarea").innerHTML = jobView(S.job);
    } else diary();
    syncComposerControls();
    if (S.job && ["queued", "working"].includes(S.job.state)) poll(S.job.id);
  } else if (page === "catalog") {
    let r = await api("/api/foods?limit=60&scope=" + S.catalogScope);
    if (seq !== S.serial) return;
    S.foods = r.items;
    S.catOffset = r.items.length;
    S.catTotal = r.total;
    catalog();
    catMore();
  } else if (page === "planner") {
    await planner.load();
  } else if (page === "overview") {
    const [r,c,v,w]=await Promise.all([api("/api/history"),api("/api/commands?limit=16"),api("/api/import-review"),api("/api/series?end="+S.date+"&days="+S.days)]);
    if (seq !== S.serial) return;
    S.review=v.items; S.history=r.items; S.cursor=r.next; S.recent=c.items; S.week=w.items;
    overview();
  } else {
    const [profile, routine] = await Promise.all([api("/api/profile"), api("/api/fiber/routine/start", "POST")]);
    if (seq !== S.serial) return;
    adoptProfile(profile);
    S.fiberRoutine = routine;
    settings();
  }
}
function historyDate(day, follow = false) {
  S.followToday = follow; S.pendingToday = false;
  S.activeJobId = null;
  S.date = day;
  S.reply = null;
  S.requestKey = null;
  return show("diary");
}
// Poll only the accepted command ID. A temporary outage must never resubmit a meal.
function stopCommandWatch() {
  const w = commandWatch;
  commandWatch = null;
  if (w) { clearTimeout(w.timer); w.controller?.abort(); }
}
function watching(w) {
  return commandWatch === w && S.page === "diary" && S.activeJobId === w.id && !!S.csrf;
}
function poll(id) {
  stopCommandWatch();
  const w = {id, timer: 0, failures: 0, controller: null};
  commandWatch = w;
  checkCommand(w);
}
function resumeCommand() {
  const w = commandWatch;
  if (w && watching(w) && !document.hidden && !w.controller) {
    clearTimeout(w.timer);
    checkCommand(w);
  }
}
document.addEventListener("visibilitychange", resumeCommand);
for (const event of ["focus", "online", "pageshow"]) window.addEventListener(event, resumeCommand);
async function checkCommand(w) {
  if (!watching(w) || document.hidden || S.resettingCommand || w.controller) return;
  const controller = new AbortController();
  w.controller = controller;
  // Bound this status GET, not Codex execution or the whole polling session.
  const timeout = setTimeout(() => controller.abort(), 12000);
  let next = 0;
  try {
    const j = await api("/api/commands/" + w.id, "GET", undefined, controller.signal);
    if (!watching(w) || S.resettingCommand) return;
    const changed = S.job?.state !== j.state || w.failures > 0;
    w.failures = 0;
    S.job = j;
    const area = root.querySelector("#jobarea");
    if (changed && area) area.innerHTML = jobView(j);
    syncComposerControls();
    if (["queued", "working"].includes(j.state)) {
      next = 1000;
    } else {
      stopCommandWatch();
      if (j.state === "applied") {
        const f = root.querySelector("#phrase");
        if (f) S.draft = f.value;
        // The result is already visible even if refreshing today's totals fails.
        show("diary").catch(e => toast(e.message));
      }
    }
  } catch (e) {
    if (!watching(w) || S.resettingCommand) return;
    const permanent = e.status >= 400 && e.status < 500 && ![408, 425, 429].includes(e.status);
    const area = root.querySelector("#jobarea");
    let hint = area?.querySelector(".poll-hint");
    if (area && !hint) {
      hint = document.createElement("p"); hint.className = "miniText poll-hint"; area.append(hint);
    }
    const message = permanent ? e.message : "Не удалось проверить ответ. Повторю автоматически, отправлять заново не нужно.";
    if (hint && hint.textContent !== message) hint.textContent = message;
    if (permanent) {
      stopCommandWatch();
      if (e.status === 404) {
        S.job = null; S.activeJobId = null;
        if (area) area.textContent = "Этот запрос больше не найден. Можно задать новый вопрос.";
        syncComposerControls();
      }
    } else next = Math.min(30000, 1000 * 2 ** Math.min(++w.failures, 5));
  } finally {
    clearTimeout(timeout);
    w.controller = null;
    if (next && watching(w) && !document.hidden) w.timer = setTimeout(() => checkCommand(w), next);
  }
}
function modalOpen(html) {
  box.innerHTML = html;
  if (!modal.open) modal.showModal();
  const focus = box.querySelector("input:not([type=hidden]),textarea,select");
  if (focus) {
    focus.focus();
    if (focus.hasAttribute("data-replace-amount")) focus.select();
  }
}
const field = (name, title, value, type = "text", extra = "") =>
  `<label>${title}<input type="${type}" name="${name}" value="${h(value)}" ${extra}></label>`;
const formend = (submit = "Сохранить", extra = "") =>
  `<p class="errorline" role="alert"></p><div class="actions">${extra}${btn("close", "Отмена", "quiet")}<button class="primary" type="submit">${submit}</button></div>`;
let selected = null,
  pendingFood = null,
  foodEntryMode = false,
  edit = null,
  recipeRows = [];
function mealField(v = "") {
  return `<label>Приём пищи<input name="meal" list="meals" maxlength="100" value="${h(v === "Без приёма" ? "" : v)}" placeholder="Необязательно"></label><datalist id="meals"><option>Завтрак</option><option>Обед</option><option>Ужин</option><option>Перекус</option></datalist>`;
}
// A nutrition basis and a saved serving describe different things. Previous
// multi-piece portions remain available as shortcuts, never an implicit order.
function initialQuantity(f) {
  // A piece always starts at one, even if a past meal contained several.
  if (f.unit === "pc") return 1;
  const saved = (f.servings ?? []).filter(s=>!s.learned);
  if (saved.length === 1) return saved[0].quantity;
  // Respect an explicitly named normal portion and retain a matching
  // nutrition basis, otherwise use the first saved option in catalog order.
  return saved.find(s => /обычн|стандартн|порция по этикетке/i.test(s.name))?.quantity ??
    saved.find(s => s.quantity === f.base_qty)?.quantity ??
    saved[0]?.quantity ?? f.base_qty;
}
function amountText(f, quantity) {
  return fmt(quantity) + " " + units[f.unit];
}
function portionSummary(f) {
  const qty = initialQuantity(f);
  const known = f.unit === "pc" || (f.servings ?? []).some(s => !s.learned && s.quantity === qty);
  return (known ? "Порция: " : "За ") + h(amountText(f, qty)) + " · " +
    foodNumber(f,"kcal",qty / f.base_qty) + " ккал";
}
function otherPortions(f) {
  const qty = initialQuantity(f);
  const opts = [...new Set((f.servings ?? []).map(s => s.quantity))].filter(n => n !== qty);
  return opts.length ? '<p class="miniText portion-other">Другие порции: ' +
    h(opts.slice(0,3).map(n => amountText(f,n)).join(" · ")) +
    (opts.length > 3 ? " и ещё " + (opts.length - 3) : "") + '</p>' : "";
}
function servingName(f, s) {
  const amount = amountText(f, s.quantity);
  if(s.learned)return amount;
  // Imported labels often consist only of the quantity; avoid showing it twice.
  const norm = v => v.replace(/\s/g,"").replace(",",".").replace(/\.$/,"").toLowerCase();
  return norm(s.name) === norm(amount) ? amount : s.name + " · " + amount;
}
function portionReadings(f, qty, live=false) {
  return '<span class="plan-readings portion-readings"'+(live?' data-basis="'+h(f.base_qty)+'" aria-live="polite"':'')+'>'+Object.keys(labels).filter(k=>k!=="kcal").map(k=>{
    const v=f.nutrients[k], unknown=v==null, approx=f.estimated?.includes(k)??false;
    return '<span class="plan-reading" data-nutrient="'+k+'"><span>'+h(labels[k])+'</span><b data-value="'+h(v??"")+'" data-approx="'+approx+'"'+(unknown?' class="plan-unknown"':'')+'>'+h(unknown?"Нет данных":(approx?"≈":"")+fmt(v*qty/f.base_qty)+" "+unit(k))+'</b></span>';
  }).join('')+'</span>';
}
function portionFields(f, full=false) {
  const qty = initialQuantity(f), saved = f.servings ?? [];
  const options = saved.length ? '<div class="portion-options"><span class="miniText">Сохранённые порции</span><div class="row">' +
    saved.map(s => btn("serving", h(servingName(f,s)), "btn serving-choice",
      idAttr("qty",s.quantity) + ' aria-pressed="' + (s.quantity === qty) + '"')).join("") +
    '</div></div>' : "";
  return '<p class="portion-reference miniText">На ' + h(amountText(f,f.base_qty)) + ' · ' +
    foodNumber(f,"kcal") + ' ккал</p>' + options + quantityField(f.unit,qty) +
    '<output class="portion-preview" aria-live="polite" data-base="' + h(f.base_qty) +
    '" data-kcal="' + h(f.nutrients.kcal ?? "") + '" data-approx="' + (f.estimated?.includes("kcal") ?? false) +
    '" data-unit="' + h(f.unit) + '">Выбрано: ' + h(amountText(f,qty)) + ' · ' +
    (f.nutrients.kcal==null?'Нет данных о калориях':foodNumber(f,"kcal",qty/f.base_qty)+' ккал') + '</output>' + (full?portionReadings(f,qty,true):"");
}
function validQuantity(raw) {
  const value = Number(raw);
  return /^(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/.test(raw) && value > 0 && value <= 999999 ? value : null;
}
function refreshPortionPreview(form) {
  const preview = form?.querySelector(".portion-preview");
  if (!preview) return;
  const qty = validQuantity(form.elements.quantity.value.trim().replace(",","."));
  for (const b of form.querySelectorAll(".serving-choice"))
    b.setAttribute("aria-pressed", String(qty !== null && Number(b.dataset.qty) === qty));
  const readings = form.querySelector(".portion-readings[data-basis]");
  if(readings){for(const node of readings.querySelectorAll("b[data-value]")){
    node.textContent=qty===null?"—":node.dataset.value===""?"Нет данных":
      (node.dataset.approx==="true"?"≈":"")+fmt(Number(node.dataset.value)*qty/Number(readings.dataset.basis))+" г";
  }}
  if (qty === null) { preview.textContent = "Укажи количество"; return; }
  const kcal = preview.dataset.kcal === "" ? "Нет данных о калориях" :
    (preview.dataset.approx === "true" ? "≈" : "") + fmt(Number(preview.dataset.kcal)*qty/Number(preview.dataset.base)) + " ккал";
  preview.textContent = "Выбрано: " + fmt(qty) + " " + units[preview.dataset.unit] + " · " + kcal;
}
const quantityField = (unitCode, qty) =>
  field("quantity", "Количество, " + units[unitCode], qty, "text",
    'inputmode="decimal" dir="ltr" autocomplete="off" data-replace-amount required');

function readQuantity(form) {
  const input = form.elements.quantity;
  const raw = input.value.trim().replace(",", ".");
  const value = validQuantity(raw);
  if (value === null) {
    input.focus();
    throw Error("Введи количество больше нуля и не больше 999 999. Можно дробное, например 0,5.");
  }
  return value;
}

function actualHint(form) {
  const note = form.querySelector(".actual-day"), date = form.elements.day?.value, time = form.elements.local_time?.value;
  if (!note || !date || !time || time >= "03:00") { if (note) note.textContent=""; return; }
  const unchanged = form.id === "editForm" && edit?.day === date && edit?.local_time === time;
  const civil = unchanged ? (edit.calendar_day || edit.day) : calendarFor(date, time);
  note.textContent = "Фактическая дата: " + shortDate(civil);
}
function refreshFormZone(seen) {
  const form = box.querySelector("#portionForm");
  if (!form || form.dataset.zone === seen.zone) return;
  // Untouched default follows the same real instant in the new zone. Deliberate
  // edits keep their wall-clock text and selected day.
  if (!form.dataset.clockEdited && form.dataset.instant) {
    const value = clockSnapshot(new Date(form.dataset.instant), seen.zone);
    form.elements.local_time.value = value.clock;
    if (!form.dataset.dayEdited) form.elements.day.value = value.day;
  }
  form.dataset.zone = seen.zone;
  actualHint(form);
}
function occurrenceFields(form, data, seen) {
  if (form.id === "editForm" && edit.day === data.day && (edit.local_time || null) === data.local_time)
    return {}; // Quantity/meal changes never re-date or re-zone old snapshots.
  const civil = !data.local_time && edit && edit.day === data.day ? (edit.calendar_day ?? data.day) : calendarFor(data.day, data.local_time);
  const zone = form.id === "editForm" ? (edit.timezone || seen.zone) : seen.zone;
  const out = {calendar_day: civil, occurred_at: null};
  if (form.id === "portionForm") out.timezone = zone;
  if (data.local_time) {
    const now = new Date();
    const candidates = form.dataset.instant && !form.dataset.clockEdited ?
      [new Date(form.dataset.instant), now] : [now];
    for (const candidate of candidates) {
      const c = clockSnapshot(candidate, zone);
      if (c.calendar === civil && c.clock === data.local_time) { out.occurred_at = c.instant; break; }
    }
  }
  return out;
}

async function pick(id) {
  let f = await api("/api/food/" + encodeURIComponent(id));
  if (f.archived) { toast("Карточка в архиве."); return; }
  openPortion(f);
}
function openPortion(f, draft=null) {
  selected = f;
  pendingFood = draft;
  edit = null;
  const seen=clockSnapshot(), current=S.date === seen.day;
  modalOpen(
    `<form id="portionForm" class="form" data-zone="${h(seen.zone)}" data-instant="${current ? h(seen.instant) : ""}"><h2>${h(f.name)}</h2>${draft?'<p class="miniText">Продукт и съеденная порция будут сохранены вместе после подтверждения.</p>':""}${portionFields(f,true)}<div class="grid">${field("day", "День дневника", S.date, "date", "required")}${field("local_time", "Время", current ? seen.clock : "", "time")}</div><small class="actual-day miniText"></small>${mealField()}<label><span><input type="checkbox" name="assumed"> Только предположение</span></label>${formend("Добавить",draft?btn("edit-pending-food","Изменить карточку","btn"):"")}</form>`,
  );
  actualHint(box.querySelector("#portionForm"));
}
function editEntry(id) {
  edit = S.d.entries.find((e) => e.external_id === id);
  if (!edit) return;
  const e = edit;
  modalOpen(
    `<form id="editForm" class="form"><h2>${h(e.name)}</h2>${quantityField(e.unit, e.quantity)}<div class="grid">${field("day", "День дневника", e.day, "date", "required")}${field("local_time", "Время", e.local_time ?? "", "time")}</div><small class="actual-day miniText"></small>${mealField(e.meal)}<label><span><input type="checkbox" name="assumed" ${e.status === "assumed" ? "checked" : ""}> Предположение</span></label><label>Заметка<textarea name="note">${h(e.note)}</textarea></label>${formend("Сохранить", btn("removeentry", "Удалить", "danger"))}</form>`,
  );
  actualHint(box.querySelector("#editForm"));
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
          `<button class="historyrow between" data-action="pick" data-id="${h(f.id)}"><span class="portion-picker-name">${h(f.name)}<small class="miniText">${portionSummary(f)}</small>${portionReadings(f,initialQuantity(f))}</span></button>`,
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
    "/api/foods?limit=60&offset=" + offset + "&scope=" + S.catalogScope + "&q=" + encodeURIComponent(q),
  );
  if (gen !== searchGeneration || S.page !== "catalog") return;
  S.foods = more ? S.foods.concat(r.items) : r.items;
  S.catOffset = S.foods.length;
  S.catTotal = r.total;
  document.querySelector("#foodlist").innerHTML = listFoods(S.foods);
  catMore();
}
function foodForm(f = null, draft = false, addToDiary = false) {
  foodEntryMode = addToDiary;
  pendingFood = null;
  selected = draft ? null : f;
  const unitOpts = Object.entries(units)
    .map(
      ([v, n]) =>
        `<option value="${v}" ${f?.unit === v ? "selected" : ""}>${n}</option>`,
    )
    .join("");
  modalOpen(
    `<form id="foodForm" class="form"><h2>${draft ? "Проверь данные с этикетки" : f ? "Карточка продукта" : "Новый продукт"}</h2>${draft ? '<p class="miniText">Это черновик. Сверь значения и основу расчёта перед сохранением. ' + h(f.message ?? "") + '</p>' : !f ? btn("labelphoto", "Заполнить по фото этикетки", "btn") : ""}${field("name", "Название", f?.name ?? "", "text", 'required maxlength="180"')}<div class="grid">${field("base_qty", "Значения за", f?.base_qty ?? (draft ? "" : 100), "number", 'step="any" min="0.001" required')}<label>Единица<select name="unit" required>${draft && !f.unit ? '<option value="">Выбери единицу</option>' : ""}${unitOpts}</select></label></div><div class="grid">${Object.keys(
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
      )}</fieldset><label>Состав · необязательно<textarea name="ingredients" maxlength="1800">${h(f?.ingredients ?? "")}</textarea></label>${field("source", "Источник", f?.source ?? "", "text", 'placeholder="Например: этикетка"')}${field("aliases", "Синонимы через запятую", f?.aliases?.join(", ") ?? "")}<label>Обычные порции, каждая с новой строки<textarea name="servings" placeholder="чашка = 250">${h((f?.servings ?? []).map((s) => s.name + " = " + s.quantity).join("\n"))}</textarea></label>${f && !draft ? '<label><span><input type="checkbox" name="archived" ' + (f.archived ? "checked" : "") + '> Скрыть из каталога (архив)</span></label>' : ""}${f?.archived ? '<p class="miniText">Чтобы вернуть карточку, уточни ккал, БЖУ и насыщенные жиры и сними отметку «Скрыть из каталога». Прошлые записи не изменятся.</p>' : ""}${formend(addToDiary?"Выбрать порцию":"Сохранить")}</form>`,
  );
}
function openRecipe(ingredients) {
  recipeRows = [];
  const opts = ingredients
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
  if (a === "focusentry") {
    const field = root.querySelector("#phrase");
    if (field) {
      field.focus({preventScroll: true});
      field.closest("form").scrollIntoView({block: "center"});
    }
    return;
  }
  if (a === "nav") {
    window.scrollTo(0, 0);
    await show(b.dataset.page);
    return;
  }
  if (a.startsWith("plan-")) return planner.action(b);
  if (a === "archive-day") {
    const dt=b.dataset.day; S.trendDay=dt; S.followToday=false; S.pendingToday=false;
    if(S.week.some(d=>d.day===dt)) updateTrend(dt); else { S.date=dt; await show("overview"); }
    root.querySelector("#trend-detail")?.scrollIntoView({block:"start"}); return;
  }
  if (a === "date") {
    await historyDate(b.dataset.day);
    window.scrollTo(0, 0);
    return;
  }
  if (a === "editfiber") {
    const d = S.d;
    if (!d || d.day !== b.dataset.day) return;
    const adj = d.fiber_adjustment;
    const hint = adj.reason === "archive" ? "В архивном итоге капсулы могли быть учтены. Введи только недостающую прибавку." :
      adj.reason === "recorded" ? "Псиллиум уже записан. Введи только дополнительную клетчатку сверх этой порции." :
      "Только для выбранного дня. 0 — без прибавки.";
    modalOpen('<form id="fiberDay" class="form" data-day="' + h(d.day) + '"><h2>Поправка на клетчатку</h2>' +
      '<p class="miniText">' + h(longDate(d.day)) + '</p>' + fiberInput(adj.override_grams ?? adj.added_grams) +
      '<p class="miniText">' + hint + '</p>' + formend("Сохранить", btn("resetfiber", "По умолчанию", "quiet")) + '</form>');
    return;
  }
  if (a === "resetfiber") {
    const dt = b.closest("form").dataset.day;
    await saveDayFiber(dt, null); return;
  }
  if (a === "pick") return pick(id);
  if (a === "edit-pending-food" && pendingFood) return foodForm(pendingFood,true,true);
  if (a === "manual") { watchGoalClock(); return manual(); }
  if (a === "editentry") return editEntry(id);
  if (a === "serving") {
    const form = b.closest("form");
    const el = form?.elements.quantity;
    if (!el) return;
    el.value = b.dataset.qty;
    el.dispatchEvent(new Event("input",{bubbles:true}));
    el.setAttribute("data-replace-amount", "");
    return;
  }
  if (a === "labelphoto") {
    const addToDiary=S.page==="diary";
    openLabel({modalOpen, box, modal, csrf: S.csrf, review: draft => foodForm({
      ...draft, source: "Этикетка · распознано по фото",
    }, true, addToDiary)});
    return;
  }
  if (a === "newfood") {
    foodForm(null,false,S.page==="diary");
    return;
  }
  if (a === "foodsettings") {
    foodForm(await api("/api/food/" + encodeURIComponent(id)));
    return;
  }
  if (a === "recipe") {
    const available = (await api("/api/foods?limit=80")).items;
    if (!available.length) {
      toast("Сначала создай карточку ингредиента.");
      return;
    }
    openRecipe(available);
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
  if (a === "trendday") {
    if (b.dataset.day !== S.profile.today) { S.followToday = false; S.pendingToday = false; }
    updateTrend(b.dataset.day, true);
    return;
  }
  if (a === "span") {
    S.days = Number(b.dataset.days);
    await show("overview");
    root.querySelector('[data-action="span"][aria-pressed="true"]')?.focus({preventScroll: true});
    return;
  }
  if (a === "reviewcheck") {
    await api(
      "/api/import-review/" + encodeURIComponent(id) + "/check",
      "POST",
    );
    let row = S.review.find((x) => x.id === id);
    if (row) row.checked = true;
    const area=root.querySelector("#review-archive"); if(area)area.innerHTML=reviewCard();
    toast("Проверено");
    return;
  }
  if (a === "morehistory") {
    if(b.disabled || !S.cursor)return; b.disabled=true; let r;
    try { r = await api("/api/history?before=" + encodeURIComponent(S.cursor)); } finally { b.disabled=false; }
    if(!b.isConnected)return;
    S.history = S.history.concat(r.items);
    S.cursor = r.next;
    root.querySelector("#archive-list").innerHTML=historyRows(); if(!S.cursor)b.remove();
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
  if (a === "newquestion") {
    if (S.submittingCommand || S.resettingCommand) return;
    if (unfinishedStates.includes(S.job?.state)) {
      // Cancel the current draft/worker server-side so it cannot return on reload
      // or commit automatically after the user started another question.
      S.resettingCommand = true;
      syncComposerControls();
      try {
        try {
          await api("/api/commands/" + S.job.id + "/discard", "POST");
        } catch (err) {
          const latest = await api("/api/commands/" + S.job.id);
          if (!["applied", "undone", "continued", "discarded"].includes(latest.state)) throw err;
          if (latest.state === "applied") toast("Предыдущая запись уже сохранена");
        }
      } catch (err) {
        S.resettingCommand = false;
        if (["queued", "working"].includes(S.job?.state)) poll(S.job.id);
        throw err;
      } finally {
        S.resettingCommand = false;
        syncComposerControls();
      }
    }
    stopCommandWatch();
    S.activeJobId = null;
    S.job = null;
    S.reply = null;
    S.requestKey = null;
    S.draft = "";
    const phrase = root.querySelector("#phrase");
    if (phrase) { phrase.value = ""; phrase.focus(); }
    const area = root.querySelector("#jobarea");
    if (area) area.innerHTML = "";
    syncComposerControls();
    if (S.pendingToday) watchGoalClock();
    return;
  }
  if (["confirmjob", "discardjob", "undojob"].includes(a)) {
    await api(
      "/api/commands/" + id + "/" + { confirmjob: "apply", discardjob: "discard", undojob: "undo" }[a],
      "POST",
    );
    toast(a === "confirmjob" ? "Записано" : "Отменено");
    S.reply = null;
    if (a === "discardjob") S.activeJobId = null;
    return show(S.page);
  }
  if (a === "clarify") {
    const j = await api("/api/commands/" + id);
    if (!continuationStates.includes(j.state)) return show("diary");
    S.followToday = false; S.pendingToday = false;
    S.date = j.day;
    await show("diary");
    root.querySelector("#phrase")?.focus();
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
    if (!passwordEnabled && !confirm("Удалить ключ этого браузера? Для повторного входа понадобится новая ссылка.")) return;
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
    location.reload();
  }
}
root.addEventListener("click", e => {
  if (e.target.matches("#fiberRoutine input[data-replace-amount]")) {
    e.target.select(); e.target.removeAttribute("data-replace-amount");
  }
});
root.addEventListener("input", e => { if (e.target.matches("#fiberRoutine input")) e.target.removeAttribute("data-replace-amount"); });
root.addEventListener("click", click);
box.addEventListener("click", click);
// Android places the caret at the tap position, even before the initial digit.
// One tap replaces a preset; subsequent taps place the caret normally.
box.addEventListener("click", e => {
  const el = e.target;
  if (el.matches("input[data-replace-amount]")) {
    el.select();
    el.removeAttribute("data-replace-amount");
  }
});
box.addEventListener("input", e => {
  e.target.removeAttribute("data-replace-amount");
  if (e.target.name === "quantity") refreshPortionPreview(e.target.form);
});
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
async function saveDayFiber(dt, grams) {
  const d = await api("/api/fiber/day/" + dt, "PUT", {grams});
  modal.close();
  if (S.page === "diary" && S.date === dt) {
    S.d = d;
    const balance = root.querySelector(".balance-card");
    if (balance) balance.outerHTML = dailyBalance(d); // Preserve active draft and scroll position.
  }
  toast("Сохранено");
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
    if(form.id.startsWith("plan-"))return await planner.submit(form);
    if (form.id === "fiberRoutine" || form.id === "fiberDay") {
      const val = get("grams").replace(",", "."), n = Number(val);
      if (!/^(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)$/.test(val) || !(n >= 0 && n <= 100)) throw Error("Введи число от 0 до 100 г.");
      if (form.id === "fiberDay") return await saveDayFiber(form.dataset.day, n);
      if (pendingFiberWrite) return;
      pendingFiberWrite = api("/api/fiber/routine", "PUT", {grams:n}).then(response => { S.fiberRoutine = response; });
      try { await pendingFiberWrite; toast("Прибавка сохранена"); } finally { pendingFiberWrite = null; }
      return;
    }
    if (form.id === "loginForm") {
      let r = await api("/api/login", "POST", {
        password: String(f.get("password")),
      });
      S.csrf = r.csrf;
      S.profile = null; S.date = ""; S.followToday = true; S.pendingToday = false;
      return await show("diary");
    }
    if (form.id === "inputForm") {
      const el = document.querySelector("#phrase"),
        text = el.value.trim();
      if (!text || commandPending()) return;
      const day = S.date;
      const parent = continuation();
      const replyTo = parent?.id ?? null;
      const fingerprint = [S.date, replyTo ?? "", text].join("|");
      if (S.requestKey?.fingerprint !== fingerprint)
        S.requestKey = { fingerprint, key: key() };
      S.submittingCommand = true;
      syncComposerControls();
      try {
        const j = await api("/api/commands", "POST", {
          text,
          day,
          submitted_at: new Date().toISOString(),
          key: S.requestKey.key,
          reply_to: replyTo,
        });
        if (S.page !== "diary" || S.date !== day) {
          S.draft = ""; S.requestKey = null;
          return;
        }
        S.job = j;
        S.activeJobId = j.id;
        S.draft = "";
        S.reply = null;
        S.requestKey = null;
        el.value = "";
        root.querySelector("#jobarea").innerHTML = jobView(j);
        poll(j.id);
      } finally {
        S.submittingCommand = false;
        syncComposerControls();
      }
      return;
    }
    if (form.id === "portionForm" || form.id === "editForm") {
      const seen = clockSnapshot();
      if (form.id === "portionForm") refreshFormZone(seen);
      const data = {
        day: form.elements.day.value,
        local_time: form.elements.local_time.value || null,
        meal: get("meal") || "Без приёма",
        quantity: readQuantity(form),
        status: f.has("assumed") ? "assumed" : "confirmed",
        note: get("note"),
      };
      Object.assign(data, occurrenceFields(form, data, seen));
      if (form.id === "portionForm") {
        let ek = form.dataset.entrykey;
        if (!ek) {
          ek = key();
          form.dataset.entrykey = ek;
        }
        const entry={...data,external_id:ek,food_id:selected.id,
          source:pendingFood?.source?.startsWith("Этикетка")?"Фото этикетки":"Ручной ввод"};
        if(pendingFood)await api("/api/foods/with-entry","POST",{food:pendingFood,entry});
        else await api("/api/entries","POST",entry);
        pendingFood=null;
      } else
        await api(
          "/api/entries/" + encodeURIComponent(edit.external_id),
          "PUT",
          { ...data, revision: edit.revision },
        );
      const follow = S.followToday && (data.day === S.date || (S.pendingToday && !form.dataset.dayEdited && data.day === seen.day));
      const destination = follow && S.pendingToday ? seen.day : data.day;
      modal.close();
      toast(destination !== data.day ? "Сохранено за " + shortDate(data.day) : "Сохранено");
      return await historyDate(destination, follow);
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
          const name=m[1].trim(), quantity=Number(m[2].replace(",", "."));
          const prior=selected?.servings?.find(s=>s.name===name&&s.quantity===quantity&&s.learned);
          return {name,quantity,...(prior?{learned:true}:{})};
        });
      const food = {
        id: selected?.id ?? "food-" + key(),
        name: get("name"),
        unit: get("unit"),
        base_qty: Number(get("base_qty")),
        nutrients: nu,
        estimated: f.getAll("est").filter(k => nu[k] != null),
        archived: f.has("archived"),
        source: get("source"),
        ingredients: get("ingredients"),
        aliases: get("aliases")
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        servings,
        recipe: selected?.recipe ?? [],
      };
      if(foodEntryMode&&!selected){
        if(!food.name.trim()||!food.unit||!Number.isFinite(food.base_qty)||food.base_qty<=0||food.archived)throw Error("Проверь название, единицу и основу расчёта.");
        if(servings.some(s=>!s.name||!Number.isFinite(s.quantity)||s.quantity<=0||s.quantity>999999)||servings.length>30)throw Error("Проверь размеры порций.");
        openPortion(food,food);return;
      }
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
      for (const k of ["protein", "fat", "carbs"]) {
        const low = get(k + "_min"), high = get(k + "_max");
        if (low && high && Number(low) > Number(high)) throw Error(labels[k] + ": нижняя граница выше верхней.");
      }
      if (pendingProfileWrite) return;
      pendingProfileWrite = api("/api/profile", "PUT", {
        goal_review_time: get("goal_review_time"),
        ...Object.fromEntries(goalFields.map(k => [k, get(k) === "" ? null : Number(get(k))])),
        rules: get("rules")
          .split("\n")
          .map((s) => s.trim())
          .filter(Boolean),
      }).then(({profile}) => adoptProfile(profile));
      try {
        await pendingProfileWrite;
        toast("Сохранено");
      } catch (error) {
        if (S.page !== "settings") toast("Не удалось сохранить настройки: " + error.message);
        throw error;
      } finally {
        pendingProfileWrite = null;
      }
      return;
    }
  } catch (e) {
    formError(form, e);
  } finally {
    if (submit && submit.isConnected) submit.disabled = false;
    if (form.id === "inputForm") syncComposerControls();
    if (S.pendingToday) watchGoalClock();
  }
}
root.addEventListener("submit", submitForm);
box.addEventListener("submit", submitForm);
document.addEventListener("input", (e) => {
  if(e.target.matches("#plan-advice textarea"))planner.remember(e.target.value);
  const dayForm = e.target.closest?.("#portionForm,#editForm");
  if (dayForm && ["day","local_time"].includes(e.target.name)) {
    dayForm.dataset[e.target.name === "day" ? "dayEdited" : "clockEdited"] = "1";
    actualHint(dayForm);
  }
  if (e.target.id === "phrase") {
    S.draft = e.target.value;
    if (!S.draft && S.pendingToday) watchGoalClock();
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
  if (e.target.id === "trend-metric" && labels[e.target.value]) {
    S.metric = e.target.value;
    overview();
    root.querySelector("#trend-metric")?.focus({preventScroll:true});
  }
  if (e.target.id === "trend-end" && e.target.value) {
    S.followToday = false; S.pendingToday = false;
    S.date = e.target.value;
    S.trendDay = null;
    show("overview").catch(err => toast(err.message));
  }
  if (e.target.id === "catalogscope") {
    S.catalogScope = e.target.value;
    catSearch(document.querySelector("#searchfood").value).catch(err => toast(err.message));
  }
  if (e.target.id === "selectdate" && e.target.value)
    historyDate(e.target.value, e.target.value === S.profile?.today).catch((err) => toast(err.message));
});
document.addEventListener("keydown", (e) => {
  if (e.target.matches?.(".trend-day")) {
    const i = S.week.findIndex(d => d.day === S.trendDay);
    const index = {ArrowLeft:i-1, ArrowRight:i+1, Home:0, End:S.week.length-1}[e.key];
    if (index != null) {
      e.preventDefault();
      const chosen = S.week[Math.max(0,Math.min(index,S.week.length-1))].day;
      if (chosen !== S.profile.today) { S.followToday = false; S.pendingToday = false; }
      updateTrend(chosen,true);
      return;
    }
  }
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
  if (S.pendingToday) watchGoalClock();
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
    await reminders.activate();
    reminders.syncZone().catch(()=>{});
  } catch (e) {
    root.removeAttribute("aria-busy");
    root.innerHTML = '<p class="loading errorline">' + h(e.message) + "</p>";
  }
})();