<script setup lang="ts">
import { nowMs } from '@/utils/clock'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { onBeforeRouteLeave } from 'vue-router'
import { UiAvatar, UiButton, UiChip, UiEmptyState, UiField, UiIcon, UiInput, UiSegmented, UiSelect, UiSkeleton, UiTextarea } from '@/components/ui'
import { academicsApi, type AttendanceStatus, type Homework, type Roster, type RosterRow } from '@/api/academics'
import LessonPayCard from '@/components/attendance/LessonPayCard.vue'
import HomeworkDrawer from '@/components/homework/HomeworkDrawer.vue'
import HomeworkModal from '@/components/homework/HomeworkModal.vue'
import { ApiError } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { dayLabel, hm } from '@/utils/dates'
import { tone } from '@/utils/levels'
import type { Locale } from '@/i18n'

interface Row extends RosterRow {
  key: string
  open: boolean
  trial_note: string
  /** the trial verdict was saved before: shown, not asked again */
  given: boolean
  lvl: number
}

const MARKS: { k: AttendanceStatus; cls: string; icon: string }[] = [
  { k: 'present', cls: 'p', icon: 'ok' },
  { k: 'absent', cls: 'a', icon: 'x' },
  { k: 'late', cls: 'l', icon: 'clock' },
  { k: 'excused', cls: 'e', icon: 'file' },
]

const { t, locale } = useI18n()
const route = useRoute()
const auth = useAuthStore()
const refs = useRefsStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)

const roster = ref<Roster | null>(null)
const rows = ref<Row[]>([])
const topic = ref('')
// Speaking Club (owner 14.12): the methodist's topic; after the lesson the speaker says whether it was done
const planTopic = ref('')
const onPlan = ref<boolean | null>(null)
const offNote = ref('')
const isClub = computed(() => lesson.value?.kind === 'club')
const onPlanPick = computed<string>({
  get: () => (onPlan.value === null ? '' : onPlan.value ? 'yes' : 'no'),
  set: (v) => { onPlan.value = v === 'yes'; dirty.value = true },
})
async function savePlanTopic() {
  try {
    const l = await academicsApi.planTopic(id.value, planTopic.value.trim() || null)
    if (roster.value) roster.value = { ...roster.value, lesson: { ...roster.value.lesson, plan_topic: l.plan_topic } }
    toast.ok(t('attendance.saved'))
  } catch (e) {
    if (e instanceof ApiError) error.value = e.detail
  }
}
/** the lesson of the level's plan that was taught: required when the level has a plan */
const planId = ref(0)
const planOptions = computed(() => [{ value: 0, label: t('nv.plan.pick') }, ...(roster.value?.plan ?? []).map((p) => ({ value: p.id, label: `${t('nv.plan.monthNo', { m: p.month, n: p.num })} · ${p.title}` }))])
const reason = ref('')
const hwTitle = ref('')
/** Homework given at this lesson (the group's list filtered by lesson) */
const lessonHw = ref<Homework[]>([])
const hwModal = ref(false)
const hwEditing = ref<Homework | null>(null)
const hwOpen = ref<Homework | null>(null)
const hwDrawer = ref(false)
const error = ref<string | null>(null)
const notFound = ref(false)
const busy = ref(false)
const dirty = ref(false)
const now = ref(nowMs())
const tick = setInterval(() => (now.value = nowMs()), 30_000)
onBeforeUnmount(() => clearInterval(tick))

const id = computed(() => Number(route.params.lessonId))
const lesson = computed(() => roster.value?.lesson)
const lockedFrozen = computed(() => !!lesson.value?.frozen && !lesson.value?.attendance_marked_at)
const editable = computed(() => !!roster.value?.can_edit && lesson.value?.status !== 'cancelled' && !lockedFrozen.value)
const liveMin = computed(() => {
  const l = lesson.value
  if (!l) return null
  const s = new Date(l.starts_at).getTime()
  return now.value >= s && now.value < new Date(l.ends_at).getTime() ? Math.round((now.value - s) / 60000) : null
})
const counted = computed(() => rows.value.filter((r) => r.status === 'present' || r.status === 'late').length)
const unmarked = computed(() => rows.value.filter((r) => !r.status && !r.frozen).length)
const absentWithParents = computed(() => rows.value.filter((r) => r.status === 'absent' && !r.is_trial).length)

function fill(r: Roster) {
  roster.value = r
  rows.value = r.rows.map((x) => ({ ...x, key: x.student_id ? `s${x.student_id}` : `l${x.lead_id}`, open: false,
    given: !!x.trial_note, lvl: x.trial_level_id ?? 0, trial_note: x.trial_note ?? '' }))
  topic.value = r.lesson.topic ?? ''
  planTopic.value = r.lesson.plan_topic ?? ''
  onPlan.value = r.lesson.on_plan ?? null
  offNote.value = r.lesson.off_plan_note ?? ''
  planId.value = r.plan?.some((p) => p.id === r.lesson.plan_item_id) ? (r.lesson.plan_item_id as number) : 0
  dirty.value = false
}

async function load() {
  notFound.value = false
  error.value = null
  try {
    fill(await academicsApi.roster(id.value))
    loadHw()
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 403)) notFound.value = true
  }
}
async function loadHw() {
  const gid = roster.value?.lesson.group_id
  if (!gid || !auth.can('homework.view')) return
  lessonHw.value = (await academicsApi.homework(gid).catch(() => [])).filter((h) => h.lesson_id === id.value)
  if (hwOpen.value) hwOpen.value = lessonHw.value.find((h) => h.id === hwOpen.value!.id) ?? hwOpen.value
}
function newHw() {
  hwEditing.value = null
  hwModal.value = true
}
function editHw(h: Homework) {
  hwEditing.value = h
  hwModal.value = true
}
function onHwSaved() {
  hwTitle.value = ''
  loadHw()
}
watch(id, load, { immediate: true })

function set(r: Row, k: AttendanceStatus) {
  if (!editable.value || r.frozen) return
  r.status = r.status === k ? null : k
  dirty.value = true
}
/** Owner 23.12.2026: a trial visitor who came needs the level and a description of it */
const askTrial = (r: Row) => r.is_trial && !r.given && (r.status === 'present' || r.status === 'late')
const levelOptions = computed(() => [{ value: 0, label: t('nv.trialv.pick') }, ...refs.levels.map((l) => ({ value: l.id, label: l.name }))])
function allPresent() {
  rows.value.forEach((r) => !r.frozen && !r.status && (r.status = 'present'))
  dirty.value = true
}
function setGrade(r: Row, g: number) {
  r.grade = r.grade === g ? null : g
  dirty.value = true
}

async function save() {
  error.value = null
  if (roster.value?.needs_reason && reason.value.trim().length < 3) {
    error.value = t('attendance.reasonNeeded')
    return
  }
  const nobody = rows.value.some((r) => r.status) && !counted.value
  if (roster.value?.plan?.length && roster.value.plan_required && !nobody && !planId.value) {
    error.value = t('nv.plan.required')
    return
  }
  if (!roster.value?.needs_reason && lesson.value?.kind !== 'support' && !nobody && topic.value.trim().length < 3) {
    error.value = t('nv.dec5.noteNeeded')
    return
  }
  if (!roster.value?.needs_reason && unmarked.value) {
    error.value = t('nv.dec4.markAll', { n: unmarked.value })
    return
  }
  const need = rows.value.find((r) => askTrial(r) && (!r.lvl || (r.trial_note ?? '').trim().length < 10))
  if (need) {
    error.value = t('nv.trialv.needed', { name: need.full_name })
    return
  }
  const marks = rows.value.filter((r) => r.status).map((r) => ({
    student_id: r.student_id, lead_id: r.lead_id, status: r.status as AttendanceStatus, grade: r.grade, comment: r.comment?.trim() || null, stars: r.stars,
    ...(askTrial(r) ? { trial_level_id: r.lvl, trial_note: (r.trial_note ?? '').trim() } : {}),
  }))
  if (!marks.length && lesson.value?.kind !== 'support' && lesson.value?.kind !== 'club') {
    error.value = t('attendance.nothing')
    return
  }
  busy.value = true
  try {
    fill(await academicsApi.mark(id.value, { marks, reason: reason.value.trim() || null, topic: topic.value.trim() || null, plan_item_id: planId.value || null,
      ...(isClub.value && onPlan.value !== null ? { on_plan: onPlan.value, off_plan_note: onPlan.value ? null : offNote.value.trim() || null } : {}) }))
    if (hwTitle.value.trim() && lesson.value?.group_id && auth.can('homework.manage')) {
      try {
        await academicsApi.addHomework(lesson.value.group_id, { title: hwTitle.value.trim(), lesson_id: id.value })
        hwTitle.value = ''
        loadHw()
      } catch (e) {
        toast.error(`${t('attendance.hw')}: ${e instanceof ApiError ? e.detail : t('errors.generic')}`)
      }
    }
    reason.value = ''
    toast.ok(t('attendance.saved'))
  } catch (e) {
    if (e instanceof ApiError) error.value = e.detail
  } finally {
    busy.value = false
  }
}

onBeforeRouteLeave(() => (dirty.value && editable.value ? window.confirm(t('attendance.leave')) : true))
</script>

<template>
  <UiEmptyState v-if="notFound" large icon="check" :title="t('attendance.notFound')" :text="t('notFound.text')">
    <UiButton to="/attendance" icon="arrow">{{ t('attendance.title') }}</UiButton>
  </UiEmptyState>
  <div v-else-if="!roster" class="card" style="padding: 20px"><UiSkeleton :lines="6" /></div>

  <template v-else-if="lesson">
    <div class="ph">
      <div>
        <nav class="crumbs" :aria-label="t('common.breadcrumbs')" style="margin: 0 0 6px"><RouterLink to="/attendance">{{ t('attendance.title') }}</RouterLink> / <span>{{ lesson.group_name }}</span></nav>
        <h1>{{ t('attendance.title') }}</h1>
        <p>{{ editable ? (roster.needs_reason ? t('attendance.fixMode') : t('attendance.window')) : t('attendance.closed') }}</p>
      </div>
    </div>

    <div v-if="lesson.status === 'cancelled'" class="alert red"><UiIcon name="alert" :size="24" /><div class="grow"><b>{{ t('schedule.cancelled') }}</b><span>{{ lesson.cancel_reason }}</span></div></div>
    <div v-else-if="lockedFrozen" class="alert info"><UiIcon name="lock" :size="24" /><div class="grow"><b>{{ t('nv.frozen') }}</b><span>{{ t('nv.frozenFull') }}</span></div></div>
    <div v-else-if="!editable" class="alert info"><UiIcon name="lock" :size="24" /><div class="grow"><b>{{ t('attendance.closedTitle') }}</b><span>{{ t('attendance.closedText') }}</span></div></div>
    <div v-else-if="roster.needs_reason" class="alert"><UiIcon name="alert" :size="24" /><div class="grow"><b>{{ t('attendance.fixTitle') }}</b><span>{{ t('attendance.fixText') }}</span></div></div>

    <div class="card">
      <div class="att-head">
        <span class="gav" :style="{ '--c': tone(refs.level(lesson.level_id)?.color) }">{{ (lesson.group_name ?? '·').slice(0, 2) }}</span>
        <div class="grow">
          <b style="font-size: 16px">{{ lesson.group_name ?? (lesson.kind === 'support' ? 'Support · ' + (lesson.topic ?? '') : t('schedule.individual')) }}<template v-if="refs.level(lesson.level_id)"> · {{ refs.level(lesson.level_id)?.name }}</template></b>
          <div class="muted" style="font-size: 13px">{{ dayLabel(lesson.starts_at, loc, { weekday: 'short', day: 'numeric', month: 'long' }) }} · {{ hm(lesson.starts_at, loc) }}–{{ hm(lesson.ends_at, loc) }} · {{ lesson.room_name }} · {{ lesson.teacher_name }}</div>
        </div>
        <UiChip v-if="liveMin !== null" tone="ok" icon="clock">{{ t('attendance.live', { n: liveMin }) }}</UiChip>
        <UiChip v-else-if="lesson.attendance_marked_at" tone="ok" icon="ok">{{ t('attendance.marked') }}</UiChip>
        <UiButton v-if="editable && unmarked" size="sm" icon="ok" @click="allPresent">{{ t('attendance.allPresent') }}</UiButton>
      </div>

      <div v-for="r in rows" :key="r.key" class="att-row" :class="{ trial: r.is_trial, frozen: r.frozen }">
        <div class="who">
          <UiAvatar :name="r.full_name" />
          <div style="min-width: 0">
            <b>
              <RouterLink v-if="r.student_id && auth.can('students.view')" :to="{ name: 'student', params: { id: r.student_id } }" class="rowlink nm" :title="r.full_name">{{ r.full_name }}</RouterLink>
              <span v-else class="nm" :title="r.full_name">{{ r.full_name }}</span>
              <UiChip v-if="r.is_trial" tone="red" small icon="flag">{{ t('schedule.trial') }}</UiChip>
            </b>
            <span v-if="r.frozen" class="sub">{{ t('attendance.frozen') }}</span>
            <span v-else-if="r.blocked" class="sub redc">{{ t('attendance.blocked') }}</span>
            <span v-else-if="r.lessons_left !== null" class="sub" :class="{ warnc: r.lessons_left <= 2 }">{{ t('students.lessonsLeft', { n: r.lessons_left }) }}<template v-if="r.lessons_left <= 2"> · {{ t('attendance.remind') }}</template></span>
            <span v-else class="sub">{{ t('attendance.trialLead') }}</span>
          </div>
        </div>
        <div class="bal">
          <button v-if="!r.is_trial" type="button" class="tgl sm" :aria-expanded="r.open" :disabled="!editable && !r.grade && !r.comment" @click="r.open = !r.open">
            <UiIcon name="grades" :size="16" />{{ r.grade ?? t('attendance.grade') }}
          </button>
        </div>
        <div class="mark" role="group" :aria-label="r.full_name">
          <button v-for="m in MARKS" :key="m.k" type="button" :class="m.cls" :aria-pressed="r.status === m.k" :disabled="!editable || r.frozen" @click="set(r, m.k)">
            <UiIcon :name="m.icon" :size="16" /><span class="t">{{ t(`attendance.s.${m.k}`) }}</span>
          </button>
        </div>
        <div v-if="r.open" class="att-extra">
          <div class="grades" role="group" :aria-label="t('attendance.grade')">
            <button v-for="g in 5" :key="g" type="button" class="tgl sm" :aria-pressed="r.grade === g" :disabled="!editable" @click="setGrade(r, g)">{{ g }}</button>
          </div>
          <input v-model="r.comment" class="inp mini" :placeholder="t('attendance.comment')" :aria-label="t('attendance.comment')" :disabled="!editable" maxlength="500" @input="dirty = true" />
        </div>
        <div v-if="askTrial(r)" class="att-trial" data-testid="trial-verdict">
          <UiField :label="t('nv.trialv.level')"><UiSelect v-model="r.lvl" :options="levelOptions" :label="t('nv.trialv.level')" block @update:model-value="dirty = true" /></UiField>
          <UiTextarea v-model="r.trial_note" :label="t('nv.trialv.note')" :placeholder="t('nv.trialv.notePh')" :rows="2" :maxlength="2000" @update:model-value="dirty = true" />
        </div>
        <div v-else-if="r.is_trial && r.given" class="att-trial muted">{{ t('nv.trialv.level') }}: {{ refs.level(r.lvl)?.name ?? '—' }} · {{ r.trial_note }}</div>
      </div>
      <p v-if="!rows.length" class="muted" style="padding: 18px; margin: 0">{{ lesson?.kind === 'support' || lesson?.kind === 'club' ? t('attendance.supportNote') : t('groups.noMembers') }}</p>

      <div v-if="lessonHw.length || (!editable && lesson.group_id && auth.can('homework.manage'))" class="att-hw">
        <div class="att-hw-h"><b>{{ t('hw.lessonHw') }}</b><span v-if="!lessonHw.length" class="muted">· {{ t('groups.hw.empty') }}</span><span class="sp" /><RouterLink :to="`/groups/${lesson.group_id}`" class="rowlink" style="font-size: 13px">{{ t('hw.openGroup') }}</RouterLink></div>
        <button v-for="h in lessonHw" :key="h.id" type="button" class="list-row hw-row" @click="hwOpen = h; hwDrawer = true">
          <UiIcon name="homework" :size="18" class="muted" />
          <div class="grow"><b>{{ h.title }}</b><span>{{ t('groups.hw.stats', { s: h.submitted, c: h.checked }) }}</span></div>
          <span v-if="h.submitted > h.checked" class="hw-pend">{{ h.submitted - h.checked }}</span>
          <UiIcon name="arrow" :size="16" class="muted" />
        </button>
        <UiButton v-if="auth.can('homework.manage')" size="sm" variant="ghost" icon="plus" @click="newHw">{{ t('groups.hw.new') }}</UiButton>
      </div>

      <div v-if="isClub && (roster.can_plan_topic || lesson.plan_topic)" class="att-extra-form club-plan">
        <template v-if="roster.can_plan_topic">
          <UiInput v-model="planTopic" :label="t('nv.club.plan')" :placeholder="t('nv.club.planPh')" :maxlength="255" />
          <UiButton size="sm" variant="ghost" icon="ok" @click="savePlanTopic">{{ t('common.save') }}</UiButton>
        </template>
        <p v-else class="m0"><span class="muted">{{ t('nv.club.plan') }}:</span> <b>{{ lesson.plan_topic }}</b></p>
        <p v-if="lesson.on_plan !== null && lesson.on_plan !== undefined && lesson.attendance_marked_at" class="m0">
          <span :class="['chip', 'xs', lesson.on_plan ? 'ok' : 'warn']">{{ lesson.on_plan ? t('nv.club.yes') : t('nv.club.no') }}</span>
          <span v-if="lesson.off_plan_note" class="muted"> {{ lesson.off_plan_note }}</span>
        </p>
      </div>
      <div v-if="editable" class="att-extra-form">
        <template v-if="isClub && lesson.plan_topic">
          <UiField :label="t('nv.club.onPlan', { t: lesson.plan_topic })">
            <UiSegmented v-model="onPlanPick" size="sm" :options="[{ value: 'yes', label: t('nv.club.yes') }, { value: 'no', label: t('nv.club.no') }]" />
          </UiField>
          <UiTextarea v-if="onPlan === false" v-model="offNote" :label="t('nv.club.why')" :rows="2" :maxlength="500" @update:model-value="dirty = true" />
        </template>
        <template v-if="roster.plan?.length">
          <UiField :label="t('attendance.topic')"><UiSelect v-model="planId" :options="planOptions" :label="t('attendance.topic')" block @update:model-value="dirty = true" /></UiField>
          <UiTextarea v-model="topic" :label="t('nv.plan.note')" :rows="2" :maxlength="255" @update:model-value="dirty = true" />
        </template>
        <UiInput v-else v-model="topic" :label="isClub ? t('nv.club.done') : t('nv.plan.note')" :placeholder="t('attendance.topicPh')" @update:model-value="dirty = true" />
        <div v-if="auth.can('homework.manage') && lesson.group_id && !lessonHw.length" class="hw-quick">
          <UiInput v-model="hwTitle" :label="t('attendance.hw')" :placeholder="t('attendance.hwPh')" />
          <UiButton size="sm" variant="ghost" @click="newHw">{{ t('hw.withDetails') }}</UiButton>
        </div>
        <UiTextarea v-if="roster.needs_reason" v-model="reason" :label="t('attendance.reason')" :rows="2" />
      </div>

      <div class="att-foot" :class="{ ro: !editable }">
        <div class="wa-note">
          <span class="srcico wa"><svg><use href="#i-wa" /></svg></span>
          <div><b>{{ t('attendance.waTitle') }}</b><div class="muted" style="font-size: 12.5px">{{ absentWithParents ? t('attendance.waAbsent', { n: absentWithParents }) : t('attendance.waNone') }}</div></div>
        </div>
        <div class="num" style="font-size: 13px; text-align: right">
          <b>{{ t('attendance.present', { n: counted, total: rows.length }) }}</b>
          <div v-if="unmarked" class="muted">{{ t('attendance.unmarked', { n: unmarked }) }}</div>
        </div>
        <UiButton v-if="editable" variant="primary" icon="ok" :loading="busy" @click="save">{{ (lesson?.kind === 'support' || lesson?.kind === 'club') && !rows.length ? t('attendance.supportDone') : t('common.save') }}</UiButton>
      </div>
      <p v-if="error" class="form-err" role="alert" style="padding: 0 18px 14px; margin: 0">{{ error }}</p>
    </div>
    <LessonPayCard v-if="roster.pay" :lesson-id="id" :pay="roster.pay" @changed="(p) => roster && (roster.pay = p)" />
  </template>
  <HomeworkDrawer v-model:open="hwDrawer" :homework="hwOpen" @edit="editHw" @changed="loadHw" />
  <HomeworkModal v-if="lesson?.group_id" v-model:open="hwModal" :group-id="lesson.group_id" :homework="hwEditing" :lesson-id="id" :default-title="hwTitle" @saved="onHwSaved" />
</template>

<style scoped>
.att-trial { grid-column: 1 / -1; display: grid; gap: 8px; padding: 10px 12px; border-radius: 12px; background: var(--paper) }
</style>
