<script setup lang="ts">
// A teacher asks to cancel or move a lesson (owner, 22.12.2026): the branch admin approves it (only then the timetable
// changes and the group is told) or declines it with a reason. The methodist sees the card too.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiTextarea } from '@/components/ui'
import { lessonChangeApi, type Task } from '@/api/tasks'
import { useToastStore } from '@/stores/toast'
import { dayLabel, hm } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const props = defineProps<{ task: Task; canDecide: boolean }>()
const emit = defineEmits<{ changed: [Task] }>()
const { t, locale } = useI18n()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const c = computed(() => props.task.lesson_change!)
const open = computed(() => !['done', 'cancelled'].includes(props.task.status))
const when = (iso: string | null | undefined) => (iso ? `${dayLabel(iso, loc.value, { day: 'numeric', month: 'long' })}, ${hm(iso, loc.value)}` : '')
const tone = computed(() => (c.value.decision === 'approved' ? 'ok' : c.value.decision === 'declined' ? 'red' : 'warn'))
const chip = computed(() => (c.value.decision ? t(`nv.lch.d.${c.value.decision}`) : t('nv.lch.waiting')))
const noOpen = ref(false)
const text = ref('')
const busy = ref(false)
const error = ref<string | null>(null)

async function send(approve: boolean) {
  error.value = null
  if (!approve && text.value.trim().length < 3) {
    error.value = t('common.reasonRequired')
    return
  }
  busy.value = true
  try {
    const x = await lessonChangeApi.result(props.task.id, { approve, text: text.value.trim() || null })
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
  <UiCard :title="c.action === 'move' ? t('nv.lch.move') : t('nv.lch.cancel')" data-testid="lesson-change-card">
    <template #actions><UiChip :tone="tone">{{ chip }}</UiChip></template>
    <dl class="dl">
      <dt>{{ t('nv.lch.who') }}</dt><dd>{{ c.asked_by }}</dd>
      <dt>{{ t('nv.lch.lesson') }}</dt><dd>{{ when(c.lesson_starts_at) }}</dd>
      <template v-if="c.action === 'move'"><dt>{{ t('nv.lch.newTime') }}</dt><dd><b>{{ when(c.starts_at) }}<template v-if="c.ends_at">–{{ hm(c.ends_at, loc) }}</template></b><template v-if="c.room"> · {{ c.room }}</template></dd></template>
      <dt>{{ t('common.reason') }}</dt><dd>{{ c.reason }}</dd>
      <template v-if="c.admin_text"><dt>{{ t('nv.lch.answer') }}</dt><dd>{{ c.admin_text }}</dd></template>
    </dl>
    <div v-if="open && canDecide" class="stack">
      <UiTextarea v-if="noOpen" v-model="text" :label="t('nv.lch.why')" :rows="2" :maxlength="1000" />
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
      <div style="display: flex; gap: 10px; flex-wrap: wrap">
        <template v-if="!noOpen">
          <UiButton variant="primary" :loading="busy" data-testid="lch-approve" @click="send(true)">{{ t('nv.lch.approve') }}</UiButton>
          <UiButton :disabled="busy" data-testid="lch-decline" @click="noOpen = true">{{ t('nv.lch.decline') }}</UiButton>
        </template>
        <template v-else>
          <UiButton variant="primary" :loading="busy" @click="send(false)">{{ t('nv.lch.decline') }}</UiButton>
          <UiButton :disabled="busy" @click="(noOpen = false), (error = null)">{{ t('common.cancel') }}</UiButton>
        </template>
      </div>
    </div>
  </UiCard>
</template>
