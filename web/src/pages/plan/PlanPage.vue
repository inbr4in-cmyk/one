<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiEmptyState, UiInput, UiModal, UiSelect, UiSkeleton, UiTabs } from '@/components/ui'
import { PLAN_METRICS, planApi, type PlanImport, type PlanMetric, type PlanMonthly, type PlanNorm, type PlanWeek, type PlanWeeks } from '@/api/plan'
import NormTable from '@/components/dashboard/NormTable.vue'
import { useAuthStore } from '@/stores/auth'
import { useBranchStore } from '@/stores/branch'
import { useToastStore } from '@/stores/toast'
import type { Locale } from '@/i18n'
import { dmy, isoDate, schoolNow } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import { keptRef } from '@/utils/kept'

/** «План» (owner's ТЗ, 08.12.2026): plan / fact / % by week and by month, the students' line to the goal. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const branch = useBranchStore()
const toast = useToastStore()
const now = schoolNow()
const tab = keptRef<'weeks' | 'months' | 'students' | 'norm'>('plan.tab', () => 'weeks')
/** «Норма 3 в день» lives here, not on the dashboard (owner, 11.12.2026); only who sees the dashboard gets the tab */
const auth = useAuthStore()
const normMonth = ref(isoDate(now).slice(0, 7))
const f = reactive({ from: isoDate(new Date(now.getFullYear(), now.getMonth(), 1)), to: isoDate(new Date(now.getFullYear(), now.getMonth() + 1, 0)) })
const data = ref<PlanWeeks | null>(null)
const monthly = ref<PlanMonthly | null>(null)
const whole = ref<PlanWeeks | null>(null)
const norms = ref<PlanNorm[]>([])
const loading = ref(true)
let seq = 0

async function load() {
  if (tab.value === 'norm') return
  const my = ++seq
  loading.value = true
  const q = { branch_id: branch.filterId, date_from: f.from, date_to: f.to }
  try {
    if (tab.value === 'weeks') {
      const d = await planApi.weeks(q)
      if (my === seq) data.value = d
    } else if (tab.value === 'months') {
      // the months and the chart cover the whole plan: from this month to the last week that has a goal
      const d = await planApi.monthly({ branch_id: branch.filterId, date_from: f.from, date_to: END })
      if (my === seq) monthly.value = d
    } else {
      const d = await planApi.weeks({ branch_id: branch.filterId, date_from: START, date_to: END })
      if (my === seq) whole.value = d
    }
  } catch (e) {
    if (my === seq) toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    if (my === seq) loading.value = false
  }
}
/** the plan the school lives by now: 07.12.2026 – 02.05.2027 (1100 students by 30.04.2027) */
const START = '2026-12-07'
const END = '2027-05-02'
watch(tab, load)
watch(() => [f.from, f.to, branch.filterId], load)
onMounted(async () => {
  load()
  norms.value = await planApi.norm().catch(() => [])
})

const tabs = computed(() => [
  { value: 'weeks' as const, label: t('nv.splan.weeks') }, { value: 'months' as const, label: t('nv.splan.months') },
  { value: 'students' as const, label: t('nv.splan.students') },
  ...(auth.can('dashboard.view') ? [{ value: 'norm' as const, label: t('nv.norm.title') }] : []),
])
const canEdit = computed(() => !!data.value?.can_edit || !!whole.value?.can_edit || canEditKept.value)
const canEditKept = ref(false)
watch(data, (d) => d && (canEditKept.value = d.can_edit))
watch(whole, (d) => d && (canEditKept.value = d.can_edit))
const tone = (p: number | null | undefined) => (p === null || p === undefined ? '' : p >= 100 ? 'ok' : p >= 70 ? 'warn' : 'bad')
const span = (w: { week_start: string; week_end: string }) => `${dmy(w.week_start, loc.value).slice(0, 5)} – ${dmy(w.week_end, loc.value).slice(0, 5)}`
const monthName = (m: string) => new Intl.DateTimeFormat(loc.value === 'kk' ? 'kk-KZ' : 'ru-RU', { month: 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${m}-01T00:00:00Z`))
const many = computed(() => (data.value?.branches.length ?? 0) > 1)

// ---- one week by hand ----
const edit = ref<PlanWeek | null>(null)
const ed = reactive<Record<PlanMetric | 'students_target' | 'comment', string>>({ leads: '', trial_booked: '', trial_visited: '', sales: '', students_target: '', comment: '' })
const busy = ref(false)
function openEdit(w: PlanWeek) {
  if (!canEdit.value) return
  edit.value = w
  for (const k of PLAN_METRICS) ed[k] = String(w.plan[k])
  ed.students_target = w.students_target === null ? '' : String(w.students_target)
  ed.comment = w.comment ?? ''
}
const int = (s: string) => (/^\d{1,6}$/.test(s.trim()) ? Number(s.trim()) : null)
async function saveEdit() {
  const w = edit.value
  if (!w) return
  const nums = PLAN_METRICS.map((k) => int(ed[k]))
  if (nums.some((n) => n === null) || (ed.students_target.trim() && int(ed.students_target) === null)) return toast.error(t('nv.splan.badNumber'))
  busy.value = true
  try {
    await planApi.saveWeek({
      branch_id: w.branch_id, week_start: w.week_start, leads: nums[0]!, trial_booked: nums[1]!, trial_visited: nums[2]!, sales: nums[3]!,
      students_target: ed.students_target.trim() ? int(ed.students_target) : null, comment: ed.comment.trim() || null,
    })
    edit.value = null
    toast.ok(t('common.saved'))
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}

// ---- the weekly norm ----
const normOpen = ref(false)
const nf = reactive({ branch_id: 0, valid_from: '', leads: '', trial_booked: '', trial_visited: '', sales: '' })
const realBranches = computed(() => branch.options.filter((b): b is typeof b & { id: number } => b.id !== null))
const branchOptions = computed(() => realBranches.value.map((b) => ({ value: b.id, label: b.name })))
function nextMonday() {
  const d = schoolNow()
  d.setDate(d.getDate() + ((8 - d.getDay()) % 7 || 7))
  return isoDate(d)
}
function openNorm() {
  nf.branch_id = branch.filterId ?? realBranches.value[0]?.id ?? 0
  nf.valid_from = nextMonday()
  fillNorm()
  normOpen.value = true
}
function fillNorm() {
  const cur = norms.value.filter((n) => n.branch_id === nf.branch_id).at(-1)
  for (const k of PLAN_METRICS) nf[k] = cur ? String(cur[k]) : ''
}
watch(() => nf.branch_id, fillNorm)
async function saveNorm() {
  const nums = PLAN_METRICS.map((k) => int(nf[k]))
  if (!nf.branch_id || !nf.valid_from || nums.some((n) => n === null)) return toast.error(t('nv.splan.badNumber'))
  busy.value = true
  try {
    await planApi.saveNorm({ branch_id: nf.branch_id, valid_from: nf.valid_from, leads: nums[0]!, trial_booked: nums[1]!, trial_visited: nums[2]!, sales: nums[3]! })
    normOpen.value = false
    toast.ok(t('common.saved'))
    norms.value = await planApi.norm().catch(() => [])
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}

// ---- the plan from a file ----
const impOpen = ref(false)
const impFile = ref<File | null>(null)
const imp = ref<PlanImport | null>(null)
async function pick(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0] ?? null
  impFile.value = file
  imp.value = null
  if (!file) return
  busy.value = true
  try {
    imp.value = await planApi.importCsv(file, false)
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
async function saveImport() {
  if (!impFile.value) return
  busy.value = true
  try {
    const r = await planApi.importCsv(impFile.value, true)
    if (!r.saved) return void (imp.value = r)
    impOpen.value = false
    toast.ok(t('nv.splan.imported', { n: r.added + r.changed }))
    await load()
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
function openImport() {
  impFile.value = null
  imp.value = null
  impOpen.value = true
}

// ---- the students' line ----
const COLORS = ['#012169', '#C8102E', '#0E8FA8', '#C98A06']
const chart = computed(() => {
  const d = whole.value
  if (!d) return null
  const weeks = [...new Set(d.weeks.map((w) => w.week_start))]
  const vals = d.weeks.flatMap((w) => [w.students_target, w.students]).filter((v): v is number => v !== null)
  if (!weeks.length || !vals.length) return null
  const lo = Math.floor(Math.min(...vals) / 50) * 50
  const hi = Math.ceil(Math.max(...vals) / 50) * 50 || 50
  const W = 860, H = 300, L = 44, R = 12, T = 12, B = 28
  const x = (i: number) => L + (weeks.length > 1 ? (i * (W - L - R)) / (weeks.length - 1) : 0)
  const y = (v: number) => T + (H - T - B) * (1 - (v - lo) / Math.max(hi - lo, 1))
  const line = (pts: [number, number][]) => pts.map(([a, b], i) => `${i ? 'L' : 'M'}${a.toFixed(1)} ${b.toFixed(1)}`).join(' ')
  const series = d.branches.map((b, bi) => {
    const rows = weeks.map((w) => d.weeks.find((r) => r.branch_id === b.id && r.week_start === w))
    const pts = (k: 'students_target' | 'students') => rows.flatMap((r, i) => (r && r[k] !== null ? [[x(i), y(r[k] as number)] as [number, number]] : []))
    return { name: b.name, color: COLORS[bi % COLORS.length], target: line(pts('students_target')), fact: line(pts('students')), dots: pts('students') }
  })
  const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * i) / 4).map((v) => ({ v: Math.round(v), y: y(v) }))
  const labels = weeks.map((w, i) => ({ i, x: x(i), text: dmy(w, loc.value).slice(0, 5) })).filter((l) => l.i % Math.ceil(weeks.length / 8) === 0)
  return { W, H, L, R, series, ticks, labels }
})
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('nav.plan') }}</h1></div>
    <span class="sp" />
    <template v-if="canEdit">
      <UiButton icon="gear" data-testid="plan-norm" @click="openNorm">{{ t('nv.splan.norm') }}</UiButton>
      <UiButton icon="dl" data-testid="plan-import" @click="openImport">{{ t('nv.splan.import') }}</UiButton>
    </template>
  </div>
  <UiTabs v-model="tab" :items="tabs" :label="t('nav.plan')" />
  <div v-if="tab === 'norm'" class="toolbar">
    <input v-model="normMonth" type="month" class="inp tb-date" :max="isoDate(now).slice(0, 7)" :aria-label="t('nv.splan.month')" data-testid="plan-norm-month" />
  </div>
  <div v-else-if="tab !== 'students'" class="toolbar">
    <UiInput v-model="f.from" type="date" :max="tab === 'weeks' ? f.to : undefined" class="tb-date" :aria-label="t('payments.from')" />
    <template v-if="tab === 'weeks'">
      <span class="muted">—</span>
      <UiInput v-model="f.to" type="date" :min="f.from" class="tb-date" :aria-label="t('payments.to')" />
    </template>
  </div>

  <NormTable v-if="tab === 'norm'" :month="normMonth" :branch-id="branch.filterId" />
  <UiCard v-else-if="tab === 'weeks'" flush>
    <div v-if="!data" class="card-pad"><UiSkeleton :lines="6" /></div>
    <UiEmptyState v-else-if="!data.weeks.length" icon="kpi" :title="t('nv.rep.empty')" />
    <div v-else class="scroll-x">
      <table class="tbl pf" :class="{ dim: loading }" data-testid="plan-weeks">
        <thead>
          <tr>
            <th rowspan="2">{{ t('nv.splan.week') }}</th><th v-if="many" rowspan="2">{{ t('nv.splan.branch') }}</th>
            <th v-for="k in PLAN_METRICS" :key="k" colspan="3" class="c grp">{{ t(`nv.splan.m.${k}`) }}</th>
            <th rowspan="2" class="r grp">{{ t('nv.splan.returnedCol') }}</th>
            <th colspan="2" class="c grp">{{ t('nv.splan.studentsCol') }}</th>
          </tr>
          <tr>
            <template v-for="k in PLAN_METRICS" :key="k"><th class="r grp">{{ t('nv.splan.plan') }}</th><th class="r">{{ t('nv.splan.fact') }}</th><th class="r">%</th></template>
            <th class="r grp">{{ t('nv.splan.goal') }}</th><th class="r">{{ t('nv.splan.fact') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="w in data.weeks" :key="`${w.week_start}:${w.branch_id}`" :class="{ cur: w.current }">
            <td class="nw">
              <b>{{ span(w) }}</b>
              <span v-if="w.comment" class="muted sm"> · {{ w.comment }}</span>
            </td>
            <td v-if="many">{{ w.branch }}</td>
            <template v-for="k in PLAN_METRICS" :key="k">
              <td class="r num grp" :class="{ ed: canEdit }" :title="canEdit ? t('nv.splan.editWeek') : undefined" @click="openEdit(w)">
                {{ w.plan[k] }}<span v-if="w.plan_today" class="today">{{ t('nv.splan.byToday', { n: w.plan_today[k] }) }}</span>
              </td>
              <td class="r num"><b>{{ w.fact ? w.fact[k] : '—' }}</b></td>
              <td class="r num"><span v-if="w.percent && w.percent[k] !== null" class="pc" :class="tone(w.percent[k])">{{ w.percent[k] }}%</span><span v-else class="muted">—</span></td>
            </template>
            <td class="r num grp"><b>{{ w.fact ? w.fact.returned ?? 0 : '—' }}</b></td>
            <td class="r num grp" :class="{ ed: canEdit }" @click="openEdit(w)">{{ w.students_target ?? '—' }}</td>
            <td class="r num"><b v-if="w.students !== null" :class="w.students_target !== null && w.students < w.students_target ? 'redc' : ''">{{ w.students }}</b><span v-else class="muted">—</span></td>
          </tr>
        </tbody>
      </table>
    </div>
  </UiCard>

  <UiCard v-else-if="tab === 'months'" flush>
    <div v-if="!monthly" class="card-pad"><UiSkeleton :lines="6" /></div>
    <div v-else class="scroll-x">
      <table class="tbl pf" :class="{ dim: loading }" data-testid="plan-months">
        <thead>
          <tr>
            <th rowspan="2">{{ t('nv.splan.month') }}</th><th rowspan="2">{{ t('nv.splan.branch') }}</th>
            <th v-for="k in PLAN_METRICS" :key="k" colspan="3" class="c grp">{{ t(`nv.splan.m.${k}`) }}</th>
            <th rowspan="2" class="r grp">{{ t('nv.splan.returnedCol') }}</th>
            <th colspan="2" class="c grp">{{ t('nv.splan.studentsCol') }}</th>
          </tr>
          <tr>
            <template v-for="k in PLAN_METRICS" :key="k"><th class="r grp">{{ t('nv.splan.plan') }}</th><th class="r">{{ t('nv.splan.fact') }}</th><th class="r">%</th></template>
            <th class="r grp">{{ t('nv.splan.goal') }}</th><th class="r">{{ t('nv.splan.fact') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="m in monthly.months" :key="`${m.month}:${m.branch_id}`">
            <td class="nw"><b>{{ monthName(m.month!) }}</b></td><td>{{ m.branch }}</td>
            <template v-for="k in PLAN_METRICS" :key="k">
              <td class="r num grp">{{ m.plan[k] }}</td><td class="r num"><b>{{ m.fact[k] }}</b></td>
              <td class="r num"><span v-if="m.percent[k] !== null" class="pc" :class="tone(m.percent[k])">{{ m.percent[k] }}%</span><span v-else class="muted">—</span></td>
            </template>
            <td class="r num grp"><b>{{ m.fact.returned ?? 0 }}</b></td>
            <td class="r num grp">{{ m.students_target ?? '—' }}</td><td class="r num">{{ m.students ?? '—' }}</td>
          </tr>
          <tr class="tot">
            <td colspan="2"><b>{{ t('nv.splan.total') }}</b></td>
            <template v-for="k in PLAN_METRICS" :key="k">
              <td class="r num grp"><b>{{ monthly.total.plan[k] }}</b></td><td class="r num"><b>{{ monthly.total.fact[k] }}</b></td>
              <td class="r num"><span v-if="monthly.total.percent[k] !== null" class="pc" :class="tone(monthly.total.percent[k])">{{ monthly.total.percent[k] }}%</span></td>
            </template>
            <td class="r num grp"><b>{{ monthly.total.fact.returned ?? 0 }}</b></td>
            <td colspan="2" />
          </tr>
        </tbody>
      </table>
    </div>
  </UiCard>

  <UiCard v-else :title="t('nv.splan.studentsTitle')">
    <UiSkeleton v-if="!whole" :lines="6" />
    <UiEmptyState v-else-if="!chart" icon="kpi" :title="t('nv.splan.noGoal')" />
    <template v-else>
      <div class="lg">
        <span v-for="s in chart.series" :key="s.name" class="lg-i"><i :style="{ background: s.color }" />{{ s.name }}</span>
        <span class="lg-i"><i class="dash" />{{ t('nv.splan.goal') }}</span><span class="lg-i"><i class="solid" />{{ t('nv.splan.fact') }}</span>
      </div>
      <svg :viewBox="`0 0 ${chart.W} ${chart.H}`" class="chart" role="img" :aria-label="t('nv.splan.studentsTitle')" data-testid="plan-chart">
        <g v-for="tk in chart.ticks" :key="tk.v">
          <line :x1="chart.L" :x2="chart.W - chart.R" :y1="tk.y" :y2="tk.y" class="grid-l" />
          <text :x="chart.L - 8" :y="tk.y + 4" text-anchor="end" class="ax">{{ tk.v }}</text>
        </g>
        <text v-for="l in chart.labels" :key="l.i" :x="l.x" :y="chart.H - 8" text-anchor="middle" class="ax">{{ l.text }}</text>
        <g v-for="s in chart.series" :key="s.name">
          <path :d="s.target" fill="none" :stroke="s.color" stroke-width="2" stroke-dasharray="6 5" />
          <path :d="s.fact" fill="none" :stroke="s.color" stroke-width="3" />
          <circle v-for="(p, i) in s.dots" :key="i" :cx="p[0]" :cy="p[1]" r="4" :fill="s.color" />
        </g>
      </svg>
    </template>
  </UiCard>

  <UiModal :open="edit !== null" :title="edit ? t('nv.splan.editTitle', { w: span(edit), b: edit.branch }) : ''" @update:open="(v) => !v && (edit = null)">
    <form id="plan-week" class="stack" @submit.prevent="saveEdit">
      <div class="form-2">
        <UiInput v-for="k in PLAN_METRICS" :key="k" v-model="ed[k]" inputmode="numeric" :maxlength="6" :label="t(`nv.splan.m.${k}`)" />
      </div>
      <UiInput v-model="ed.students_target" inputmode="numeric" :maxlength="6" :label="t('nv.splan.goalFull')" />
      <UiInput v-model="ed.comment" :maxlength="255" :label="t('nv.splan.comment')" />
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" type="submit" form="plan-week" :loading="busy">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>

  <UiModal v-model:open="normOpen" :title="t('nv.splan.norm')">
    <form id="plan-norm" class="stack" @submit.prevent="saveNorm">
      <div class="form-2">
        <UiSelect v-model="nf.branch_id" :options="branchOptions" :label="t('nv.splan.branch')" block />
        <UiInput v-model="nf.valid_from" type="date" :label="t('nv.splan.validFrom')" />
      </div>
      <div class="form-2">
        <UiInput v-for="k in PLAN_METRICS" :key="k" v-model="nf[k]" inputmode="numeric" :maxlength="6" :label="t(`nv.splan.m.${k}`)" />
      </div>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" type="submit" form="plan-norm" :loading="busy">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>

  <UiModal v-model:open="impOpen" :title="t('nv.splan.import')">
    <div class="stack">
      <input type="file" accept=".csv,text/csv" data-testid="plan-file" @change="pick" />
      <template v-if="imp">
        <p class="m0" data-testid="plan-preview">{{ t('nv.splan.preview', { rows: imp.rows, added: imp.added, changed: imp.changed, same: imp.same }) }}</p>
        <ul v-if="imp.errors.length" class="form-err m0 errs"><li v-for="e in imp.errors" :key="e">{{ e }}</li></ul>
      </template>
    </div>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :disabled="!imp || !!imp.errors.length || !(imp.added + imp.changed)" :loading="busy" data-testid="plan-import-save" @click="saveImport">{{ t('nv.splan.importSave') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.pf { min-width: 1080px }
.pf.dim { opacity: 0.6 }
.pf th.c { text-align: center }
.pf .grp { border-left: 1px solid var(--line) }
.pf .nw { white-space: nowrap }
.pf tr.cur td { background: color-mix(in srgb, var(--navy) 6%, transparent) }
.pf td.ed { cursor: pointer }
.pf td.ed:hover { background: color-mix(in srgb, var(--navy) 10%, transparent) }
.pf .today { display: block; font-size: 11px; color: var(--muted); font-weight: 500 }
.pf .sm { font-size: 12px }
.pc { display: inline-block; min-width: 46px; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 12px; text-align: center }
.pc.ok { background: #e3f5ec; color: #14703f }
.pc.warn { background: #fdf1d3; color: #8a5a00 }
.pc.bad { background: #fde4e7; color: #b00d23 }
.chart { width: 100%; height: auto; max-height: 420px }
.grid-l { stroke: var(--line); stroke-width: 1 }
.ax { font-size: 11px; fill: var(--muted) }
.lg { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 10px; font-size: 13px }
.lg-i { display: inline-flex; align-items: center; gap: 6px }
.lg-i i { display: inline-block; width: 18px; height: 4px; border-radius: 2px; background: var(--muted) }
.lg-i i.dash { background: repeating-linear-gradient(90deg, var(--muted) 0 5px, transparent 5px 9px) }
.errs { padding-left: 18px }
</style>
