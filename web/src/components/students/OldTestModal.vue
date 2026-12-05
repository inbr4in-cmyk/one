<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiField, UiInput, UiModal, UiSelect } from '@/components/ui'
import { studentsApi } from '@/api/students'
import { useRefsStore } from '@/stores/refs'
import { apiErr } from '@/utils/err'
import { todayIso } from '@/utils/dates'

/** «Добавить старый результат»: a test the student took before the site. Level, test, score, date (today by default). */
const props = defineProps<{ studentId: number; levelId: number | null }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ saved: [] }>()
const { t } = useI18n()
const refs = useRefsStore()
const form = reactive({ level_id: 0, test: 'p1', score: '', max: '100', on: todayIso() })
const busy = ref(false)
const error = ref<string | null>(null)
watch(open, (v) => {
  if (!v) return
  refs.load()
  error.value = null
  Object.assign(form, { level_id: props.levelId ?? 0, test: 'p1', score: '', max: '100', on: todayIso() })
})
const levels = computed(() => [{ value: 0, label: t('nv.dec5.pickLevel') }, ...refs.levels.map((l) => ({ value: l.id, label: l.name }))])
const tests = computed(() => [...[1, 2, 3, 4].map((n) => ({ value: `p${n}`, label: `Progress Test ${n}` })), { value: 'final', label: 'Final Test' }])
async function save() {
  const score = Number(form.score), max = Number(form.max)
  error.value = !form.level_id ? t('nv.dec5.pickLevel')
    : form.score.trim() === '' || !Number.isInteger(score) || score < 0 || !Number.isInteger(max) || max < 1 || score > max ? t('nv.dec5.badScore') : null
  if (error.value) return
  busy.value = true
  try {
    await studentsApi.addOldTest(props.studentId, {
      level_id: form.level_id, kind: form.test === 'final' ? 'final' : 'progress', number: form.test === 'final' ? 1 : Number(form.test.slice(1)),
      score, max_score: max, taken_on: form.on || null,
    })
    open.value = false
    emit('saved')
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiModal v-model:open="open" :title="t('nv.dec5.oldAdd')">
    <form id="old-test-form" class="form-grid" @submit.prevent="save">
      <UiField :label="t('nv.dec5.level')"><UiSelect v-model="form.level_id" :options="levels" :label="t('nv.dec5.level')" block /></UiField>
      <UiField :label="t('nv.dec5.test')"><UiSelect v-model="form.test" :options="tests" :label="t('nv.dec5.test')" block /></UiField>
      <div class="ot-2">
        <UiInput v-model="form.score" :label="t('nv.dec5.score')" inputmode="numeric" />
        <UiInput v-model="form.max" :label="t('nv.dec5.max')" inputmode="numeric" />
      </div>
      <UiInput v-model="form.on" type="date" :max="todayIso()" :label="t('nv.dec5.date')" />
      <p v-if="error" class="form-err m0" role="alert">{{ error }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="navy" type="submit" form="old-test-form" :loading="busy">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.ot-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px }
</style>
