<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { UiButton, UiCard, UiChip, UiEmptyState, UiField, UiInput, UiSelect, UiSkeleton, UiTabs } from '@/components/ui'
import { hiringApi, type CandidateShort, type HireMeta, type Vacancy } from '@/api/hiring'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import CandidateDrawer from './CandidateDrawer.vue'
import CandidateNew from './CandidateNew.vue'
import VacancyModal from './VacancyModal.vue'
import HrDocsTab from './HrDocsTab.vue'
import HireSettingsTab from './HireSettingsTab.vue'

/** «Найм» (owner's ТЗ 24.12.2026): the hiring funnel, separate from the sales one. An interviewer without the module's
 * rights sees only the candidates he interviews (the server decides). */
const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const refs = useRefsStore()
const toast = useToastStore()
const meta = ref<HireMeta | null>(null)
const items = ref<CandidateShort[] | null>(null)
const vacs = ref<Vacancy[]>([])
const sum = ref<{ open: number; new: number; today: number; to_sign: number } | null>(null)
const tab = ref<'board' | 'vacancies' | 'docs' | 'settings'>('board')
const f = reactive({ vacancy_id: 0, branch_id: 0, q: '' })
const openId = ref<number | null>(null)
const showNew = ref(false)
const editVac = ref<Vacancy | null | 'new'>(null)

const rights = computed(() => meta.value?.rights)
const tabs = computed(() => {
  const r = rights.value
  const out: { value: typeof tab.value; label: string }[] = []
  if (!r) return out
  if (r.view || !r.docs) out.push({ value: 'board', label: r.view ? t('hr.tabs.board') : t('hr.mine') })
  if (r.view) out.push({ value: 'vacancies', label: t('hr.tabs.vacancies') })
  if (r.docs) out.push({ value: 'docs', label: t('hr.tabs.docs') })
  if (r.vacancies) out.push({ value: 'settings', label: t('hr.tabs.settings') })
  return out
})
const stages = computed(() => meta.value?.stages ?? [])
const byStage = computed(() => {
  const m = new Map<number, CandidateShort[]>()
  for (const c of items.value ?? []) m.set(c.stage_id, [...(m.get(c.stage_id) ?? []), c])
  return m
})

async function load() {
  items.value = await hiringApi.candidates({ vacancy_id: f.vacancy_id || null, branch_id: f.branch_id || null, q: f.q.trim() || undefined })
}
async function loadAll() {
  meta.value = await hiringApi.meta()
  if (!tabs.value.some((x) => x.value === tab.value) && tabs.value[0]) tab.value = tabs.value[0].value
  if (meta.value.rights.view) {
    const [v, s] = await Promise.all([hiringApi.vacancies(), hiringApi.summary()])
    vacs.value = v
    sum.value = s
  }
  await load()
}
onMounted(() => {
  refs.load()
  refs.loadStaff()
  loadAll()
  const c = Number(route.query.c)
  if (c) openId.value = c
  if (route.query.tab === 'settings') tab.value = 'settings'
  const hh = route.query.hh
  if (hh === 'ok' || hh === 'denied' || hh === 'error') {
    if (hh === 'ok') toast.ok(t('hr.hh.ok'))
    else toast.error(t(`hr.hh.${hh}`))
    router.replace({ query: {} })
  }
})
watch(() => route.query.c, (c) => { if (c) openId.value = Number(c) })
watch(openId, (v) => { if (!v && route.query.c) router.replace({ query: {} }) })
let tm: ReturnType<typeof setTimeout> | undefined
watch(f, () => {
  clearTimeout(tm)
  tm = setTimeout(load, 300)
})

const vacOptions = computed(() => [{ value: 0, label: t('hr.allVac') }, ...vacs.value.map((v) => ({ value: v.id, label: v.title }))])
const branchOptions = computed(() => [{ value: 0, label: t('nv.calls.all') }, ...refs.branches.map((b) => ({ value: b.id, label: b.name }))])
const days = (iso: string) => Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86400000))
function changed() {
  load()
  if (rights.value?.view) hiringApi.summary().then((s) => (sum.value = s))
}
async function vacSaved() {
  editVac.value = null
  vacs.value = await hiringApi.vacancies()
}
</script>

<template>
  <div class="page stack">
    <div class="hr-head">
      <h1 class="page-title">{{ rights?.view || !meta ? t('nav.hiring') : t('nav.interviews') }}</h1>
      <UiButton v-if="rights?.edit && tab === 'board'" variant="primary" icon="plus" @click="showNew = true">{{ t('hr.add') }}</UiButton>
      <UiButton v-if="rights?.vacancies && tab === 'vacancies'" variant="primary" icon="plus" @click="editVac = 'new'">{{ t('hr.vac.add') }}</UiButton>
    </div>
    <div v-if="sum" class="hr-sum">
      <UiCard><div class="hr-num"><b>{{ sum.open }}</b><span>{{ t('hr.sum.open') }}</span></div></UiCard>
      <UiCard><div class="hr-num"><b>{{ sum.new }}</b><span>{{ t('hr.sum.new') }}</span></div></UiCard>
      <UiCard><div class="hr-num"><b>{{ sum.today }}</b><span>{{ t('hr.sum.today') }}</span></div></UiCard>
      <UiCard><div class="hr-num"><b>{{ sum.to_sign }}</b><span>{{ t('hr.sum.toSign') }}</span></div></UiCard>
    </div>
    <UiTabs v-if="tabs.length > 1" v-model="tab" :items="tabs" />
    <UiSkeleton v-if="!meta" :lines="6" />

    <template v-else-if="tab === 'board'">
      <div v-if="rights?.view" class="hr-f">
        <UiInput v-model="f.q" :label="t('hr.search')" :maxlength="60" />
        <UiField :label="t('hr.f.vacancy')"><UiSelect v-model="f.vacancy_id" :options="vacOptions" :label="t('hr.f.vacancy')" block /></UiField>
        <UiField v-if="refs.branches.length > 1" :label="t('hr.f.branch')"><UiSelect v-model="f.branch_id" :options="branchOptions" :label="t('hr.f.branch')" block /></UiField>
      </div>
      <UiSkeleton v-if="!items" :lines="5" />
      <div v-else-if="rights?.view" class="hr-board">
        <section v-for="s in stages" :key="s.id" class="hr-col" :class="s.kind">
          <header><b>{{ s.name }}</b><span>{{ byStage.get(s.id)?.length ?? 0 }}</span></header>
          <button v-for="c in byStage.get(s.id) ?? []" :key="c.id" type="button" class="hr-cardlet" data-testid="hr-card" @click="openId = c.id">
            <b>{{ c.full_name }}</b>
            <span>{{ c.vacancy ?? '—' }}</span>
            <span class="row">
              <UiChip v-if="c.hanging" small tone="red">{{ t('hr.hang') }}</UiChip>
              <UiChip v-if="c.score" small tone="info">{{ c.score }}</UiChip>
              <UiChip v-if="c.employment_status" small :tone="c.employment_status === 'working' ? 'ok' : 'warn'">{{ t(`hr.dec.empSt.${c.employment_status}`) }}</UiChip>
              <small>{{ t(`hr.src.${c.source}`) }} · {{ days(c.stage_changed_at) }} {{ t('time.d') }}</small>
            </span>
          </button>
        </section>
      </div>
      <UiCard v-else flush>
        <UiEmptyState v-if="!items.length" icon="teachers" :title="t('hr.none')" />
        <div v-else class="card-b">
          <button v-for="c in items" :key="c.id" type="button" class="list-row hr-row" @click="openId = c.id">
            <div class="grow"><b>{{ c.full_name }}</b><span>{{ c.vacancy ?? '—' }}</span></div>
          </button>
        </div>
      </UiCard>
    </template>

    <template v-else-if="tab === 'vacancies'">
      <UiCard flush>
        <UiEmptyState v-if="!vacs.length" icon="teachers" :title="t('hr.vac.none')" />
        <div v-else class="card-b">
          <div v-for="v in vacs" :key="v.id" class="list-row">
            <div class="grow">
              <b>{{ v.title }}</b>
              <span>{{ v.role ?? '—' }} · {{ v.branch_ids.map((b) => refs.branchName(b)).join(', ') || t('nv.calls.all') }} · {{ v.owner ?? '—' }}
                <template v-if="v.days_open !== null"> · {{ t('hr.vac.days', { n: v.days_open }) }}</template></span>
              <span class="hr-counts"><template v-for="s in stages" :key="s.id"><em v-if="v.counts[String(s.id)]">{{ s.name }}: {{ v.counts[String(s.id)] }}</em></template></span>
            </div>
            <UiChip small :tone="v.status === 'open' ? 'ok' : v.status === 'paused' ? 'warn' : undefined">{{ t(`hr.vac.st.${v.status}`) }}</UiChip>
            <UiButton size="sm" variant="ghost" icon="filter" @click="f.vacancy_id = v.id; tab = 'board'">{{ t('hr.tabs.board') }}</UiButton>
            <UiButton v-if="rights?.vacancies" size="sm" variant="ghost" icon="edit" @click="editVac = v">{{ t('hr.card.edit') }}</UiButton>
          </div>
        </div>
      </UiCard>
    </template>

    <HrDocsTab v-else-if="tab === 'docs'" @open="(id) => (openId = id)" />
    <HireSettingsTab v-else-if="tab === 'settings'" />

    <CandidateDrawer v-if="openId && meta" :id="openId" :meta="meta" :vacancies="vacs" @close="openId = null" @changed="changed" />
    <CandidateNew v-if="showNew && meta" :meta="meta" :vacancies="vacs" @close="showNew = false" @created="(id) => { showNew = false; changed(); openId = id }" />
    <VacancyModal v-if="editVac && meta" :meta="meta" :vacancy="editVac === 'new' ? null : editVac" @close="editVac = null" @saved="vacSaved" />
  </div>
</template>

<style scoped>
.hr-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap }
.hr-head .page-title { flex: 1 }
.hr-sum { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px }
.hr-num { padding: 12px 14px; display: grid; gap: 2px }
.hr-sum b { font-size: 22px; color: var(--navy, #1b2a6b) }
.hr-sum span { color: var(--muted, #667); font-size: 13px }
.hr-f { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px }
.hr-board { display: grid; grid-auto-flow: column; grid-auto-columns: minmax(220px, 1fr); gap: 10px; overflow-x: auto; padding-bottom: 8px }
.hr-col { background: var(--surface-2, #f4f6fb); border-radius: 12px; padding: 8px; display: grid; align-content: start; gap: 6px; min-height: 120px }
.hr-col.won { background: #eef8f1 }
.hr-col.lost { background: #fbf0f0 }
.hr-col header { display: flex; justify-content: space-between; font-size: 13px; padding: 2px 4px }
.hr-cardlet { text-align: left; background: var(--surface, #fff); border: 1px solid var(--line, #e3e6ee); border-radius: 10px; padding: 8px 10px; display: grid; gap: 3px; cursor: pointer; font: inherit }
.hr-cardlet:hover { border-color: var(--navy, #1b2a6b) }
.hr-cardlet span { font-size: 12px; color: var(--muted, #667) }
.hr-cardlet .row { display: flex; gap: 4px; align-items: center; flex-wrap: wrap }
.hr-counts { display: flex; gap: 8px; flex-wrap: wrap }
.hr-counts em { font-style: normal; font-size: 12px; color: var(--muted, #667) }
.hr-row { width: 100%; background: none; border: 0; text-align: left; font: inherit; cursor: pointer }
</style>
