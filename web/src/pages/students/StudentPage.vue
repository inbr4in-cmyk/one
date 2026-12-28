<script setup lang="ts">
import { useSourceLabel } from '@/composables/useSourceLabel'
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { UiAvatar, UiButton, UiCard, UiChip, UiEmptyState, UiIcon, UiPrompt, UiSkeleton, UiTable, UiTabs, type TableColumn } from '@/components/ui'
import StatusChip from '@/components/students/StatusChip.vue'
import LevelTag from '@/components/students/LevelTag.vue'
import PaymentModal from '@/components/students/PaymentModal.vue'
import TransferModal from '@/components/students/TransferModal.vue'
import JoinGroupModal from '@/components/students/JoinGroupModal.vue'
import FreezeModal from '@/components/students/FreezeModal.vue'
import GuardianModal from '@/components/students/GuardianModal.vue'
import RefundModal from '@/components/students/RefundModal.vue'
import PaymentEditModal from '@/components/payments/PaymentEditModal.vue'
import StudentEditModal from '@/components/students/StudentEditModal.vue'
import LeaveDecisionModal from '@/components/students/LeaveDecisionModal.vue'
import AttendanceCard from '@/components/students/AttendanceCard.vue'
import OldTestModal from '@/components/students/OldTestModal.vue'
import StudentCoinsTab from '@/components/store/StudentCoinsTab.vue'
import StudentFeedbackTab from '@/components/methodist/StudentFeedbackTab.vue'
import ReferenceModal from '@/components/students/ReferenceModal.vue'
import ContractModal from '@/components/students/ContractModal.vue'
import LoginAccessModal from '@/components/students/LoginAccessModal.vue'
import StudentCertificates from '@/components/students/StudentCertificates.vue'
import StudentLeadTab from '@/components/crm/StudentLeadTab.vue'
import DiagPanel from '@/components/diag/DiagPanel.vue'
import StudentBooksTab from '@/components/store/StudentBooksTab.vue'
import { studentsApi, type Attempt, type AttendanceMark, type Guardian, type HistoryItem, type LedgerEntry, type Student } from '@/api/students'
import { paymentsApi, type Payment } from '@/api/payments'
import { chatsApi } from '@/api/chats'
import { ApiError } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { dmy, money } from '@/utils/dates'
import { shortDate } from '@/utils/format'
import { formatPhone } from '@/utils/phone'
import type { Locale } from '@/i18n'
import LearningMap from '@/components/school/LearningMap.vue'
import { schoolApi, type LearningMapData } from '@/api/school'

type Tab = 'overview' | 'map' | 'history' | 'ledger' | 'payments' | 'tests' | 'coins' | 'books' | 'lead' | 'feedback' | 'diag'

const { t, locale } = useI18n()
const srcLabel = useSourceLabel()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const refs = useRefsStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)

const s = ref<Student | null>(null)
const notFound = ref(false)
const tab = ref<Tab>('overview')
const ledger = ref<LedgerEntry[] | null>(null)
const hist = ref<HistoryItem[] | null>(null)
const HIST_ICON: Record<HistoryItem['kind'], string> = { created: 'add', group: 'groups', transfer: 'transfer', status: 'flag', level: 'level', branch: 'branches', freeze: 'clock', other: 'edit' }
const payments = ref<Payment[] | null>(null)
const attempts = ref<Attempt[] | null>(null)
const marks = ref<AttendanceMark[] | null>(null)
const oldTest = ref(false)
const oldDel = ref<Attempt | null>(null)
const canOldTest = ref(false)
const refOpen = ref(false)
const ctOpen = ref(false)
async function reloadTests() {
  attempts.value = await studentsApi.tests(id.value).catch(() => [])
}
async function removeOld() {
  const a = oldDel.value
  if (!a?.old_id) return
  await studentsApi.removeOldTest(id.value, a.old_id).catch(() => null)
  oldDel.value = null
  await reloadTests()
}
const modal = ref<'pay' | 'package' | 'transfer' | 'freeze' | 'guardian' | 'unfreeze' | 'archive' | 'edit' | 'leave' | null>(null)
const refundOf = ref<Payment | null>(null)
const editPay = ref<Payment | null>(null)
const editG = ref<Guardian | null>(null)
const joinOpen = ref(false)
const delG = ref<Guardian | null>(null)
/** Full removal of a mistaken payment: owner / branch admin only. */
const delPay = ref<Payment | null>(null)
const canDelPay = (p: Payment) => auth.can('students.archive') && p.source !== 'import'
async function removePayment() {
  if (!delPay.value) return
  busy.value = true
  try {
    await paymentsApi.remove(delPay.value.id)
    toast.ok(t('nv.payDel.done'))
    delPay.value = null
    await load()
  } catch (e) {
    toast.error(e instanceof ApiError ? e.detail || t('errors.generic') : t('errors.generic'))
    delPay.value = null
  } finally { busy.value = false }
}
async function removeGuardian() {
  if (!s.value || !delG.value) return
  busy.value = true
  try { updated(await studentsApi.removeGuardian(s.value.id, delG.value.id)); delG.value = null } finally { busy.value = false }
}
const busy = ref(false)

const id = computed(() => Number(route.params.id))
const activeGroups = computed(() => s.value?.groups.filter((g) => !g.left_on) ?? [])
const left = computed(() => s.value?.balance.lessons_left ?? 0)
const ringTone = computed(() => (left.value <= 0 ? 'var(--red)' : left.value <= 3 ? 'var(--warn)' : 'var(--ok)'))
const ringDash = computed(() => {
  const c = 2 * Math.PI * 40
  return `${(Math.min(1, Math.max(0, left.value) / 12) * c).toFixed(1)} ${c.toFixed(1)}`
})

const tabs = computed(() => {
  const items: { value: Tab; label: string }[] = [{ value: 'overview', label: t('students.tab.overview') }]
  // a teacher: the lessons side only (tests, coins); the history, the balance, payments and books are closed
  const full = !s.value?.limited
  items.push({ value: 'map', label: t('nv.sch.map.tab') })
  if (full) items.push({ value: 'history', label: t('students.tab.history') })
  if (full) items.push({ value: 'ledger', label: t('students.tab.ledger') })
  if (full && auth.can('payments.view')) items.push({ value: 'payments', label: t('students.tab.payments') })
  items.push({ value: 'tests', label: t('students.tab.tests') })
  if (auth.can('diag.view')) items.push({ value: 'diag', label: t('nv.dg.title') })
  if (auth.can('coins.view')) items.push({ value: 'coins', label: t('students.tab.coins') })
  if (full) items.push({ value: 'books', label: t('students.tab.books') })
  if (full && auth.can('crm.view')) items.push({ value: 'lead', label: t('nv.sl.tab') })
  if (auth.isStaff) items.push({ value: 'feedback', label: t('nv.md.fb.tab') })
  return items
})

async function load() {
  notFound.value = false
  try {
    s.value = await studentsApi.get(id.value)
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 403)) notFound.value = true
    return
  }
  ledger.value = payments.value = attempts.value = marks.value = hist.value = null
  if (auth.can('payments.view')) loadPayments()
  studentsApi.attendance(id.value).then((m) => (marks.value = m), () => (marks.value = []))
  if (tab.value !== 'overview') loadTab(tab.value)
}

async function loadPayments() {
  payments.value = (await paymentsApi.list({ student_id: id.value, limit: 50 }).catch(() => ({ items: [] }))).items
}

const map = ref<LearningMapData | null>(null)
const mapLoaded = ref(false)
async function loadTab(v: Tab) {
  if (v === 'map') {
    mapLoaded.value = false
    map.value = await schoolApi.map(id.value).catch(() => null)
    mapLoaded.value = true
    return
  }
  if (v === 'history' && !hist.value) hist.value = await studentsApi.history(id.value).catch(() => [])
  if (v === 'ledger' && !ledger.value) ledger.value = await studentsApi.ledger(id.value).catch(() => [])
  if (v === 'tests' && !attempts.value) {
    studentsApi.mayAddOldTest(id.value).then((r) => (canOldTest.value = r.allowed), () => (canOldTest.value = false))
    attempts.value = await studentsApi.tests(id.value).catch(() => [])
  }
}

watch(id, load, { immediate: true })
watch(tab, loadTab)

function updated(next: Student) {
  s.value = next
  ledger.value = hist.value = null
  if (tab.value === 'ledger' || tab.value === 'history') loadTab(tab.value)
}

async function afterPayment() {
  await load()
}

async function message() {
  if (!s.value?.user_id) return
  try {
    const chat = await chatsApi.direct(s.value.user_id)
    router.push({ path: `/chats/${chat.id}` })
  } catch {
    /* the 403 reason is shown as a toast */
  }
}

async function giveAccount() {
  if (!s.value) return
  try {
    s.value = await studentsApi.account(s.value.id)
    toast.ok(t('students.accountDone', { phone: s.value.phone ?? '' }))
  } catch {
    /* the reason is shown as a toast */
  }
}

async function phoneToParent() {
  if (!s.value || !window.confirm(t('nv.la.toParentAsk', { phone: s.value.phone ?? '' }))) return
  try {
    updated(await studentsApi.phoneToParent(s.value.id))
    toast.ok(t('nv.la.toParentDone'))
  } catch {
    /* the reason is shown as a toast */
  }
}

const loginOpen = ref(false)
async function loginDone() {
  if (s.value) s.value = await studentsApi.get(s.value.id)
}

async function resetPassword() {
  if (!s.value || !window.confirm(t('nv.pp.resetAsk'))) return
  await studentsApi.passwordReset(s.value.id).then(() => toast.ok(t('nv.pp.resetDone'))).catch(() => undefined)
}

async function unfreeze() {
  if (!s.value) return
  busy.value = true
  try {
    updated(await studentsApi.unfreeze(s.value.id))
    toast.ok(t('students.unfrozen'))
    modal.value = null
  } finally {
    busy.value = false
  }
}

async function archive() {
  if (!s.value) return
  busy.value = true
  try {
    await studentsApi.archive(s.value.id)
    toast.ok(t('students.archived'))
    router.push('/students')
  } finally {
    busy.value = false
  }
}

const ledgerCols = computed<TableColumn[]>(() => [
  { key: 'at', label: t('students.col.date') },
  { key: 'kind', label: t('students.ledger.kind') },
  { key: 'lessons_delta', label: t('students.ledger.lessons'), align: 'right' },
  { key: 'money_delta', label: t('students.ledger.money'), align: 'right' },
  { key: 'lessons_after', label: t('students.ledger.after'), align: 'right' },
])
const payCols = computed<TableColumn[]>(() => [
  { key: 'paid_at', label: t('students.col.date') },
  { key: 'amount', label: t('payments.col.amount'), align: 'right' },
  { key: 'method', label: t('payments.col.method') },
  { key: 'actions', label: '', align: 'right' },
])
const signed = (n: number) => (n > 0 ? `+${n}` : String(n))
const kindLabel = (k: string) => (['payment', 'lesson', 'transfer', 'refund', 'freeze', 'manual', 'trial'].includes(k) ? t(`students.ledger.k.${k}`) : k)
const recentPayments = computed(() => payments.value?.slice(0, 4) ?? [])
const canRefund = (p: Payment) => auth.can('payments.refund') && p.refunded < p.amount
async function toggleGreet() {
  if (!s.value) return
  s.value = await studentsApi.update(s.value.id, { no_greet: !s.value.no_greet })
}
</script>

<template>
  <UiEmptyState v-if="notFound" large icon="users" :title="t('students.notFound')" :text="t('notFound.text')">
    <UiButton to="/students" icon="arrow">{{ t('students.title') }}</UiButton>
  </UiEmptyState>

  <template v-else-if="!s">
    <div class="card" style="padding: 20px; margin-bottom: 16px"><UiSkeleton :lines="3" /></div>
    <div class="grid stu-grid"><div v-for="i in 3" :key="i" class="card" style="padding: 18px"><UiSkeleton :lines="4" /></div></div>
  </template>

  <template v-else>
    <nav class="crumbs" :aria-label="t('common.breadcrumbs')">
      <RouterLink to="/students">{{ t('students.title') }}</RouterLink>
      <template v-if="activeGroups[0]"> / <RouterLink v-if="auth.can('schedule.view')" :to="`/groups/${activeGroups[0].id}`">{{ activeGroups[0].name }}</RouterLink><span v-else>{{ activeGroups[0].name }}</span></template>
      / <span>{{ s.full_name }}</span>
    </nav>

    <div class="card" style="margin-bottom: 16px">
      <div class="stu-head">
        <UiAvatar :name="s.full_name" :src="s.photo_url" size="lg" />
        <div style="flex: 1; min-width: 220px">
          <h2>{{ s.full_name }}</h2>
          <div class="muted" style="margin-top: 2px">
            <template v-if="s.birth_date">🎂 {{ s.birth_date.split('-').reverse().join('.') }}<template v-if="s.age !== null && s.age >= 3"> ({{ t('students.age', { n: s.age }) }})</template><b v-else class="redc"> ({{ t('nv.attr.checkBirth') }})</b> · </template>
            <template v-else-if="s.age !== null">{{ t('students.age', { n: s.age }) }} · </template>
            <template v-if="s.phone">{{ formatPhone(s.phone) }} · </template>
            <template v-if="!s.limited">{{ t('students.since', { date: shortDate(s.created_at, loc) }) }}</template>
            <template v-if="s.subscription"> · <b>{{ t('payments.subscription', { name: s.subscription.name, date: dmy(s.subscription.valid_to, loc) }) }}</b></template><template v-if="s.contract_no"> · {{ t('contract.short', { no: s.contract_no }) }}<template v-if="s.contract_date"> {{ t('contract.from', { date: dmy(s.contract_date, loc) }) }}</template></template>
          </div>
          <div class="facts">
            <StatusChip :status="s.status" />
            <span v-if="s.level_id" class="chip"><LevelTag :id="s.level_id" full /></span>
            <span v-for="g in activeGroups" :key="g.id" class="chip">{{ t('students.groupN', { name: g.name }) }}</span>
            <span class="chip">{{ refs.branchName(s.branch_id) }}</span>
            <span v-if="s.gift_until" class="chip okc">🎁 {{ t('nv.bd.gift', { d: dmy(s.gift_until, loc) }) }}</span>
            <button v-if="auth.can('students.edit') && !s.limited" type="button" class="chip" data-testid="stu-no-greet" @click="toggleGreet">
              {{ s.no_greet ? '🔕 ' + t('nv.bd.noGreet') : '🎂 ' + t('nv.bd.greet') }}
            </button>
          </div>
        </div>
        <div class="head-acts">
          <UiButton v-if="auth.can('students.edit')" icon="edit" @click="modal = 'edit'">{{ t('students.edit.action') }}</UiButton>
          <UiButton v-if="auth.can('contracts.view') && !['lead', 'trial'].includes(s.status) && !s.archived_at" icon="file" data-testid="ct-open" @click="ctOpen = true">{{ t('nv.ct.action') }}<template v-if="s.contract_no"> № {{ s.contract_no }}</template></UiButton>
          <UiButton v-if="auth.can('docs.issue') && s.status === 'active' && !s.archived_at" icon="file" data-testid="ref-open" @click="refOpen = true">{{ t('nv.ref.action') }}</UiButton>
          <UiButton v-if="auth.can('chats.use') && s.user_id" icon="chat" @click="message">{{ t('students.message') }}</UiButton>
          <UiButton v-if="auth.can('students.edit') && !s.user_id && s.phone && !s.archived_at" icon="key" @click="giveAccount">{{ t('students.account') }}</UiButton>
          <UiButton v-if="auth.can('students.edit') && s.user_id && !s.portal_login && !s.archived_at" icon="key" @click="resetPassword">{{ t('nv.pp.reset') }}</UiButton>
          <UiButton v-if="auth.can('students.edit') && s.phone && !s.archived_at" icon="users" @click="phoneToParent">{{ t('nv.la.toParent') }}</UiButton>
          <UiButton v-if="auth.can('students.edit') && !s.phone && !s.archived_at && (!s.user_id || s.portal_login)" icon="key" @click="loginOpen = true">{{ s.portal_login ? t('nv.la.newPassword') : t('nv.la.title') }}</UiButton>
          <UiButton v-if="auth.can('students.transfer') && s.status !== 'frozen'" icon="arrow" @click="modal = 'transfer'">{{ t('students.transfer.action') }}</UiButton>
          <UiButton v-if="auth.can('students.transfer') && ['active', 'waiting', 'lead', 'trial'].includes(s.status)" icon="clock" @click="modal = 'freeze'">{{ t('students.freeze.action') }}</UiButton>
          <UiButton v-if="auth.can('students.transfer') && s.status === 'frozen'" icon="play" @click="modal = 'unfreeze'">{{ t('students.unfreeze') }}</UiButton>
          <UiButton v-if="auth.can('payments.create')" icon="card" @click="modal = 'package'">{{ t('payments.sellPackage') }}</UiButton>
          <UiButton v-if="auth.can('payments.create')" variant="primary" icon="wallet" @click="modal = 'pay'">{{ t('payments.take') }}</UiButton>
        </div>
      </div>
      <UiTabs v-model="tab" :items="tabs" :label="t('students.title')" class="stu-tabs" />
    </div>

    <Transition name="fade" mode="out-in">
      <div v-if="tab === 'overview'" key="o">
        <div v-if="s.leave_request" class="alert">
          <UiIcon name="alert" :size="24" />
          <div class="grow">
            <b>{{ t('nv.leave.pending') }}</b>
            <span>{{ t('nv.leave.pendingBy', { date: dmy(s.leave_request.at, loc), by: s.leave_request.by ?? '—' }) }}</span>
          </div>
          <UiButton v-if="s.can_decide_leave" size="sm" variant="navy" @click="modal = 'leave'">{{ t('nv.leave.decide') }}</UiButton>
        </div>
        <div v-else-if="s.status === 'left'" class="alert info">
          <UiIcon name="flag" :size="24" />
          <div class="grow">
            <b>{{ s.leave_reason ? t('nv.leave.reasonIs', { reason: s.leave_reason }) : t('nv.leave.noReason') }}</b>
            <span v-if="s.return_note">{{ t('nv.leave.returnIs', { note: s.return_note }) }}</span>
          </div>
          <UiButton v-if="s.can_decide_leave" size="sm" @click="modal = 'leave'">{{ s.leave_reason ? t('common.edit') : t('nv.leave.addReason') }}</UiButton>
        </div>
        <div v-if="!s.limited && left <= 3 && s.status === 'active'" class="alert" :class="{ red: left <= 0 }">
          <UiIcon name="alert" :size="24" />
          <div class="grow">
            <b>{{ left <= 0 ? t('students.alert.debt', { n: -left }) : t('students.alert.few', { n: left }) }}</b>
            <span>{{ t('students.alert.text') }}</span>
          </div>
          <UiButton v-if="auth.can('payments.create')" size="sm" variant="primary" @click="modal = 'pay'">{{ t('students.alert.extend') }}</UiButton>
        </div>

        <div class="grid stu-grid stagger">
          <UiCard v-if="!s.limited" :title="t('students.balance')">
            <div class="balance">
              <svg class="ring" viewBox="0 0 96 96" role="img" :aria-label="t('students.lessonsLeft', { n: left })">
                <circle cx="48" cy="48" r="40" fill="none" stroke="var(--grid)" stroke-width="10" />
                <circle cx="48" cy="48" r="40" fill="none" :stroke="ringTone" stroke-width="10" stroke-linecap="round" :stroke-dasharray="ringDash" transform="rotate(-90 48 48)" class="ring-arc" />
                <text x="48" y="52" text-anchor="middle" font-size="22" fill="var(--ink)">{{ left }}</text>
                <text x="48" y="67" text-anchor="middle" font-size="9" fill="var(--muted)" style="font-family: 'Golos Text'; font-weight: 500">{{ t('students.ringSub') }}</text>
              </svg>
              <dl class="bal-l">
                <dt>{{ t('students.bal.paid') }}</dt><dd>{{ s.balance.lessons_paid }}</dd>
                <dt>{{ t('students.bal.done') }}</dt><dd>{{ s.balance.lessons_done }}</dd>
                <dt>{{ t('students.bal.left') }}</dt><dd :style="{ color: ringTone }">{{ left }}</dd>
                <dt>{{ t('students.bal.price') }}</dt><dd>{{ money(s.balance.lesson_price, loc) }}</dd>
                <dt>{{ t('students.bal.money') }}</dt><dd>{{ money(s.balance.money_balance, loc) }}</dd>
              </dl>
            </div>
          </UiCard>

          <UiCard :title="t('students.groups')">
            <template v-if="auth.can('students.edit') && !['frozen', 'left'].includes(s.status)" #actions>
              <UiButton size="sm" icon="plus" @click="joinOpen = true">{{ t('nv.join.title') }}</UiButton>
            </template>
            <div v-if="activeGroups.length" class="lr-list">
              <component :is="auth.can('schedule.view') ? 'RouterLink' : 'div'" v-for="g in activeGroups" :key="g.id" :to="`/groups/${g.id}`" class="list-row">
                <span class="av" :style="{ borderRadius: '10px' }">{{ g.name.slice(0, 2) }}</span>
                <div class="grow"><b>{{ g.name }}</b><span>{{ refs.level(g.level_id)?.name }} · {{ t('students.joined', { date: dmy(g.joined_on, loc) }) }}</span></div>
              </component>
            </div>
            <p v-else class="muted m0">{{ t('students.noGroups') }}</p>
            <div v-if="s.stars || s.coins" class="coins" style="margin-top: 12px">
              <span class="coin sm">OE</span>
              <div><b class="num">{{ s.coins }}</b> <span class="muted">{{ t('students.coins') }}</span> · <b class="num">{{ s.stars }}</b> <span class="muted">{{ t('students.stars') }}</span></div>
            </div>
          </UiCard>

          <AttendanceCard :student-id="s.id" />

          <UiCard :title="t('students.guardians')">
            <template v-if="auth.can('students.edit')" #actions>
              <UiButton size="sm" variant="ghost" icon="plus" @click="modal = 'guardian'">{{ t('common.add') }}</UiButton>
            </template>
            <div v-for="g in s.guardians" :key="g.id" class="list-row">
              <UiAvatar :name="g.full_name" />
              <div class="grow"><b>{{ g.full_name }}<template v-if="g.relation"> · {{ g.relation }}</template></b><span>{{ g.phone ? formatPhone(g.phone) : '—' }}</span></div>
              <span v-if="g.notify" class="srcico wa" :title="t('students.notifyOn')"><svg><use href="#i-wa" /></svg></span>
              <template v-if="auth.can('students.edit')">
                <UiButton size="sm" variant="ghost" icon="edit" :aria-label="`${t('common.edit')}: ${g.full_name}`" :title="t('common.edit')" @click="editG = g" />
                <UiButton size="sm" variant="ghost" icon="delete" :aria-label="`${t('students.removeGuardian')}: ${g.full_name}`" :title="t('students.removeGuardian')" @click="delG = g" />
              </template>
            </div>
            <p v-if="!s.guardians.length" class="muted m0">{{ t('students.noGuardians') }}</p>
          </UiCard>

          <UiCard v-if="auth.can('payments.view')" :title="t('students.tab.payments')">
            <template #actions><span v-if="s.source" class="muted" style="font-size: 12px">{{ t('students.sourceIs', { src: srcLabel(s.source) }) }}</span></template>
            <UiSkeleton v-if="!payments" :lines="3" />
            <table v-else-if="recentPayments.length">
              <tbody>
                <tr v-for="p in recentPayments" :key="p.id">
                  <td class="num">{{ dmy(p.paid_at, loc) }}</td>
                  <td class="r num">{{ money(p.amount, loc) }}<div class="muted" style="font-size: 12px">{{ t('students.nLessons', { n: p.lessons }) }}</div></td>
                  <td v-if="auth.can('payments.create')" class="r"><UiButton size="sm" variant="ghost" icon="edit" :aria-label="t('payEdit.action')" :title="t('payEdit.action')" @click="editPay = p" /></td>
                  <td><span class="method"><i :class="p.method === 'kaspi' && 'kaspi'" :style="p.method !== 'kaspi' ? { background: `var(--${p.method === 'cash' ? 'ok' : 'info'})` } : undefined">{{ p.method === 'kaspi' ? 'K' : p.method === 'cash' ? '₸' : '▭' }}</i>{{ t(`payments.method.${p.method}`) }}</span></td>
                </tr>
              </tbody>
            </table>
            <p v-else class="muted m0">{{ t('students.noPayments') }}</p>
          </UiCard>

          <UiCard v-if="s.notes" :title="t('students.form.notes')"><p class="m0 pre">{{ s.notes }}</p></UiCard>
        </div>
        <div v-if="auth.can('students.archive') && !s.archived_at" class="danger-zone">
          <UiButton size="sm" variant="ghost" danger icon="archive" @click="modal = 'archive'">{{ t('students.archive') }}</UiButton>
        </div>
      </div>

      <UiCard v-else-if="tab === 'history'" key="h">
        <UiSkeleton v-if="!hist" :lines="5" />
        <UiEmptyState v-else-if="!hist.length" icon="history" :title="t('students.history.empty')" />
        <ol v-else class="hist">
          <li v-for="(h, i) in hist" :key="i" :class="h.kind">
            <span class="hi"><UiIcon :name="HIST_ICON[h.kind] ?? 'edit'" :size="14" /></span>
            <div><b>{{ h.text }}</b><span class="muted">{{ dmy(h.at, loc) }}<template v-if="h.actor"> · {{ h.actor }}</template></span></div>
          </li>
        </ol>
      </UiCard>

      <UiCard v-else-if="tab === 'ledger'" key="l" flush>
        <UiTable :columns="ledgerCols" :rows="ledger ?? []" :loading="!ledger">
          <template #cell-at="{ row }"><span class="num">{{ dmy(row.at as string, loc) }}</span></template>
          <template #cell-kind="{ row }"><b>{{ kindLabel(row.kind as string) }}</b><div v-if="row.note" class="muted" style="font-size: 12px">{{ row.note }}</div></template>
          <template #cell-lessons_delta="{ row }"><span class="num" :class="{ okc: (row.lessons_delta as number) > 0 }">{{ signed(row.lessons_delta as number) }}</span></template>
          <template #cell-money_delta="{ row }"><span class="num">{{ (row.money_delta as number) ? money(row.money_delta as number, loc) : '—' }}</span></template>
          <template #cell-lessons_after="{ row }"><b class="num">{{ row.lessons_after }}</b></template>
          <template #empty><UiEmptyState icon="history" :title="t('students.ledger.empty')" /></template>
        </UiTable>
      </UiCard>

      <UiCard v-else-if="tab === 'payments'" key="p" flush>
        <UiTable :columns="payCols" :rows="payments ?? []" :loading="!payments">
          <template #cell-paid_at="{ row }"><span class="num">{{ dmy(row.paid_at as string, loc) }}</span></template>
          <template #cell-amount="{ row }">
            <b class="num">{{ money(row.amount as number, loc) }}</b>
            <div class="muted" style="font-size: 12px">{{ t('students.nLessons', { n: row.lessons }) }}<template v-if="(row.refunded as number) > 0"> · <span class="redc">{{ t('payments.refunded', { sum: money(row.refunded as number, loc) }) }}</span></template></div>
          </template>
          <template #cell-method="{ row }">{{ t(`payments.method.${row.method}`) }}</template>
          <template #cell-actions="{ row }">
            <UiButton v-if="auth.can('payments.create')" size="sm" variant="ghost" icon="edit" :title="t('payEdit.action')" @click="editPay = row as Payment">{{ t('common.edit') }}</UiButton>
            <UiButton v-if="canRefund(row)" size="sm" variant="ghost" icon="history" @click="refundOf = row">{{ t('payments.refund') }}</UiButton>
            <UiButton v-if="canDelPay(row as Payment)" size="sm" variant="ghost" danger icon="delete" @click="delPay = row as Payment">{{ t('nv.payDel.action') }}</UiButton>
          </template>
          <template #empty><UiEmptyState icon="wallet" :title="t('students.noPayments')" /></template>
        </UiTable>
      </UiCard>

      <StudentCoinsTab v-else-if="tab === 'coins'" key="c" :student="s" />
      <DiagPanel v-else-if="tab === 'diag'" key="dg" :student-id="s.id" style="max-width: 720px" />
      <StudentLeadTab v-else-if="tab === 'lead'" key="ld" :student-id="s.id" />
      <StudentFeedbackTab v-else-if="tab === 'feedback'" key="fb" :student-id="s.id" />
      <UiCard v-else-if="tab === 'map'" key="m" style="max-width: 720px">
        <UiSkeleton v-if="!mapLoaded" :lines="6" />
        <UiEmptyState v-else-if="!map || !map.levels.length" icon="trend" :title="t('nv.sch.map.empty')" />
        <LearningMap v-else :data="map" />
      </UiCard>
      <StudentBooksTab v-else-if="tab === 'books'" key="b" :student="s" @sold="afterPayment" />
      <UiCard v-else key="t" flush>
        <div v-if="canOldTest" class="old-add"><UiButton size="sm" icon="plus" data-testid="old-test-add" @click="oldTest = true">{{ t('nv.dec5.oldAdd') }}</UiButton></div>
        <StudentCertificates :student-id="s.id" />
        <div v-if="!attempts" style="padding: 18px"><UiSkeleton :lines="3" /></div>
        <div v-else-if="attempts.length" class="card-b" style="padding-top: 6px">
          <div v-for="a in attempts" :key="a.id" class="list-row">
            <span class="grade">{{ a.score }}</span>
            <div class="grow">
              <b>{{ a.test_title ?? t('students.testN', { n: a.test_id }) }}</b>
              <span>{{ t('students.score', { s: a.score, max: a.max_score ?? '—' }) }}<template v-if="a.duration_sec"> · {{ t('nv.gt.min', { m: Math.floor(a.duration_sec / 60), s: a.duration_sec % 60 }) }}</template><template v-if="a.finished_at"> · {{ shortDate(a.finished_at, loc) }}</template><template v-if="a.recommended_level_id"> · {{ t('students.recommended', { lv: refs.level(a.recommended_level_id)?.name }) }}</template></span>
            </div>
            <template v-if="a.old_id">
              <UiChip small>{{ t('nv.dec5.old') }}</UiChip>
              <UiButton v-if="a.can_delete" size="sm" variant="ghost" icon="delete" :aria-label="t('nv.sch.del')" :title="t('nv.sch.del')" @click="oldDel = a" />
            </template>
            <UiChip v-else :tone="a.status === 'reviewed' || a.status === 'done' ? 'ok' : 'warn'" small>{{ t(`students.attempt.${a.status}`, a.status) }}</UiChip>
          </div>
        </div>
        <UiEmptyState v-else icon="tests" :title="t('students.noTests')" />
      </UiCard>
    </Transition>

    <PaymentModal :open="modal === 'pay'" :student="s" @update:open="(v) => !v && (modal = null)" @paid="afterPayment" />
    <PaymentModal :open="modal === 'package'" :student="s" mode="package" @update:open="(v) => !v && (modal = null)" @paid="afterPayment" />
    <JoinGroupModal v-model:open="joinOpen" :student="s" @done="load" />
    <TransferModal :open="modal === 'transfer'" :student="s" @update:open="(v) => !v && (modal = null)" @done="updated" />
    <FreezeModal :open="modal === 'freeze'" :student="s" @update:open="(v) => !v && (modal = null)" @done="updated" />
    <ReferenceModal v-if="s" v-model:open="refOpen" :student-id="s.id" />
    <ContractModal v-if="s" v-model:open="ctOpen" :student-id="s.id" />
    <LoginAccessModal v-if="s" v-model:open="loginOpen" :student-id="s.id" :login="s.portal_login ?? null" @done="loginDone" />
    <StudentEditModal :open="modal === 'edit'" :student="s" @update:open="(v) => !v && (modal = null)" @done="updated" />
    <LeaveDecisionModal :open="modal === 'leave'" :student="s" @update:open="(v) => !v && (modal = null)" @done="updated" />
    <GuardianModal :open="modal === 'guardian'" :student="s" @update:open="(v) => !v && (modal = null)" @done="updated" />
    <RefundModal :payment="refundOf" @close="refundOf = null" @done="afterPayment" />
    <PaymentEditModal :payment="editPay" @close="editPay = null" @done="afterPayment" />
    <GuardianModal :open="editG !== null" :student="s" :guardian="editG" @update:open="(v) => !v && (editG = null)" @done="updated" />
    <UiPrompt :open="delPay !== null" :title="t('nv.payDel.title')"
      :text="delPay ? t('nv.payDel.text', { sum: money(delPay.amount, loc), date: dmy(delPay.paid_at, loc) }) : ''"
      :confirm-label="t('nv.payDel.confirm')" danger :busy="busy" @update:open="(v) => !v && (delPay = null)" @confirm="removePayment" />
    <UiPrompt :open="delG !== null" :title="t('students.removeGuardian')" :text="t('students.removeGuardianText', { name: delG?.full_name ?? '' })"
      :confirm-label="t('students.removeGuardian')" danger :busy="busy" @update:open="(v) => !v && (delG = null)" @confirm="removeGuardian" />
    <OldTestModal v-model:open="oldTest" :student-id="s.id" :level-id="s.level_id ?? null" @saved="reloadTests" />
    <UiPrompt :open="oldDel !== null" :title="t('nv.dec5.removeOld')" :text="oldDel?.test_title ?? ''" :confirm-label="t('nv.sch.del')" danger @update:open="(v) => !v && (oldDel = null)" @confirm="removeOld" />
    <UiPrompt :open="modal === 'unfreeze'" :title="t('students.unfreeze')" :text="t('students.unfreezeText')" :confirm-label="t('students.unfreeze')" :busy="busy" @update:open="(v) => !v && (modal = null)" @confirm="unfreeze" />
    <UiPrompt :open="modal === 'archive'" :title="t('students.archive')" :text="t('students.archiveText', { name: s.full_name })" :confirm-label="t('students.archive')" danger :busy="busy" @update:open="(v) => !v && (modal = null)" @confirm="archive" />
  </template>
</template>

<style scoped>
.old-add { padding: 14px 18px 0; display: flex; justify-content: flex-end }
</style>
