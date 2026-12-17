<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiCheck, UiDrawer, UiInput, UiModal, UiSegmented, UiSkeleton, UiTextarea } from '@/components/ui'
import MdTable from '@/components/methodist/MdTable.vue'
import { branchDashApi, type BdAbsences, type BdData, type BdFilters, type BdSettings } from '@/api/branchdash'
import type { MdCard, MdRow } from '@/api/methodist'
import { tasksApi } from '@/api/tasks'
import { useToastStore } from '@/stores/toast'
import { isoDate, schoolIso, schoolNow } from '@/utils/dates'
import { apiErr } from '@/utils/err'

/** Branch admin's dashboard (owner's ТЗ, 17.12.2026): the admin's own branch; the director and the methodist switch. */
const { t } = useI18n()
const router = useRouter()
const toast = useToastStore()
const data = ref<BdData | null>(null)
const loading = ref(false)

type Period = 'today' | 'week' | 'month' | 'custom'
const period = ref<Period>('week')
const f = reactive({ branch: 0, from: '', to: '', week: '' })

function range(): { from: string; to: string } {
  const to = isoDate(schoolNow())
  if (period.value === 'today') return { from: to, to }
  if (period.value === 'week') {
    const d = new Date(`${to}T00:00:00Z`)
    d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7))
    return { from: d.toISOString().slice(0, 10), to }
  }
  if (period.value === 'month') return { from: `${to.slice(0, 8)}01`, to }
  return { from: f.from || `${to.slice(0, 8)}01`, to: f.to || to }
}
const filters = computed<BdFilters>(() => ({ ...range(), branch_id: f.branch || null, week: f.week || undefined }))

async function load() {
  loading.value = true
  try {
    data.value = await branchDashApi.get(filters.value)
    if (!f.branch && data.value.branches.length === 1) f.branch = data.value.branches[0]!.id
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    loading.value = false
  }
}
let timer: number | undefined
onMounted(() => {
  load()
  timer = window.setInterval(load, 15 * 60 * 1000)
})
onUnmounted(() => window.clearInterval(timer))
watch(() => [period.value, f.branch, f.week], load)
watch(() => [f.from, f.to], () => { if (period.value === 'custom' && f.from && f.to) load() })

const periods = computed(() => [
  { value: 'today' as Period, label: t('nv.md.today') }, { value: 'week' as Period, label: t('nv.md.week') },
  { value: 'month' as Period, label: t('nv.md.month') }, { value: 'custom' as Period, label: t('nv.md.custom') },
])
const branchOpts = computed(() => [{ value: 0, label: t('nv.md.allBranches') }, ...(data.value?.branches ?? []).map((b) => ({ value: b.id, label: b.name }))])
function shiftWeek(days: number) {
  const base = data.value?.plan.week ?? range().from
  const d = new Date(`${base}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  f.week = d.toISOString().slice(0, 10)
}

// ---- lists ----
const openKey = ref<string | null>(null)
const openList = computed(() => (openKey.value && data.value ? data.value.lists[openKey.value] : null))
const listOpen = computed({ get: () => !!openKey.value, set: (v) => { if (!v) openKey.value = null } })
const show = (k: string) => (openKey.value = k)
const excel = (k: string) => branchDashApi.exportList(k, filters.value)
const tone = (c: MdCard['color']) => ({ green: 'ok', yellow: 'warn', red: 'red' })[c]
const EMPTY = { title: '', cols: [], rows: [] }
const cnt = (k: string) => data.value?.lists[k]?.rows.length ?? 0

// «связались» (absences, payments) and the overdue task (close or move) right from the list
const markRow = ref<MdRow | null>(null)
const markKind = ref<'absence' | 'pay'>('absence')
const mf = reactive({ contacted: false, comment: '' })
const taskRow = ref<MdRow | null>(null)
const tf = reactive({ due: '', result: '' })
const busy = ref(false)
// «Пропуски больше 3» → the student's misses and all his tasks with the reason (owner, 17.12.2026)
const absRow = ref<MdRow | null>(null)
const abs = ref<BdAbsences | null>(null)
const absOpen = computed({ get: () => !!absRow.value, set: (v) => { if (!v) absRow.value = null } })
async function openAbsences(r: MdRow) {
  absRow.value = r
  abs.value = null
  abs.value = await branchDashApi.absences(Number(r._id), r._ref ? String(r._ref) : undefined).catch(() => null)
}
function markFromAbs() {
  const r = absRow.value
  if (!r) return
  const m = (r._mark ?? {}) as { contacted?: boolean; comment?: string | null }
  markKind.value = 'absence'
  mf.contacted = !!m.contacted
  mf.comment = m.comment ?? ''
  absRow.value = null
  markRow.value = r
}
function onRow(key: string, r: MdRow) {
  if (key.startsWith('absences') && r._id) {
    void openAbsences(r)
    return
  }
  const kind = key.startsWith('absences') ? 'absence' : key.startsWith('pay_') ? 'pay' : null
  if (kind && data.value?.can_edit && r._ref) {
    const m = (r._mark ?? {}) as { contacted?: boolean; comment?: string | null }
    markKind.value = kind
    mf.contacted = !!m.contacted
    mf.comment = m.comment ?? ''
    markRow.value = r
    return
  }
  if (r._task && data.value?.can_edit) {
    tf.due = isoDate(schoolNow())
    tf.result = ''
    taskRow.value = r
    return
  }
  if (r._link) router.push(r._link)
}
const markOpen = computed({ get: () => !!markRow.value, set: (v) => { if (!v) markRow.value = null } })
const taskOpen = computed({ get: () => !!taskRow.value, set: (v) => { if (!v) taskRow.value = null } })
async function run(fn: () => Promise<unknown>) {
  busy.value = true
  try {
    await fn()
    markRow.value = null
    taskRow.value = null
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
const saveMark = () => run(() => branchDashApi.mark({ kind: markKind.value, student_id: markRow.value!._id!, ref: markRow.value!._ref!, contacted: mf.contacted, comment: mf.comment || null }))
const moveTask = () => run(async () => {
  const id = taskRow.value!._id!
  await tasksApi.patch(id, { due_at: schoolIso(tf.due, '18:00') })
  if (tf.result.trim()) await tasksApi.comment(id, tf.result.trim())
})
const closeTask = () => run(() => tasksApi.patch(taskRow.value!._id!, { status: 'done', result: tf.result.trim() }))

// ---- the director's settings: the week's money plan, rows and thresholds ----
const setOpen = ref(false)
const sf = reactive<Record<string, string>>({})
const rowsOn = reactive<Record<string, boolean>>({})
const money = reactive<Record<string, string>>({})
const NUMS: (keyof BdSettings)[] = ['workdays', 'lead_red_hours', 'attendance_hours', 'pay_window_days', 'streak_limit', 'absence_limit', 'wait_days', 'tests_days']
function openSettings() {
  const s = data.value!.settings
  for (const k of NUMS) sf[k] = String(s[k])
  for (const k of Object.keys(data.value!.metrics)) rowsOn[k] = s.rows.includes(k)
  for (const b of data.value!.branches) money[String(b.id)] = String(s.money_week[String(b.id)] ?? '')
  setOpen.value = true
}
async function saveSettings() {
  const body = {
    ...Object.fromEntries(NUMS.map((k) => [k, Number(sf[k])])),
    rows: Object.keys(rowsOn).filter((k) => rowsOn[k]),
    money_week: Object.fromEntries(Object.entries(money).filter(([, v]) => v !== '').map(([k, v]) => [k, Number(v.replace(/\s/g, ''))])),
  } as unknown as BdSettings
  busy.value = true
  try {
    await branchDashApi.settings(body)
    setOpen.value = false
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}

interface Num { label: string; value: number | string; list: string; sub?: string; red?: boolean; yellow?: boolean }
const delta = (n: number) => (n > 0 ? `+${n}` : n < 0 ? `−${-n}` : '±0')
const money_ = (n: number) => `${n.toLocaleString('ru-RU')} ₸`
const BLOCKS = computed<{ key: string; title: string; table: string; nums: Num[]; note?: string; week?: boolean; extra?: string }[]>(() => {
  const d = data.value
  if (!d) return []
  return [
    { key: 'plan', title: t('nv.adm.b.plan'), table: 'plan_week', week: true, extra: 'plan_days', nums: [
      { label: t('nv.adm.n.pct'), value: d.plan.pct !== null ? `${d.plan.pct}%` : '—', list: 'plan_week', red: d.plan.pct !== null && d.plan.pct < 80, yellow: d.plan.pct !== null && d.plan.pct < 100 },
      { label: t('nv.adm.n.days'), value: 7, list: 'plan_days' }] },
    { key: 'students', title: t('nv.adm.b.students'), table: 'students_waiting', nums: [
      { label: t('nv.md.n.active'), value: d.students.active, list: 'students_active' },
      { label: t('nv.md.n.new'), value: d.students.new, list: 'students_new', sub: delta(d.students.delta.new) },
      { label: t('nv.md.n.left'), value: d.students.left, list: 'students_left', sub: delta(d.students.delta.left) },
      { label: t('nv.md.n.frozen'), value: d.students.frozen, list: 'students_frozen', red: d.students.frozen_late > 0 },
      { label: t('nv.md.n.waiting'), value: d.students.waiting, list: 'students_waiting', red: d.students.long_wait > 0 }] },
    { key: 'crm', title: t('nv.adm.b.crm'), table: 'crm_unprocessed', extra: 'crm_managers', nums: [
      { label: t('nv.adm.n.in'), value: d.crm.in, list: 'crm_all' },
      { label: t('nv.adm.n.done'), value: d.crm.done, list: 'crm_all', sub: d.crm.conv_done !== null ? `${d.crm.conv_done}%` : undefined },
      { label: t('nv.adm.n.booked'), value: d.crm.booked, list: 'crm_booked', sub: d.crm.conv_booked !== null ? `${d.crm.conv_booked}%` : undefined },
      { label: t('nv.adm.n.unprocessed'), value: d.crm.unprocessed, list: 'crm_unprocessed', red: d.crm.late > 0, yellow: d.crm.unprocessed > 0 },
      { label: t('nv.adm.n.managers'), value: cnt('crm_managers'), list: 'crm_managers' },
      { label: t('nv.adm.n.sources'), value: cnt('crm_sources'), list: 'crm_sources' }] },
    { key: 'attendance', title: t('nv.adm.b.attendance'), table: 'att_unmarked', nums: [
      { label: t('nv.md.n.unmarked'), value: d.attendance.unmarked, list: 'att_unmarked', red: d.attendance.unmarked > 0 }] },
    { key: 'today', title: t('nv.adm.b.today'), table: 'today_trials', extra: 'today_buy', nums: [
      { label: t('nv.adm.n.trials'), value: `${d.today.came} / ${d.today.trials}`, list: 'today_trials', red: d.today.missed > 0 },
      { label: t('nv.adm.n.buy'), value: `${d.today.bought} / ${d.today.buy}`, list: 'today_buy' }] },
    { key: 'tasks', title: t('nv.adm.b.tasks'), table: 'tasks_overdue', nums: [
      { label: t('nv.adm.n.overdue'), value: d.tasks.overdue, list: 'tasks_overdue', red: d.tasks.overdue > 0 }] },
    { key: 'payments', title: t('nv.adm.b.payments'), table: 'pay_debtors', extra: 'pay_soon', nums: [
      { label: t('nv.adm.n.debtors'), value: d.payments.debtors, list: 'pay_debtors', red: d.payments.debtors > 0, sub: money_(d.payments.debt_sum) },
      { label: t('nv.adm.n.soon', { n: d.settings.pay_window_days }), value: d.payments.soon, list: 'pay_soon' }] },
    { key: 'absences', title: t('nv.adm.b.absences', { n: d.settings.absence_limit }), table: 'absences', nums: [
      { label: t('nv.md.n.absent'), value: d.absences.count, list: 'absences' },
      { label: t('nv.adm.n.streak', { n: d.settings.streak_limit }), value: d.absences.streak, list: 'absences_streak', red: d.absences.streak > 0 },
      { label: t('nv.md.n.notContacted'), value: d.absences.not_contacted, list: 'absences_open', red: d.absences.not_contacted > 0 }] },
    { key: 'tests', title: t('nv.adm.b.tests'), table: 'tests', nums: [
      { label: t('nv.adm.n.tests'), value: d.tests.count, list: 'tests' },
      { label: t('nv.adm.n.testsSoon', { n: d.settings.tests_days }), value: d.tests.soon, list: 'tests_soon', yellow: d.tests.soon > 0 }] },
  ]
})
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('nv.adm.title') }}</h1></div>
    <span class="sp" />
    <UiButton v-if="data?.can_settings" icon="gear" @click="openSettings">{{ t('nv.adm.settings') }}</UiButton>
    <UiButton icon="history" :loading="loading" @click="load">{{ t('nv.md.refresh') }}</UiButton>
  </div>
  <div class="toolbar md-f">
    <UiSegmented v-model="period" :options="periods" size="sm" :label="t('nv.md.period')" />
    <template v-if="period === 'custom'">
      <input v-model="f.from" class="inp md-d" type="date" :aria-label="t('nv.md.from')" />
      <input v-model="f.to" class="inp md-d" type="date" :aria-label="t('nv.md.to')" />
    </template>
    <UiSegmented v-if="(data?.branches.length ?? 0) > 1" v-model="f.branch" :options="branchOpts" size="sm" :label="t('nv.md.branch')" />
  </div>

  <div v-if="!data" class="card card-pad"><UiSkeleton :lines="8" /></div>
  <template v-else>
    <div class="md-cards" :class="{ dim: loading }" data-testid="bd-cards">
      <button v-for="c in data.cards" :key="c.key" type="button" class="md-card" :class="tone(c.color)" :data-testid="`bd-card-${c.key}`" @click="show(c.list)">
        <span class="md-ct">{{ c.title }}</span>
        <b class="md-cv num">{{ c.value }}</b>
        <span class="md-cs">{{ c.sub }}</span>
      </button>
    </div>

    <UiCard v-for="(b, i) in BLOCKS" :key="b.key" class="md-b" :data-testid="`bd-block-${b.key}`">
      <div class="md-bh">
        <h2>{{ i + 1 }}. {{ b.title }}</h2>
        <template v-if="b.week">
          <UiButton size="sm" variant="ghost" icon="arrow" class="flip" :aria-label="t('nv.content.prev')" @click="shiftWeek(-7)" />
          <span class="wk num">{{ data.plan.week.slice(8, 10) }}.{{ data.plan.week.slice(5, 7) }}–{{ data.plan.week_end.slice(8, 10) }}.{{ data.plan.week_end.slice(5, 7) }}</span>
          <UiButton size="sm" variant="ghost" icon="arrow" :aria-label="t('nv.content.next')" @click="shiftWeek(7)" />
        </template>
        <span class="sp" />
        <UiButton size="sm" variant="ghost" icon="dl" @click="excel(b.table)">Excel</UiButton>
      </div>
      <div class="md-nums">
        <button v-for="n in b.nums" :key="n.label" type="button" class="md-num" :class="{ red: n.red, yellow: n.yellow && !n.red }" @click="show(n.list)">
          <b class="num">{{ n.value }}</b><span>{{ n.label }}<em v-if="n.sub" class="md-dl">{{ n.sub }}</em></span>
        </button>
      </div>
      <MdTable :list="data.lists[b.table] ?? EMPTY" :limit="b.key === 'plan' ? 10 : 6" @row="onRow(b.table, $event)" @more="show(b.table)" />
      <template v-if="b.extra">
        <h3 class="md-sub">{{ data.lists[b.extra]?.title }}</h3>
        <MdTable :list="data.lists[b.extra] ?? EMPTY" :limit="b.key === 'plan' ? 10 : 6" @row="onRow(b.extra!, $event)" @more="show(b.extra!)" />
      </template>
    </UiCard>
  </template>

  <UiModal v-model:open="listOpen" drawer wide :title="openList?.title">
    <MdTable v-if="openList && openKey" :list="openList" @row="onRow(openKey!, $event)" @excel="excel(openKey!)" />
  </UiModal>

  <UiDrawer v-model:open="absOpen" :title="absRow ? String(absRow.name ?? '') : ''">
    <UiSkeleton v-if="!abs" :lines="6" />
    <div v-else class="stack ab-d" data-testid="bd-absences">
      <div class="ab-sum"><b class="num">{{ abs.misses.length }}</b> {{ t('nv.adm.abs.misses') }}<template v-if="abs.excused"> · {{ t('nv.adm.abs.excused', { n: abs.excused }) }}</template></div>
      <div class="ab-list">
        <div v-for="(m, i) in abs.misses" :key="i" class="ab-m">
          <span class="num">{{ m.at }}</span><span class="muted">{{ m.group }}</span>
          <span :class="m.excused ? 'okc' : 'redc'">{{ m.excused ? t('nv.adm.abs.warned') : t('nv.adm.abs.absent') }}</span>
          <span v-if="m.reason" class="ab-r">{{ m.reason }}</span>
        </div>
      </div>
      <h4 class="m0">{{ t('nv.adm.abs.tasks') }}</h4>
      <p v-if="!abs.tasks.length" class="muted m0">{{ t('nv.adm.abs.noTasks') }}</p>
      <div v-for="x in abs.tasks" :key="x.id" class="ab-t" :class="{ done: x.done }">
        <div class="ab-th"><b>{{ x.title }}</b><span class="sp" /><span class="ab-st">{{ x.status }}</span></div>
        <span class="muted">{{ x.created }}<template v-if="x.due"> → {{ x.due }}</template><template v-if="x.responsible"> · {{ x.responsible }}</template></span>
        <div v-if="x.reason" class="ab-reason"><b>{{ t('nv.adm.abs.reason') }}:</b> {{ x.reason }}</div>
        <div v-for="(c, i) in x.comments" :key="i" class="ab-c"><span class="muted">{{ c.at }} {{ c.author }}:</span> {{ c.text }}</div>
        <button type="button" class="linkish" @click="router.push(x.link)">{{ t('nv.adm.openTask') }}</button>
      </div>
    </div>
    <template #footer>
      <UiButton v-if="absRow?._link" variant="ghost" @click="router.push(String(absRow._link))">{{ t('nv.md.openCard') }}</UiButton>
      <UiButton v-if="data?.can_edit && absRow?._ref" variant="primary" @click="markFromAbs">{{ t('nv.md.contacted') }}</UiButton>
    </template>
  </UiDrawer>
  <UiModal v-model:open="markOpen" :title="markRow ? String(markRow.name ?? '') : ''">
    <div class="stack">
      <UiCheck v-model="mf.contacted" :label="t('nv.md.contacted')" />
      <UiTextarea v-model="mf.comment" :label="t('nv.md.comment')" :maxlength="1000" :placeholder="markKind === 'pay' ? t('nv.adm.payPh') : undefined" />
      <div class="row-end">
        <UiButton v-if="markRow?._link" variant="ghost" @click="router.push(String(markRow._link))">{{ t('nv.md.openCard') }}</UiButton>
        <UiButton variant="primary" :loading="busy" @click="saveMark">{{ t('common.save') }}</UiButton>
      </div>
    </div>
  </UiModal>

  <UiModal v-model:open="taskOpen" :title="taskRow ? String(taskRow.title ?? '') : ''">
    <div class="stack">
      <UiInput v-model="tf.due" type="date" :label="t('nv.adm.newDue')" />
      <UiTextarea v-model="tf.result" :label="t('nv.adm.taskComment')" :maxlength="4000" />
      <div class="row-end">
        <UiButton variant="ghost" @click="router.push(String(taskRow?._link))">{{ t('nv.adm.openTask') }}</UiButton>
        <UiButton :loading="busy" :disabled="!tf.due" @click="moveTask">{{ t('nv.adm.move') }}</UiButton>
        <UiButton variant="primary" :loading="busy" :disabled="!tf.result.trim()" @click="closeTask">{{ t('nv.adm.close') }}</UiButton>
      </div>
    </div>
  </UiModal>

  <UiModal v-model:open="setOpen" :title="t('nv.adm.settings')">
    <div class="stack">
      <b>{{ t('nv.adm.rows') }}</b>
      <div class="chk-row"><UiCheck v-for="(title, k) in data?.metrics ?? {}" :key="k" v-model="rowsOn[k]!" :label="title" /></div>
      <div class="md-set">
        <UiInput v-for="b in data?.branches ?? []" :key="b.id" v-model="money[String(b.id)]" inputmode="numeric" :label="t('nv.adm.moneyWeek', { b: b.name })" />
        <UiInput v-for="k in NUMS" :key="k" v-model="sf[k]" type="number" :min="1" :label="t(`nv.adm.s.${k}`)" />
      </div>
      <div class="row-end"><UiButton variant="primary" :loading="busy" @click="saveSettings">{{ t('common.save') }}</UiButton></div>
    </div>
  </UiModal>
</template>

<style scoped>
.md-f { flex-wrap: wrap; gap: 8px; align-items: center }
.md-d { width: auto }
.dim { opacity: 0.6 }
.flip :deep(svg) { transform: scaleX(-1) }
.wk { font-size: 13px; color: var(--muted) }
.md-cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; margin-bottom: 16px }
.md-card { display: grid; gap: 2px; text-align: left; background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--ok);
  border-radius: 12px; padding: 12px 14px; cursor: pointer; color: inherit; font: inherit }
.md-card:hover { background: var(--navy-50) }
.md-card.warn { border-left-color: var(--warn) }
.md-card.red { border-left-color: var(--red) }
.md-card.red .md-cv { color: var(--red) }
.md-ct { font-size: 13px; color: var(--muted) }
.md-cv { font-size: 24px; line-height: 1.15 }
.md-cs { font-size: 12.5px; color: var(--muted) }
.md-b { margin-bottom: 14px }
.md-bh { display: flex; align-items: center; gap: 6px; margin-bottom: 10px }
.md-bh h2 { font-size: 16px; margin: 0 6px 0 0 }
.md-sub { font-size: 14px; margin: 16px 0 8px }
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
.stack { display: grid; gap: 10px }
.chk-row { display: flex; flex-wrap: wrap; gap: 6px 16px }
.md-set { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 10px }
.row-end { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 8px; margin-top: 8px }
@media (max-width: 760px) {
  .md-cards { grid-template-columns: 1fr 1fr }
  .md-cv { font-size: 20px }
}
.ab-sum { font-size: 15px }
.ab-sum b { font-size: 20px }
.ab-list { display: grid; gap: 6px }
.ab-m { display: flex; flex-wrap: wrap; gap: 4px 10px; font-size: 13.5px; padding: 6px 0; border-bottom: 1px solid var(--line) }
.ab-r { flex-basis: 100%; color: var(--muted) }
.ab-t { border: 1px solid var(--line); border-left: 3px solid var(--red-600); border-radius: 10px; padding: 10px 12px; display: grid; gap: 4px; font-size: 13.5px }
.ab-t.done { border-left-color: var(--ok, #14703f) }
.ab-th { display: flex; gap: 8px; align-items: baseline }
.ab-st { font-size: 12px; color: var(--muted); white-space: nowrap }
.ab-reason { background: var(--bg, #f6f6f6); border-radius: 8px; padding: 6px 8px }
.ab-c { font-size: 13px }
.linkish { background: none; border: 0; padding: 0; color: var(--navy-600); font: inherit; font-size: 13px; text-align: left; cursor: pointer }
</style>
