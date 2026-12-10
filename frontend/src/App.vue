<script setup>
import {nextTick, onMounted, onUnmounted, ref, shallowRef, watch} from "vue";
import {loadTickets, post} from "./api.js";
import AnalyticsView from "./AnalyticsView.vue";
import QueueView from "./QueueView.vue";
import TicketDialogs from "./TicketDialogs.vue";

const views = {
  workspace: ["Диспетчерская", "inbox"],
  analytics: ["Аналитика", "chart"],
};
const view = ref("workspace");
const queue = ref(null);
const dialogs = ref(null);
const snapshot = shallowRef(null);
const refreshing = ref(false);
const failed = ref(false);
const changingStatus = ref(false);
const notice = ref(null);
let noticeTimer;
let requestVersion = 0;

function syncView() {
  const requested = location.hash.slice(1);
  view.value = Object.hasOwn(views, requested) ? requested : "workspace";
}

function navigate(target, event) {
  if (event && (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)) return;
  event?.preventDefault();
  if (location.hash !== `#${target}`) history.pushState(null, "", `#${target}`);
  syncView();
  window.scrollTo(0, 0);
}

function dismissNotice() {
  clearTimeout(noticeTimer);
  notice.value = null;
}

function notify(text, error = false) {
  dismissNotice();
  notice.value = {text, error};
  noticeTimer = setTimeout(dismissNotice, error ? 7000 : 4000);
}

watch(view, (name) => {
  document.title = `${views[name][0]} · Сервис-деск IT`;
  dismissNotice();
}, {immediate: true, flush: "sync"});

async function refresh(options = {}) {
  const version = ++requestVersion;
  refreshing.value = true;
  try {
    const params = queue.value.requestParams(options);
    const data = await loadTickets(params);
    if (version !== requestVersion) return;
    snapshot.value = {...data, params};
    failed.value = false;
    await nextTick();
    if (options.focusId) await queue.value.selectById(options.focusId, options.openOnMobile);
  } catch (error) {
    if (version !== requestVersion) return;
    failed.value = true;
    notify(error.message, true);
  } finally {
    if (version === requestVersion) refreshing.value = false;
  }
}

async function changeStatus({ticket, status}) {
  changingStatus.value = true;
  try {
    await post(`tickets/${ticket.id}/status`, {status, from_status: ticket.status});
    const message = {new: "Заявка возвращена в новые.", in_progress: "Заявка в работе.", resolved: "Заявка завершена."};
    if (view.value === "workspace") notify(message[status]);
    await refresh({focusId: queue.value.selectedId === ticket.external_id ? ticket.external_id : undefined});
  } catch (error) {
    notify(error.message, true);
  } finally {
    changingStatus.value = false;
  }
}

async function onSubmitted({text, focusId, created = false, deleted = false}) {
  navigate("workspace");
  notify(text);
  if (created) queue.value.resetFilters();
  await refresh({focusId, openOnMobile: created});
  if (deleted && view.value === "workspace") await queue.value.closeCard();
}

onMounted(() => {
  syncView();
  window.addEventListener("hashchange", syncView);
  refresh();
});
onUnmounted(() => {
  window.removeEventListener("hashchange", syncView);
  dismissNotice();
});
</script>

<template>
  <div class="shell">
    <aside class="sidebar">
      <a class="brand" href="#workspace" aria-label="Сервис-деск IT, диспетчерская" @click="navigate('workspace', $event)">
        <span class="brand-icon" aria-hidden="true"><i></i><i></i><i></i></span>
        <span>Сервис-деск<small>IT-отдел</small></span>
      </a>
      <nav class="navigation" aria-label="Разделы">
        <a v-for="([label, icon], name) in views" :id="`${name}-link`" :key="name" :href="`#${name}`"
           :aria-current="view === name ? 'page' : undefined" @click="navigate(name, $event)">
          <i :class="['nav-icon', icon]" aria-hidden="true"></i>{{ label }}
        </a>
      </nav>
    </aside>
    <div class="main-column">
      <header class="topbar">
        <div class="breadcrumb"><span>IT-отдел</span><span>{{ views[view][0] }}</span></div>
        <div class="top-actions">
          <button class="secondary" @click="dialogs.open('import')">Импорт CSV</button>
          <button :disabled="!snapshot" @click="dialogs.open('create')"><span aria-hidden="true">+</span> Новая заявка</button>
        </div>
      </header>
      <main class="content">
        <QueueView v-show="view === 'workspace'" ref="queue" :snapshot="snapshot" :refreshing="refreshing"
                   :failed="failed" :changing-status="changingStatus" @refresh="refresh" @change-status="changeStatus"
                   @manage="dialogs.open($event.action, $event.ticket)" />
        <AnalyticsView v-show="view === 'analytics'" :snapshot="snapshot" />
      </main>
    </div>
  </div>
  <div aria-live="polite" aria-atomic="true" class="toast-region">
    <div v-if="notice" class="notice toast" :class="{error: notice.error}">
      <p>{{ notice.text }}</p>
      <button class="icon-button quiet" aria-label="Закрыть уведомление" @click="dismissNotice"><span aria-hidden="true">×</span></button>
    </div>
  </div>
  <TicketDialogs ref="dialogs" :categories="snapshot?.category_options ?? []" @submitted="onSubmitted" />
</template>
