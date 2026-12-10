<script setup>
defineProps({page: Number, pages: Number, label: String, pending: Boolean});
const emit = defineEmits(["change"]);
</script>

<template>
  <nav v-if="pages > 1" class="page-controls" :aria-label="label">
    <button type="button" class="secondary icon-button" :disabled="pending || page === 1" aria-label="Предыдущая страница"
            @click="emit('change', page - 1)">‹</button>
    <span aria-live="polite">{{ page }} из {{ pages }}</span>
    <button type="button" class="secondary icon-button" :disabled="pending || page === pages" aria-label="Следующая страница"
            @click="emit('change', page + 1)">›</button>
  </nav>
</template>
