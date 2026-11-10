"use strict";

const $ = (id) => document.getElementById(id);
const statusText = {new: "Новая", in_progress: "В работе", resolved: "Завершена"};
const slaText = {ok: "В сроке", risk: "Под угрозой", overdue: "Просрочена", met: "Соблюдён"};
const priorityClass = {"Критический": "critical", "Высокий": "high"};
let data;

function element(tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  return el;
}

function localNumber(number) {
  return number.toLocaleString("ru-RU", {maximumFractionDigits: 1});
}

function dateTime(stamp) {
  return stamp.replace("T", " ").slice(0, 16) + " UTC";
}

async function request(url, options) {
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) throw new Error(payload.error);
  return payload;
}

function post(url, body, type = "application/json") {
  return request(url, {method: "POST", headers: {"Content-Type": type}, body});
}

function notice(text, error = false) {
  const message = $("message");
  message.textContent = text;
  message.classList.toggle("error", error);
  message.hidden = !text;
}

function renderMetrics() {
  const m = data.metrics;
  const compliance = m.resolved ? Math.round(100 * m.met / m.resolved) + "%" : "—";
  const items = [
    ["В очереди", m.active], ["Критические", m.critical, "danger"],
    ["SLA под угрозой", m.risk, "warning"], ["Просрочены", m.overdue, "danger"],
    ["Завершены в срок", compliance],
  ];
  $("metrics").replaceChildren(...items.map(([label, value, color]) => {
    const block = element("div", undefined, color);
    block.append(element("dt", label), element("dd", value));
    if (label === "Завершены в срок") block.title = `${m.met} из ${m.resolved} завершённых заявок`;
    return block;
  }));
}

function renderFlow() {
  const max = Math.max(1, ...data.days.flatMap((day) => [day.arrived, day.resolved]));
  const legend = element("div", undefined, "legend");
  legend.append(element("span", "Поступили"), element("span", "Завершены"));
  const plot = element("div", undefined, "plot");
  for (const day of data.days) {
    const label = `${day.date}. Поступили ${day.arrived}, завершены ${day.resolved}`;
    const column = element("div", undefined, "day");
    column.setAttribute("role", "img");
    column.setAttribute("aria-label", label);
    column.title = label;
    const bars = element("div", undefined, "bars");
    for (const key of ["arrived", "resolved"]) {
      const bar = element("span", undefined, "bar " + key);
      bar.style.height = `${100 * day[key] / max}%`;
      bars.append(bar);
    }
    const date = day.date.slice(8) + "." + day.date.slice(5, 7);
    column.append(bars, element("small", date));
    plot.append(column);
  }
  $("flow").replaceChildren(legend, plot);
}

function renderCategories() {
  const max = data.categories[0]?.count ?? 1;
  const rows = data.categories.map(({name, count}) => {
    const row = element("li");
    const bar = element("progress");
    bar.max = max;
    bar.value = count;
    bar.setAttribute("aria-label", name);
    row.append(element("span", name), bar, element("strong", count));
    return row;
  });
  $("categories").replaceChildren(...(rows.length ? rows : [element("li", "Очередь пуста")]));
}

function showDetail(ticket) {
  const rules = element("ol");
  for (const rule of ticket.rules) {
    rules.append(element("li", `Влияние — ${rule.impact}, срочность — ${rule.urgency}, расход SLA — ${rule.sla}.`
      + ` Балл ${localNumber(rule.result)}, вес ${localNumber(100 * rule.weight)}%.`));
  }
  $("details").replaceChildren(
    element("p", ticket.title),
    element("p", `${ticket.priority} приоритет · ${localNumber(ticket.score)} из 100`),
    element("p", `Влияние ${ticket.impact}/10, срочность ${ticket.urgency}/10, израсходовано ${localNumber(ticket.elapsed_percent)}% SLA.`),
    element("p", `Поступила ${dateTime(ticket.created_at)}. Срок ${dateTime(ticket.deadline)}.`),
    ...(ticket.resolved_at ? [element("p", `Завершена ${dateTime(ticket.resolved_at)}.`)] : []),
    element("p", "Сработавшие правила, от большего веса к меньшему"),
    rules,
  );
  $("detail-dialog").showModal();
}

async function changeStatus(ticket, button) {
  button.disabled = true;
  try {
    const status = ticket.status === "new" ? "in_progress" : "resolved";
    await post(`/api/tickets/${ticket.id}/status`, JSON.stringify({status}));
    notice("Статус заявки обновлён.");
    await refresh();
  } catch (error) {
    notice(error.message, true);
    button.disabled = false;
  }
}

function renderQueue() {
  if (!data) return;
  const status = $("status-filter").value;
  const category = $("category-filter").value;
  const tickets = data.tickets.filter((t) =>
    (status === "all" || t.status === status || (status === "active" && t.status !== "resolved"))
    && (!category || t.category === category));
  $("queue-count").textContent = `Показано ${tickets.length} из ${data.tickets.length}`;
  const rows = tickets.map((ticket) => {
    const row = element("tr");
    const subject = element("td");
    subject.append(element("strong", ticket.title), element("small", ticket.external_id));
    const priority = element("td", undefined, "score");
    const explain = element("button", `${localNumber(ticket.score)} · ${ticket.priority}`,
      "secondary badge " + (priorityClass[ticket.priority] ?? ""));
    explain.setAttribute("aria-label", `Обоснование приоритета заявки ${ticket.external_id}`);
    explain.addEventListener("click", () => showDetail(ticket));
    priority.append(explain);
    const sla = element("td");
    sla.append(element("span", slaText[ticket.sla], "badge " + ticket.sla), element("small", dateTime(ticket.deadline)));
    const action = element("td");
    if (ticket.status !== "resolved") {
      const button = element("button", ticket.status === "new" ? "В работу" : "Завершить", "secondary");
      button.addEventListener("click", () => changeStatus(ticket, button));
      action.append(button);
    }
    row.append(subject, element("td", ticket.category), priority, sla, element("td", statusText[ticket.status]), action);
    return row;
  });
  if (!rows.length) {
    const row = element("tr");
    const cell = element("td", "Заявок по выбранным фильтрам нет.");
    cell.colSpan = 6;
    row.append(cell);
    rows.push(row);
  }
  $("queue").replaceChildren(...rows);
}

async function refresh() {
  $("refresh").disabled = true;
  try {
    const first = !data;
    data = await request("/api/tickets");
    if (first) {
      for (const category of data.category_options) {
        $("category-filter").add(new Option(category, category));
        $("create-form").elements.category.add(new Option(category, category));
      }
    }
    $("as-of").textContent = "Срез на " + dateTime(data.as_of);
    renderMetrics();
    renderFlow();
    renderCategories();
    renderQueue();
  } catch (error) {
    $("as-of").textContent = "Срез недоступен";
    notice(error.message, true);
  } finally {
    $("refresh").disabled = false;
  }
}

function bindDialog(name, submit) {
  const dialog = $(name + "-dialog");
  const form = $(name + "-form");
  const message = form.querySelector(".error");
  $("show-" + name).addEventListener("click", () => {
    message.hidden = true;
    dialog.showModal();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    message.hidden = true;
    try {
      notice(await submit(new FormData(form)));
      dialog.close();
      form.reset();
      await refresh();
    } catch (error) {
      message.textContent = error.message;
      message.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
}

bindDialog("create", async (form) => {
  await post("/api/tickets", JSON.stringify(Object.fromEntries(form)));
  $("status-filter").value = "active";
  $("category-filter").value = "";
  return "Заявка создана.";
});
bindDialog("import", async (form) => {
  const {inserted, skipped} = await post("/api/import", form.get("file"), "text/csv");
  return `Импорт завершён. Добавлено ${inserted}, пропущено дубликатов ${skipped}.`;
});
for (const button of document.querySelectorAll(".dismiss")) {
  button.addEventListener("click", () => button.closest("dialog").close());
}
$("status-filter").addEventListener("change", renderQueue);
$("category-filter").addEventListener("change", renderQueue);
$("refresh").addEventListener("click", () => {
  notice("");
  refresh();
});
refresh();
