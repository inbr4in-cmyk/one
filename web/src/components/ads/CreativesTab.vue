<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiEmptyState, UiInput, UiModal, UiSelect, UiTabs, UiSkeleton, UiTextarea } from '@/components/ui'
import { creativesApi, type Creative, type CreativeIn, type CrAd, type CrDecision, type CrRow, type CrSettings, type CrSignal } from '@/api/ads'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { addDays, dmy, isoDate, schoolNow } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Креативы» in «Реклама» (owner's ТЗ 26.12.2026). */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const toast = useToastStore()
const screen = ref<'library' | 'results' | 'ads' | 'settings'>('library')
const screens = computed(() => [
  { value: 'library' as const, label: t('nv.cr.library') }, { value: 'results' as const, label: t('nv.cr.results') },
  { value: 'ads' as const, label: t('nv.cr.ads') }, { value: 'settings' as const, label: t('nv.cr.settings') },
])
const STATUSES = ['draft', 'review', 'approved', 'rejected'] as const
const DECISIONS: CrDecision[] = ['extend', 'off', 'banner', 'few']
const tone = { draft: undefined, review: 'warn', approved: 'ok', rejected: 'red' } as const

function monday(d: Date) {
  const x = new Date(d)
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7))
  return x
}

// Library
const f = reactive({ week: '', status: '', audience: '', branch_id: 0 })
const items = ref<Creative[] | null>(null)
const me = ref({ edit: false, decide: false })
const audiences = ref<string[]>([])
const signals = ref<CrSignal[]>([])
async function loadLib() {
  try {
    const r = await creativesApi.list({ week: f.week || undefined, status: f.status || undefined, audience: f.audience || undefined, branch_id: f.branch_id || null })
    items.value = r.items
    me.value = r.me
    audiences.value = r.audiences
    signals.value = r.signals
  } catch {
    items.value = []
  }
}
watch(f, loadLib)
const weeks = computed(() => {
  const by = new Map<string, Creative[]>()
  for (const c of items.value ?? []) by.set(c.week, [...(by.get(c.week) ?? []), c])
  return [...by.entries()]
})
const flagged = computed(() => new Set(signals.value.map((s) => s.creative_id).filter(Boolean)))
const branchOpts = computed(() => [{ value: 0, label: t('nv.cr.both') }, ...refs.branches.map((b) => ({ value: b.id, label: b.name }))])
const audOpts = computed(() => audiences.value.map((a) => ({ value: a, label: a })))

// Editor
const edit = ref<Creative | null>(null)
const open = ref(false)
const form = reactive({ week: isoDate(monday(addDays(schoolNow(), 7))), num: '', branch_id: 0, audience: '', hook: '', text_ru: '', text_kk: '', banner_url: '', story_url: '', old_code: '' })
function startNew() {
  edit.value = null
  Object.assign(form, { week: isoDate(monday(addDays(schoolNow(), 7))), num: '', branch_id: 0, audience: audiences.value[0] ?? '', hook: '', text_ru: '', text_kk: '', banner_url: '', story_url: '', old_code: '' })
  open.value = true
}
function startEdit(c: Creative) {
  edit.value = c
  Object.assign(form, { week: c.week, num: String(c.num), branch_id: c.branch_id ?? 0, audience: c.audience, hook: c.hook ?? '', text_ru: c.text_ru ?? '',
    text_kk: c.text_kk ?? '', banner_url: c.banner_url ?? '', story_url: c.story_url ?? '', old_code: c.old_code ?? '' })
  open.value = true
}
async function save(status?: 'draft' | 'review') {
  const body: CreativeIn = { branch_id: form.branch_id || null, audience: form.audience, hook: form.hook || null, text_ru: form.text_ru || null,
    text_kk: form.text_kk || null, banner_url: form.banner_url || null, story_url: form.story_url || null, old_code: form.old_code || null }
  try {
    if (edit.value) await creativesApi.patch(edit.value.id, { ...body, ...(status ? { status } : {}) })
    else await creativesApi.create({ ...body, week: form.week, num: Number(form.num) || null, status: status ?? 'draft' })
    open.value = false
    toast.ok(t('common.saved'))
    await loadLib()
  } catch {
  }
}
async function upload(c: Creative, kind: 'banner' | 'story', e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0]
  if (!file) return
  try {
    await creativesApi.upload(c.id, kind, file)
    await loadLib()
  } catch {
  }
}
const comment = reactive<Record<number, string>>({})
async function decide(c: Creative, approve: boolean) {
  try {
    await creativesApi.decide(c.id, approve, comment[c.id] || null)
    toast.ok(t('common.saved'))
    await loadLib()
  } catch {
  }
}
const mark = (s: string | null) => (s ?? '').replace(/(\[уточнить[^\]]*\]?|\[директормен нақтылау[^\]]*\]?)/gi, '⚠ $1')

// Ads
const ads = ref<CrAd[] | null>(null)
const approved = computed(() => (items.value ?? []).filter((c) => c.status === 'approved'))
const linkOpts = computed(() => [{ value: 0, label: '—' }, ...approved.value.map((c) => ({ value: c.id, label: `${c.code} · ${c.audience}` }))])
async function loadAds() {
  ads.value = null
  try {
    ads.value = (await creativesApi.ads()).items
    if (!items.value) await loadLib()
  } catch {
    ads.value = []
  }
}
async function link(a: CrAd, id: number) {
  try {
    await creativesApi.link(a.ad_id, id || null)
    a.creative_id = id || null
    a.code = approved.value.find((c) => c.id === id)?.code ?? null
  } catch {
  }
}

// Results
const rf = reactive({ from: isoDate(monday(schoolNow())), to: isoDate(addDays(monday(schoolNow()), 6)) })
const res = ref<Awaited<ReturnType<typeof creativesApi.results>> | null>(null)
async function loadRes() {
  res.value = null
  try {
    res.value = await creativesApi.results({ date_from: rf.from, date_to: rf.to })
  } catch {
  }
}
watch(() => [rf.from, rf.to], () => screen.value === 'results' && loadRes())
async function setDecision(r: CrRow, d: string) {
  if (!r.creative_id) return
  try {
    await creativesApi.decision(r.creative_id, rf.from, (d || null) as CrDecision | null, r.note ?? null)
    r.decision = (d || null) as CrDecision | null
  } catch {
  }
}
async function setNote(r: CrRow, e: Event) {
  if (!r.creative_id || !r.decision) return
  r.note = (e.target as HTMLInputElement).value
  await creativesApi.decision(r.creative_id, rf.from, r.decision, r.note).catch(() => {})
}
const decOpts = computed(() => [{ value: '', label: '—' }, ...DECISIONS.map((d) => ({ value: d, label: t(`nv.cr.d.${d}`) }))])
const num = (n: number | null | undefined, d = 0) => (n == null ? '—' : n.toLocaleString('ru-RU', { minimumFractionDigits: d, maximumFractionDigits: d }))

// Settings
const cfg = ref<CrSettings | null>(null)
const audText = ref('')
async function loadCfg() {
  cfg.value = await creativesApi.settings()
  audText.value = cfg.value.audiences.join('\n')
}
function syncAud() {
  if (!cfg.value) return
  const list = audText.value.split('\n').map((x) => x.trim()).filter(Boolean)
  cfg.value.audiences = list
  cfg.value.aud_shares = Object.fromEntries(list.map((a) => [a, cfg.value!.aud_shares[a] ?? 0]))
}
const audSum = computed(() => Object.values(cfg.value?.aud_shares ?? {}).reduce((a, b) => a + Number(b || 0), 0))
const brSum = computed(() => Object.values(cfg.value?.branch_shares ?? {}).reduce((a, b) => a + Number(b || 0), 0))
async function saveCfg() {
  if (!cfg.value) return
  try {
    const c = cfg.value
    cfg.value = await creativesApi.saveSettings({ audiences: c.audiences, aud_shares: c.aud_shares, branch_shares: brSum.value ? c.branch_shares : {},
      cpl_k: Number(c.cpl_k), freq_max: Number(c.freq_max), per_week: Number(c.per_week), few: Number(c.few), folder: c.folder })
    toast.ok(t('common.saved'))
  } catch {
  }
}

watch(screen, (s) => {
  if (s === 'library') void loadLib()
  if (s === 'ads') void loadAds()
  if (s === 'results') void loadRes()
  if (s === 'settings') void loadCfg()
})
onMounted(() => { void refs.load(); void loadLib() })
</script>

<template>
  <div class="toolbar">
    <UiTabs v-model="screen" :items="screens" :label="t('nv.cr.tab')" />
    <UiButton v-if="screen === 'library' && me.edit" icon="plus" data-testid="cr-new" @click="startNew">{{ t('nv.cr.new') }}</UiButton>
    <UiButton v-if="screen === 'library'" variant="ghost" icon="dl" @click="creativesApi.download()">{{ t('nv.adr.download') }}</UiButton>
    <UiButton v-if="screen === 'results'" variant="ghost" icon="dl" @click="creativesApi.resultsXlsx({ date_from: rf.from, date_to: rf.to })">{{ t('nv.adr.download') }}</UiButton>
  </div>

  <div v-if="signals.length && (screen === 'library' || screen === 'results')" class="card card-pad cr-sig" data-testid="cr-signals">
    <b>{{ t('nv.cr.signals') }}</b>
    <ul class="m0"><li v-for="s in signals" :key="s.key">{{ s.text }}</li></ul>
  </div>

  <template v-if="screen === 'library'">
    <div class="toolbar">
      <UiInput v-model="f.week" type="date" size="sm" :aria-label="t('nv.cr.week')" />
      <UiSelect v-model="f.status" :options="[{ value: '', label: t('nv.cr.allStatuses') }, ...STATUSES.map((s) => ({ value: s, label: t(`nv.cr.s.${s}`) }))]" size="sm" />
      <UiSelect v-model="f.audience" :options="[{ value: '', label: t('nv.cr.allAud') }, ...audOpts]" size="sm" />
      <UiSelect v-model="f.branch_id" :options="[{ value: 0, label: t('nv.calls.all') }, ...refs.branches.map((b) => ({ value: b.id, label: b.name }))]" size="sm" />
    </div>
    <div v-if="!items" class="card card-pad"><UiSkeleton :lines="6" /></div>
    <UiCard v-else-if="!items.length"><UiEmptyState icon="image" :title="t('nv.cr.none')" /></UiCard>
    <div v-for="[w, list] in weeks" :key="w" class="cr-week">
      <h4 class="sec-h">{{ t('nv.cr.weekOf', { d: dmy(w, loc) }) }}</h4>
      <div class="cr-grid">
        <div v-for="c in list" :key="c.id" class="card cr-card" :class="{ 'cr-flag': flagged.has(c.id) }" :data-testid="`cr-${c.code}`">
          <div class="cr-img">
            <img v-if="c.banner && /\.(jpe?g|png|webp)|\/api\/files\//i.test(c.banner)" :src="c.banner" alt="" />
            <a v-else-if="c.banner" :href="c.banner" target="_blank" rel="noopener">{{ t('nv.cr.bannerLink') }}</a>
            <span v-else class="muted">{{ t('nv.cr.noBanner') }}</span>
          </div>
          <div class="cr-body">
            <div class="cr-h">
              <b>{{ c.code }}</b>
              <UiChip :tone="tone[c.status]" small>{{ t(`nv.cr.s.${c.status}`) }}</UiChip>
              <UiChip :tone="c.running ? 'ok' : undefined" small>{{ c.running ? t('nv.adr.active') : t('nv.adr.idle') }}</UiChip>
              <UiChip v-if="c.via_ai" tone="info" small>{{ t('nv.cr.ai') }}</UiChip>
            </div>
            <div class="muted cr-s">{{ c.audience }} · {{ c.branch_id ? refs.branchName(c.branch_id) : t('nv.cr.both') }}<template v-if="c.old_code"> · {{ c.old_code }}</template></div>
            <p v-if="c.hook" class="m0"><b>{{ c.hook }}</b></p>
            <p v-if="c.text_ru" class="cr-t" :class="{ 'cr-unsure': c.unsure }">{{ mark(c.text_ru) }}</p>
            <p v-if="c.text_kk" class="cr-t muted">{{ mark(c.text_kk) }}</p>
            <p v-if="c.comment" class="cr-s"><b>{{ t('nv.cr.comment') }}:</b> {{ c.comment }}</p>
            <div class="muted cr-s">{{ c.created_by }} · {{ dmy(c.created_at, loc) }}<template v-if="c.decided_by"> · {{ c.decided_by }} {{ dmy(c.decided_at!, loc) }}</template><template v-if="c.ads.length"> · {{ t('nv.cr.adsN', { n: c.ads.length }) }}</template></div>
            <div class="cr-acts">
              <UiButton v-if="me.edit" size="sm" variant="ghost" icon="edit" @click="startEdit(c)">{{ t('common.edit') }}</UiButton>
              <label v-if="me.edit" class="btn btn-sm btn-ghost">{{ t('nv.cr.upload') }}<input type="file" accept="image/jpeg,image/png,image/webp" hidden @change="upload(c, 'banner', $event)" /></label>
              <UiButton v-if="me.edit && c.status === 'draft'" size="sm" @click="creativesApi.patch(c.id, { status: 'review' }).then(loadLib)">{{ t('nv.cr.send') }}</UiButton>
            </div>
            <div v-if="me.decide && c.status === 'review'" class="cr-dec">
              <UiInput v-model="comment[c.id]" size="sm" :placeholder="t('nv.cr.comment')" />
              <UiButton size="sm" variant="primary" :disabled="c.unsure || !c.has_banner" :data-testid="`cr-ok-${c.code}`" @click="decide(c, true)">{{ t('nv.cr.approve') }}</UiButton>
              <UiButton size="sm" danger @click="decide(c, false)">{{ t('nv.cr.reject') }}</UiButton>
            </div>
            <div v-if="me.decide && c.status === 'review' && (c.unsure || !c.has_banner)" class="redc cr-s">{{ c.unsure ? t('nv.cr.unsure') : t('nv.cr.noBanner') }}</div>
          </div>
        </div>
      </div>
    </div>
  </template>

  <template v-else-if="screen === 'results'">
    <div class="toolbar">
      <UiInput v-model="rf.from" type="date" size="sm" :aria-label="t('payments.from')" />
      <span class="muted">—</span>
      <UiInput v-model="rf.to" type="date" size="sm" :aria-label="t('payments.to')" />
    </div>
    <div v-if="!res" class="card card-pad"><UiSkeleton :lines="6" /></div>
    <UiCard v-else flush>
      <div class="scroll-x">
        <table class="tbl cr-res" data-testid="cr-results">
          <thead><tr>
            <th>{{ t('nv.cr.code') }}</th><th>{{ t('nv.adr.branch') }}</th><th>{{ t('nv.cr.aud') }}</th><th class="r">$</th><th class="r">₸</th>
            <th class="r">{{ t('nv.adr.results') }}</th><th class="r">{{ t('nv.adr.leads') }}</th><th class="r">{{ t('nv.adr.targeted') }}</th>
            <th class="r">{{ t('nv.adr.booked') }}</th><th class="r">{{ t('nv.adr.visited') }}</th><th class="r">{{ t('nv.cr.paid') }}</th>
            <th class="r">{{ t('nv.adr.revenue') }}</th><th class="r">{{ t('nv.cr.cpl') }}</th><th class="r">{{ t('nv.cr.cac') }}</th><th class="r">{{ t('nv.cr.freq') }}</th>
            <th class="r">{{ t('nv.cr.all') }}</th><th>{{ t('nv.cr.hint') }}</th><th>{{ t('nv.cr.decision') }}</th>
          </tr></thead>
          <tbody class="num">
            <tr v-for="r in res.rows" :key="`${r.creative_id}-${r.branch_id}`">
              <td><b>{{ r.code }}</b></td><td>{{ r.branch }}</td><td>{{ r.audience }}</td>
              <td class="r">{{ num(r.spend_usd, 2) }}</td><td class="r">{{ num(r.spend) }}</td><td class="r">{{ r.results }}</td><td class="r">{{ r.leads }}</td>
              <td class="r">{{ r.targeted }}</td><td class="r">{{ r.booked }}</td><td class="r">{{ r.visited }}</td><td class="r">{{ r.paid }}</td>
              <td class="r">{{ num(r.revenue) }}</td><td class="r">{{ num(r.cpl) }}</td><td class="r">{{ num(r.cac) }}</td>
              <td class="r" :class="{ redc: (r.freq ?? 0) > 3 }">{{ num(r.freq, 2) }}</td>
              <td class="r">{{ r.all_leads }} / {{ r.all_paid }}<template v-if="r.all_cac"> · {{ num(r.all_cac) }}</template></td>
              <td><UiChip v-if="r.hint" :tone="r.hint === 'off' ? 'red' : r.hint === 'extend' ? 'ok' : undefined" small>{{ t(`nv.cr.d.${r.hint}`) }}</UiChip></td>
              <td>
                <template v-if="res.me.edit">
                  <UiSelect :model-value="r.decision ?? ''" :options="decOpts" size="sm" @update:model-value="(v) => setDecision(r, String(v))" />
                  <input v-if="r.decision" class="adr-in" :value="r.note ?? ''" :placeholder="t('nv.cr.comment')" @change="setNote(r, $event)" />
                </template>
                <template v-else>{{ r.decision ? t(`nv.cr.d.${r.decision}`) : '' }} {{ r.note }}</template>
              </td>
            </tr>
            <tr v-for="r in res.extra" :key="r.kind! + r.branch_id" class="cr-extra">
              <td colspan="3"><b>{{ r.kind === 'noad' ? t('nv.cr.noad') : t('nv.cr.noCreative') }}</b> · {{ r.branch }}</td>
              <td class="r">{{ num(r.spend_usd, 2) }}</td><td class="r">{{ num(r.spend) }}</td><td class="r">{{ r.results }}</td><td class="r">{{ r.leads }}</td>
              <td class="r">{{ r.targeted }}</td><td class="r">{{ r.booked }}</td><td class="r">{{ r.visited }}</td><td class="r">{{ r.paid }}</td>
              <td class="r">{{ num(r.revenue) }}</td><td class="r">{{ num(r.cpl) }}</td><td class="r">{{ num(r.cac) }}</td><td colspan="4"></td>
            </tr>
            <tr class="cr-total">
              <td colspan="3"><b>{{ t('nv.cr.total') }}</b></td>
              <td class="r">{{ num(res.total.spend_usd, 2) }}</td><td class="r">{{ num(res.total.spend) }}</td><td class="r">{{ res.total.results }}</td><td class="r">{{ res.total.leads }}</td>
              <td class="r">{{ res.total.targeted }}</td><td class="r">{{ res.total.booked }}</td><td class="r">{{ res.total.visited }}</td><td class="r">{{ res.total.paid }}</td>
              <td class="r">{{ num(res.total.revenue) }}</td><td class="r">{{ num(res.total.cpl) }}</td><td class="r">{{ num(res.total.cac) }}</td><td colspan="4"></td>
            </tr>
          </tbody>
        </table>
      </div>
    </UiCard>
  </template>

  <template v-else-if="screen === 'ads'">
    <div v-if="!ads" class="card card-pad"><UiSkeleton :lines="6" /></div>
    <UiCard v-else-if="!ads.length"><UiEmptyState icon="trend" :title="t('nv.cr.noAds')" /></UiCard>
    <UiCard v-else flush>
      <table class="tbl" data-testid="cr-ads">
        <thead><tr><th>{{ t('nv.adr.campaign') }}</th><th>{{ t('nv.cr.group') }}</th><th>{{ t('nv.cr.ad') }}</th><th class="r">$ 30</th><th>{{ t('nv.adr.status') }}</th><th>{{ t('nv.cr.creative') }}</th></tr></thead>
        <tbody>
          <tr v-for="a in ads" :key="a.ad_id" :class="{ 'cr-nolink': !a.creative_id }">
            <td>{{ a.campaign }}</td><td>{{ a.adset }}</td><td>{{ a.name }} <span class="muted cr-s">{{ a.ad_id }}</span></td>
            <td class="r num">{{ num(a.spend30, 2) }}</td>
            <td>{{ a.running ? t('nv.adr.active') : t('nv.adr.idle') }}</td>
            <td>
              <UiSelect v-if="me.edit" :model-value="a.creative_id ?? 0" :options="linkOpts" size="sm" @update:model-value="(v) => link(a, Number(v))" />
              <template v-else>{{ a.code ?? '—' }}</template>
              <span v-if="a.how === 'auto'" class="muted cr-s"> {{ t('nv.cr.auto') }}</span>
            </td>
          </tr>
        </tbody>
      </table>
    </UiCard>
  </template>

  <div v-else-if="screen === 'settings'" class="card card-pad stack">
    <UiSkeleton v-if="!cfg" :lines="6" />
    <template v-else>
      <div class="muted">{{ t('nv.cr.budget', { usd: num(cfg.budget_usd, 2), kzt: num(cfg.budget_kzt) }) }}</div>
      <UiTextarea v-model="audText" :label="t('nv.cr.audList')" :rows="4" :disabled="!cfg.can_edit" @update:model-value="syncAud" />
      <h4 class="sec-h">{{ t('nv.cr.audShares') }} <span :class="audSum === 100 ? 'okc' : 'redc'">{{ audSum }}%</span></h4>
      <div class="cr-row">
        <UiInput v-for="a in cfg.audiences" :key="a" :model-value="String(cfg.aud_shares[a] ?? 0)" type="number" :label="a" size="sm" :disabled="!cfg.can_edit"
                 @update:model-value="(x: string) => (cfg!.aud_shares[a] = Number(x) || 0)" />
      </div>
      <h4 class="sec-h">{{ t('nv.cr.brShares') }} <span v-if="brSum" :class="brSum === 100 ? 'okc' : 'redc'">{{ brSum }}%</span></h4>
      <div class="cr-row">
        <UiInput v-for="b in cfg.branches" :key="b.id" :model-value="String(cfg.branch_shares[String(b.id)] ?? 0)" type="number" :label="b.name" size="sm" :disabled="!cfg.can_edit"
                 @update:model-value="(x: string) => (cfg!.branch_shares = { ...cfg!.branch_shares, [String(b.id)]: Number(x) || 0 })" />
      </div>
      <div class="cr-row">
        <UiInput :model-value="String(cfg.cpl_k)" type="number" :label="t('nv.cr.cplK')" size="sm" :disabled="!cfg.can_edit" @update:model-value="(x: string) => (cfg!.cpl_k = Number(x))" />
        <UiInput :model-value="String(cfg.freq_max)" type="number" :label="t('nv.cr.freqMax')" size="sm" :disabled="!cfg.can_edit" @update:model-value="(x: string) => (cfg!.freq_max = Number(x))" />
        <UiInput :model-value="String(cfg.per_week)" type="number" :label="t('nv.cr.perWeek')" size="sm" :disabled="!cfg.can_edit" @update:model-value="(x: string) => (cfg!.per_week = Number(x))" />
        <UiInput :model-value="String(cfg.few)" type="number" :label="t('nv.cr.few')" size="sm" :disabled="!cfg.can_edit" @update:model-value="(x: string) => (cfg!.few = Number(x))" />
      </div>
      <UiInput :model-value="cfg?.folder ?? ''" :label="t('nv.cr.folder')" placeholder="https://drive.google.com/…" :disabled="!cfg?.can_edit" @update:model-value="(x: string) => (cfg!.folder = x)" />
      <div v-if="cfg?.can_edit"><UiButton data-testid="cr-cfg-save" :disabled="audSum !== 100 || (!!brSum && brSum !== 100)" @click="saveCfg">{{ t('common.save') }}</UiButton></div>
    </template>
  </div>

  <UiModal v-model:open="open" :title="edit ? edit.code : t('nv.cr.new')" wide>
    <div class="stack">
      <div class="cr-row">
        <UiInput v-if="!edit" v-model="form.week" type="date" :label="t('nv.cr.week')" size="sm" />
        <UiInput v-if="!edit" v-model="form.num" type="number" :label="t('nv.cr.num')" placeholder="авто" size="sm" />
        <UiSelect v-model="form.branch_id" :options="branchOpts" :label="t('nv.adr.branch')" size="sm" />
        <UiSelect v-model="form.audience" :options="audOpts" :label="t('nv.cr.aud')" size="sm" />
        <UiInput v-model="form.old_code" :label="t('nv.cr.oldCode')" size="sm" />
      </div>
      <UiInput v-model="form.hook" :label="t('nv.cr.hook')" />
      <UiTextarea v-model="form.text_ru" :label="t('nv.cr.textRu')" :rows="4" />
      <UiTextarea v-model="form.text_kk" :label="t('nv.cr.textKk')" :rows="4" />
      <UiInput v-model="form.banner_url" :label="t('nv.cr.banner')" placeholder="https://…" />
      <UiInput v-model="form.story_url" :label="t('nv.cr.story')" placeholder="https://…" />
    </div>
    <template #footer>
      <UiButton variant="ghost" @click="save()">{{ t('common.save') }}</UiButton>
      <UiButton variant="primary" data-testid="cr-save-review" @click="save('review')">{{ t('nv.cr.send') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.cr-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 12px; margin-bottom: 16px; }
.cr-card { display: flex; flex-direction: column; overflow: hidden; }
.cr-flag { box-shadow: inset 3px 0 0 var(--red); }
.cr-img { aspect-ratio: 4 / 5; max-height: 220px; background: var(--bg-soft, #f3f5f9); display: grid; place-items: center; }
.cr-img img { width: 100%; height: 100%; object-fit: cover; }
.cr-body { padding: 12px; display: flex; flex-direction: column; gap: 6px; }
.cr-h { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.cr-s { font-size: 12px; }
.cr-t { margin: 0; white-space: pre-wrap; font-size: 13px; max-height: 8.5em; overflow: auto; }
.cr-unsure { color: var(--red-ink); }
.cr-acts, .cr-dec, .cr-row { display: flex; gap: 6px; flex-wrap: wrap; align-items: flex-end; }
.cr-sig { border-left: 3px solid var(--red); margin-bottom: 12px; }
.cr-nolink td { color: var(--red-ink); }
.cr-extra td { background: var(--bg-soft, #f7f8fb); }
.cr-total td { font-weight: 600; border-top: 2px solid var(--line); }
.cr-res td, .cr-res th { white-space: nowrap; }
</style>
