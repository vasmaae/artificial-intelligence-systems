<script setup>
import {ref} from "vue";
import {dateTime, deadlineLabel, forecastPercent, number, percent, priorityClass, statusActions, statusText} from "./format.js";

defineProps({ticket: Object, tab: String, asOf: String, pending: Boolean});
const emit = defineEmits(["close", "tab", "changeStatus", "manage"]);
const panel = ref(null);
const factorNames = ["Влияние", "Срочность", "Расход SLA"];
const levelNames = ["Низкий", "Средний", "Высокий"];

defineExpose({focus() {
  panel.value.focus({preventScroll: true});
  panel.value.scrollIntoView({block: "start"});
}});
</script>

<template>
  <aside ref="panel" class="surface ticket-panel" id="ticket-panel" aria-labelledby="ticket-heading" tabindex="-1">
    <div class="ticket-top">
      <div><p class="ticket-meta">{{ ticket?.external_id ?? 'Карточка заявки' }}</p><h2 id="ticket-heading">{{ ticket?.title ?? 'Выберите заявку' }}</h2></div>
      <button class="icon-button quiet mobile-back" aria-label="Вернуться к очереди" title="Вернуться к очереди" @click="emit('close')"><span aria-hidden="true">×</span></button>
    </div>
    <p v-if="!ticket" class="muted ticket-placeholder">Выберите заявку в очереди.</p>
    <template v-else>
      <div class="ticket-switch" aria-label="Разделы карточки">
        <button class="quiet" :aria-pressed="tab === 'overview'" @click="emit('tab', 'overview')">Карточка</button>
        <button class="quiet" :aria-pressed="tab === 'priority'" @click="emit('tab', 'priority')">Расчёт приоритета</button>
      </div>
      <div v-show="tab === 'overview'" class="ticket-body">
        <div class="ticket-state">
          <span :class="['badge', priorityClass[ticket.priority]]"><i></i><span>{{ ticket.priority }}</span></span>
          <span :class="['badge', `state-${ticket.status}`]">{{ statusText[ticket.status] }}</span>
        </div>
        <section :class="['ticket-sla', ticket.sla]">
          <div class="ticket-sla-head"><h3>Срок SLA</h3><strong>{{ number(ticket.elapsed_percent) }}%</strong></div>
          <progress max="100" :value="Math.min(100, Math.max(0, ticket.elapsed_percent))" aria-label="Израсходовано времени по SLA"></progress>
          <p>{{ deadlineLabel(ticket, asOf) }}</p>
        </section>
        <section v-if="ticket.sla_forecast" class="ticket-forecast" :class="{warning: ticket.sla_forecast.alert}">
          <div class="ticket-sla-head"><h3>Прогноз нарушения SLA</h3><strong>{{ forecastPercent(ticket.sla_forecast.probability) }}</strong></div>
          <p>Других заявок в ожидании {{ ticket.sla_forecast.waiting_others }}. Из них с более высоким баллом {{ ticket.sla_forecast.higher_priority_waiting }}.</p>
        </section>
        <dl class="ticket-fields">
          <div><dt>Категория</dt><dd>{{ ticket.category }}</dd></div>
          <div><dt>Поступила</dt><dd>{{ dateTime(ticket.created_at) }}</dd></div>
          <div><dt>Крайний срок</dt><dd>{{ dateTime(ticket.deadline) }}</dd></div>
          <div v-if="ticket.resolved_at"><dt>Закрыта</dt><dd>{{ dateTime(ticket.resolved_at) }}</dd></div>
        </dl>
      </div>
      <div class="ticket-body" id="ticket-priority" v-show="tab === 'priority'">
        <div class="priority-result">
          <strong>{{ number(ticket.score) }} из 100</strong>
          <span :class="['badge', priorityClass[ticket.priority]]"><i></i><span>{{ ticket.priority }}</span></span>
        </div>
        <p class="muted">Влияние {{ ticket.impact }}/10 · срочность {{ ticket.urgency }}/10 · расход SLA {{ number(ticket.elapsed_percent) }}%</p>
        <h3>Степени принадлежности</h3>
        <div class="table-scroll detail-table"><table>
          <thead><tr><th scope="col">Фактор</th><th v-for="name in levelNames" :key="name" scope="col">{{ name }}</th></tr></thead>
          <tbody><tr v-for="(axis, index) in ticket.memberships" :key="factorNames[index]">
            <th scope="row">{{ factorNames[index] }}</th><td v-for="(degree, level) in axis" :key="level">{{ number(degree, 3) }}</td>
          </tr></tbody>
        </table></div>
        <h3>Сработавшие правила</h3>
        <p class="muted rule-note">Порядок термов — влияние, срочность, расход SLA.</p>
        <div class="table-scroll detail-table rule-table"><table>
          <thead><tr><th scope="col">Термы</th><th scope="col">Вес</th><th scope="col">Выход</th><th scope="col">Вклад</th></tr></thead>
          <tbody><tr v-for="rule in ticket.rules" :key="[rule.impact, rule.urgency, rule.sla].join('/')">
            <td>{{ [rule.impact, rule.urgency, rule.sla].join(' / ') }}</td><td>{{ percent(rule.weight, 1, 2) }}</td>
            <td>{{ number(rule.result) }}</td><td>{{ number(rule.weight * rule.result, 3) }}</td>
          </tr></tbody>
        </table></div>
        <p class="muted">Балл равен сумме вкладов, делённой на сумму весов.</p>
      </div>
      <div class="ticket-actions">
        <button v-for="action in statusActions[ticket.status]" :key="action.status" :disabled="pending"
                :class="{secondary: action.status === 'new'}"
                @click="emit('changeStatus', {ticket, status: action.status})">{{ action.label }}</button>
        <div class="ticket-management">
          <button class="secondary" :disabled="pending" @click="emit('manage', {action: 'edit', ticket})">Редактировать</button>
          <button class="secondary danger-text" :disabled="pending" @click="emit('manage', {action: 'delete', ticket})">Удалить</button>
        </div>
      </div>
    </template>
  </aside>
</template>
