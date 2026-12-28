<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { UiButton, UiCard, UiCheck, UiChip, UiEmptyState, UiInput, UiSegmented, UiSelect, UiSkeleton, UiTextarea } from '@/components/ui'
import { birthdaysApi, type BdCase, type BdCfg, type BdKind, type BdRecipient, type BdUpcoming } from '@/api/birthdays'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { addDays, dmy, isoDate, schoolNow } from '@/utils/dates'
import { formatPhone } from '@/utils/phone'
import type { Locale } from '@/i18n'

/** «Поздравления» (owner's ТЗ 26.12.2026): the manager sends each ready text in WhatsApp himself and marks it. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const route = useRoute()
const refs = useRefsStore()
const toast = useToastStore()
const tab = ref<'today' | 'upcoming' | 'missing' | 'log' | 'settings'>('today')
const cases = ref<BdCase[] | null>(null)
const fails = ref<string[]>([])
const upcoming = ref<BdUpcoming[] | null>(null)
const missing = ref<{ total: number; items: { id: number; name: string; branch_id: number | null }[] } | null>(null)
const cfg = ref<BdCfg | null>(null)
const defaults = ref<Record<BdKind, { ru: string; kk: string }> | null>(null)
const canEdit = ref(false)
const lang = reactive<Record<string, 'ru' | 'kk'>>({})
const failOf = reactive<Record<string, string>>({})
const log = reactive({ from: isoDate(addDays(schoolNow(), -30)), to: isoDate(schoolNow()) })
const KINDS: BdKind[] = ['student', 'parent', 'gift_adult', 'gift_parent']

const tabs = computed(() => [
  { value: 'today', label: t('nv.bd.today') },
  ...(upcoming.value ? [{ value: 'upcoming', label: t('nv.bd.upcoming') }] : []),
  ...(missing.value ? [{ value: 'missing', label: t('nv.bd.missing', { n: missing.value.total }) }] : []),
  { value: 'log', label: t('nv.bd.log') },
  ...(cfg.value ? [{ value: 'settings', label: t('nv.bd.settings') }] : []),
])
const failOpts = computed(() => fails.value.map((f) => ({ value: f, label: f })))

async function loadCases() {
  cases.value = null
  try {
    const c = Number(route.query.case) || undefined
    const r = tab.value === 'log' ? await birthdaysApi.list({ date_from: log.from, date_to: log.to }) : await birthdaysApi.list(c ? { case: c } : {})
    cases.value = r.items
    fails.value = r.fails
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
    cases.value = []
  }
}
onMounted(async () => {
  void loadCases()
  birthdaysApi.upcoming().then((r) => (upcoming.value = r.items), () => {})
  birthdaysApi.missing().then((r) => (missing.value = r), () => {})
  birthdaysApi.settings().then((r) => { cfg.value = r.settings; defaults.value = r.defaults; canEdit.value = r.can_edit }, () => {})
})
watch(tab, (v) => { if (v === 'today' || v === 'log') void loadCases() })
watch(() => route.query.case, () => { tab.value = 'today'; void loadCases() })

function digits(p: string) {
  let d = p.replace(/\D/g, '')
  if (d.length === 11 && d.startsWith('8')) d = '7' + d.slice(1)
  if (d.length === 10) d = '7' + d
  return d
}
const textOf = (c: BdCase, r: BdRecipient) => r.texts[lang[`${c.id}:${r.key}`] ?? r.lang]
const waLink = (c: BdCase, r: BdRecipient) => `https://wa.me/${digits(r.phone)}?text=${encodeURIComponent(textOf(c, r))}`
async function copy(c: BdCase, r: BdRecipient) {
  try {
    await navigator.clipboard.writeText(textOf(c, r))
    toast.ok(t('nv.bd.copied'))
  } catch {
    toast.error(t('errors.generic'))
  }
}
async function mark(c: BdCase, r: BdRecipient, sent: boolean) {
  const fail = failOf[`${c.id}:${r.key}`]
  if (!sent && !fail) return toast.error(t('nv.bd.pickReason'))
  try {
    const n = await birthdaysApi.mark(c.id, { key: r.key, sent, fail: sent ? null : fail })
    cases.value = (cases.value ?? []).map((x) => (x.id === n.id ? n : x))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
function toggleBranch(id: number) {
  if (!cfg.value) return
  const s = new Set(cfg.value.branch_ids)
  if (s.has(id)) s.delete(id)
  else s.add(id)
  cfg.value.branch_ids = [...s]
}
const txt = (k: string, lg: 'ru' | 'kk') => cfg.value?.texts[k]?.[lg] ?? ''
function setTxt(k: string, lg: 'ru' | 'kk', v: string) {
  if (!cfg.value) return
  cfg.value.texts = { ...cfg.value.texts, [k]: { ...cfg.value.texts[k], [lg]: v } }
}
async function save() {
  if (!cfg.value) return
  try {
    cfg.value = (await birthdaysApi.save(cfg.value)).settings
    toast.ok(t('common.saved'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
async function test(kind: BdKind, lg: 'ru' | 'kk') {
  try {
    await birthdaysApi.test({ kind, lang: lg, late: false })
    toast.ok(t('nv.bd.testSent'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
</script>

<template>
  <div class="ph"><div><h1>{{ t('nav.birthdays') }}</h1></div></div>
  <UiSegmented v-model="tab" :options="tabs" style="margin-bottom: 16px" />

  <template v-if="tab === 'today' || tab === 'log'">
    <div v-if="tab === 'log'" class="row" style="margin-bottom: 12px">
      <UiInput v-model="log.from" type="date" :label="t('nv.bd.from')" size="sm" />
      <UiInput v-model="log.to" type="date" :label="t('nv.bd.to')" size="sm" />
      <UiButton size="sm" @click="loadCases">{{ t('nv.bd.show') }}</UiButton>
    </div>
    <div v-if="!cases" class="card card-pad"><UiSkeleton :lines="6" /></div>
    <UiCard v-else-if="!cases.length"><UiEmptyState icon="gift" :title="t('nv.bd.none')" /></UiCard>
    <div v-else class="stack" data-testid="bd-cases">
      <div v-for="c in cases" :key="c.id" class="card card-pad">
        <div class="bd-h">
          <RouterLink :to="c.kind === 'student' ? `/students/${c.ref_id}` : { path: '/crm', query: { lead: String(c.ref_id) } }"><b>{{ c.name }}</b></RouterLink>
          <UiChip small>{{ t(`nv.bd.g.${c.group}`) }}</UiChip>
          <span class="muted">{{ dmy(c.day, loc) }}<template v-if="c.branch"> · {{ c.branch }}</template><template v-if="c.assignee"> · {{ c.assignee }}</template></span>
          <UiChip v-if="c.late" tone="warn" small>{{ t('nv.bd.late') }}</UiChip>
          <UiChip :tone="c.status === 'done' ? 'ok' : 'info'" small>{{ t(`nv.bd.s.${c.status}`) }}</UiChip>
          <UiChip v-if="c.discount_until" tone="ok" small>{{ t('nv.bd.gift', { d: dmy(c.discount_until, loc) }) }}</UiChip>
          <span v-if="c.chats.some((x) => x.status === 'sent')" class="muted">· {{ t('nv.bd.inChat', { n: c.chats.filter((x) => x.status === 'sent').length }) }}</span>
        </div>
        <p v-if="!c.recipients.length" class="warnc m0" style="margin-top: 8px">{{ t('nv.bd.noPhone') }}</p>
        <div v-for="r in c.recipients" :key="r.key" class="bd-r">
          <div class="bd-who">
            <b>{{ r.name }}</b> <span class="muted">· {{ t(`nv.bd.w.${r.who}`) }} · {{ formatPhone(r.phone) }}</span>
            <UiSegmented :model-value="lang[`${c.id}:${r.key}`] ?? r.lang" size="sm" :options="[{ value: 'ru', label: 'RU' }, { value: 'kk', label: 'KK' }]" style="margin-left: auto" @update:model-value="(v) => (lang[`${c.id}:${r.key}`] = v as 'ru' | 'kk')" />
          </div>
          <p class="bd-text">{{ textOf(c, r) }}</p>
          <div v-if="r.sent_at" class="okc">✓ {{ t('nv.bd.sent') }}</div>
          <div v-else-if="r.fail" class="redc">✕ {{ r.fail }}</div>
          <div v-else class="row">
            <UiButton size="sm" variant="primary" icon="whatsapp" :href="waLink(c, r)" target="_blank" rel="noopener">{{ t('nv.bd.openWa') }}</UiButton>
            <UiButton size="sm" variant="ghost" icon="clip" @click="copy(c, r)">{{ t('nv.bd.copy') }}</UiButton>
            <UiButton size="sm" icon="check" :data-testid="`bd-sent-${c.id}-${r.key}`" @click="mark(c, r, true)">{{ t('nv.bd.markSent') }}</UiButton>
            <UiSelect :model-value="failOf[`${c.id}:${r.key}`] ?? ''" :options="failOpts" :placeholder="t('nv.bd.reason')" size="sm" @update:model-value="(v) => (failOf[`${c.id}:${r.key}`] = String(v))" />
            <UiButton size="sm" variant="ghost" @click="mark(c, r, false)">{{ t('nv.bd.markFail') }}</UiButton>
          </div>
        </div>
      </div>
    </div>
  </template>

  <UiCard v-else-if="tab === 'upcoming'" flush>
    <UiEmptyState v-if="!upcoming?.length" icon="gift" :title="t('nv.bd.none')" />
    <table v-else class="tbl">
      <thead><tr><th>{{ t('nv.bd.day') }}</th><th>{{ t('nv.bd.name') }}</th><th>{{ t('nv.bd.group') }}</th><th class="r">{{ t('nv.bd.age') }}</th></tr></thead>
      <tbody>
        <tr v-for="u in upcoming" :key="`${u.kind}${u.id}`">
          <td>{{ dmy(u.day, loc) }}</td>
          <td><RouterLink :to="u.kind === 'student' ? `/students/${u.id}` : { path: '/crm', query: { lead: String(u.id) } }">{{ u.name }}</RouterLink></td>
          <td>{{ t(`nv.bd.g.${u.group}`) }}</td>
          <td class="r num">{{ u.age ?? '—' }}</td>
        </tr>
      </tbody>
    </table>
  </UiCard>

  <UiCard v-else-if="tab === 'missing'" flush>
    <UiEmptyState v-if="!missing?.items.length" icon="gift" :title="t('nv.bd.none')" />
    <table v-else class="tbl">
      <thead><tr><th>{{ t('nv.bd.name') }}</th><th>{{ t('nv.splan.branch') }}</th></tr></thead>
      <tbody>
        <tr v-for="m in missing.items" :key="m.id">
          <td><RouterLink :to="`/students/${m.id}`">{{ m.name }}</RouterLink></td>
          <td>{{ m.branch_id ? refs.branchName(m.branch_id) : '—' }}</td>
        </tr>
      </tbody>
    </table>
  </UiCard>

  <div v-else-if="tab === 'settings' && cfg" class="card card-pad stack" data-testid="bd-cfg">
    <UiCheck v-model="cfg.enabled" :disabled="!canEdit" :label="t('nv.bd.enabled')" />
    <div class="row">
      <UiCheck v-for="b in refs.branches" :key="b.id" :model-value="!cfg.branch_ids.length || cfg.branch_ids.includes(b.id)" :disabled="!canEdit" :label="b.name" @update:model-value="toggleBranch(b.id)" />
    </div>
    <div class="row">
      <UiCheck v-model="cfg.chats_current" :disabled="!canEdit" :label="t('nv.bd.chats')" />
      <UiCheck v-model="cfg.task_current" :disabled="!canEdit" :label="t('nv.bd.taskCurrent')" />
      <UiCheck v-model="cfg.task_former" :disabled="!canEdit" :label="t('nv.bd.taskFormer')" />
      <UiCheck v-model="cfg.task_lead" :disabled="!canEdit" :label="t('nv.bd.taskLead')" />
    </div>
    <div class="row">
      <UiInput v-model="cfg.chat_time" type="time" :label="t('nv.bd.chatTime')" size="sm" :disabled="!canEdit" />
      <UiInput v-model="cfg.task_time" type="time" :label="t('nv.bd.taskTime')" size="sm" :disabled="!canEdit" />
      <UiInput v-model="cfg.due_time" type="time" :label="t('nv.bd.dueTime')" size="sm" :disabled="!canEdit" />
      <UiInput :model-value="String(cfg.discount_pct)" type="number" :min="0" :max="100" :label="t('nv.bd.pct')" size="sm" :disabled="!canEdit" @update:model-value="(x: string) => (cfg!.discount_pct = Number(x) || 0)" />
      <UiInput :model-value="String(cfg.discount_days)" type="number" :min="1" :max="60" :label="t('nv.bd.days')" size="sm" :disabled="!canEdit" @update:model-value="(x: string) => (cfg!.discount_days = Number(x) || 14)" />
    </div>
    <template v-for="k in KINDS" :key="k">
      <h4 class="sec-h">{{ t(`nv.bd.k.${k}`) }}</h4>
      <div class="grid2">
        <div v-for="lg in (['ru', 'kk'] as const)" :key="lg">
          <UiTextarea :model-value="txt(k, lg)" :label="lg.toUpperCase()" :placeholder="defaults?.[k]?.[lg]" :rows="3" :maxlength="1000" :disabled="!canEdit" @update:model-value="(x: string) => setTxt(k, lg, x)" />
          <UiButton v-if="canEdit" size="sm" variant="ghost" @click="test(k, lg)">{{ t('nv.bd.test') }}</UiButton>
        </div>
      </div>
    </template>
    <div v-if="canEdit"><UiButton data-testid="bd-save" @click="save">{{ t('common.save') }}</UiButton></div>
  </div>
</template>

<style scoped>
.row { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; }
.bd-h { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.bd-r { border-top: 1px solid var(--line); margin-top: 12px; padding-top: 12px; }
.bd-who { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.bd-text { white-space: pre-wrap; background: var(--bg-soft, #f5f7fb); border-radius: 8px; padding: 8px 10px; margin: 8px 0; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
@media (max-width: 720px) { .grid2 { grid-template-columns: 1fr; } }
</style>
