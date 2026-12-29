<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiCheck, UiEmptyState, UiInput, UiSelect, UiSkeleton, UiTabs } from '@/components/ui'
import { targetApi, type TrFilter, type TrReport, type TrRow, type TrScreen, type TrSettings } from '@/api/ads'
import { useToastStore } from '@/stores/toast'
import type { Locale } from '@/i18n'
import { dmy, isoDate, schoolNow } from '@/utils/dates'

const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const now = schoolNow()

const screen = ref<TrScreen>('summary')
const months = computed(() => {
  const out: { value: string; label: string }[] = []
  for (let i = 2; i >= -12; i--) {
    const d = new Date(now.getFullYear(), now.getMonth() + i, 1)
    out.push({ value: isoDate(d).slice(0, 7), label: d.toLocaleDateString(loc.value === 'kk' ? 'kk-KZ' : 'ru-RU', { month: 'long', year: 'numeric' }) })
  }
  return [...out, { value: '', label: t('nv.adr.range') }]
})
const f = reactive({ month: isoDate(now).slice(0, 7), from: isoDate(new Date(now.getFullYear(), now.getMonth(), 1)), to: isoDate(now), branch: 0, campaign: '' })
const filter = computed<TrFilter>(() => ({
  ...(f.month ? { month: f.month } : { date_from: f.from, date_to: f.to }),
  branch_id: f.branch || null,
  campaign_id: f.campaign || null,
}))

const data = ref<TrReport | null>(null)
const cfg = ref<TrSettings | null>(null)
const loading = ref(true)
const me = computed(() => data.value?.me ?? cfg.value?.me ?? { full: false, edit: false, settings: false })
const tabs = computed(() => [
  { value: 'summary' as TrScreen, label: t('nv.adr.summary') },
  ...(me.value.full ? [{ value: 'days' as TrScreen, label: t('nv.adr.days') }] : []),
  { value: 'campaigns' as TrScreen, label: t('nv.adr.campaigns') },
  ...(me.value.full ? [{ value: 'settings' as TrScreen, label: t('nv.adr.settings') }] : []),
])

async function load() {
  loading.value = true
  try {
    if (screen.value === 'settings') {
      cfg.value = await targetApi.settings()
      form.budget = String(cfg.value.budget_usd)
      form.unq = Object.fromEntries(cfg.value.kinds.map((k) => [k.code, cfg.value!.unqualified.includes(k.code)]))
    } else {
      data.value = await targetApi.report(screen.value, filter.value)
    }
  } catch {
    if (screen.value !== 'settings') data.value = null
  } finally {
    loading.value = false
  }
}
watch([screen, filter], load, { deep: true })
onMounted(load)

const dl = ref(false)
async function download() {
  if (screen.value === 'settings') return
  dl.value = true
  try {
    await targetApi.download(screen.value, filter.value)
  } finally {
    dl.value = false
  }
}

const branchOpts = computed(() => [{ value: 0, label: t('nv.adr.allBranches') }, ...(data.value?.branches ?? cfg.value?.branches ?? []).map((b) => ({ value: b.id, label: b.name }))])
const campOpts = computed(() => [{ value: '', label: t('nv.adr.allCampaigns') }, ...(data.value?.campaign_list ?? []).map((c) => ({ value: c.id, label: c.name }))])

const num = (n: number | null | undefined, d = 0) => (n == null ? '—' : n.toLocaleString('ru-RU', { minimumFractionDigits: d, maximumFractionDigits: d }))
const pct = (n: number | null | undefined) => (n == null ? '—' : `${n}%`)

type Col = { key: keyof TrRow; label: string; fmt?: (r: TrRow) => string; red?: (r: TrRow) => boolean }
const metricCols = computed<Col[]>(() => [
  { key: 'spend_usd', label: t('nv.adr.spendUsd'), fmt: (r) => num(r.spend_usd, 2) },
  { key: 'spend', label: t('nv.adr.spendKzt'), fmt: (r) => num(r.spend) },
  { key: 'impressions', label: t('nv.adr.impressions'), fmt: (r) => num(r.impressions) },
  { key: 'clicks', label: t('nv.adr.clicks'), fmt: (r) => num(r.clicks) },
  { key: 'ctr', label: t('nv.adr.ctr'), fmt: (r) => num(r.ctr, 2) },
  { key: 'results', label: t('nv.adr.results'), fmt: (r) => num(r.results) },
  { key: 'leads', label: t('nv.adr.leads'), fmt: (r) => num(r.leads) },
  { key: 'targeted', label: t('nv.adr.targeted'), fmt: (r) => num(r.targeted) },
  { key: 'booked', label: t('nv.adr.booked'), fmt: (r) => num(r.booked) },
  { key: 'visited', label: t('nv.adr.visited'), fmt: (r) => num(r.visited) },
  { key: 'paid', label: t('nv.adr.paid'), fmt: (r) => num(r.paid) },
  { key: 'revenue', label: t('nv.adr.revenue'), fmt: (r) => num(r.revenue) },
  { key: 'cpl', label: t('nv.adr.cpl'), fmt: (r) => num(r.cpl) },
  { key: 'cpl_target', label: t('nv.adr.cplT'), fmt: (r) => num(r.cpl_target) },
  { key: 'target_share', label: t('nv.adr.share'), fmt: (r) => pct(r.target_share) },
  { key: 'booked_conv', label: t('nv.adr.conv'), fmt: (r) => pct(r.booked_conv) },
  { key: 'cac', label: t('nv.adr.cac'), fmt: (r) => num(r.cac) },
  { key: 'roas', label: t('nv.adr.roas'), fmt: (r) => num(r.roas, 2) },
  { key: 'mismatch', label: t('nv.adr.mismatch'), fmt: (r) => num(r.mismatch), red: (r) => r.mismatch_red },
])
const planKeys = [['leads', 'leads'], ['trial_booked', 'booked'], ['trial_visited', 'visited'], ['sales', 'sales']] as const

// Day comments and the targetologist's campaign fields: saved when the field is left
async function saveNote(r: TrRow, e: Event) {
  const text = (e.target as HTMLInputElement).value
  if ((r.note ?? '') === text.trim()) return
  const res = await targetApi.note({ day: r.day!, branch_id: r.branch_id ?? null, campaign_id: r.campaign_id ?? null, text })
  r.note = res.text
  toast.ok(t('common.saved'))
}
async function saveCamp(r: { campaign_id?: string | null; id?: string }, key: 'code' | 'goal' | 'creative' | 'budget' | 'decision', e: Event) {
  const id = r.campaign_id ?? r.id
  if (!id) return
  const raw = (e.target as HTMLInputElement).value.trim()
  const value = key === 'budget' ? (raw ? Number(raw.replace(/\s/g, '')) : null) : raw || null
  const cur = (r as Record<string, unknown>)[key] ?? null
  if (cur === value) return
  try {
    await targetApi.campaign(id, { [key]: value })
    ;(r as Record<string, unknown>)[key] = value
    toast.ok(t('common.saved'))
  } catch {
    (e.target as HTMLInputElement).value = cur == null ? '' : String(cur)
  }
}
async function setBranch(c: TrSettings['campaigns'][number], id: number) {
  await targetApi.campaign(c.id, { branch_id: id || null })
  toast.ok(t('common.saved'))
  await load()
}

const form = reactive<{ budget: string; unq: Record<string, boolean> }>({ budget: '', unq: {} })
const saving = ref(false)
async function saveSettings() {
  saving.value = true
  try {
    cfg.value = await targetApi.saveSettings({ budget_usd: Number(form.budget.replace(/\s/g, '').replace(',', '.')) || 0, unqualified: Object.keys(form.unq).filter((k) => form.unq[k]) })
    toast.ok(t('common.saved'))
  } finally {
    saving.value = false
  }
}
const unassigned = computed(() => (cfg.value?.campaigns ?? []).filter((c) => !c.branch_id))
const branchPick = computed(() => [{ value: 0, label: t('nv.adr.unassigned') }, ...(cfg.value?.branches ?? []).map((b) => ({ value: b.id, label: b.name }))])
</script>

<template>
  <div class="toolbar adr-bar">
    <UiTabs v-model="screen" :items="tabs" :label="t('nv.adr.tabTarget')" />
  </div>
  <div v-if="screen !== 'settings'" class="toolbar">
    <UiSelect v-model="f.month" :options="months" :label="t('nv.adr.month')" />
    <template v-if="!f.month">
      <UiInput v-model="f.from" type="date" :max="f.to" class="tb-date" :aria-label="t('payments.from')" />
      <span class="muted">—</span>
      <UiInput v-model="f.to" type="date" :min="f.from" class="tb-date" :aria-label="t('payments.to')" />
    </template>
    <UiSelect v-if="branchOpts.length > 2" v-model="f.branch" :options="branchOpts" :label="t('nv.adr.branch')" />
    <UiSelect v-model="f.campaign" :options="campOpts" :label="t('nv.adr.campaign')" />
    <UiButton icon="download" variant="ghost" :loading="dl" data-testid="adr-download" @click="download">{{ t('nv.adr.download') }}</UiButton>
  </div>

  <div v-if="loading && !data && !cfg" class="card" style="padding: 18px"><UiSkeleton :lines="6" /></div>

  <!-- Настройки -->
  <template v-else-if="screen === 'settings'">
    <template v-if="cfg">
      <div class="grid adr-two" style="margin-bottom: 16px">
        <UiCard :title="t('nv.adr.budget')">
          <form class="adr-form" @submit.prevent="saveSettings">
            <UiInput v-model="form.budget" inputmode="numeric" :label="t('nv.adr.budget') + ', $'" :disabled="!me.settings" />
            <div v-if="cfg.rate.usd" class="muted adr-s">≈ {{ num(Math.round((Number(form.budget.replace(',', '.')) || 0) * cfg.rate.usd)) }} ₸</div>
            <div class="muted adr-s">{{ t('nv.adr.rate') }}: {{ cfg.rate.usd ? t('nv.adr.rateOn', { r: num(cfg.rate.usd, 2), d: dmy(cfg.rate.day!, loc) }) : '—' }}</div>
            <div class="adr-k">{{ t('nv.adr.unq') }}</div>
            <div class="adr-checks">
              <UiCheck v-for="k in cfg.kinds" :key="k.code" :model-value="!!form.unq[k.code]" @update:model-value="(v: boolean) => (form.unq[k.code] = v)" :label="k.name" :disabled="!me.settings" />
            </div>
            <UiButton v-if="me.settings" type="submit" variant="navy" :loading="saving">{{ t('common.save') }}</UiButton>
          </form>
        </UiCard>
        <UiCard v-if="unassigned.length" :title="t('nv.adr.unassigned')">
          <div v-for="c in unassigned" :key="c.id" class="adr-un">
            <span>{{ c.name }}</span>
            <span class="adr-btns">
              <UiButton v-for="b in cfg.branches" :key="b.id" size="sm" variant="ghost" :disabled="!me.settings" @click="setBranch(c, b.id)">{{ b.name }}</UiButton>
            </span>
          </div>
        </UiCard>
      </div>
      <UiCard :title="t('nv.adr.campaigns')" flush>
        <div class="scroll-x">
          <table class="adr-t">
            <thead><tr><th>{{ t('nv.adr.campaign') }}</th><th>{{ t('nv.adr.code') }}</th><th>{{ t('nv.adr.branch') }}</th><th>{{ t('nv.adr.status') }}</th></tr></thead>
            <tbody>
              <tr v-for="c in cfg.campaigns" :key="c.id" :class="{ 'adr-nocode': !c.code }">
                <td><b>{{ c.name }}</b></td>
                <td><input class="adr-in adr-code" :value="c.code ?? ''" :placeholder="t('nv.adr.noCode')" :disabled="!me.edit" maxlength="32" @change="saveCamp(c, 'code', $event)" /></td>
                <td>
                  <UiSelect v-if="me.settings" :model-value="c.branch_id ?? 0" :options="branchPick" :label="t('nv.adr.branch')" @update:model-value="(v: number) => setBranch(c, v)" />
                  <template v-else>{{ c.branch ?? t('nv.adr.unassigned') }}</template>
                </td>
                <td :class="c.idle ? 'adr-red' : ''">{{ c.idle ? t('nv.adr.idle') : t('nv.adr.active') }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </UiCard>
    </template>
  </template>

  <UiEmptyState v-else-if="!data" icon="trend" :title="t('crm.noData')" />

  <!-- Сводка -->
  <template v-else-if="screen === 'summary'">
    <div class="grid kpis stagger" style="margin-bottom: 16px">
      <div v-if="data.budget" class="card kpi" :class="{ 'adr-warn': data.budget.warn }">
        <div class="k">{{ t('nv.adr.budget') }}</div><div class="v num">$ {{ num(data.budget.left_usd, 2) }}</div>
        <div class="muted adr-s">{{ t('nv.adr.spent') }} $ {{ num(data.budget.spent_usd, 2) }} / $ {{ num(data.budget.budget_usd, 2) }}<template v-if="data.budget.budget"> · ≈ {{ num(data.budget.budget) }} ₸</template></div>
        <div v-if="data.budget.warn" class="adr-red adr-s">{{ t('nv.adr.warn') }}</div>
      </div>
      <div class="card kpi"><div class="k">{{ t('nv.adr.spendKzt') }}</div><div class="v num">{{ num(data.total.spend) }}</div><div class="muted adr-s">$ {{ num(data.total.spend_usd, 2) }}</div></div>
      <div class="card kpi"><div class="k">{{ t('nv.adr.leads') }}</div><div class="v num">{{ num(data.total.leads) }}</div><div class="muted adr-s">{{ t('nv.adr.cpl') }} {{ num(data.total.cpl) }} ₸</div></div>
      <div class="card kpi"><div class="k">{{ t('nv.adr.paid') }}</div><div class="v num">{{ num(data.total.paid) }}</div><div class="muted adr-s">{{ t('nv.adr.cac') }} {{ num(data.total.cac) }} ₸</div></div>
      <div class="card kpi"><div class="k">{{ t('nv.adr.revenue') }}</div><div class="v num">{{ num(data.total.revenue) }}</div><div class="muted adr-s">{{ t('nv.adr.roas') }} {{ num(data.total.roas, 2) }}</div></div>
    </div>
    <UiCard :title="t('nv.adr.summary')" flush style="margin-bottom: 16px">
      <div class="scroll-x">
        <table class="adr-t">
          <thead><tr><th>{{ t('nv.adr.branch') }}</th><th v-for="c in metricCols" :key="c.key" class="r">{{ c.label }}</th></tr></thead>
          <tbody class="num">
            <tr v-for="r in [...data.rows, data.total]" :key="r.branch ?? 'all'" :class="{ 'adr-tot': r === data.total }">
              <td><b>{{ r === data.total ? t('nv.adr.school') : r.branch }}</b></td>
              <td v-for="c in metricCols" :key="c.key" class="r" :class="{ 'adr-red': c.red?.(r) }">{{ c.fmt!(r) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </UiCard>
    <UiCard v-if="data.plan" :title="t('nv.adr.planFact')" flush style="margin-bottom: 16px">
      <div class="scroll-x">
        <table class="adr-t">
          <thead>
            <tr><th>{{ t('nv.adr.metric') }}</th><th v-for="b in data.plan.rows" :key="b.branch" colspan="4" class="c">{{ b.branch_id ? b.branch : t('nv.adr.school') }}</th></tr>
            <tr><th /><template v-for="b in data.plan.rows" :key="b.branch"><th class="r">{{ t('nv.adr.plan') }}</th><th class="r">{{ t('nv.adr.fact') }}</th><th class="r">{{ t('nv.adr.pct') }}</th><th class="r">{{ t('nv.adr.forecast') }}</th></template></tr>
          </thead>
          <tbody class="num">
            <tr v-for="[k, lbl] in planKeys" :key="k">
              <td><b>{{ t(`nv.adr.${lbl}`) }}</b></td>
              <template v-for="b in data.plan.rows" :key="b.branch">
                <td class="r">{{ num(b[k].plan) }}</td>
                <td class="r">{{ num(b[k].fact) }} <span class="muted adr-all" :title="t('nv.adr.all')">/ {{ num(b[k].all) }}</span></td>
                <td class="r">{{ pct(b[k].percent) }}</td>
                <td class="r">{{ num(b[k].forecast) }}</td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="muted adr-s adr-pad">{{ t('nv.adr.planDates', { a: dmy(data.plan.date_from, loc), b: dmy(data.plan.date_to, loc) }) }}</div>
    </UiCard>
    <div class="grid adr-two">
      <UiCard v-if="data.assigned" :title="t('nv.adr.assigned')">
        <div class="adr-chips">
          <span>{{ t('nv.adr.byCode') }}: <b>{{ data.assigned.code }}</b></span>
          <span>{{ t('nv.adr.auto') }}: <b>{{ data.assigned.auto }}</b></span>
          <span>{{ t('nv.adr.manual') }}: <b>{{ data.assigned.manual }}</b></span>
          <span :class="{ 'adr-red': data.assigned.none }">{{ t('nv.adr.none') }}: <b>{{ data.assigned.none }}</b></span>
        </div>
        <div v-if="data.assigned.leads.length" class="adr-list">
          <RouterLink v-for="l in data.assigned.leads" :key="l.id" :to="{ path: '/crm', query: { lead: l.id } }">{{ l.name }} · {{ dmy(l.created_at, loc) }}</RouterLink>
        </div>
      </UiCard>
      <UiCard v-if="data.idle?.length" :title="t('nv.adr.idleList')">
        <div v-for="c in data.idle" :key="c.id" class="adr-un"><span>{{ c.name }}</span><span class="muted">{{ c.last_spend ? dmy(c.last_spend, loc) : '—' }}</span></div>
      </UiCard>
    </div>
  </template>

  <!-- По дням -->
  <UiCard v-else-if="screen === 'days'" flush>
    <div class="scroll-x">
      <table class="adr-t adr-days">
        <thead><tr><th>{{ t('nv.adr.day') }}</th><th>{{ t('nv.adr.branch') }}</th><th>{{ t('nv.adr.campaign') }}</th><th class="r">{{ t('nv.adr.rate') }}</th><th v-for="c in metricCols" :key="c.key" class="r">{{ c.label }}</th><th>{{ t('nv.adr.note') }}</th></tr></thead>
        <tbody class="num">
          <tr v-for="r in data.rows" :key="`${r.day}-${r.branch_id}-${r.campaign_id}`">
            <td>{{ dmy(r.day!, loc) }}</td><td>{{ r.branch }}</td><td>{{ r.campaign }}</td><td class="r">{{ num(r.rate, 2) }}</td>
            <td v-for="c in metricCols" :key="c.key" class="r" :class="{ 'adr-red': c.red?.(r) }">{{ c.fmt!(r) }}</td>
            <td><input v-if="me.edit" class="adr-in" :value="r.note ?? ''" maxlength="2000" @change="saveNote(r, $event)" /><template v-else>{{ r.note }}</template></td>
          </tr>
          <tr class="adr-tot"><td colspan="4"><b>{{ t('nv.adr.school') }}</b></td><td v-for="c in metricCols" :key="c.key" class="r">{{ c.fmt!(data.total) }}</td><td /></tr>
        </tbody>
      </table>
    </div>
  </UiCard>

  <!-- Кампании -->
  <UiCard v-else flush>
    <div class="scroll-x">
      <table class="adr-t">
        <thead><tr>
          <th>{{ t('nv.adr.campaign') }}</th><th>{{ t('nv.adr.branch') }}</th><th>{{ t('nv.adr.code') }}</th><th>{{ t('nv.adr.launched') }}</th><th>{{ t('nv.adr.status') }}</th>
          <th v-for="c in metricCols" :key="c.key" class="r">{{ c.label }}</th>
          <th>{{ t('nv.adr.goal') }}</th><th>{{ t('nv.adr.creative') }}</th><th>{{ t('nv.adr.cbudget') }}</th><th>{{ t('nv.adr.decision') }}</th>
        </tr></thead>
        <tbody class="num">
          <tr v-for="r in data.rows" :key="r.campaign_id ?? 'none'">
            <td><b>{{ r.campaign_id ? r.campaign : t('nv.adr.noCampaign') }}</b></td><td>{{ r.branch }}</td>
            <td :class="{ 'adr-red': r.campaign_id && !r.code }">{{ r.code ?? (r.campaign_id ? t('nv.adr.noCode') : '') }}</td>
            <td>{{ r.first_day ? dmy(r.first_day, loc) : '' }}</td>
            <td :class="{ 'adr-red': r.status === 'idle' }">{{ r.status === 'idle' ? t('nv.adr.idle') : r.status === 'active' ? t('nv.adr.active') : '' }}</td>
            <td v-for="c in metricCols" :key="c.key" class="r" :class="{ 'adr-red': c.red?.(r) }">{{ c.fmt!(r) }}</td>
            <template v-if="r.campaign_id && me.edit">
              <td v-for="k in (['goal', 'creative', 'budget', 'decision'] as const)" :key="k">
                <input class="adr-in" :value="r[k] ?? ''" :inputmode="k === 'budget' ? 'numeric' : 'text'" @change="saveCamp(r, k, $event)" />
              </td>
            </template>
            <template v-else><td>{{ r.goal }}</td><td>{{ r.creative }}</td><td class="r">{{ num(r.budget) }}</td><td>{{ r.decision }}</td></template>
          </tr>
          <tr v-if="!data.rows.length"><td colspan="30" class="muted">{{ t('nv.ads.none') }}</td></tr>
        </tbody>
      </table>
    </div>
  </UiCard>
</template>

<style scoped>
.adr-bar { margin-bottom: 4px }
.adr-t { min-width: 900px; font-size: 13px }
.adr-t th { white-space: nowrap }
.adr-t th.c { text-align: center }
.adr-days { min-width: 2200px }
.adr-tot td { border-top: 2px solid var(--line); font-weight: 600 }
.adr-red { color: var(--red, #c8102e); font-weight: 600 }
.adr-warn { box-shadow: inset 0 0 0 2px var(--red, #c8102e) }
.adr-s { font-size: 12px; margin-top: 4px }
.adr-pad { padding: 8px 14px 12px }
.adr-all { font-size: 11.5px }
.adr-in { width: 100%; min-width: 140px; border: 1px solid var(--line); border-radius: 8px; padding: 5px 8px; font: inherit; background: var(--surface, #fff); color: inherit }
.adr-code { min-width: 80px; width: 110px }
.adr-nocode .adr-code { border-color: var(--red, #c8102e) }
.adr-two { grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px }
.adr-form { display: grid; gap: 12px; max-width: 520px }
.adr-k { font-weight: 600; font-size: 13px }
.adr-checks { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 6px }
.adr-un { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 6px 0; border-bottom: 1px solid var(--line); flex-wrap: wrap }
.adr-btns { display: flex; gap: 4px; flex-wrap: wrap }
.adr-chips { display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 8px }
.adr-list { display: grid; gap: 4px; max-height: 260px; overflow: auto; font-size: 13px }
</style>
