<script setup lang="ts">
import { keptRef } from '@/utils/kept'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { UiAvatar, UiButton, UiCard, UiChip, UiDrawer, UiEmptyState, UiPeriod, UiPrompt, UiSkeleton, UiTabs } from '@/components/ui'
import SettleModal from '@/components/ops/SettleModal.vue'
import TimesheetGrid from '@/components/ops/TimesheetGrid.vue'
import PayBreakdownView from '@/components/ops/PayBreakdown.vue'
import EarnCalendar from '@/components/ops/EarnCalendar.vue'
import { payrollApi, type Accrual, type PayBreakdown, type PayrollPerson, type PayrollSheet, type PeriodStatus } from '@/api/payroll'
import { ApiError } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useBranchStore } from '@/stores/branch'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { dmy, money } from '@/utils/dates'
import { periodLabel, periodOf } from '@/utils/period'
import type { Locale } from '@/i18n'

const { t, te, locale } = useI18n()
const auth = useAuthStore()
const branch = useBranchStore()
const refs = useRefsStore()
refs.load()
const toast = useToastStore()
const route = useRoute()
const router = useRouter()
const loc = computed(() => locale.value as Locale)

/** Own-scope payroll.view is "my pay" only; branch or network scope also sees the sheet. */
const canSheet = computed(() => auth.can('payroll.view', 'branch'))
type Tab = 'sheet' | 'timesheet' | 'earn' | 'my'
/** «Мой заработок» (owner, 17.12.2026): managers and branch admins see their own month day by day; teachers have their lessons grid */
const canEarn = computed(() => !auth.user?.roles.includes('teacher') && !auth.user?.roles.includes('owner'))
const tab = keptRef<Tab>('payroll.tab', () => (canSheet.value ? 'sheet' : canEarn.value ? 'earn' : 'my'))
if (route.query.tab === 'timesheet' && canSheet.value) tab.value = 'timesheet'
else if (route.query.tab === 'earn' && canEarn.value) tab.value = 'earn'
else if (route.query.tab === 'my' || (!canSheet.value && tab.value !== 'earn')) tab.value = 'my'
if (tab.value === 'earn' && !canEarn.value) tab.value = canSheet.value ? 'sheet' : 'my'
const tabs = computed(() => [
  ...(canSheet.value ? [{ value: 'sheet' as const, label: t('payroll.tab.sheet') }, { value: 'timesheet' as const, label: t('payroll.tab.timesheet') }] : []),
  ...(canEarn.value ? [{ value: 'earn' as const, label: t('nv.earn.title') }] : []),
  { value: 'my' as const, label: t('nav.myPay') },
])
const period = keptRef('payroll.period', () => periodOf())
const sheet = ref<PayrollSheet | null>(null)
const my = ref<{ total: number; rates_total?: number; salary_total?: number; paid?: number; items: Accrual[]; breakdown?: PayBreakdown; veiled?: boolean } | null>(null)
const breakdown = ref<PayBreakdown | null>(null)
const detail = ref<PayrollPerson | null>(null)
const accruals = ref<Accrual[] | null>(null)
const adjustOpen = ref(false)
const adjustFor = ref<number | null>(null)
const confirm = ref<'approve' | 'paid' | null>(null)
const busy = ref(false)
const error = ref<string | null>(null)

const status = computed<PeriodStatus | null>(() => (branch.filterId === null ? null : sheet.value?.status[String(branch.filterId)] ?? 'draft'))
const finished = computed(() => period.value < periodOf())

async function loadSheet() {
  if (!canSheet.value) return
  sheet.value = null
  sheet.value = await payrollApi.sheet({ period: period.value, branch_id: branch.filterId }).catch(() => ({ period: period.value, status: {}, people: [], total: 0 }))
}
async function loadMy() {
  my.value = null
  my.value = await payrollApi.my(period.value).catch(() => ({ period: period.value, total: 0, items: [] }))
}
const load = () => (tab.value === 'sheet' ? loadSheet() : tab.value === 'my' ? loadMy() : undefined)
onMounted(load)
watch(() => [period.value, branch.filterId, tab.value], load)

async function openPerson(p: PayrollPerson) {
  detail.value = p
  accruals.value = null
  breakdown.value = null
  const q = { period: period.value, user_id: p.user_id, branch_id: branch.filterId }
  payrollApi.breakdown(q).then((b) => (detail.value?.user_id === p.user_id ? (breakdown.value = b) : undefined), () => undefined)
  accruals.value = await payrollApi.accruals(q).catch(() => [])
}
function adjust(userId: number | null) {
  adjustFor.value = userId
  adjustOpen.value = true
}
function afterAdjust() {
  loadSheet()
  if (detail.value) openPerson(detail.value)
}
async function runConfirm() {
  const id = branch.filterId
  if (!id || !confirm.value) return
  busy.value = true
  error.value = null
  try {
    if (confirm.value === 'approve') await payrollApi.approve(period.value, id)
    else await payrollApi.paid(period.value, id)
    toast.ok(confirm.value === 'approve' ? t('payroll.approved') : t('payroll.markedPaid'))
    confirm.value = null
    loadSheet()
  } catch (e) {
    error.value = e instanceof ApiError ? e.detail || t('errors.generic') : t('errors.generic')
  } finally {
    busy.value = false
  }
}
const kindLabel = (k: string) => (te(`payroll.kind.${k}`) ? t(`payroll.kind.${k}`) : k)
const topKinds = (p: PayrollPerson) => Object.entries(p.by_kind).sort((a, b) => Math.abs(b[1].amount) - Math.abs(a[1].amount)).slice(0, 3)
const signed = (n: number) => (n > 0 ? `+${money(n, loc.value)}` : n < 0 ? `−${money(-n, loc.value)}` : money(0, loc.value))
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('nav.payroll') }}</h1><p>{{ t('payroll.subtitle') }}</p></div>
    <span class="sp" />
    <UiButton v-if="tab === 'sheet' && auth.can('payroll.adjust')" variant="primary" icon="wallet" @click="adjust(null)">{{ t('nv.settle.btn') }}</UiButton>
  </div>

  <div class="toolbar">
    <UiPeriod v-model="period" />
    <UiTabs v-if="tabs.length > 1" v-model="tab" :items="tabs" :label="t('nav.payroll')" />
  </div>

  <TimesheetGrid v-if="tab === 'timesheet'" :period="period" :branch-id="branch.filterId" />
  <EarnCalendar v-else-if="tab === 'earn'" :period="period" />

  <template v-else-if="tab === 'sheet'">
    <div v-if="branch.filterId === null" class="alert info">
      <div class="grow">
        <span>{{ t('payroll.pickBranch') }}</span>
        <div v-if="sheet && Object.keys(sheet.status).length" class="chips-row" style="margin-top: 8px">
          <UiChip v-for="(st, id) in sheet.status" :key="id" small :tone="st === 'paid' ? 'ok' : st === 'approved' ? 'info' : undefined">{{ refs.branchName(Number(id)) }} · {{ t(`payroll.status.${st}`) }}</UiChip>
        </div>
      </div>
    </div>
    <div v-else-if="sheet && status" class="alert" :class="status === 'paid' ? 'ok' : status === 'approved' ? 'info' : ''">
      <div class="grow">
        <b>{{ t(`payroll.status.${status}`) }} · {{ periodLabel(period, loc) }}</b>
        <span>{{ status === 'draft' ? (finished ? t('payroll.draftNote') : t('payroll.openNote')) : status === 'approved' ? t('payroll.approvedNote') : t('payroll.paidNote') }}</span>
      </div>
    </div>

    <UiCard flush>
      <template #header><h3>{{ t('payroll.sheetTitle') }}</h3></template>
      <template #actions><b v-if="sheet" class="num">{{ money(sheet.total, loc) }}</b></template>
      <div v-if="!sheet" class="card-pad"><UiSkeleton :lines="5" /></div>
      <div v-else-if="sheet.people.length" class="card-b lr-list">
        <button v-for="p in sheet.people" :key="p.user_id" type="button" class="list-row pick" @click="router.push({ name: 'payroll-person', params: { id: p.user_id }, query: { period } })">
          <UiAvatar :name="p.full_name" />
          <div class="grow">
            <b>{{ p.full_name }}</b>
            <span>{{ p.position ?? '—' }}<template v-if="p.salary_total"> · {{ t('payroll.bySalary') }} {{ money(p.salary_total, loc) }} · {{ t('payroll.byRates') }} {{ money(p.rates_total, loc) }}</template><template v-else><template v-for="[k, v] in topKinds(p)" :key="k"> · {{ kindLabel(String(k)) }} {{ money(v.amount, loc) }}</template></template></span>
          </div>
          <span class="pay-sum"><b class="num">{{ money(p.total, loc) }}</b><span v-if="p.paid" class="num" :class="(p.left ?? 0) < 0 ? 'redc' : 'muted'">{{ (p.left ?? 0) < 0 ? t('nv.settle.debt', { sum: money(-(p.left ?? 0), loc) }) : (p.left ?? 0) === 0 ? t('nv.settle.paidAll') : t('nv.settle.left', { sum: money(p.left ?? 0, loc) }) }}</span></span>
        </button>
      </div>
      <UiEmptyState v-else icon="salary" :title="t('payroll.empty')" />
    </UiCard>
  </template>

  <UiEmptyState v-else-if="my?.veiled" icon="salary" :title="t('nv.dec4.veiled')" data-testid="pay-veiled" />
  <template v-else>
    <div class="grid fin-k">
      <div class="card kpi">
        <div class="k">{{ t('payroll.myTotal', { period: periodLabel(period, loc) }) }}</div>
        <div v-if="my" class="v num">{{ money(my.total, loc) }}</div><UiSkeleton v-else :lines="1" />
        <span v-if="my && my.paid" class="muted" style="font-size: 12px; display: block">{{ t('nv.settle.paid') }} {{ money(my.paid, loc) }} · {{ my.total - my.paid < 0 ? t('nv.settle.debt', { sum: money(my.paid - my.total, loc) }) : t('nv.settle.left', { sum: money(my.total - my.paid, loc) }) }}</span>
        <span v-if="my && my.salary_total" class="muted" style="font-size: 12px">{{ t('payroll.bySalary') }} {{ money(my.salary_total, loc) }} · {{ t('payroll.byRates') }} {{ money(my.rates_total ?? 0, loc) }}</span>
      </div>
    </div>
    <PayBreakdownView v-if="my?.breakdown && my.items.length" :data="my.breakdown" style="margin-bottom: 16px; background: var(--surface)" />
    <UiCard :title="t('payroll.lines')" flush>
      <div v-if="!my" class="card-pad"><UiSkeleton :lines="5" /></div>
      <div v-else-if="my.items.length" class="card-b lr-list">
        <div v-for="a in my.items" :key="a.id" class="list-row">
          <div class="grow"><b>{{ kindLabel(a.kind) }}</b><span>{{ a.description }} · {{ dmy(a.created_at, loc) }}</span></div>
          <b class="num" :class="a.amount < 0 ? 'redc' : 'okc'">{{ signed(a.amount) }}</b>
        </div>
      </div>
      <UiEmptyState v-else icon="salary" :title="t('payroll.myEmpty')" />
    </UiCard>
  </template>

  <UiDrawer :open="detail !== null" :title="detail?.full_name ?? ''" @update:open="(v) => !v && (detail = null)">
    <template v-if="detail">
      <div class="stack">
        <div class="muted">{{ detail.position ?? '' }} · {{ periodLabel(period, loc) }}</div>
        <PayBreakdownView v-if="breakdown" :data="breakdown" />
        <div v-else class="kv-grid">
          <template v-for="(v, k) in detail.by_kind" :key="k"><span>{{ kindLabel(String(k)) }} <span class="muted">× {{ v.count }}</span></span><b class="num">{{ money(v.amount, loc) }}</b></template>
          <template v-if="detail.salary_total">
            <span class="muted">{{ t('payroll.bySalary') }}</span><b class="num">{{ money(detail.salary_total, loc) }}</b>
            <span class="muted">{{ t('payroll.byRates') }}</span><b class="num">{{ money(detail.rates_total, loc) }}</b>
          </template>
          <span><b>{{ t('fin.total') }}</b></span><b class="num">{{ money(detail.total, loc) }}</b>
        </div>
        <h4 class="m0">{{ t('payroll.lines') }}</h4>
        <UiSkeleton v-if="!accruals" :lines="4" />
        <div v-else class="lr-list">
          <div v-for="a in accruals" :key="a.id" class="list-row">
            <div class="grow"><b>{{ kindLabel(a.kind) }}</b><span>{{ a.description }} · {{ dmy(a.created_at, loc) }}</span></div>
            <b class="num" :class="a.amount < 0 ? 'redc' : undefined">{{ signed(a.amount) }}</b>
          </div>
        </div>
      </div>
    </template>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.close') }}</UiButton>
      <UiButton v-if="auth.can('payroll.adjust') && (detail?.user_id !== auth.user?.id || auth.user?.roles.includes('owner'))" variant="primary" icon="wallet" @click="adjust(detail?.user_id ?? null)">{{ t('nv.settle.btn') }}</UiButton>
    </template>
  </UiDrawer>

  <SettleModal v-model:open="adjustOpen" :period="period" :user-id="adjustFor" @saved="afterAdjust" />
  <UiPrompt
    :open="confirm !== null"
    :title="confirm === 'approve' ? t('payroll.approveTitle', { period: periodLabel(period, loc) }) : t('payroll.paidTitle', { period: periodLabel(period, loc) })"
    :text="confirm === 'approve' ? t('payroll.approveText', { sum: money(sheet?.total ?? 0, loc) }) : t('payroll.paidText')"
    :confirm-label="confirm === 'approve' ? t('payroll.approve') : t('payroll.markPaid')"
    :busy="busy"
    :error="error"
    @update:open="(v) => !v && ((confirm = null), (error = null))"
    @confirm="runConfirm"
  />
</template>

<style scoped>
.pay-sum { display: flex; flex-direction: column; align-items: flex-end; gap: 1px }
.pay-sum span { font-size: 12px }
</style>
