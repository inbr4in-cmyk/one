<script setup lang="ts">
// A freeze asked from the cabinet (owner, 11.12.2026): the admin of the branch agrees (the dates may be corrected) or declines.
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiInput, UiTextarea } from '@/components/ui'
import { freezeAskApi, type Task } from '@/api/tasks'
import { useToastStore } from '@/stores/toast'
import { dmy } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const props = defineProps<{ task: Task }>()
const emit = defineEmits<{ changed: [Task] }>()
const { t, locale } = useI18n()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const f = computed(() => props.task.freeze!)
const open = computed(() => f.value.status === 'pending' && !['done', 'cancelled'].includes(props.task.status))
const form = reactive({ from: props.task.freeze!.starts_on, to: props.task.freeze!.ends_on, text: '' })
const busy = ref(false)
const error = ref<string | null>(null)

async function decide(approve: boolean) {
  error.value = !approve && form.text.trim().length < 5 ? t('nv.fz.needText') : null
  if (error.value) return
  busy.value = true
  try {
    const x = await freezeAskApi.decide(props.task.id, { approve, starts_on: approve ? form.from : null, ends_on: approve ? form.to : null, text: form.text.trim() || null })
    toast.ok(t('common.saved'))
    emit('changed', x)
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiCard :title="t('nv.fz.card')" data-testid="freeze-card">
    <template #actions><UiChip :tone="f.status === 'approved' ? 'ok' : f.status === 'declined' ? 'red' : 'warn'">{{ t(`nv.fz.${f.status}`) }}</UiChip></template>
    <dl class="dl">
      <dt>{{ t('nv.fz.student') }}</dt><dd><RouterLink v-if="f.student_id" :to="`/students/${f.student_id}`">{{ f.student }}</RouterLink></dd>
      <dt>{{ t('nv.fz.dates') }}</dt><dd>{{ dmy(f.starts_on, loc) }} – {{ dmy(f.ends_on, loc) }}</dd>
      <dt>{{ t('nv.fz.reason') }}</dt><dd>{{ f.reason }}</dd>
      <template v-if="f.answer"><dt>{{ t('nv.fz.answer') }}</dt><dd>{{ f.answer }}</dd></template>
    </dl>
    <form v-if="open" class="stack" @submit.prevent>
      <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px">
        <UiInput v-model="form.from" type="date" :label="t('nv.fz.from')" />
        <UiInput v-model="form.to" type="date" :label="t('nv.fz.to')" />
      </div>
      <UiTextarea v-model="form.text" :label="t('nv.fz.note')" :rows="2" :maxlength="1000" />
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
      <div style="display: flex; gap: 10px; flex-wrap: wrap">
        <UiButton variant="primary" :loading="busy" data-testid="freeze-approve" @click="decide(true)">{{ t('nv.fz.approve') }}</UiButton>
        <UiButton :disabled="busy" data-testid="freeze-decline" @click="decide(false)">{{ t('nv.fz.decline') }}</UiButton>
      </div>
    </form>
  </UiCard>
</template>
