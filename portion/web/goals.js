// Judge the recorded amount, not the person. An estimate is still a usable number;
// an unknown total (or an unresolved archive correction) is not.
const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

export const defaultReviewTime = "21:00";
export function reviewMinute(profile) {
  const [hour, minute] = (profile?.goal_review_time ?? defaultReviewTime).split(":").map(Number);
  return hour * 60 + minute;
}
export function localMinute(now = new Date()) {
  return now.getHours() * 60 + now.getMinutes();
}
export function assessGoal(day, key, profile, deviceMinute = localMinute()) {
  const low = (key === "kcal" ? profile.kcal_goal : profile[key + "_min"]) ?? 0;
  const high = (key === "kcal" ? profile.kcal_goal : profile[key + "_max"]) ?? 0;
  if (!low && !high) return null;
  const unit = key === "kcal" ? "ккал" : "г";
  const amount = (n) => number.format(n) + " " + unit;
  const target = low && high
    ? (low === high ? "" : number.format(low) + "–") + amount(high)
    : (low ? "от " : "до ") + amount(low || high);
  const t = day.totals?.[key], v = t?.value;
  const ref = day.reference;
  const incompleteDay = Boolean(ref && ref.completeness !== "final");
  const missing = (t?.missing ?? 0) > 0;
  const partial = incompleteDay || missing;
  const today = day.day === profile.today;
  const future = day.day > profile.today;
  const highlightLow = today ? deviceMinute >= reviewMinute(profile) : !future && !partial;
  const qualifier = [t?.estimated && "Приблизительно", partial && "По части записей"].filter(Boolean).join(" · ");
  const info = {target, value: v, limit: high || low, qualifier, partial, within: false};
  const result = (tone, note, within = false) => ({...info, tone, note, within});

  if (v == null) return result("unknown", "Нет данных");
  if (t.uncertain) return result("unknown", "Нужна сверка");
  // Allow a 5% margin relative to the nearest configured boundary, inclusively.
  // Compare scaled amounts to avoid treating 23.1 / 22, e.g., as just outside.
  const inside = (a, b) => a <= b + Number.EPSILON * 8 * Math.max(Math.abs(a), Math.abs(b));
  const belowMargin = low > 0 && !inside(low * 95, v * 100);
  const aboveMargin = high > 0 && !inside(v * 100, high * 105);
  if (aboveMargin) return result("over", (partial ? "Уже выше на " : "Выше на ") + amount(v - high));
  // Known subtotals are lower bounds. A missing measurement can hide an excess;
  // it cannot undo the minimum already reached for a minimum-only goal.
  if (missing && !(low && !high && !belowMargin)) return result("unknown", "Не все значения учтены");
  if (high && v > high) return result("met", "Выше на " + amount(v - high) + " · в пределах 5%", true);
  if (low && v < low) {
    if (!belowMargin) return result("met", "До цели " + amount(low - v) + " · в пределах 5%", true);
    const tone = highlightLow ? "low" : today || future ? "progress" : "working";
    return result(tone, (tone === "low" ? "Ниже цели на " : "До цели ") + amount(low - v));
  }
  // The range describes the recorded total right now; a day can still be open.
  if (low && high) return result("met", low === high ? "Точно в цель" : "В диапазоне", true);
  if (low) return result("met", "Минимум набран", true);
  return result("met", "В пределах", true);
}

export const goalSymbols = {met: "✓", progress: "→", working: "→", low: "↓", over: "↑", unknown: "·"};

export function goalSummary(goals) {
  const configured = goals.filter(Boolean);
  if (!configured.length) return "";
  const measured = configured.filter(g => g.tone !== "unknown");
  if (!measured.length) return "";
  const met = measured.filter(g => g.within).length;
  if (met === configured.length) return "Все цели в норме";
  return "В норме: " + met + " из " + measured.length + (measured.length < configured.length ? " с данными" : "");
}
