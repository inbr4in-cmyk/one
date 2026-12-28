<script setup lang="ts">
import { keptRef } from '@/utils/kept'
import { useSourceLabel } from '@/composables/useSourceLabel'
import { useSourcesStore } from '@/stores/sources'
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { stageRenamed } from '@/utils/stages'
import { useRoute, useRouter } from 'vue-router'
import { UiAvatar, UiButton, UiIcon, UiInput, UiModal, UiSelect, UiSkeleton, UiTabs } from '@/components/ui'
import LevelTag from '@/components/students/LevelTag.vue'
import LeadCreateDrawer from '@/components/crm/LeadCreateDrawer.vue'
import LeadDrawer from '@/components/crm/LeadDrawer.vue'
import LostReasonModal from '@/components/crm/LostReasonModal.vue'
import CrmAnalytics from '@/components/crm/CrmAnalytics.vue'
import CrmUnderdone from '@/components/crm/CrmUnderdone.vue'
import CrmCalls from '@/components/crm/CrmCalls.vue'
import CrmTasks from '@/components/crm/CrmTasks.vue'
import { crmApi, leadTasksApi, type Board, type Lead, type LostKind, type NotLeadRow, type Pipeline, type Stage, type TaskSummary } from '@/api/crm'
import { ApiError } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useBranchStore } from '@/stores/branch'
import { useToastStore } from '@/stores/toast'
import { useRealtime } from '@/composables/useRealtime'
import { dayLabel, hm, waitLabel } from '@/utils/dates'
import type { Locale } from '@/i18n'
import { tone } from '@/utils/levels'
import { formatPhone } from '@/utils/phone'

const { t, te, locale } = useI18n()
const srcLabel = useSourceLabel()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const branch = useBranchStore()
const toast = useToastStore()

const pipelines = ref<Pipeline[]>([])
const tab = keptRef<string>('crm.tab', () => 'main')
const board = ref<Board | null>(null)
const loading = ref(true)
const q = keptRef('crm.q', () => '')
const source = keptRef('crm.source', () => '')
// opened from a source tile of the dashboard: the board of that source
if (typeof route.query.source === 'string') {
  source.value = route.query.source
  tab.value = route.query.source === 'return' ? 'return' : 'main'
}
const owner = keptRef('crm.owner', () => 0)
const waitingOnly = ref(false)
const freeOnly = ref(false)
const creating = ref(false)
const openId = ref<number | null>(Number(route.query.lead) || null)
const dragId = ref<number | null>(null)
const tasksView = ref<{ load: () => void } | null>(null)
const dropStage = ref<number | null>(null)
const lostMove = ref<{ lead: Lead; stage: Stage } | null>(null)
const busy = ref(false)
let seq = 0

const tabs = computed(() => [
  ...pipelines.value.map((p) => ({
    value: p.code,
    label: p.code === 'main' ? t('crm.tabSales') : p.code === 'return' ? t('crm.tabReturn') : p.name,
    count: p.code === tab.value ? board.value?.columns.reduce((a, c) => a + (c.stage.is_won || c.stage.is_lost || c.stage.code === 'old' || c.stage.code === 'archive' ? 0 : c.total), 0) : undefined,
  })),
  { value: 'tasks', label: t('nv.lt.title') },
  { value: 'underdone', label: t('nv.ud.title') },
  { value: 'calls', label: t('nv.calls.title') },
  { value: 'analytics', label: t('crm.tabAnalytics') },
])
const sourcesStore = useSourcesStore()
void sourcesStore.load()
const sourceOptions = computed(() => [{ value: '', label: t('crm.allSources') }, ...sourcesStore.items.map((s) => ({ value: s.code, label: s.name }))])
const owners = computed(() => {
  const m = new Map<number, string>()
  board.value?.columns.forEach((c) => c.leads.forEach((l) => l.owner_id && l.owner_name && m.set(l.owner_id, l.owner_name)))
  return [...m]
})
const ownerOptions = computed(() => [{ value: 0, label: t('crm.allOwners') }, ...owners.value.map(([id, name]) => ({ value: id, label: name }))])
const waitingCount = computed(() => board.value?.columns.reduce((a, c) => a + c.leads.filter(isWaiting).length, 0) ?? 0)
const isWaiting = (l: Lead) => l.waiting_min !== null && l.waiting_min > 30
const freeCount = computed(() => board.value?.columns.reduce((a, c) => a + c.leads.filter((l) => l.free).length, 0) ?? 0)
const visible = (leads: Lead[]) => leads.filter((l) => (!waitingOnly.value || isWaiting(l)) && (!freeOnly.value || l.free))
const stageName = (s: Stage) => (te(`crm.stage.${s.code}`) && !stageRenamed(s.code, s.name) ? t(`crm.stage.${s.code}`) : s.name)

const sum = ref<TaskSummary | null>(null)
async function loadSum() {
  sum.value = await leadTasksApi.summary(branch.filterId).catch(() => sum.value)
}
async function load() {
  if (tab.value === 'analytics' || tab.value === 'tasks' || tab.value === 'calls' || tab.value === 'underdone') return
  void loadSum()
  const my = ++seq
  loading.value = !board.value || board.value.pipeline.code !== tab.value
  try {
    const b = await crmApi.board({ pipeline: tab.value, branch_id: branch.filterId, source: source.value || undefined, owner_id: owner.value || null, q: q.value.trim() || undefined })
    if (my === seq) board.value = b
  } catch {
    /* toast */
  } finally {
    if (my === seq) loading.value = false
  }
}
let timer: ReturnType<typeof setTimeout> | undefined
watch(q, () => {
  clearTimeout(timer)
  timer = setTimeout(load, 300)
})
watch([tab, source, owner, () => branch.filterId], load)
watch(openId, (id) => {
  router.replace({ query: { ...route.query, lead: id ?? undefined } })
  const f = id ? findLead(id) : null
  if (f && f.lead.conversation_id && auth.can('inbox.view')) f.lead.unread = 0 // the chat opens inside the card and is read
})
onMounted(async () => {
  pipelines.value = await crmApi.pipelines().catch(() => [])
  load()
})
// A lead became free or somebody took it: the board follows.
useRealtime('alert', (e) => {
  if (e.kind !== 'lead') return
  clearTimeout(timer)
  timer = setTimeout(load, 800)
})
// New DMs create leads and move "waiting" timers.
useRealtime('inbox.message', () => {
  clearTimeout(timer)
  timer = setTimeout(load, 800)
})

/* ---------- drag & drop: optimistic, rolled back on error ---------- */
function findLead(id: number) {
  for (const c of board.value?.columns ?? []) {
    const i = c.leads.findIndex((l) => l.id === id)
    if (i >= 0) return { col: c, i, lead: c.leads[i]! }
  }
  return null
}
function onDragStart(e: DragEvent, l: Lead) {
  dragId.value = l.id
  e.dataTransfer?.setData('text/plain', String(l.id))
  if (e.dataTransfer) e.dataTransfer.effectAllowed = 'move'
}
function onDragEnd() {
  dragId.value = dropStage.value = null
}
/** Owner's rule: «Записан на пробный», «Пришёл на пробный», «Оплатил» and «Отказ» are set only inside the lead card. */
function canDrop(s: Stage) {
  if (s.code === 'archive') return auth.can('crm.edit')
  return !['trial_booked', 'trial_done', 'paid'].includes(s.code) && !s.is_won && !s.is_lost
}
function onDrop(s: Stage) {
  const id = dragId.value
  dropStage.value = dragId.value = null
  if (id === null) return
  const found = findLead(id)
  if (!found) return
  if (s.code === 'archive' || found.lead.archived_at) return void toArchive(found.lead, s)
  if (found.lead.stage_id === s.id) return
  if (!canDrop(s)) return toast.error(t('nv.cardOnly', { stage: s.name }))
  if (s.is_lost) {
    lostMove.value = { lead: found.lead, stage: s }
    return
  }
  move(found.lead, s, null)
}

async function move(lead: Lead, s: Stage, reason: { kind: LostKind; note: string } | null) {
  const b = board.value
  const from = findLead(lead.id)
  const to = b?.columns.find((c) => c.stage.id === s.id)
  if (!b || !from || !to) return
  // Optimistic: move the card now
  from.col.leads.splice(from.i, 1)
  from.col.total--
  const moved = { ...lead, stage_id: s.id, waiting_min: null }
  to.leads.unshift(moved)
  to.total++
  try {
    const fresh = await crmApi.stage(lead.id, s.id, reason, true)
    const i = to.leads.findIndex((l) => l.id === lead.id)
    if (i >= 0) to.leads[i] = fresh
  } catch (e) {
    // Roll back
    const i = to.leads.findIndex((l) => l.id === lead.id)
    if (i >= 0) to.leads.splice(i, 1)
    to.total--
    from.col.leads.splice(from.i, 0, lead)
    from.col.total++
    toast.error(e instanceof ApiError && e.detail ? e.detail : t('crm.moveFailed'))
  }
}
/** Into «Архив», or out of it onto a stage (owner, 15.12.2026) */
async function toArchive(lead: Lead, s: Stage) {
  if (s.code === 'archive' && lead.archived_at) return
  if (s.code !== 'archive' && !canDrop(s)) return toast.error(t('nv.cardOnly', { stage: s.name }))
  try {
    if (s.code === 'archive') {
      await crmApi.archive(lead.id)
      toast.ok(t('crm.archived'))
    } else {
      await crmApi.restore(lead.id, s.id)
      toast.ok(t('nv.crmx.restored'))
    }
  } catch (e) {
    toast.error(e instanceof ApiError && e.detail ? e.detail : t('crm.moveFailed'))
  }
  void load()
}
const staffOpen = ref(false)
const staffRows = ref<NotLeadRow[] | null>(null)
async function openStaff() {
  staffOpen.value = true
  staffRows.value = await crmApi.notLeads().catch(() => [])
}
async function removeStaff(id: number) {
  try {
    await crmApi.deleteNotLead(id)
    staffRows.value = (staffRows.value ?? []).filter((x) => x.id !== id)
  } catch {
    toast.error(t('errors.generic'))
  }
}

async function confirmLost(kind: LostKind, note: string) {
  const m = lostMove.value
  if (!m) return
  lostMove.value = null
  await move(m.lead, m.stage, { kind, note })
}

function onChanged(l: Lead) {
  tasksView.value?.load()
  const found = findLead(l.id)
  if (found && found.lead.stage_id === l.stage_id && !found.lead.archived_at === !l.archived_at) found.col.leads[found.i] = l
  else load()
}
function onRemoved(id: number) {
  const found = findLead(id)
  if (found) {
    found.col.leads.splice(found.i, 1)
    found.col.total--
  }
}
const SRC: Record<string, { cls: string; icon: string }> = {
  instagram: { cls: 'ig', icon: 'ig' }, whatsapp: { cls: 'wa', icon: 'wa' }, qr: { cls: 'qr', icon: 'qr' }, site: { cls: 'web', icon: 'globe' },
  referral: { cls: 'ref', icon: 'ref' }, sales: { cls: 'call', icon: 'phone' }, return: { cls: 'call', icon: 'lead-return' }, walk_in: { cls: 'call', icon: 'user' }, call: { cls: 'call', icon: 'phone' },
}
const units = computed(() => ({ m: t('time.min'), h: t('time.h'), d: t('time.d') }))
function onCardKey(e: KeyboardEvent, l: Lead) {
  if (e.key === 'Enter' || e.key === ' ') {
    e.preventDefault()
    openId.value = l.id
  }
}
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('crm.title') }}</h1><p>{{ t('crm.subtitle') }}</p></div>
    <span class="sp" />
    <UiButton v-if="auth.can('crm.create')" variant="primary" icon="plus" @click="creating = true">{{ t('crm.newLead') }}</UiButton>
  </div>
  <UiTabs v-model="tab" :items="tabs" :label="t('crm.title')" />

  <CrmAnalytics v-if="tab === 'analytics'" />
  <CrmUnderdone v-else-if="tab === 'underdone'" @open="(id) => (openId = id)" />
  <CrmCalls v-else-if="tab === 'calls'" @open="(id) => (openId = id)" />
  <CrmTasks v-else-if="tab === 'tasks'" ref="tasksView" @open="(id) => (openId = id)" />
  <template v-else>
    <div class="toolbar">
      <UiInput v-model="q" type="search" icon="search" :placeholder="t('crm.searchPh')" class="tb-search" />
      <UiSelect v-model="source" :options="sourceOptions" :label="t('crm.sourceLabel')" />
      <UiSelect v-if="owners.length > 1" v-model="owner" :options="ownerOptions" :label="t('crm.owner')" />
      <button v-if="waitingCount || waitingOnly" type="button" class="tgl danger" :aria-pressed="waitingOnly" @click="waitingOnly = !waitingOnly">
        <UiIcon name="clock" :size="16" />{{ t('crm.waiting', { n: waitingCount }) }}
      </button>
      <button v-if="freeCount || freeOnly" type="button" class="tgl danger" :aria-pressed="freeOnly" @click="freeOnly = !freeOnly">
        <UiIcon name="zap" :size="16" />{{ t('nv.lw.freeN', { n: freeCount }) }}
      </button>
    </div>

    <div v-if="sum && tab === 'main'" class="crm-sum" data-testid="crm-sum">
      <button type="button" @click="tab = 'tasks'"><span>{{ t('nv.cs.today') }}</span><b>{{ sum.today }}</b></button>
      <button type="button" @click="tab = 'tasks'"><span>{{ t('nv.cs.noTask') }}</span><b :class="{ warn: sum.no_task }">{{ sum.no_task }}</b></button>
      <button type="button" @click="tab = 'tasks'"><span>{{ t('nv.cs.overdue') }}</span><b :class="{ red: sum.overdue }">{{ sum.overdue }}</b></button>
      <div><span>{{ t('nv.cs.fresh') }}</span><b>{{ sum.new_today }} / {{ sum.new_yesterday }}</b></div>
    </div>

    <div class="scroll-x scroll-top">
      <div v-if="loading" class="kanban"><div v-for="i in 5" :key="i" class="col"><UiSkeleton :lines="5" /></div></div>
      <div v-else-if="board" class="kanban">
        <section
          v-for="c in board.columns" :key="c.stage.id" class="col"
          :class="{ drop: dropStage === c.stage.id && canDrop(c.stage), nodrop: dropStage === c.stage.id && !canDrop(c.stage) }"
          :aria-label="stageName(c.stage)"
          @dragover.prevent="dropStage = c.stage.id" @dragleave="dropStage === c.stage.id && (dropStage = null)" @drop.prevent="onDrop(c.stage)"
        >
          <div class="col-h">
            <span class="st" :style="{ background: tone(c.stage.color) }" /><b>{{ stageName(c.stage) }}</b><span class="c">{{ c.total }}</span><span class="sp" />
            <UiIcon v-if="!canDrop(c.stage)" name="lock" :size="14" class="muted" :title="t('crm.trialDoneAuto')" />
            <button v-if="c.stage.code === 'archive' && auth.can('crm.edit')" type="button" class="linkbtn" data-testid="crm-staff-list" @click="openStaff">{{ t('nv.crmx.staffList') }}</button>
          </div>
          <p v-if="c.stage.hint" class="col-hint">{{ c.stage.hint }}</p>
          <TransitionGroup name="fade" tag="div" class="col-b">
            <article
              v-for="l in visible(c.leads)" :key="l.id" class="lead" :class="{ arch: !!l.archived_at, hot: isWaiting(l), dragging: dragId === l.id, star: l.is_hot, unans: l.unanswered || isWaiting(l), free: l.free, newmsg: (l.unread ?? 0) > 0 }"
              :draggable="auth.can('crm.edit')" tabindex="0" role="button" :aria-label="l.full_name"
              @dragstart="onDragStart($event, l)" @dragend="onDragEnd" @click="openId = l.id" @keydown="onCardKey($event, l)"
            >
              <div class="r1">
                <span class="srcico" :class="SRC[l.source]?.cls" :title="srcLabel(l.source)"><svg><use :href="`#i-${SRC[l.source]?.icon ?? 'user'}`" /></svg></span>
                <b>{{ l.full_name }}</b>
                <span v-if="(l.unread ?? 0) > 0" class="newbadge" :title="t('nv.crmx.newMsg')">{{ l.unread }}</span>
                <UiAvatar v-if="l.owner_name" :name="l.owner_name" size="sm" :title="l.owner_name" />
                <span v-else class="chip red xs" :title="t('crm.unassigned')"><span class="chip-t">{{ t('crm.unassigned') }}</span></span>
              </div>
              <div class="meta">
                <template v-if="l.lost_kind || l.lost_reason">{{ t('crm.reason', { r: [l.lost_kind ? t(`crm.lostKind.${l.lost_kind}`) : '', l.lost_reason].filter(Boolean).join('. ') }) }}</template>
                <template v-else-if="l.trial_at">{{ t('crm.trialAt', { when: `${dayLabel(l.trial_at, locale as Locale, { day: 'numeric', month: 'short' })}, ${hm(l.trial_at, locale as Locale)}` }) }}<template v-if="l.trial_teacher"> · {{ l.trial_teacher }}</template></template>
                <template v-else-if="l.phone">{{ formatPhone(l.phone) }}</template>
                <template v-else-if="l.age">{{ t('students.age', { n: l.age }) }}</template>
              </div>
              <div v-if="l.free" class="freeline"><UiIcon name="zap" :size="14" />{{ t('nv.lw.free') }}</div>
              <div v-if="l.last_note" class="lnote" :title="l.last_note">{{ l.last_note }}</div>
              <div v-if="l.task" class="ltask" :class="{ bad: l.task.overdue }"><UiIcon name="task" :size="14" /><span>{{ l.task.title }}</span><b v-if="l.task.due_at">{{ dayLabel(l.task.due_at, locale as Locale, { day: 'numeric', month: 'short' }) }}, {{ hm(l.task.due_at, locale as Locale) }}</b></div>
              <div v-else-if="l.needs_task" class="ltask bad"><UiIcon name="task" :size="14" /><span>{{ t('nv.lt.none') }}</span></div>
              <div class="r3">
                <LevelTag v-if="l.level_id" :id="l.level_id" /><span v-else class="muted" style="font-size: 12px">{{ t('crm.noLevel') }}</span>
                <span class="sp" />
                <UiIcon v-if="l.is_hot" name="zap" :size="14" class="redc" />
                <span v-if="l.waiting_min !== null" class="wait" :class="{ bad: isWaiting(l) }"><UiIcon name="clock" :size="16" />{{ isWaiting(l) ? `${waitLabel(l.waiting_min, units)} ${t('crm.noReply')}` : waitLabel(l.waiting_min, units) }}</span>
                <span v-else-if="l.unanswered" class="wait bad">{{ t('crm.noReply') }}</span>
                <span v-else-if="l.stale" class="wait bad">{{ t('crm.stale') }}</span>
              </div>
            </article>
          </TransitionGroup>
          <p v-if="!visible(c.leads).length" class="col-empty">{{ t('crm.emptyCol') }}</p>
          <p v-if="c.total > c.leads.length" class="col-empty">{{ t('crm.more', { n: c.total - c.leads.length }) }}</p>
        </section>
      </div>
    </div>
  </template>

  <LeadCreateDrawer v-model:open="creating" @created="(l) => { load(); openId = l.id }" />
  <LeadDrawer :lead-id="openId" :pipelines="pipelines" @close="openId = null" @changed="onChanged" @removed="onRemoved" />
  <UiModal v-model:open="staffOpen" :title="t('nv.crmx.staffList')">
    <p class="muted" style="margin: 0 0 8px">{{ t('nv.crmx.staffHint') }}</p>
    <p v-if="staffRows && !staffRows.length" class="muted m0">{{ t('nv.crmx.staffEmpty') }}</p>
    <div v-for="x in staffRows ?? []" :key="x.id" class="list-row">
      <div class="grow"><b>{{ x.name ?? '—' }}</b><span>{{ [x.phone ? formatPhone(x.phone) : '', x.username ? `@${x.username}` : '', x.by].filter(Boolean).join(' · ') }}</span></div>
      <UiButton size="sm" variant="ghost" danger @click="removeStaff(x.id)">{{ t('nv.crmx.staffRemove') }}</UiButton>
    </div>
  </UiModal>
  <LostReasonModal :open="lostMove !== null" :confirm-label="t('crm.markLost')" :busy="busy" @update:open="(v) => !v && (lostMove = null)" @confirm="confirmLost" />
</template>

<style scoped>
.ltask { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); margin: 0 0 8px; min-width: 0 }
.ltask span { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
.ltask b { font-weight: 600; white-space: nowrap }
.ltask.bad { color: var(--red-ink); font-weight: 600 }
.lead.arch { opacity: .75 }
.lead.newmsg { border-color: var(--red); animation: newmsg 1.2s ease-in-out infinite }
.newbadge { min-width: 20px; height: 20px; padding: 0 6px; border-radius: 10px; background: var(--red); color: #fff; font-size: 12px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center }
@keyframes newmsg { 0%, 100% { box-shadow: 0 0 0 0 rgba(220, 38, 38, .45) } 50% { box-shadow: 0 0 0 5px rgba(220, 38, 38, .12); background: #fff5f5 } }
@media (prefers-reduced-motion: reduce) { .lead.newmsg { animation: none; background: #fff5f5 } }
.linkbtn { background: none; border: 0; padding: 0; color: var(--navy, #1f3a8a); font-size: 12px; cursor: pointer }
</style>
