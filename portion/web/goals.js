// Judge the recorded amount, not the person. An estimate is still a usable number;
// an unknown total (or an unresolved archive correction) is not.
const number = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

export function assessGoal(day, key, profile) {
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
  const ended = !partial && (ref?.completeness === "final" || day.day < profile.today);
  const qualifier = [t?.estimated && "Приблизительно", partial && "По части записей"].filter(Boolean).join(" · ");
  const info = {target, value: v, limit: high || low, qualifier, partial, within: false};
  const result = (tone, note, within = false) => ({...info, tone, note, within});

  if (v == null) return result("unknown", "Нет данных");
  if (t.uncertain) return result("unknown", "Нужна сверка");
  // Unknown food quantities are nonnegative: exceeding the cap, or reaching
  // a minimum-only goal, can already be visible in the known subtotal.
  if (high && v > high) {
    return result("over", (partial ? "Уже выше на " : "Выше на ") + amount(v - high));
  }
  if (missing && !(low && !high && v >= low)) return result("working", "Не все значения учтены");
  if (low && v < low) {
    // Amber when still filling the day, or just shy of the line. The final
    // 5% is a visual cue only: it never changes the goal or counts it as met.
    const close = v >= low * .95;
    const tone = ended && !close ? "low" : "working";
    return result(tone, (tone === "low" ? "Ниже цели на " : "До цели ") + amount(low - v));
  }
  if (partial && high) return result("working", "Пока в пределах");
  if (low && high) return result("met", low === high ? "Точно в цель" : "В диапазоне", true);
  if (low) return result("met", "Минимум набран", true);
  return result("met", ended ? "В пределах лимита" : "Пока в пределах", true);
}

export const goalSymbols = {met: "✓", working: "→", low: "↓", over: "↑", unknown: "·"};

export function goalSummary(goals) {
  const configured = goals.filter(Boolean);
  if (!configured.length) return "";
  const measured = configured.filter(g => g.tone !== "unknown");
  if (!measured.length) return "";
  const met = measured.filter(g => g.within).length;
  if (met === configured.length) return "Все цели в норме";
  return "В норме: " + met + " из " + measured.length + (measured.length < configured.length ? " с данными" : "");
}
