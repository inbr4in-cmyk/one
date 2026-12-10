<script setup lang="ts">
// A teacher asks for a support lesson (owner, 10.12.2026): the students and the reason; the task goes to the branch admin.
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiField, UiModal, UiTextarea } from '@/components/ui'
import StudentPicker from '@/components/students/StudentPicker.vue'
import { supportApi, type Task } from '@/api/tasks'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'

const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ saved: [Task] }>()
const { t } = useI18n()
const toast = useToastStore()
const picked = ref<{ id: number; full_name: string }[]>([])
const picking = ref(true)
const reason = ref('')
const error = ref<string | null>(null)
const busy = ref(false)

watch(open, (v) => {
  if (!v) return
  picked.value = []
  picking.value = true
  reason.value = ''
  error.value = null
})

async function submit() {
  error.value = !picked.value.length ? t('nv.sup.pickStudent') : reason.value.trim().length < 5 ? t('nv.sup.reasonMin') : null
  if (error.value) return
  busy.value = true
  try {
    const task = await supportApi.ask({ student_ids: picked.value.map((s) => s.id), reason: reason.value.trim() })
    toast.ok(t('nv.sup.sent'))
    open.value = false
    emit('saved', task)
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiModal v-model:open="open" :title="t('nv.sup.askTitle')">
    <form id="sup-ask" class="stack" @submit.prevent="submit">
      <UiField :label="t('nv.sup.students')">
        <div class="sup-list">
          <span v-for="s in picked" :key="s.id" class="chip">{{ s.full_name }}
            <button type="button" class="chip-x" :aria-label="`${t('common.remove')}: ${s.full_name}`" @click="picked = picked.filter((x) => x.id !== s.id)">×</button></span>
          <UiButton v-if="!picking && picked.length < 8" size="sm" icon="plus" @click="picking = true">{{ t('nv.sup.addStudent') }}</UiButton>
        </div>
        <StudentPicker v-if="picking" :exclude="picked.map((s) => s.id)" @pick="(s) => { picked.push({ id: s.id, full_name: s.full_name }); picking = false }" />
      </UiField>
      <UiTextarea v-model="reason" :label="t('nv.sup.reason')" :placeholder="t('nv.sup.reasonPh')" :rows="4" :maxlength="4000" />
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" type="submit" form="sup-ask" :loading="busy">{{ t('nv.sup.send') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.sup-list { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 8px; }
.chip-x { border: 0; background: none; cursor: pointer; padding: 0 0 0 4px; font-size: 15px; line-height: 1; color: inherit; }
</style>
