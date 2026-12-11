<script setup lang="ts">
// After a trial lesson (owner, 11.12.2026): the teacher writes which level suits the pupil and sends it to the branch admin.
import { computed, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiField, UiSelect, UiTextarea } from '@/components/ui'
import { trialLevelApi, type Task } from '@/api/tasks'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { dmy, hm } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const props = defineProps<{ task: Task }>()
const emit = defineEmits<{ changed: [Task] }>()
const { t, locale } = useI18n()
const auth = useAuthStore()
const refs = useRefsStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const tr = computed(() => props.task.trial!)
const open = computed(() => !['done', 'cancelled'].includes(props.task.status))
const canWrite = computed(() => open.value && tr.value.stage === 'teacher'
  && (props.task.assignees.some((a) => a.id === auth.user?.id) || auth.can('students.archive')))
const form = reactive({ level_id: 0, text: '' })
const busy = ref(false)
const error = ref<string | null>(null)
refs.load()
const levelOptions = computed(() => [{ value: 0, label: t('nv.tl.pickLevel') }, ...refs.levels.map((l) => ({ value: l.id, label: l.name }))])

async function send() {
  error.value = form.text.trim().length < 10 ? t('nv.tl.short') : null
  if (error.value) return
  busy.value = true
  try {
    const x = await trialLevelApi.send(props.task.id, { level_id: form.level_id || null, text: form.text.trim() })
    toast.ok(t('nv.tl.sent'))
    emit('changed', x)
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiCard :title="t('nv.tl.title')" data-testid="trial-card">
    <template #actions><UiChip :tone="!open ? 'ok' : tr.stage === 'teacher' ? 'warn' : 'info'">{{ t(!open ? 'nv.tl.stage.done' : `nv.tl.stage.${tr.stage}`) }}</UiChip></template>
    <dl class="dl">
      <dt>{{ t('nv.tl.pupil') }}</dt>
      <dd><RouterLink v-if="tr.lead_id && auth.can('crm.view')" :to="`/crm?lead=${tr.lead_id}`">{{ tr.lead }}</RouterLink><template v-else>{{ tr.lead ?? '—' }}</template></dd>
      <template v-if="tr.lesson_at"><dt>{{ t('nv.tl.lesson') }}</dt><dd>{{ dmy(tr.lesson_at, loc) }}, {{ hm(tr.lesson_at, loc) }}<template v-if="tr.teacher"> · {{ tr.teacher }}</template></dd></template>
      <template v-if="tr.stage === 'admin'">
        <dt>{{ t('nv.tl.level') }}</dt><dd>{{ tr.level ?? '—' }}</dd>
        <dt>{{ t('nv.tl.text') }}</dt><dd class="pre">{{ tr.text }}</dd>
      </template>
    </dl>
    <form v-if="canWrite" class="stack" @submit.prevent="send">
      <UiField :label="t('nv.tl.level')"><UiSelect v-model="form.level_id" :options="levelOptions" :label="t('nv.tl.level')" block /></UiField>
      <UiTextarea v-model="form.text" :label="t('nv.tl.text')" :rows="5" :maxlength="4000" data-testid="trial-text" />
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
      <div><UiButton variant="primary" type="submit" :loading="busy" data-testid="trial-send">{{ t('nv.tl.send') }}</UiButton></div>
    </form>
    <p v-else-if="open && tr.stage === 'teacher'" class="muted m0">{{ t('nv.tl.wait') }}</p>
  </UiCard>
</template>
