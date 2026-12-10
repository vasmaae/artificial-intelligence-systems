<script setup>
import {computed} from "vue";
import {percent, priorityClass} from "./format.js";

const props = defineProps({snapshot: Object});
const maxDaily = computed(() => Math.max(1, ...(props.snapshot?.days ?? []).flatMap(({arrived, resolved}) => [arrived, resolved])));
const dailyLabel = (day) => `${day.date}. Поступили ${day.arrived}, завершены ${day.resolved}`;
const slaLabel = (day) => day.resolved
  ? `${day.date}. В срок ${day.met} из ${day.resolved}. С опозданием ${day.resolved - day.met}.`
  : `${day.date}. Завершённых заявок нет.`;
const priorityBands = Object.entries(priorityClass);
const riskBands = [["До 25%", "low"], ["25–<50%", "medium"], ["50–<75%", "high"], ["От 75%", "critical"]];

const distributions = computed(() => {
  if (!props.snapshot) return [];
  const {priority_counts, forecast_counts} = props.snapshot;
  return [
    {id: "priorities", title: "Заявки по приоритету", description: "Баллы Сугено в открытой очереди",
      items: priorityBands.map(([name, level]) => ({name, level, count: priority_counts[name]}))},
    {id: "forecast", title: "Прогноз просрочки", description: "Вероятность для открытых заявок до дедлайна",
      items: riskBands.map(([name, level], index) => ({name, level, count: forecast_counts[index]})),
      empty: "Нет заявок с прогнозом."},
    {id: "categories", title: "Категории в очереди", description: "Открытые заявки по типу обращения",
      items: props.snapshot.categories},
  ];
});
const distributionMax = (items) => Math.max(0, ...items.map(({count}) => count));
const summary = computed(() => {
  if (!props.snapshot) return [];
  const {active, resolved, met, overdue} = props.snapshot.metrics;
  return [
    ["Открытые заявки", active], ["Завершённые", resolved],
    ["Выполнение SLA", resolved ? percent(met, resolved) : "—", resolved ? `${met} из ${resolved} закрыты в срок` : ""],
    ["Просрочены сейчас", overdue],
  ];
});
</script>

<template>
  <section id="analytics" aria-labelledby="analytics-heading">
    <header class="page-head"><div><h1 id="analytics-heading">Аналитика потока</h1><p class="muted">Загрузка очереди и соблюдение SLA по всем заявкам</p></div></header>
    <template v-if="snapshot">
      <div class="queue-metrics">
        <div v-for="[label, value, hint] in summary" :key="label" class="queue-metric"><span>{{ label }}</span><strong>{{ value }}</strong><small v-if="hint">{{ hint }}</small></div>
      </div>
      <div class="analytics-grid">
        <section class="surface report-panel" aria-labelledby="flow-heading">
          <h2 id="flow-heading">Поступления и завершения</h2><p class="muted">За 14 дней по календарным датам UTC</p>
          <div class="chart-scroll" tabindex="0" role="region" aria-labelledby="flow-heading">
            <div class="legend"><span>Поступили</span><span>Завершены</span><small>Шкала 0–{{ maxDaily }}</small></div>
            <div class="plot">
              <div v-for="day in snapshot.days" :key="day.date" class="day" role="img" :aria-label="dailyLabel(day)" :title="dailyLabel(day)">
                <div class="bars"><span class="bar" :style="{height: `${100 * day.arrived / maxDaily}%`}"></span><span class="bar resolved" :style="{height: `${100 * day.resolved / maxDaily}%`}"></span></div>
                <small>{{ day.date.slice(8) }}.{{ day.date.slice(5, 7) }}</small>
              </div>
            </div>
          </div>
        </section>
        <section class="surface report-panel" aria-labelledby="daily-sla-heading">
          <h2 id="daily-sla-heading">Соблюдение SLA по дням</h2><p class="muted">Доля закрытий в срок и с опозданием</p>
          <div class="chart-scroll" tabindex="0" role="region" aria-labelledby="daily-sla-heading">
            <div class="legend sla-legend"><span>В срок</span><span>С опозданием</span><small>Шкала 0–100%</small></div>
            <div class="plot">
              <div v-for="day in snapshot.days" :key="day.date" class="day" role="img" :aria-label="slaLabel(day)" :title="slaLabel(day)">
                <div class="bars">
                  <div v-if="day.resolved" class="sla-column">
                    <span :style="{height: `${100 * day.met / day.resolved}%`}"></span>
                  </div>
                </div>
                <small>{{ day.date.slice(8) }}.{{ day.date.slice(5, 7) }}</small>
              </div>
            </div>
          </div>
        </section>
      </div>
      <div class="analytics-distributions">
        <section v-for="chart in distributions" :key="chart.id" class="surface report-panel" :aria-labelledby="`analytics-${chart.id}`">
          <h2 :id="`analytics-${chart.id}`">{{ chart.title }}</h2><p class="muted">{{ chart.description }}</p>
          <ol v-if="distributionMax(chart.items)" class="distribution">
            <li v-for="{name, count, level} in chart.items" :key="name" :class="level">
              <span>{{ name }}</span><progress :max="distributionMax(chart.items)" :value="count" :aria-label="name"></progress><strong>{{ count }}</strong>
            </li>
          </ol>
          <p v-else class="muted chart-empty">{{ chart.empty ?? 'Очередь пуста.' }}</p>
        </section>
      </div>
    </template>
  </section>
</template>
