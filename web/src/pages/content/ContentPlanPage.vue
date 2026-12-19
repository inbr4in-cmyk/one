<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiDrawer, UiEmptyState, UiIcon, UiInput, UiModal, UiSegmented, UiSkeleton, UiTabs } from '@/components/ui'
import SmmCompetitors from '@/components/content/SmmCompetitors.vue'
import SmmStats from '@/components/content/SmmStats.vue'
import { contentApi, type ContentImport, type ContentItem, type ContentStatus, type ContentWeek } from '@/api/content'
import { useToastStore } from '@/stores/toast'
import type { Locale } from '@/i18n'
import { dmy, isoDate, schoolNow, weekdayShort } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import { safeUrl } from '@/utils/url'

/** SMM content plan (owner, 15.12.2026): the SMM loads each week from Excel, the team marks what came out. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const data = ref<ContentWeek | null>(null)
const loading = ref(true)
const week = ref(isoDate(schoolNow()))
const todayIso = isoDate(schoolNow())
// ТЗ SMM v5 п. 6.3, 15 (owner 19.12.2026): statistics and competitors next to the plan
const view = ref<'plan' | 'stats' | 'comp'>('plan')
const views = computed(() => (['plan', 'stats', 'comp'] as const).map((v) => ({ value: v, label: t(`nv.smm.tabs.${v}`) })))

async function load() {
  loading.value = true
  try {
    data.value = await contentApi.week(week.value)
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    loading.value = false
  }
}
onMounted(load)
function shift(days: number) {
  const d = new Date(`${data.value?.week_start ?? week.value}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  week.value = d.toISOString().slice(0, 10)
  load()
}
const span = computed(() => (data.value ? `${dmy(data.value.week_start, loc.value).slice(0, 5)} – ${dmy(data.value.week_end, loc.value)}` : ''))
const days = computed(() => {
  const d = data.value
  if (!d) return []
  const out: { iso: string; title: string; items: ContentItem[] }[] = []
  for (let i = 0; i < 7; i++) {
    const x = new Date(`${d.week_start}T00:00:00Z`)
    x.setUTCDate(x.getUTCDate() + i)
    const iso = x.toISOString().slice(0, 10)
    const items = d.items.filter((it) => it.day === iso)
    if (items.length) out.push({ iso, title: `${weekdayShort(i, loc.value)}, ${dmy(iso, loc.value).slice(0, 5)}`, items })
  }
  return out
})
const total = computed(() => (data.value?.summary ?? []).reduce((a, s) => ({ plan: a.plan + s.plan, done: a.done + s.done }), { plan: 0, done: 0 }))
const pct = (p: number, d: number) => (p ? Math.round((d * 100) / p) : 0)
const tone = (s: ContentStatus, late: boolean): 'ok' | 'warn' | 'red' | 'info' | undefined =>
  s === 'published' ? 'ok' : s === 'missed' || late ? 'red' : s === 'ready' ? 'info' : undefined

// ---- one line: the script and the fact ----
const cur = ref<ContentItem | null>(null)
const mf = reactive<{ status: ContentStatus; done: string; link: string; note: string }>({ status: 'planned', done: '', link: '', note: '' })
const busy = ref(false)
function open(it: ContentItem) {
  cur.value = it
  Object.assign(mf, { status: it.status, done: it.done_qty === null ? '' : String(it.done_qty), link: it.link ?? '', note: it.note ?? '' })
}
const statusOptions = computed(() => (['planned', 'ready', 'published', 'missed'] as const).map((v) => ({ value: v, label: t(`nv.content.st.${v}`) })))
async function save() {
  const it = cur.value
  if (!it) return
  const done = mf.done.trim()
  if (done && !/^\d{1,3}$/.test(done)) return toast.error(t('nv.splan.badNumber'))
  busy.value = true
  try {
    const fresh = await contentApi.mark(it.id, {
      status: mf.status, done_qty: mf.status === 'published' && done ? Number(done) : null, link: mf.link.trim() || null, note: mf.note.trim() || null,
    })
    cur.value = null
    toast.ok(t('common.saved'))
    if (fresh) await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}

// ---- the week from a file ----
const impOpen = ref(false)
const impFile = ref<File | null>(null)
const imp = ref<ContentImport | null>(null)
async function pick(e: Event) {
  const file = (e.target as HTMLInputElement).files?.[0] ?? null
  impFile.value = file
  imp.value = null
  if (!file) return
  busy.value = true
  try {
    imp.value = await contentApi.importFile(file, false)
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
    const r = await contentApi.importFile(impFile.value, true)
    if (!r.saved) return void (imp.value = r)
    impOpen.value = false
    toast.ok(t('nv.content.loaded', { n: r.rows }))
    week.value = r.weeks[0] ?? week.value
    await load()
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
function openImport() {
  imp.value = null
  impFile.value = null
  impOpen.value = true
}
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('nav.content') }}</h1></div>
    <span class="sp" />
    <template v-if="view === 'plan'">
      <UiButton icon="dl" data-testid="content-template" @click="contentApi.template()">{{ t('nv.content.template') }}</UiButton>
      <UiButton v-if="data?.can_edit" variant="primary" icon="file" data-testid="content-import" @click="openImport">{{ t('nv.content.load') }}</UiButton>
    </template>
  </div>
  <UiTabs v-model="view" :items="views" class="vtabs" />
  <SmmStats v-if="view === 'stats'" />
  <SmmCompetitors v-else-if="view === 'comp'" />
  <template v-else>
  <div class="toolbar wk">
    <UiButton size="sm" variant="ghost" icon="arrow" class="flip" :aria-label="t('nv.content.prev')" @click="shift(-7)" />
    <b class="wk-t">{{ span }}</b>
    <UiButton size="sm" variant="ghost" icon="arrow" :aria-label="t('nv.content.next')" @click="shift(7)" />
    <select v-if="data?.weeks.length" class="inp wk-s" :aria-label="t('nv.content.weeks')" :value="data.week_start" @change="week = ($event.target as HTMLSelectElement).value; load()">
      <option v-if="!data.weeks.includes(data.week_start)" :value="data.week_start">{{ span }}</option>
      <option v-for="w in data.weeks" :key="w" :value="w">{{ dmy(w, loc).slice(0, 5) }}</option>
    </select>
  </div>

  <div v-if="!data" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <UiCard v-else-if="!data.items.length">
    <UiEmptyState icon="calendar-add" :title="t('nv.content.empty')" />
  </UiCard>
  <template v-else>
    <div class="sum" :class="{ dim: loading }" data-testid="content-summary">
      <div class="sum-t tot">
        <span>{{ t('nv.content.total') }}</span><b>{{ total.done }} / {{ total.plan }}</b>
        <i class="bar"><i :style="{ width: `${Math.min(100, pct(total.plan, total.done))}%` }" /></i>
      </div>
      <div v-for="s in data.summary" :key="s.format" class="sum-t">
        <span>{{ s.format }}</span><b>{{ s.done }} / {{ s.plan }}</b>
        <i class="bar"><i :style="{ width: `${Math.min(100, pct(s.plan, s.done))}%` }" /></i>
      </div>
    </div>

    <UiCard v-for="d in days" :key="d.iso" flush class="cday" :class="{ dim: loading, now: d.iso === todayIso }">
      <div class="day-h"><b>{{ d.title }}</b><UiChip v-if="d.iso === todayIso" tone="info" small>{{ t('chats.today') }}</UiChip></div>
      <button v-for="it in d.items" :key="it.id" type="button" class="it" :data-testid="`content-item-${it.code}`" @click="open(it)">
        <span class="tm">{{ it.time ?? '' }}</span>
        <span class="fm"><b>{{ it.format }}</b><span v-if="it.qty > 1" class="muted"> × {{ it.qty }}</span></span>
        <span class="tp">
          <span class="code">{{ it.code }}</span> {{ it.topic }}
          <span class="meta">
            {{ [[it.account, it.coauthor].filter(Boolean).join(' + '), it.rubric, it.responsible].filter(Boolean).join(' · ') }}
          </span>
        </span>
        <span class="tags">
          <UiChip v-if="it.code_word" small>{{ it.code_word }}</UiChip>
          <UiChip v-if="it.todo" tone="warn" small>{{ t('nv.content.todo') }}</UiChip>
          <UiChip :tone="tone(it.status, it.late)" small>{{ it.late && it.status === 'planned' ? t('nv.content.late') : t(`nv.content.st.${it.status}`) }}<template v-if="it.status === 'published' && it.done_qty !== null && it.qty > 1"> {{ it.done_qty }}/{{ it.qty }}</template></UiChip>
        </span>
      </button>
    </UiCard>
  </template>
  </template>

  <UiDrawer :open="cur !== null" :title="cur ? `${cur.code} · ${cur.format}` : ''" @update:open="(v) => !v && (cur = null)">
    <div v-if="cur" class="stack">
      <div class="muted">{{ dmy(cur.day, loc) }}<template v-if="cur.time"> · {{ cur.time }}</template><template v-if="cur.account"> · {{ cur.account }}</template><template v-if="cur.coauthor"> + {{ cur.coauthor }}</template></div>
      <h3 class="m0">{{ cur.topic }}</h3>
      <div class="tags">
        <UiChip v-if="cur.rubric" small>{{ cur.rubric }}</UiChip><UiChip v-if="cur.code_word" small>{{ cur.code_word }}</UiChip>
        <UiChip v-if="cur.lang" small>{{ cur.lang }}</UiChip><UiChip v-if="cur.responsible" small>{{ cur.responsible }}</UiChip>
        <UiChip v-if="cur.todo" tone="warn" small>{{ t('nv.content.todo') }}</UiChip>
      </div>
      <div v-if="cur.script" class="script">{{ cur.script }}</div>
      <template v-if="data?.can_edit">
        <UiSegmented v-model="mf.status" :options="statusOptions" :label="t('nv.content.status')" size="sm" block />
        <UiInput v-if="mf.status === 'published' && (cur.qty > 1 || /сторис/i.test(cur.format))" v-model="mf.done" inputmode="numeric" :label="t('nv.content.doneQty', { n: cur.qty })" />
        <UiInput v-if="mf.status === 'published'" v-model="mf.link" :label="t('nv.content.link')" placeholder="https://instagram.com/…" :maxlength="500" />
        <UiInput v-model="mf.note" :label="t('nv.content.note')" :maxlength="500" />
      </template>
      <template v-else>
        <div><UiChip :tone="tone(cur!.status, cur!.late)" small>{{ t(`nv.content.st.${cur!.status}`) }}</UiChip></div>
        <a v-if="safeUrl(cur!.link)" :href="safeUrl(cur!.link)!" target="_blank" rel="noopener noreferrer" class="rowlink"><UiIcon name="globe" :size="14" /> {{ t('nv.content.open') }}</a>
        <div v-if="cur!.note">{{ cur!.note }}</div>
      </template>
      <div v-if="cur?.marked_by" class="muted sm">{{ t('nv.content.marked', { who: cur.marked_by, at: dmy(cur.marked_at ?? cur.day, loc) }) }}</div>
    </div>
    <template v-if="data?.can_edit" #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :loading="busy" data-testid="content-save" @click="save">{{ t('common.save') }}</UiButton>
    </template>
  </UiDrawer>

  <UiModal v-model:open="impOpen" :title="t('nv.content.load')">
    <div class="stack">
      <input type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" data-testid="content-file" @change="pick" />
      <template v-if="imp">
        <p v-if="imp.rows" class="m0" data-testid="content-preview">
          {{ t('nv.content.preview', { rows: imp.rows, weeks: imp.weeks.map((w) => dmy(w, loc).slice(0, 5)).join(', ') }) }}
          <template v-if="imp.replaced"> {{ t('nv.content.replaces', { n: imp.replaced }) }}</template>
        </p>
        <ul v-if="imp.errors.length" class="form-err m0 errs"><li v-for="e in imp.errors" :key="e">{{ e }}</li></ul>
      </template>
    </div>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :disabled="!imp || !!imp.errors.length || !imp.rows" :loading="busy" data-testid="content-import-save" @click="saveImport">{{ t('nv.content.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.wk { align-items: center; gap: 8px }
.vtabs { margin-bottom: 12px }
.wk-t { font-size: 15px; min-width: 150px; text-align: center }
.wk-s { width: auto; margin-left: auto }
.flip :deep(svg) { transform: scaleX(-1) }
.dim { opacity: 0.6 }
.sum { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 16px }
.sum-t { background: var(--surface); border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; display: grid; gap: 4px }
.sum-t span { font-size: 12.5px; color: var(--muted) }
.sum-t b { font-size: 18px }
.sum-t.tot { border-color: var(--navy-600) }
.bar { display: block; height: 5px; border-radius: 3px; background: var(--line); overflow: hidden }
.bar i { display: block; height: 100%; background: var(--ok, #14703f) }
.cday { margin-bottom: 12px }
.cday.now { border-color: var(--navy-600) }
.day-h { display: flex; align-items: center; gap: 8px; padding: 10px 14px; border-bottom: 1px solid var(--line); text-transform: capitalize }
.it { display: grid; grid-template-columns: 76px 130px minmax(0, 1fr) auto; gap: 12px; align-items: start; width: 100%; text-align: left; background: none; border: 0; border-bottom: 1px solid var(--line); padding: 10px 14px; cursor: pointer; color: inherit; font: inherit }
.it:last-child { border-bottom: 0 }
.it:hover { background: var(--navy-50) }
.tm { color: var(--muted); font-size: 13px; font-variant-numeric: tabular-nums }
.tp { min-width: 0 }
.code { font-weight: 700; color: var(--navy-600); margin-right: 4px }
.meta { display: block; font-size: 12.5px; color: var(--muted); margin-top: 2px }
.tags { display: flex; flex-wrap: wrap; gap: 4px; justify-content: flex-end }
.script { white-space: pre-wrap; background: var(--paper); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; font-size: 13.5px; max-height: 340px; overflow: auto }
.sm { font-size: 12.5px }
.errs { padding-left: 18px }
@media (max-width: 760px) {
  .it { grid-template-columns: 56px minmax(0, 1fr); }
  .fm { grid-column: 2 }
  .tp { grid-column: 1 / -1 }
  .tags { grid-column: 1 / -1; justify-content: flex-start }
}
</style>
