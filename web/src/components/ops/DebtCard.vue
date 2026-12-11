<script setup lang="ts">
// Work with a debtor (owner, 11.12.2026): the admin writes how the call went — promised by a date, no answer, refuses.
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiInput, UiSegmented, UiTextarea } from '@/components/ui'
import { debtApi, type DebtResult, type Task } from '@/api/tasks'
import { useToastStore } from '@/stores/toast'
import { dmy, todayIso } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const props = defineProps<{ task: Task }>()
const emit = defineEmits<{ changed: [Task] }>()
const { t, locale } = useI18n()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const d = computed(() => props.task.debt!)
const open = computed(() => !['done', 'cancelled'].includes(props.task.status))
const form = reactive({ result: 'promised' as DebtResult, date: '', text: '' })
const busy = ref(false)
const error = ref<string | null>(null)
const options = computed(() => (['promised', 'no_answer', 'refused'] as const).map((k) => ({ value: k, label: t(`nv.debt.r.${k}`) })))

async function save() {
  error.value = form.result === 'promised' && !form.date ? t('nv.debt.needDate') : form.result === 'refused' && form.text.trim().length < 5 ? t('nv.debt.needText') : null
  if (error.value) return
  busy.value = true
  try {
    const x = await debtApi.result(props.task.id, { result: form.result, promise_date: form.result === 'promised' ? form.date : null, text: form.text.trim() || null })
    toast.ok(t('common.saved'))
    form.text = ''
    emit('changed', x)
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiCard :title="t('nv.debt.title')" data-testid="debt-card">
    <template #actions><UiChip :tone="d.lessons ? 'red' : 'ok'">{{ d.lessons ? t('nv.debt.lessons', { n: d.lessons }) : t('nv.debt.paid') }}</UiChip></template>
    <dl class="dl">
      <dt>{{ t('nv.debt.student') }}</dt><dd><RouterLink v-if="d.student_id" :to="`/students/${d.student_id}`">{{ d.student }}</RouterLink></dd>
      <template v-if="d.since"><dt>{{ t('nv.debt.since') }}</dt><dd>{{ dmy(d.since, loc) }}</dd></template>
      <dt>{{ t('nv.debt.lastPay') }}</dt><dd>{{ d.last_payment_at ? dmy(d.last_payment_at, loc) : '—' }}</dd>
      <template v-if="d.result"><dt>{{ t('nv.debt.last') }}</dt><dd>{{ t(`nv.debt.r.${d.result}`) }}<template v-if="d.result === 'promised' && d.promise_date"> · {{ dmy(d.promise_date, loc) }}</template><template v-if="d.tries"> · {{ t('nv.debt.tries', { n: d.tries }) }}</template></dd></template>
    </dl>
    <form v-if="open" class="stack" @submit.prevent="save">
      <UiSegmented v-model="form.result" :options="options" :label="t('nv.debt.result')" />
      <UiInput v-if="form.result === 'promised'" v-model="form.date" type="date" :min="todayIso()" :label="t('nv.debt.until')" data-testid="debt-date" />
      <UiTextarea v-model="form.text" :label="t('nv.debt.text')" :rows="3" :maxlength="2000" />
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
      <div><UiButton variant="primary" type="submit" :loading="busy" data-testid="debt-save">{{ t('nv.debt.save') }}</UiButton></div>
    </form>
  </UiCard>
</template>
