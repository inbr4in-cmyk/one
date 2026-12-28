<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCheck, UiChip, UiEmptyState, UiInput, UiModal, UiSegmented, UiSelect, UiSkeleton, UiTextarea } from '@/components/ui'
import { underdoneApi, type TouchCfg, type UnderdoneRow } from '@/api/crm'
import { useRefsStore } from '@/stores/refs'
import { useSourcesStore } from '@/stores/sources'
import { useToastStore } from '@/stores/toast'
import { useSourceLabel } from '@/composables/useSourceLabel'
import { apiErr } from '@/utils/err'
import { addDays, dmy, hm, isoDate, schoolIso, schoolNow } from '@/utils/dates'
import { formatPhone } from '@/utils/phone'
import type { Locale } from '@/i18n'

/** «Недожатые» (owner's ТЗ 26.12.2026): who got in touch and did not buy; tasks for one or many; touch settings. */
const emit = defineEmits<{ open: [number] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const sources = useSourcesStore()
const toast = useToastStore()
const srcLabel = useSourceLabel()
const f = reactive({ days: 30 as number | 0, branch_id: 0, manager_id: 0, source: '', stage_id: 0, no_task: false, show_lost: false, q: '' })
const data = ref<Awaited<ReturnType<typeof underdoneApi.list>> | null>(null)
const loading = ref(true)
const picked = ref<Set<number>>(new Set())
const taskOpen = ref(false)
const task = reactive({ title: '', date: isoDate(addDays(schoolNow(), 1)), time: '11:00' })
const cfg = ref<TouchCfg | null>(null)
const showCfg = ref(false)

const params = computed(() => ({ days: f.days || null, branch_id: f.branch_id || null, manager_id: f.manager_id || null, source: f.source || null,
  stage_id: f.stage_id || null, no_task: f.no_task || undefined, show_lost: f.show_lost || undefined, q: f.q.trim() || null }))
const periods = computed(() => [{ value: 7, label: t('nv.ud.d7') }, { value: 30, label: t('nv.ud.d30') }, { value: 90, label: t('nv.ud.d90') }, { value: 0, label: t('nv.ud.all') }])
const branchOpts = computed(() => [{ value: 0, label: t('nv.calls.all') }, ...refs.branches.map((b) => ({ value: b.id, label: b.name }))])
const managerOpts = computed(() => [{ value: 0, label: t('nv.ud.allManagers') }, ...refs.staff.filter((u) => !u.roles || u.roles.some((r) => r !== 'teacher')).map((u) => ({ value: u.id, label: u.full_name }))])
const sourceOpts = computed(() => [{ value: '', label: t('crm.allSources') }, ...sources.items.map((s) => ({ value: s.code, label: s.name }))])
const stageOpts = computed(() => {
  const seen = new Map<number, string>()
  for (const r of data.value?.items ?? []) if (r.stage_name) seen.set(r.stage_id, r.stage_name)
  if (f.stage_id && !seen.has(f.stage_id)) seen.set(f.stage_id, '…')
  return [{ value: 0, label: t('nv.ud.allStages') }, ...[...seen].map(([value, label]) => ({ value, label }))]
})
const allPicked = computed(() => !!data.value?.items.length && data.value.items.every((r) => picked.value.has(r.id)))

async function load() {
  loading.value = true
  try {
    data.value = await underdoneApi.list(params.value)
    picked.value = new Set([...picked.value].filter((id) => data.value!.items.some((r) => r.id === id)))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    loading.value = false
  }
}
let tm: ReturnType<typeof setTimeout> | undefined
watch(f, () => { clearTimeout(tm); tm = setTimeout(load, 300) })
onMounted(async () => {
  void sources.load()
  void refs.loadStaff()
  await load()
  cfg.value = await underdoneApi.settings().catch(() => null)
})
function toggle(r: UnderdoneRow) {
  const s = new Set(picked.value)
  if (s.has(r.id)) s.delete(r.id)
  else s.add(r.id)
  picked.value = s
}
function toggleAll() {
  picked.value = allPicked.value ? new Set() : new Set(data.value?.items.map((r) => r.id))
}
async function makeTasks() {
  try {
    const r = await underdoneApi.tasks([...picked.value], task.title.trim(), schoolIso(task.date, task.time))
    toast.ok(t('nv.ud.made', { n: r.made }))
    taskOpen.value = false
    picked.value = new Set()
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
async function copyPhones() {
  try {
    const r = await underdoneApi.phones(params.value)
    await navigator.clipboard.writeText(r.phones.join('\n'))
    toast.ok(t('nv.ud.copied', { n: r.phones.length }))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
function textOf(n: number, lang: 'ru' | 'kk') {
  const c = cfg.value!
  c.texts[String(n)] ??= { ru: '', kk: '' }
  return c.texts[String(n)]![lang]
}
function setText(n: number, lang: 'ru' | 'kk', v: string) {
  const c = cfg.value!
  c.texts[String(n)] ??= { ru: '', kk: '' }
  c.texts[String(n)]![lang] = v
}
function toggleBranch(id: number) {
  const c = cfg.value!
  c.branch_ids = c.branch_ids.includes(id) ? c.branch_ids.filter((x) => x !== id) : [...c.branch_ids, id]
}
async function saveCfg() {
  if (!cfg.value) return
  try {
    cfg.value = await underdoneApi.save({ enabled: cfg.value.enabled, branch_ids: cfg.value.branch_ids, days: cfg.value.days, ai: cfg.value.ai, texts: cfg.value.texts })
    toast.ok(t('nv.ud.saved'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
</script>

<template>
  <div class="toolbar">
    <UiSegmented v-model="f.days" :options="periods" :label="t('nv.ud.period')" />
    <UiSelect v-model="f.branch_id" :options="branchOpts" :label="t('branch.label')" size="sm" />
    <UiSelect v-model="f.manager_id" :options="managerOpts" :label="t('nv.ud.manager')" size="sm" />
    <UiSelect v-model="f.source" :options="sourceOpts" :label="t('crm.sourceLabel')" size="sm" />
    <UiSelect v-model="f.stage_id" :options="stageOpts" :label="t('nv.ud.stage')" size="sm" />
    <UiCheck v-model="f.no_task" :label="t('nv.ud.onlyNoTask')" />
    <UiCheck v-model="f.show_lost" :label="t('nv.ud.showLost')" />
    <UiInput v-model="f.q" type="search" icon="search" :placeholder="t('nv.ud.search')" class="tb-search" />
  </div>
  <div v-if="data" class="ud-sum" data-testid="ud-sum">
    <span><b>{{ data.summary.total }}</b> {{ t('nv.ud.total') }}</span>
    <span><b>{{ data.summary.no_task }}</b> {{ t('nv.ud.noTask') }}</span>
    <span><b>{{ data.summary.silent3 }}</b> {{ t('nv.ud.silent3') }}</span>
    <span class="grow" />
    <UiButton v-if="picked.size" size="sm" variant="primary" @click="taskOpen = true">{{ t('nv.ud.setTask') }} · {{ picked.size }}</UiButton>
    <UiButton v-if="data.phones" size="sm" icon="clip" @click="copyPhones">{{ t('nv.ud.copy') }}</UiButton>
    <UiButton v-if="cfg?.can_edit" size="sm" variant="ghost" @click="showCfg = !showCfg">{{ t('nv.ud.settings') }}</UiButton>
  </div>
  <div v-if="showCfg && cfg" class="card card-pad stack" data-testid="ud-cfg">
    <UiCheck v-model="cfg.enabled" :label="t('nv.ud.enabled')" />
    <div class="row">
      <small>{{ t('nv.ud.branches') }}:</small>
      <UiCheck v-for="b in refs.branches" :key="b.id" :model-value="cfg.branch_ids.includes(b.id)" :label="b.name" @update:model-value="toggleBranch(b.id)" />
    </div>
    <div class="row">
      <small>{{ t('nv.ud.days3') }}</small>
      <UiInput v-for="(d, i) in cfg.days" :key="i" :model-value="String(d)" type="number" :min="1" :max="60" style="width: 80px" :aria-label="t('nv.ud.textN', { n: i + 1 })" @update:model-value="(x: string) => (cfg!.days[i] = Number(x) || 1)" />
    </div>
    <UiCheck v-model="cfg.ai" :label="t('nv.ud.ai')" />
    <div v-for="(_, i) in cfg.days" :key="`t${i}`" class="grid2">
      <UiTextarea :model-value="textOf(i + 1, 'ru')" :label="`${t('nv.ud.textN', { n: i + 1 })}: ${t('nv.ud.textRu')}`" :placeholder="cfg.defaults?.[String(i + 1)]?.ru" :rows="2" :maxlength="1000" @update:model-value="(x: string) => setText(i + 1, 'ru', x)" />
      <UiTextarea :model-value="textOf(i + 1, 'kk')" :label="`${t('nv.ud.textN', { n: i + 1 })}: ${t('nv.ud.textKk')}`" :placeholder="cfg.defaults?.[String(i + 1)]?.kk" :rows="2" :maxlength="1000" @update:model-value="(x: string) => setText(i + 1, 'kk', x)" />
    </div>
    <UiButton size="sm" variant="primary" @click="saveCfg">{{ t('common.save') }}</UiButton>
  </div>
  <div v-if="loading && !data" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <UiEmptyState v-else-if="!data || !data.items.length" icon="crm" :title="t('nv.ud.none')" />
  <div v-else class="card" data-testid="underdone">
    <div class="scroll-x">
      <table class="ud">
        <thead><tr>
          <th><input type="checkbox" :checked="allPicked" :aria-label="t('nv.ud.selected', { n: picked.size })" @change="toggleAll" /></th>
          <th>{{ t('nv.ud.name') }}</th><th>{{ t('branch.label') }}</th><th>{{ t('crm.sourceLabel') }}</th><th>{{ t('nv.ud.stage') }}</th>
          <th>{{ t('nv.ud.manager') }}</th><th>{{ t('nv.ud.last') }}</th><th class="r">{{ t('nv.ud.days') }}</th><th class="r">{{ t('nv.ud.touches') }}</th><th>{{ t('nv.ud.task') }}</th>
        </tr></thead>
        <tbody>
          <tr v-for="r in data.items" :key="r.id" :class="{ late: r.days_silent > 3 && !r.task }">
            <td><input type="checkbox" :checked="picked.has(r.id)" :aria-label="r.full_name" @change="toggle(r)" /></td>
            <td><button type="button" class="linkbtn" @click="emit('open', r.id)">{{ r.full_name }}</button><div class="muted nw">{{ r.phone ? formatPhone(r.phone) : '—' }}</div></td>
            <td>{{ r.branch_id ? refs.branchName(r.branch_id) : '—' }}</td>
            <td>{{ srcLabel(r.source) }}</td>
            <td><UiChip small :style="r.stage_color ? { borderColor: r.stage_color } : undefined" :tone="r.lost ? 'red' : undefined">{{ r.stage_name }}</UiChip></td>
            <td>{{ r.manager ?? '—' }}</td>
            <td class="msg"><small v-if="r.last_dir" class="muted">{{ r.last_dir === 'in' ? '←' : '→' }}</small> {{ r.last_text ?? '—' }}</td>
            <td class="r num">{{ r.days_silent }}</td>
            <td class="r num">{{ r.touches }}</td>
            <td><template v-if="r.task">{{ r.task.title }}<div v-if="r.task.due_at" class="muted nw">{{ dmy(r.task.due_at, loc) }} {{ hm(r.task.due_at, loc) }}</div></template><UiChip v-else tone="warn" small>{{ t('nv.ud.noTask') }}</UiChip></td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="data.more" class="muted card-pad">{{ t('nv.ud.more', { n: data.summary.total }) }}</p>
  </div>
  <UiModal :open="taskOpen" :title="`${t('nv.ud.setTask')} · ${t('nv.ud.selected', { n: picked.size })}`" @close="taskOpen = false">
    <div class="stack">
      <UiInput v-model="task.title" :label="t('nv.ud.taskTitle')" :maxlength="255" />
      <div class="row">
        <UiInput v-model="task.date" type="date" :label="t('nv.ud.due')" />
        <UiInput v-model="task.time" type="time" :aria-label="t('nv.ud.due')" />
      </div>
      <UiButton variant="primary" :disabled="!task.title.trim()" @click="makeTasks">{{ t('nv.ud.setTask') }}</UiButton>
    </div>
  </UiModal>
</template>

<style scoped>
.ud { min-width: 1100px }
.ud .msg { max-width: 280px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
tr.late td { background: color-mix(in srgb, var(--red-100) 30%, transparent) }
.nw { white-space: nowrap }
.ud-sum { display: flex; gap: 18px; align-items: center; flex-wrap: wrap; margin: 10px 0 }
.grow { flex: 1 }
.row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px }
</style>
