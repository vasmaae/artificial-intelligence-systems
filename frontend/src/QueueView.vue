<script setup>
import {computed, nextTick, reactive, ref, watch} from "vue";
import {dateTime, deadlineLabel, forecastPercent, number, priorityClass, statusActions, statusText} from "./format.js";
import PageControls from "./PageControls.vue";
import TicketCard from "./TicketCard.vue";

const props = defineProps({snapshot: Object, refreshing: Boolean, failed: Boolean, changingStatus: Boolean});
const emit = defineEmits(["refresh", "changeStatus", "manage"]);
const tabs = {active: "Открытые", new: "Новые", in_progress: "В работе", resolved: "Завершённые", all: "Все"};
const metricLabels = {active: "Открытые заявки", critical: "Критические", risk: "SLA под угрозой", overdue: "Просрочены"};
const defaults = {status: "active", category: "", priority: "", sla: "", query: ""};
const statuses = ["new", "in_progress", "resolved"];
const filters = reactive({...defaults});
const mode = ref("list");
const selectedId = ref();
const tab = ref("overview");
const mobileOpen = ref(false);
const card = ref(null);
const queueSurface = ref(null);
const search = ref(null);

const listTickets = computed(() => props.snapshot?.tickets ?? []);
const listInfo = computed(() => props.snapshot?.pagination);
const columns = computed(() => props.snapshot?.columns);
const displayedTickets = computed(() => mode.value === "list" ? listTickets.value
  : Object.values(columns.value ?? {}).flatMap(({tickets}) => tickets));
const filteredTotal = computed(() => mode.value === "list" ? listInfo.value?.total ?? 0
  : Object.values(columns.value ?? {}).reduce((total, {pagination}) => total + pagination.total, 0));
const selectedTicket = computed(() => {
  const detail = props.snapshot?.focused_ticket;
  return displayedTickets.value.find((ticket) => ticket.external_id === selectedId.value)
    ?? (detail?.external_id === selectedId.value ? detail : undefined);
});
const requestFilters = computed(() => ({
  view: mode.value,
  ...filters,
  status: mode.value === "list" ? filters.status : "all",
  query: filters.query.trim(),
}));
let requestedKey;
let searchTimer;
const hasFilters = computed(() => Object.keys(defaults).some((key) =>
  (key !== "status" || mode.value === "list") && filters[key] !== defaults[key]));
const activeMetric = computed(() => {
  if (mode.value !== "list" || filters.status !== "active" || filters.category || filters.query.trim()) return "";
  if (filters.priority) return filters.priority === "Критический" && !filters.sla ? "critical" : "";
  return filters.sla || "active";
});

watch(requestFilters, (current, previous, onCleanup) => {
  if (JSON.stringify(current) === requestedKey) return;
  if (current.query !== previous.query && Object.keys(current).every((key) => key === "query" || current[key] === previous[key])) {
    searchTimer = setTimeout(() => emit("refresh"), 250);
    onCleanup(() => clearTimeout(searchTimer));
  } else emit("refresh");
});

watch(displayedTickets, (tickets) => {
  if (!tickets.some((ticket) => ticket.external_id === selectedId.value)) {
    selectedId.value = tickets[0]?.external_id;
    tab.value = "overview";
  }
}, {immediate: true});

function requestParams({page, column, focusId} = {}) {
  clearTimeout(searchTimer);
  const params = {...requestFilters.value};
  const sameFilters = Object.entries(params).every(([key, value]) => props.snapshot?.params?.[key] === value);
  requestedKey = JSON.stringify(params);
  if (sameFilters && params.view === "list") {
    params.page = page ?? listInfo.value?.page ?? 1;
  }
  if (sameFilters && params.view === "board") {
    for (const status of statuses) {
      params[`${status}_page`] = column === status ? page : columns.value?.[status].pagination.page ?? 1;
    }
  }
  if (focusId) params.focus = focusId;
  return params;
}

function resetFilters() {
  Object.assign(filters, defaults);
}

function filterMetric(key) {
  mode.value = "list";
  resetFilters();
  if (key === "critical") filters.priority = "Критический";
  if (key === "risk" || key === "overdue") filters.sla = key;
}

async function selectTicket(ticket, target = "overview", open = true) {
  selectedId.value = ticket.external_id;
  tab.value = target;
  if (open && window.matchMedia("(max-width: 900px)").matches) {
    mobileOpen.value = true;
    await nextTick();
    card.value.focus();
  }
}

async function selectById(id, open = false) {
  const ticket = displayedTickets.value.find((item) => item.external_id === id) ?? props.snapshot?.focused_ticket;
  if (!ticket) return;
  const targetTab = selectedId.value === id ? tab.value : "overview";
  await selectTicket(ticket, targetTab, open);
}

async function closeCard() {
  mobileOpen.value = false;
  await nextTick();
  (queueSurface.value.querySelector('.ticket-link[aria-pressed="true"]') ?? search.value).focus();
}

defineExpose({closeCard, selectById, resetFilters, requestParams, selectedId});
</script>

<template>
  <section id="workspace" aria-labelledby="workspace-heading" :class="{'mobile-ticket-open': mobileOpen}">
    <header class="page-head">
      <div><h1 id="workspace-heading">Очередь заявок</h1><p class="muted">Обработка обращений и контроль сроков SLA</p></div>
      <div class="snapshot">
        <span :title="snapshot && dateTime(snapshot.as_of)">{{ failed ? 'Срез недоступен' : snapshot ? `Срез ${snapshot.as_of.slice(11, 16)} UTC` : 'Загрузка данных…' }}</span>
        <button class="icon-button secondary" :disabled="refreshing" aria-label="Обновить срез" title="Обновить срез" @click="emit('refresh')"><span aria-hidden="true">↻</span></button>
      </div>
    </header>
    <div v-if="snapshot" class="queue-metrics" aria-label="Быстрые фильтры очереди">
      <button v-for="(label, key) in metricLabels" :key="key" :class="['queue-metric', key]" :aria-pressed="activeMetric === key"
              @click="filterMetric(key)"><span>{{ label }}</span><strong>{{ snapshot.metrics[key] }}</strong></button>
    </div>
    <div class="workspace-grid">
      <section ref="queueSurface" class="surface queue" aria-label="Заявки">
        <div class="queue-tools">
          <div class="queue-tabs" aria-label="Вид очереди">
            <button type="button" :aria-pressed="mode === 'list'" @click="mode = 'list'">Список</button>
            <button type="button" :aria-pressed="mode === 'board'" @click="mode = 'board'">Канбан</button>
          </div>
          <div v-if="mode === 'list'" class="queue-tabs" aria-label="Статус заявки">
            <button v-for="(label, key) in tabs" :key="key" type="button" :aria-pressed="filters.status === key" @click="filters.status = key">{{ label }}</button>
          </div>
          <div class="filters">
            <label class="search-field"><span class="sr-only">Поиск по теме или номеру</span><input v-model="filters.query" ref="search" type="search" placeholder="Поиск по теме или номеру"></label>
            <label><span class="sr-only">Категория</span><select v-model="filters.category"><option value="">Категория</option><option v-for="category in snapshot?.category_options" :key="category">{{ category }}</option></select></label>
            <label><span class="sr-only">Приоритет</span><select v-model="filters.priority"><option value="">Приоритет</option><option v-for="(_, priority) in priorityClass" :key="priority">{{ priority }}</option></select></label>
            <label><span class="sr-only">Срок SLA</span><select v-model="filters.sla">
              <option value="">Срок SLA</option><option value="risk">Под угрозой</option><option value="overdue">Просрочена</option>
              <option value="ok">В сроке</option><option value="met">Соблюдён</option>
            </select></label>
          </div>
        </div>
        <div v-if="mode === 'list'" class="table-scroll">
          <table class="queue-table" aria-label="Очередь по убыванию приоритета">
            <thead><tr><th scope="col">Заявка</th><th scope="col">Приоритет</th><th scope="col">Срок SLA</th><th scope="col" class="queue-status">Статус</th></tr></thead>
            <tbody>
              <tr v-for="ticket in listTickets" :key="ticket.id" :data-ticket="ticket.external_id" :class="{selected: selectedId === ticket.external_id}"
                  @click="!$event.target.closest('button') && selectTicket(ticket)">
                <td class="queue-subject">
                  <button class="ticket-link quiet" :aria-pressed="selectedId === ticket.external_id" aria-controls="ticket-panel" @click="selectTicket(ticket)">{{ ticket.title }}</button>
                  <small class="queue-meta">{{ ticket.external_id }} · {{ ticket.category }}</small>
                  <small class="mobile-state">{{ statusText[ticket.status] }}</small>
                </td>
                <td class="queue-priority">
                  <button class="score-button quiet" :aria-label="`Обоснование приоритета заявки ${ticket.external_id}`" aria-controls="ticket-priority" @click="selectTicket(ticket, 'priority')">
                    <span :class="['badge', priorityClass[ticket.priority]]"><i></i><span>{{ ticket.priority }}</span></span>
                    <small class="priority-points">{{ number(ticket.score) }} / 100</small>
                  </button>
                </td>
                <td class="queue-deadline">
                  <strong :class="['deadline', ticket.sla]" :title="dateTime(ticket.deadline)">{{ deadlineLabel(ticket, snapshot.as_of) }}</strong>
                  <small class="deadline-date">{{ dateTime(ticket.deadline) }}</small>
                  <small v-if="ticket.sla_forecast?.alert" class="forecast-alert">Риск {{ forecastPercent(ticket.sla_forecast.probability) }}</small>
                </td>
                <td class="queue-status"><span :class="['badge', `state-${ticket.status}`]">{{ statusText[ticket.status] }}</span></td>
              </tr>
              <tr v-if="!listTickets.length"><td colspan="4" class="empty">
                <template v-if="!listInfo || refreshing">{{ failed ? 'Загрузить очередь не удалось.' : 'Загружаем заявки…' }}</template>
                <template v-else-if="snapshot.metrics.active + snapshot.metrics.resolved">Заявок по выбранным фильтрам нет.</template>
                <template v-else>Заявок пока нет. Создайте заявку или импортируйте CSV.</template>
              </td></tr>
            </tbody>
          </table>
        </div>
        <div v-else-if="columns" class="kanban-board" aria-label="Канбан по статусам">
          <section v-for="status in statuses" :key="status" class="kanban-column" :aria-labelledby="`kanban-${status}`">
            <header class="column-heading">
              <h3 :id="`kanban-${status}`">{{ tabs[status] }}</h3><span class="badge" :class="`state-${status}`">{{ columns[status].pagination.total }}</span>
            </header>
            <article v-for="ticket in columns[status].tickets" :key="ticket.id" class="kanban-ticket"
                     :class="{selected: selectedId === ticket.external_id}" :data-ticket="ticket.external_id">
              <button class="quiet ticket-link" :aria-pressed="selectedId === ticket.external_id" aria-controls="ticket-panel"
                      @click="selectTicket(ticket)">{{ ticket.title }}</button>
              <small class="queue-meta">{{ ticket.external_id }} · {{ ticket.category }}</small>
              <div class="kanban-detail">
                <span class="badge" :class="priorityClass[ticket.priority]">{{ ticket.priority }}</span>
                <span class="deadline" :class="ticket.sla">{{ deadlineLabel(ticket, snapshot.as_of) }}</span>
                <small v-if="ticket.sla_forecast?.alert" class="forecast-alert">Риск {{ forecastPercent(ticket.sla_forecast.probability) }}</small>
              </div>
              <div class="kanban-actions">
                <button v-for="action in statusActions[status]" :key="action.status" type="button" class="secondary"
                        :disabled="changingStatus" :aria-label="`${action.label} · ${ticket.external_id}`"
                        @click="emit('changeStatus', {ticket, status: action.status})">{{ action.short }}</button>
              </div>
            </article>
            <p v-if="!columns[status].pagination.total" class="muted">Пока нет заявок.</p>
            <PageControls :page="columns[status].pagination.page" :pages="columns[status].pagination.pages" :pending="refreshing"
                          :label="`Страницы колонки «${tabs[status]}»`" @change="emit('refresh', {page: $event, column: status})" />
          </section>
        </div>
        <p v-else class="empty">{{ failed ? 'Загрузить очередь не удалось.' : 'Загружаем заявки…' }}</p>
        <div class="queue-footer">
          <p class="muted" aria-live="polite">Показано {{ displayedTickets.length }} из {{ filteredTotal }}</p>
          <PageControls v-if="mode === 'list' && listInfo" :page="listInfo.page" :pages="listInfo.pages" :pending="refreshing"
                        label="Страницы списка" @change="emit('refresh', {page: $event})" />
          <button v-show="hasFilters" class="quiet" @click="resetFilters">Сбросить фильтры</button>
        </div>
      </section>
      <TicketCard ref="card" :ticket="selectedTicket" :tab="tab" :as-of="snapshot?.as_of" :pending="changingStatus"
                  @close="closeCard" @tab="tab = $event" @change-status="emit('changeStatus', $event)"
                  @manage="emit('manage', $event)" />
    </div>
  </section>
</template>
