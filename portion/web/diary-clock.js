// Fixed 03:00 local wall time, not an elapsed three-hour UTC offset. In a DST
// fold *both* occurrences of 02:xx belong to yesterday.
export const dayStartMinutes = 180;
export function deviceZone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
}
export function shiftDay(isoDay, count) {
  const day = new Date(isoDay + "T12:00:00Z");
  day.setUTCDate(day.getUTCDate() + count);
  return day.toISOString().slice(0, 10);
}
export function calendarFor(diary, clock) {
  return clock && clock < "03:00" ? shiftDay(diary, 1) : diary;
}
let lastFormat, lastZone;
export function clockSnapshot(now = new Date(), zone = deviceZone()) {
  if (zone !== lastZone || !lastFormat) {
    lastFormat = new Intl.DateTimeFormat("en-GB", {timeZone: zone, hourCycle: "h23",
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit"});
    lastZone = zone;
  }
  const p = Object.fromEntries(lastFormat.formatToParts(now).map(x => [x.type, x.value]));
  const calendar = p.year + "-" + p.month + "-" + p.day, clock = p.hour + ":" + p.minute;
  return {zone, calendar, clock, day: clock < "03:00" ? shiftDay(calendar,-1) : calendar,
    instant: new Date(Math.floor(now.getTime() / 60000) * 60000).toISOString()};
}
export const diaryMinute = minute => (minute - dayStartMinutes + 1440) % 1440;
