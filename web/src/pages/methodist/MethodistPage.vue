<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiInput, UiModal, UiSegmented, UiSelect, UiSkeleton, UiTextarea } from '@/components/ui'
import MdTable from '@/components/methodist/MdTable.vue'
import { methodistApi, type MdCard, type MdData, type MdFilters, type MdRow, type MdSettings } from '@/api/methodist'
import { orgApi, type Branch, type DirectoryEntry, type Level } from '@/api/org'
import { academicsApi, type Group } from '@/api/academics'
import { useToastStore } from '@/stores/toast'
import { isoDate, schoolNow } from '@/utils/dates'
import { apiErr } from '@/utils/err'

/** Methodist dashboard (owner's ТЗ, 15.12.2026): what needs action today, every number opens its list. */
const { t } = useI18n()
const router = useRouter()
const toast = useToastStore()
const data = ref<MdData | null>(null)
const loading = ref(false)

type Period = 'today' | 'week' | 'month' | 'custom'
const period = ref<Period>('month')
const f = reactive<{ branch: number; teacher: number; level: number; group: number; from: string; to: string }>({
  branch: 0, teacher: 0, level: 0, group: 0, from: '', to: '',
})
const branches = ref<Branch[]>([])
const teachers = ref<DirectoryEntry[]>([])
const levels = ref<Level[]>([])
const groups = ref<Group[]>([])

function range(): { from: string; to: string } {
  const now = schoolNow()
  const to = isoDate(now)
  if (period.value === 'today') return { from: to, to }
  if (period.value === 'week') {
    const d = new Date(`${to}T00:00:00Z`)
    d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7))
    return { from: d.toISOString().slice(0, 10), to }
  }
  if (period.value === 'month') return { from: `${to.slice(0, 8)}01`, to }
  return { from: f.from || `${to.slice(0, 8)}01`, to: f.to || to }
}
const filters = computed<MdFilters>(() => ({
  ...range(), branch_id: f.branch || null, teacher_id: f.teacher || null, level_id: f.level || null, group_id: f.group || null,
}))

async function load() {
  loading.value = true
  try {
    data.value = await methodistApi.dashboard(filters.value)
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    loading.value = false
  }
}
let timer: number | undefined
onMounted(async () => {
  load()
  timer = window.setInterval(load, 15 * 60 * 1000)
  const [b, te, l, g] = await Promise.all([
    orgApi.branches().catch(() => []), orgApi.directory({ role: 'teacher' }).catch(() => []),
    orgApi.levels().catch(() => []), academicsApi.groups().catch(() => []),
  ])
  branches.value = b
  teachers.value = te
  levels.value = l
  groups.value = g.filter((x) => x.kind !== 'club')
})
onUnmounted(() => window.clearInterval(timer))
watch(() => [period.value, f.branch, f.teacher, f.level, f.group], load)
watch(() => [f.from, f.to], () => { if (period.value === 'custom' && f.from && f.to) load() })

const periods = computed(() => [
  { value: 'today' as Period, label: t('nv.md.today') }, { value: 'week' as Period, label: t('nv.md.week') },
  { value: 'month' as Period, label: t('nv.md.month') }, { value: 'custom' as Period, label: t('nv.md.custom') },
])
const opt = (all: string, xs: { id: number; name: string }[]) => [{ value: 0, label: all }, ...xs.map((x) => ({ value: x.id, label: x.name }))]
const branchOpts = computed(() => opt(t('nv.md.allBranches'), branches.value))
const teacherOpts = computed(() => opt(t('nv.md.allTeachers'), teachers.value.map((x) => ({ id: x.id, name: x.full_name }))))
const levelOpts = computed(() => opt(t('nv.md.allLevels'), levels.value))
const groupOpts = computed(() => opt(t('nv.md.allGroups'), groups.value.filter((g) =>
  (!f.branch || g.branch_id === f.branch) && (!f.teacher || g.teacher_id === f.teacher) && (!f.level || g.level_id === f.level))))

// ---- a list opened from a number ----
const openKey = ref<string | null>(null)
const openList = computed(() => (openKey.value && data.value ? data.value.lists[openKey.value] : null))
const show = (key: string) => (openKey.value = key)
const listOpen = computed({ get: () => !!openKey.value, set: (v) => { if (!v) openKey.value = null } })
const excel = (key: string) => methodistApi.exportList(key, filters.value)
const tone = (c: MdCard['color']) => ({ green: 'ok', yellow: 'warn', red: 'red' })[c]

// a row: the methodist marks absences and low scores herself; anything else opens its page
const markRow = ref<MdRow | null>(null)
const markKind = ref<'absence' | 'low'>('absence')
const mf = reactive({ contacted: false, decision: '', due: '', status: 'new', comment: '' })
const busy = ref(false)
function onRow(listKey: string, r: MdRow) {
  const kind = listKey.startsWith('absences') ? 'absence' : listKey.startsWith('low_') && listKey !== 'low_groups' ? 'low' : null
  if (kind && data.value?.can_edit && r._ref) {
    const m = (r._mark ?? {}) as Record<string, string | boolean | null>
    markKind.value = kind
    mf.contacted = !!m.contacted
    mf.decision = (m.decision as string) ?? ''
    mf.due = (m.due_on as string) ?? ''
    mf.status = (m.status as string) ?? 'new'
    mf.comment = (m.comment as string) ?? ''
    markRow.value = r
    return
  }
  if (r._link) router.push(r._link)
}
const markOpen = computed({ get: () => !!markRow.value, set: (v) => { if (!v) markRow.value = null } })
const decisionOpts = computed(() => [{ value: '', label: '—' }, ...Object.entries(data.value?.decisions ?? {}).map(([value, label]) => ({ value, label }))])
const statusOpts = computed(() => Object.entries(data.value?.mark_statuses ?? {}).map(([value, label]) => ({ value, label })))
async function saveMark() {
  const r = markRow.value
  if (!r?._id || !r._ref) return
  busy.value = true
  try {
    await methodistApi.mark(markKind.value === 'absence'
      ? { kind: 'absence', student_id: r._id, ref: r._ref, contacted: mf.contacted, comment: mf.comment || null }
      : { kind: 'low', student_id: r._id, ref: r._ref, decision: mf.decision || null, due_on: mf.due || null, status: mf.status, comment: mf.comment || null })
    markRow.value = null
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}

// ---- thresholds ----
const setOpen = ref(false)
const sf = reactive<Record<string, string>>({})
const SET_KEYS: (keyof MdSettings)[] = ['attendance_hours', 'tests_days', 'results_days', 'absence_limit', 'plan_late', 'plan_far', 'plan_ahead',
  'wait_days', 'feedback_red_day', 'feedback_age_min', 'feedback_age_max']
function openSettings() {
  for (const k of SET_KEYS) sf[k] = String(data.value?.settings[k] ?? '')
  setOpen.value = true
}
async function saveSettings() {
  busy.value = true
  try {
    await methodistApi.settings(Object.fromEntries(SET_KEYS.map((k) => [k, Number(sf[k])])) as unknown as MdSettings)
    setOpen.value = false
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}

interface Num { label: string; value: number | string; list: string; sub?: string; red?: boolean; yellow?: boolean }
const cnt = (k: string) => data.value?.lists[k]?.rows.length ?? 0
const EMPTY = { title: '', cols: [], rows: [] }
const delta = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `−${-n}` : '±0')
const BLOCKS = computed<{ key: string; title: string; table: string; nums: Num[]; note?: string }[]>(() => {
  const d = data.value
  if (!d) return []
  return [
    { key: 'tasks', title: t('nv.md.b.tasks'), table: 'tasks_open', nums: [
      { label: t('nv.md.n.open'), value: d.tasks.open, list: 'tasks_open' },
      { label: t('nv.md.n.overdue'), value: d.tasks.overdue, list: 'tasks_overdue', red: d.tasks.overdue > 0 },
      { label: t('nv.md.n.period'), value: cnt('tasks_all'), list: 'tasks_all' },
      { label: t('nv.md.n.byTeacher'), value: cnt('tasks_teachers'), list: 'tasks_teachers' }] },
    { key: 'students', title: t('nv.md.b.students'), table: 'students_waiting', nums: [
      { label: t('nv.md.n.total'), value: d.students.total, list: 'students_total' },
      { label: t('nv.md.n.active'), value: d.students.active, list: 'students_active' },
      { label: t('nv.md.n.new'), value: d.students.new, list: 'students_new', sub: delta(d.students.delta.new) },
      { label: t('nv.md.n.frozen'), value: d.students.frozen, list: 'students_frozen' },
      { label: t('nv.md.n.left'), value: d.students.left, list: 'students_left', sub: delta(d.students.delta.left) },
      { label: t('nv.md.n.waiting'), value: d.students.waiting, list: 'students_waiting', red: d.students.long_wait > 0 }] },
    { key: 'attendance', title: t('nv.md.b.attendance'), table: 'att_unmarked', nums: [
      { label: t('nv.md.n.unmarked'), value: d.attendance.unmarked, list: 'att_unmarked', red: d.attendance.unmarked > 0 },
      { label: t('nv.md.n.rating'), value: cnt('att_rating'), list: 'att_rating' }] },
    { key: 'plan', title: t('nv.md.b.plan'), table: 'plan_all', nums: [
      { label: t('nv.md.n.ok'), value: d.plan.ok, list: 'plan_ok' },
      { label: t('nv.md.n.late'), value: d.plan.late, list: 'plan_late', yellow: d.plan.late > 0 },
      { label: t('nv.md.n.far'), value: d.plan.far, list: 'plan_far', red: d.plan.far > 0 },
      { label: t('nv.md.n.ahead'), value: d.plan.ahead, list: 'plan_ahead' },
      { label: t('nv.md.n.nodata'), value: d.plan.nodata, list: 'plan_nodata' }] },
    { key: 'tests', title: t('nv.md.b.tests', { n: d.settings.tests_days }), table: 'tests_soon', nums: [
      { label: t('nv.md.n.soon'), value: d.tests.soon, list: 'tests_soon' },
      { label: t('nv.md.n.notLoaded'), value: d.tests.not_loaded, list: 'tests_soon', red: d.tests.not_loaded > 0 },
      { label: t('nv.md.n.noResults'), value: d.tests.missing, list: 'tests_missing', red: d.tests.missing > 0 }] },
    { key: 'low', title: t('nv.md.b.low'), table: 'low_open', nums: [
      { label: t('nv.md.n.lowOpen'), value: d.low.open, list: 'low_open' },
      { label: t('nv.md.n.noDecision'), value: d.low.no_decision, list: 'low_new', red: d.low.no_decision > 0 },
      { label: t('nv.md.n.closed'), value: cnt('low_closed'), list: 'low_closed' },
      { label: t('nv.md.n.byGroup'), value: cnt('low_groups'), list: 'low_groups' }] },
    { key: 'absences', title: t('nv.md.b.absences', { n: d.settings.absence_limit }), table: 'absences', nums: [
      { label: t('nv.md.n.absent'), value: d.absences.count, list: 'absences' },
      { label: t('nv.md.n.notContacted'), value: d.absences.not_contacted, list: 'absences_open', red: d.absences.not_contacted > 0 }] },
    { key: 'feedback', title: t('nv.md.b.feedback'), table: 'feedback_teachers', nums: [
      { label: t('nv.md.n.given'), value: `${d.feedback.given} / ${d.feedback.total}`, list: 'feedback_teachers' },
      { label: t('nv.md.n.missing'), value: cnt('feedback_missing'), list: 'feedback_missing', red: d.feedback.red && cnt('feedback_missing') > 0 }],
      note: d.feedback.no_age ? t('nv.md.noAge', { n: d.feedback.no_age }) : '' },
  ]
})
function cardClick(c: MdCard) {
  show(c.list)
}
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('nv.md.title') }}</h1></div>
    <span class="sp" />
    <UiButton v-if="data?.can_edit" icon="gear" @click="openSettings">{{ t('nv.md.settings') }}</UiButton>
    <UiButton icon="history" :loading="loading" @click="load">{{ t('nv.md.refresh') }}</UiButton>
  </div>

  <div class="toolbar md-f">
    <UiSegmented v-model="period" :options="periods" size="sm" :label="t('nv.md.period')" />
    <template v-if="period === 'custom'">
      <input v-model="f.from" class="inp md-d" type="date" :aria-label="t('nv.md.from')" />
      <input v-model="f.to" class="inp md-d" type="date" :aria-label="t('nv.md.to')" />
    </template>
    <UiSelect v-if="branches.length > 1" v-model="f.branch" :options="branchOpts" :label="t('nv.md.branch')" />
    <UiSelect v-model="f.teacher" :options="teacherOpts" :label="t('nv.md.teacher')" />
    <UiSelect v-model="f.level" :options="levelOpts" :label="t('nv.md.level')" />
    <UiSelect v-model="f.group" :options="groupOpts" :label="t('nv.md.group')" />
  </div>

  <div v-if="!data" class="card card-pad"><UiSkeleton :lines="8" /></div>
  <template v-else>
    <div class="md-cards" :class="{ dim: loading }" data-testid="md-cards">
      <button v-for="c in data.cards" :key="c.key" type="button" class="md-card" :class="tone(c.color)" :data-testid="`md-card-${c.key}`" @click="cardClick(c)">
        <span class="md-ct">{{ c.title }}</span>
        <b class="md-cv num">{{ c.value }}</b>
        <span class="md-cs">{{ c.sub }}</span>
      </button>
    </div>

    <UiCard v-for="b in BLOCKS" :key="b.key" class="md-b" :data-testid="`md-block-${b.key}`">
      <div class="md-bh">
        <h2>{{ b.title }}</h2>
        <span class="sp" />
        <UiButton size="sm" variant="ghost" icon="dl" @click="excel(b.table)">Excel</UiButton>
      </div>
      <div class="md-nums">
        <button v-for="n in b.nums" :key="n.label" type="button" class="md-num" :class="{ red: n.red, yellow: n.yellow }" @click="show(n.list)">
          <b class="num">{{ n.value }}</b><span>{{ n.label }}<em v-if="n.sub" class="md-dl">{{ n.sub }}</em></span>
        </button>
      </div>
      <p v-if="b.note" class="md-note">{{ b.note }}</p>
      <div v-if="b.key === 'students'" class="md-by">
        <div v-for="(rows, k) in data.students.by" :key="k" class="md-byc">
          <span class="md-byt">{{ t(`nv.md.by.${k}`) }}</span>
          <span v-for="[name, n] in rows.slice(0, 6)" :key="name" class="md-byr"><span>{{ name }}</span><b class="num">{{ n }}</b></span>
        </div>
      </div>
      <MdTable :list="data.lists[b.table] ?? EMPTY" :limit="6" @row="onRow(b.table, $event)" @more="show(b.table)" />
    </UiCard>
  </template>

  <UiModal v-model:open="listOpen" drawer wide :title="openList?.title">
    <MdTable v-if="openList && openKey" :list="openList" @row="onRow(openKey!, $event)" @excel="excel(openKey!)" />
  </UiModal>

  <UiModal v-model:open="markOpen" :title="markRow ? String(markRow.name ?? '') : ''">
    <div class="stack">
      <template v-if="markKind === 'absence'">
        <label class="md-chk"><input v-model="mf.contacted" type="checkbox" /> {{ t('nv.md.contacted') }}</label>
      </template>
      <template v-else>
        <p class="md-note">{{ markRow?.test }} · {{ markRow?.score }}</p>
        <label class="fld"><span>{{ t('nv.md.decision') }}</span><UiSelect v-model="mf.decision" :options="decisionOpts" block /></label>
        <UiInput v-model="mf.due" type="date" :label="t('nv.md.due')" />
        <label class="fld"><span>{{ t('nv.md.status') }}</span><UiSelect v-model="mf.status" :options="statusOpts" block /></label>
      </template>
      <UiTextarea v-model="mf.comment" :label="t('nv.md.comment')" :maxlength="1000" />
      <div class="row-end">
        <UiButton v-if="markRow?._link" variant="ghost" @click="router.push(String(markRow._link))">{{ t('nv.md.openCard') }}</UiButton>
        <UiButton variant="primary" :loading="busy" @click="saveMark">{{ t('common.save') }}</UiButton>
      </div>
    </div>
  </UiModal>

  <UiModal v-model:open="setOpen" :title="t('nv.md.settings')">
    <div class="md-set">
      <UiInput v-for="k in SET_KEYS" :key="k" v-model="sf[k]" type="number" :min="1" :label="t(`nv.md.s.${k}`)" />
    </div>
    <div class="row-end"><UiButton variant="primary" :loading="busy" @click="saveSettings">{{ t('common.save') }}</UiButton></div>
  </UiModal>
</template>

<style scoped>
.md-f { flex-wrap: wrap; gap: 8px; align-items: center }
.md-d { width: auto }
.dim { opacity: 0.6 }
.md-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; margin-bottom: 16px }
.md-card { display: grid; gap: 2px; text-align: left; background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--ok);
  border-radius: 12px; padding: 12px 14px; cursor: pointer; color: inherit; font: inherit }
.md-card:hover { background: var(--navy-50) }
.md-card.warn { border-left-color: var(--warn) }
.md-card.red { border-left-color: var(--red) }
.md-card.red .md-cv { color: var(--red) }
.md-ct { font-size: 13px; color: var(--muted) }
.md-cv { font-size: 26px; line-height: 1.15 }
.md-cs { font-size: 12.5px; color: var(--muted) }
.md-b { margin-bottom: 14px }
.md-bh { display: flex; align-items: center; gap: 8px; margin-bottom: 10px }
.md-bh h2 { font-size: 16px; margin: 0 }
.md-nums { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px }
.md-num { display: flex; align-items: baseline; gap: 6px; background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 7px 11px;
  cursor: pointer; color: inherit; font: inherit }
.md-num:hover { border-color: var(--navy-600) }
.md-num b { font-size: 17px }
.md-num span { font-size: 13px; color: var(--muted) }
.md-num em { font-style: normal; font-weight: 600; margin-left: 6px; font-size: 12px }
.md-num.red { border-color: var(--red) }
.md-num.red b { color: var(--red) }
.md-num.yellow { border-color: var(--warn) }
.md-note { color: var(--muted); font-size: 13px; margin: 0 0 10px }
.md-by { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px 24px; margin-bottom: 12px }
.md-byc { display: grid; gap: 3px; font-size: 13px; min-width: 0; align-content: start }
.md-byt { font-weight: 600 }
.md-byr { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); min-width: 0 }
.md-byr b { flex: none }
.md-byr span { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.md-chk { display: flex; gap: 8px; align-items: center }
.fld { display: grid; gap: 4px; font-size: 13px }
.md-set { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px; margin-bottom: 12px }
.row-end { display: flex; justify-content: flex-end; gap: 8px; margin-top: 8px }
.stack { display: grid; gap: 10px }
@media (max-width: 760px) {
  .md-cards { grid-template-columns: 1fr 1fr }
  .md-cv { font-size: 22px }
}
</style>
