<script setup>
import {nextTick, ref, shallowRef} from "vue";
import {patch, post, remove} from "./api.js";

const props = defineProps({categories: Array});
const emit = defineEmits(["submitted"]);
const dialog = ref(null);
const form = ref(null);
const mode = ref("create");
const pending = ref(false);
const error = ref("");
const ticket = shallowRef(null);
const values = ref({});
const modes = {
  create: ["Новая заявка", "Создать заявку"],
  edit: ["Редактирование заявки", "Сохранить"],
  import: ["Импорт CSV", "Загрузить"],
  delete: ["Удаление заявки", "Удалить заявку"],
};

async function open(target, selected = null) {
  mode.value = target;
  ticket.value = selected;
  if (target === "create") {
    values.value = {title: "", category: props.categories[0], impact: 5, urgency: 5, sla_hours: 24};
  } else if (target === "edit") {
    const {title, category, impact, urgency, sla_hours} = selected;
    values.value = {title, category, impact, urgency, sla_hours};
  }
  error.value = "";
  await nextTick();
  if (target === "import") form.value.reset();
  dialog.value.showModal();
}

async function submit() {
  pending.value = true;
  error.value = "";
  try {
    let result;
    if (mode.value === "create") {
      const {external_id: focusId} = await post("tickets", values.value);
      result = {text: "Заявка создана.", focusId, created: true};
    } else if (mode.value === "edit") {
      const changes = Object.fromEntries(Object.entries(values.value).filter(([key, value]) => value !== ticket.value[key]));
      if (!Object.keys(changes).length) {
        dialog.value.close();
        return;
      }
      await patch(`tickets/${ticket.value.id}`, changes);
      result = {text: "Изменения сохранены.", focusId: ticket.value.external_id};
    } else if (mode.value === "delete") {
      await remove(`tickets/${ticket.value.id}`);
      result = {text: "Заявка удалена.", deleted: true};
    } else {
      const file = new FormData(form.value).get("file");
      if (file.size > 1_048_576) throw new Error("Размер CSV должен быть не больше 1 МиБ.");
      const {inserted, skipped} = await post("import", file);
      result = {text: `Импорт завершён. Добавлено ${inserted}, пропущено дубликатов ${skipped}.`};
    }
    dialog.value.close();
    emit("submitted", result);
  } catch (failure) {
    error.value = failure.message;
  } finally {
    pending.value = false;
  }
}

defineExpose({open});
</script>

<template>
  <dialog ref="dialog" aria-labelledby="dialog-heading" @cancel="pending && $event.preventDefault()">
    <form :key="mode" ref="form" @submit.prevent="submit">
      <h2 id="dialog-heading">{{ modes[mode][0] }}</h2>
      <template v-if="mode === 'create' || mode === 'edit'">
        <label>Тема<input v-model="values.title" name="title" autofocus required maxlength="160" placeholder="Например, не открывается корпоративная почта"></label>
        <label>Категория<select v-model="values.category" name="category" required><option v-for="category in categories" :key="category">{{ category }}</option></select></label>
        <div class="fields">
          <label>Влияние<input v-model="values.impact" name="impact" type="number" required min="0" max="10"></label>
          <label>Срочность<input v-model="values.urgency" name="urgency" type="number" required min="0" max="10"></label>
          <label>SLA, часы<input v-model="values.sla_hours" name="sla_hours" type="number" required min="1" max="720"></label>
        </div>
        <p class="muted">Шкала влияния и срочности от 0 до 10. SLA отсчитывается в календарных часах с момента поступления заявки.</p>
      </template>
      <template v-else-if="mode === 'import'">
        <p class="muted">До 1000 строк в UTF-8. Разделитель — запятая, время — в UTC.</p>
        <p><a href="/api/template.csv" download="tickets-template.csv">Скачать шаблон CSV</a></p>
        <label>Файл заявок<input name="file" type="file" accept=".csv,text/csv" required autofocus></label>
      </template>
      <template v-else>
        <p>{{ ticket.external_id }} · {{ ticket.title }}</p>
        <p class="muted">После удаления заявка исчезнет из очереди и статистики.</p>
      </template>
      <p v-show="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button type="button" class="secondary" :autofocus="mode === 'delete'" :disabled="pending" @click="dialog.close()">Отмена</button>
        <button type="submit" :class="{danger: mode === 'delete'}" :disabled="pending">{{ modes[mode][1] }}</button>
      </div>
    </form>
  </dialog>
</template>
