// 白板库里和日期有关的几件事：今天从哪一刻起、「最近」分到哪一组、卡片上的时间怎么写。
// 只算数，不碰页面，tests/js/library-days.test.mjs 直接测。
//
// 一天按这台设备的本地日期算（当地零点到下一个零点）。夏令时换钟的那天有 23 或 25 小时，
// 所以数日子用日历往前数，不用 24 小时去减。

/** ``ms`` 那一刻所在的本地日期从哪一刻开始；``shift`` 往后（负数往前）数几天。 */
export function dayStart(ms, shift = 0) {
  const day = new Date(ms);
  return new Date(day.getFullYear(), day.getMonth(), day.getDate() + shift).getTime();
}

/** 「本周」往前数几天：今天之前的 6 天，连今天一共 7 天，不是从星期一开始。 */
export const WEEK_DAYS = 6;

/** 最近那一栏的分组：今天（今天零点起）、本周（今天之前的 6 天）、更早。 */
export function recentGroup(seconds, now = Date.now()) {
  const ms = seconds * 1000;
  if (ms >= dayStart(now)) return "today";
  if (ms >= dayStart(now, -WEEK_DAYS)) return "week";
  return "earlier";
}

/** 卡片下面那行时间：今天只给时刻，昨天加上昨天，今年给月日，更早给年月日。 */
export function boardDate(seconds, now = Date.now()) {
  const ms = seconds * 1000;
  const when = new Date(ms);
  const clock = when.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  if (ms >= dayStart(now)) return clock;
  if (ms >= dayStart(now, -1)) return `昨天 ${clock}`;
  if (when.getFullYear() === new Date(now).getFullYear()) return `${when.getMonth() + 1}月${when.getDate()}日`;
  return `${when.getFullYear()}年${when.getMonth() + 1}月${when.getDate()}日`;
}

/** 上次同步：刚刚、今天 14:20、昨天 18:20、12月20日。 */
export function syncedText(seconds, now = Date.now()) {
  if (!seconds) return "尚未同步";
  if (now - seconds * 1000 < 60 * 1000) return "上次同步 刚刚";
  const when = boardDate(seconds, now);
  return `上次同步 ${/^\d/.test(when) && when.includes(":") ? `今天 ${when}` : when}`;
}
