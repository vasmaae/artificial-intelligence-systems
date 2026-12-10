export const statusText = {new: "Новая", in_progress: "В работе", resolved: "Завершена"};
export const statusActions = {
  new: [{status: "in_progress", label: "Взять в работу", short: "В работу"}],
  in_progress: [
    {status: "new", label: "Вернуть в новые", short: "В новые"},
    {status: "resolved", label: "Завершить заявку", short: "Завершить"},
  ],
  resolved: [{status: "in_progress", label: "Вернуть в работу", short: "В работу"}],
};
export const priorityClass = {"Критический": "critical", "Высокий": "high", "Средний": "medium", "Низкий": "low"};
export const number = (value, digits = 1) => value.toLocaleString("ru-RU", {maximumFractionDigits: digits});
export const percent = (part, total, digits = 1) => `${number(100 * part / total, digits)}%`;
export const dateTime = (stamp) => stamp.replace("T", " ").slice(0, 16) + " UTC";

export function forecastPercent(probability) {
  if (probability < 0.001) return "менее 0,1%";
  if (probability > 0.999) return "более 99,9%";
  return percent(probability, 1);
}

function duration(milliseconds) {
  const minutes = Math.floor(Math.abs(milliseconds) / 60000);
  if (!minutes) return "менее минуты";
  if (minutes < 60) return `${minutes} мин`;
  const hours = Math.floor(minutes / 60);
  const parts = hours < 24 ? [[hours, "ч"], [minutes % 60, "мин"]]
    : [[Math.floor(hours / 24), "д"], [hours % 24, "ч"]];
  return parts.filter(([value]) => value).map(([value, unit]) => `${value} ${unit}`).join(" ");
}

export function deadlineLabel(ticket, asOf) {
  const difference = Date.parse(ticket.deadline) - Date.parse(ticket.resolved_at ?? asOf);
  if (ticket.sla === "overdue") return `Просрочка ${duration(difference)}`;
  if (ticket.status === "resolved") return "Закрыта в срок";
  return difference === 0 ? "Срок истекает" : `Осталось ${duration(difference)}`;
}
