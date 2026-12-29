// UI context is separate from nutritional measurements and meal confirmation.
const fmt = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const grams = n => fmt.format(n) + " г";
export function fiberText(a) {
  if (!a) return "";
  if (a.reason === "recorded") return "Псиллиум уже записан. Второй раз не добавлен.";
  if (a.reason === "archive") return "Архивный итог: автоматическая прибавка не применена.";
  if (a.reason === "skipped") return "Без прибавки в этот день.";
  if (a.added_grams > 0) {
    const extra = "+" + grams(a.added_grams) + (a.reason === "routine" ? " по умолчанию" : " вручную");
    return a.food_grams == null ? extra : grams(a.food_grams) + " до поправки · " + extra;
  }
  return "";
}
export function fiberInput(value) {
  return '<label>Прибавка, г<input name="grams" type="text" inputmode="decimal" dir="ltr" data-replace-amount autocomplete="off" required value="' + Number(value) + '"></label>';
}
export function fiberSettings(a) {
  return '<form id="fiberRoutine" class="card form"><h2>Поправка на клетчатку</h2>' +
    '<p class="miniText">Для дней с записями. 0 отключает прибавку. Прошлые дни не изменятся.</p>' +
    fiberInput(a?.grams ?? 1) + '<p class="miniText">Две капсулы NOW Psyllium Husk 700 мг дают 1 г клетчатки.</p>' +
    '<div class="actions"><button class="primary" type="submit">Сохранить прибавку</button><span class="errorline" role="alert"></span></div></form>';
}
