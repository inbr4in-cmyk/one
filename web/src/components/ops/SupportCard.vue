<script setup lang="ts">
// The support-lesson block of a task (owner, 10.12.2026): the admin sets the lesson or declines, the teacher reports.
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiField, UiInput, UiModal, UiPrompt, UiSelect, UiTextarea } from '@/components/ui'
import { supportApi, type SupportLesson, type Task } from '@/api/tasks'
import type { Room } from '@/api/org'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { dmy, hm, isoDate, schoolIso, schoolNow } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const props = defineProps<{ task: Task }>()
const emit = defineEmits<{ changed: [Task] }>()
const { t, locale } = useI18n()
const auth = useAuthStore()
const refs = useRefsStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const sup = computed(() => props.task.support!)
const lessons = computed(() => sup.value.lessons ?? (sup.value.lesson ? [sup.value.lesson] : []))
const repLesson = ref<SupportLesson | null>(null)
const me = computed(() => auth.user?.id ?? 0)
const canDecide = computed(() => sup.value.stage === 'request' && auth.can('students.archive'))
const canAdd = computed(() => sup.value.stage === 'scheduled' && auth.can('students.archive'))
const mine = (l: SupportLesson) => sup.value.stage === 'scheduled' && !l.reported && !l.cancelled && (l.teacher_id === me.value || auth.can('students.archive'))
const TONE = { request: 'warn', scheduled: 'info', done: 'ok', declined: undefined } as const

const setOpen = ref(false)
const declineOpen = ref(false)
const reportOpen = ref(false)
const busy = ref(false)
const error = ref<string | null>(null)
const rooms = ref<Room[]>([])
const form = reactive({ date: '', start: '16:00', end: '17:00', teacher_id: 0, room_id: 0 })
const rep = reactive({ topic: '', text: '' })
const teacherOptions = computed(() => [{ value: 0, label: t('nv.sup.pickTeacher') }, ...refs.teachers
  .filter((x) => !props.task.branch_id || !x.branch_ids?.length || x.branch_ids.includes(props.task.branch_id))
  .map((x) => ({ value: x.id, label: x.full_name })).sort((a, b) => a.label.localeCompare(b.label))])
const roomOptions = computed(() => [{ value: 0, label: t('nv.sup.pickRoom') }, ...rooms.value.filter((r) => r.status === 'active').map((r) => ({ value: r.id, label: r.name }))])

watch(setOpen, async (v) => {
  if (!v) return
  error.value = null
  Object.assign(form, { date: isoDate(schoolNow()), start: '16:00', end: '17:00', teacher_id: props.task.creator_id, room_id: 0 })
  await refs.loadStaff()
  if (!teacherOptions.value.some((x) => x.value === form.teacher_id)) form.teacher_id = 0
  rooms.value = props.task.branch_id ? await refs.roomsOf(props.task.branch_id) : []
})
watch(reportOpen, (v) => {
  if (!v) return
  error.value = null
  Object.assign(rep, { topic: repLesson.value?.topic ?? '', text: '' })
})

async function run(call: () => Promise<Task>, done: string, close: () => void) {
  busy.value = true
  error.value = null
  try {
    const x = await call()
    close()
    toast.ok(done)
    emit('changed', x)
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
    if (declineOpen.value) toast.error(error.value)
  } finally {
    busy.value = false
  }
}
function schedule() {
  error.value = !form.teacher_id ? t('nv.sup.pickTeacher') : !form.room_id ? t('nv.sup.pickRoom') : form.end <= form.start ? t('nv.sup.badTime') : null
  if (error.value) return
  run(() => supportApi.schedule(props.task.id, { teacher_id: form.teacher_id, room_id: form.room_id, starts_at: schoolIso(form.date, form.start), ends_at: schoolIso(form.date, form.end) }),
    t('nv.sup.scheduled'), () => (setOpen.value = false))
}
const decline = (reason: string) => run(() => supportApi.decline(props.task.id, reason), t('nv.sup.declined'), () => (declineOpen.value = false))
function openReport(l: SupportLesson) {
  repLesson.value = l
  reportOpen.value = true
}
function report() {
  error.value = rep.topic.trim().length < 3 ? t('nv.sup.topic') : rep.text.trim().length < 5 ? t('nv.sup.what') : null
  if (error.value) return
  run(() => supportApi.report(props.task.id, { topic: rep.topic.trim(), text: rep.text.trim(), lesson_id: repLesson.value?.id }), t('nv.sup.reportedOne'), () => (reportOpen.value = false))
}
</script>

<template>
  <UiCard :title="t('nv.sup.ask')" data-testid="support-card">
    <template #actions><UiChip :tone="TONE[sup.stage]">{{ t(`nv.sup.stage.${sup.stage}`) }}</UiChip></template>
    <dl class="dl">
      <dt>{{ t('nv.sup.students') }}</dt>
      <dd><RouterLink v-for="s in sup.students" :key="s.id" :to="`/students/${s.id}`" class="chip" style="margin: 0 6px 6px 0">{{ s.full_name }}</RouterLink></dd>
    </dl>
    <div v-for="(l, i) in lessons" :key="l.id" class="sup-lesson" data-testid="support-lesson">
      <div class="grow">
        <b>{{ lessons.length > 1 ? t('nv.sup.lessonN', { n: i + 1 }) : t('nv.sup.lesson') }}: {{ dmy(l.starts_at, loc) }}, {{ hm(l.starts_at, loc) }}–{{ hm(l.ends_at, loc) }}</b>
        <div class="muted">{{ [l.teacher, l.room, t('nv.sup.length', { n: l.minutes })].filter(Boolean).join(' · ') }}<template v-if="l.topic"> · {{ l.topic }}</template></div>
      </div>
      <UiChip v-if="l.cancelled" tone="red">{{ t('nv.sup.cancelled') }}</UiChip>
      <UiChip v-else-if="l.reported" tone="ok" icon="ok">{{ t('nv.sup.stage.done') }}</UiChip>
      <template v-else-if="mine(l)">
        <UiButton v-if="!l.marked" variant="navy" size="sm" :to="`/attendance/${l.id}`">{{ t('nv.sup.mark') }}</UiButton>
        <UiButton variant="primary" size="sm" :disabled="!l.marked" :title="l.marked ? undefined : t('nv.sup.markFirst')" data-testid="support-report" @click="openReport(l)">{{ t('nv.sup.report') }}</UiButton>
      </template>
    </div>
    <p v-if="sup.stage === 'request' && !canDecide" class="muted m0">{{ t('nv.sup.notSet') }}</p>
    <div v-if="canDecide" class="row-acts task-moves">
      <UiButton variant="primary" size="sm" data-testid="support-set" @click="setOpen = true">{{ t('nv.sup.set') }}</UiButton>
      <UiButton variant="ghost" size="sm" @click="declineOpen = true">{{ t('nv.sup.decline') }}</UiButton>
    </div>
    <div v-if="canAdd" class="row-acts task-moves">
      <UiButton size="sm" icon="plus" data-testid="support-add" @click="setOpen = true">{{ t('nv.sup.addLesson') }}</UiButton>
    </div>
  </UiCard>

  <UiModal v-model:open="setOpen" :title="t('nv.sup.set')">
    <form id="sup-set" class="stack" @submit.prevent="schedule">
      <div class="form-3">
        <UiInput v-model="form.date" type="date" :label="t('nv.sup.date')" />
        <UiInput v-model="form.start" type="time" :label="t('nv.sup.start')" />
        <UiInput v-model="form.end" type="time" :label="t('nv.sup.end')" />
      </div>
      <div class="form-2">
        <UiField :label="t('nv.sup.teacher')"><UiSelect v-model="form.teacher_id" :options="teacherOptions" :label="t('nv.sup.teacher')" block /></UiField>
        <UiField :label="t('nv.sup.room')"><UiSelect v-model="form.room_id" :options="roomOptions" :label="t('nv.sup.room')" block /></UiField>
      </div>
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" type="submit" form="sup-set" :loading="busy">{{ t('nv.sup.set') }}</UiButton>
    </template>
  </UiModal>
  <UiPrompt v-model:open="declineOpen" :title="t('nv.sup.decline')" :text="task.title" :label="t('nv.sup.declineReason')" reason required :confirm-label="t('nv.sup.decline')" danger :busy="busy" @confirm="decline" />
  <UiModal v-model:open="reportOpen" :title="t('nv.sup.report')">
    <form id="sup-rep" class="stack" @submit.prevent="report">
      <UiInput v-model="rep.topic" :label="t('nv.sup.topic')" :maxlength="255" />
      <UiTextarea v-model="rep.text" :label="t('nv.sup.what')" :rows="5" :maxlength="3500" />
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" type="submit" form="sup-rep" :loading="busy">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.sup-lesson { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 0; border-top: 1px solid var(--line); }
.sup-lesson .grow { flex: 1; min-width: 200px; }
</style>
