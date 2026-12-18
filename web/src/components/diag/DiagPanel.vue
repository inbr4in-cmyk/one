<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiEmptyState, UiIcon, UiSegmented, UiSkeleton } from '@/components/ui'
import DiagFrame from './DiagFrame.vue'
import { diagApi, type DiagKind, type Diagnostic } from '@/api/diagnostics'
import { useAuthStore } from '@/stores/auth'
import { useToastStore } from '@/stores/toast'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Диагностика» in the lead card and the student card (owner, 18.12.2026): give the test link (kids / adults),
 *  see the level it suggests, open the full report, a retake after a level with the difference. */
const props = defineProps<{ leadId?: number; studentId?: number; compact?: boolean }>()
const { t, locale } = useI18n()
const loc = locale as unknown as { value: Locale }
const auth = useAuthStore()
const toast = useToastStore()
const rows = ref<Diagnostic[] | null>(null)
const kind = ref<DiagKind>('kids')
const busy = ref(false)
const report = ref<{ id: number; html: string; edit: boolean } | null>(null)
const canSend = computed(() => auth.can('diag.send'))
const hasDone = computed(() => (rows.value ?? []).some((r) => r.status === 'done'))

async function load() {
  rows.value = await (props.studentId ? diagApi.ofStudent(props.studentId) : diagApi.ofLead(props.leadId!)).catch(() => [])
}
const url = (token: string) => `${location.origin}/diag/${token}`
async function copy(token: string) {
  try { await navigator.clipboard.writeText(url(token)); toast.ok(t('nv.dg.copied')) } catch { toast.show(url(token), 'info', 0) }
}
async function send() {
  busy.value = true
  try {
    const l = await (props.studentId ? diagApi.sendStudent(props.studentId, kind.value) : diagApi.sendLead(props.leadId!, kind.value))
    await load()
    await copy(l.token)
  } catch { /* the toast came from http */ } finally { busy.value = false }
}
async function cancel(d: Diagnostic) {
  await diagApi.cancel(d.id).catch(() => null)
  await load()
}
async function open(d: Diagnostic) {
  const r = await diagApi.report(d.id).catch(() => null)
  if (r) report.value = { id: d.id, html: r.html, edit: r.can_edit }
}
let saveT: ReturnType<typeof setTimeout> | null = null
function onResult(rec: Record<string, unknown>) {
  if (!report.value?.edit) return
  const id = report.value.id
  if (saveT) clearTimeout(saveT)
  saveT = setTimeout(async () => { await diagApi.saveRecord(id, rec).catch(() => null); await load() }, 600)
}
const sign = (n: number) => (n > 0 ? `+${n}` : String(n))
onMounted(load)
</script>

<template>
  <component :is="props.compact ? 'section' : UiCard" class="dg" data-testid="diag-panel" :title="props.compact ? undefined : t('nv.dg.title')">
    <h4 v-if="props.compact" class="sec-h">{{ t('nv.dg.title') }}</h4>
    <div v-if="canSend" class="dg-send">
      <UiSegmented v-model="kind" :options="[{ value: 'kids', label: t('nv.dg.kids') }, { value: 'adults', label: t('nv.dg.adults') }]" size="sm" />
      <UiButton size="sm" variant="navy" icon="level-test" :loading="busy" data-testid="diag-send" @click="send">{{ hasDone ? t('nv.dg.again') : t('nv.dg.send') }}</UiButton>
    </div>
    <UiSkeleton v-if="!rows" :lines="3" />
    <UiEmptyState v-else-if="!rows.length && !props.compact" icon="tests" :title="t('nv.dg.none')" />
    <ul v-else class="dg-list">
      <li v-for="d in rows" :key="d.id" class="dg-row">
        <div class="dg-top">
          <b>{{ d.kind_name }}</b>
          <span class="muted">{{ dmy(d.done_at ?? d.created_at, loc.value) }}</span>
          <UiChip v-if="d.status === 'sent'" tone="warn" small>{{ t('nv.dg.waiting') }}</UiChip>
          <UiChip v-else-if="d.pending" tone="warn" small>{{ t('nv.dg.pending') }}</UiChip>
        </div>
        <template v-if="d.status === 'done'">
          <div class="dg-lv"><span class="dg-score">{{ d.score }}%</span> {{ d.level_name }}<span v-if="d.level_code" class="muted"> · {{ d.level_code }}</span></div>
          <div class="dg-parts"><span v-for="p in d.parts" :key="p.key">{{ p.name }} {{ p.value }}%</span></div>
          <div v-if="d.diff" class="dg-diff" data-testid="diag-diff">
            <UiIcon name="arrow" :size="14" />
            {{ t('nv.dg.since', { date: d.diff.from_date ? dmy(d.diff.from_date, loc.value) : '' }) }}:
            <b :class="d.diff.score >= 0 ? 'up' : 'down'">{{ sign(d.diff.score) }}%</b>
            <template v-if="d.diff.from_level && d.diff.from_level !== d.level_name"> · {{ d.diff.from_level }} → {{ d.level_name }}</template>
            <span v-for="p in d.diff.parts" :key="p.key" class="muted"> · {{ p.name }} {{ sign(p.value) }}</span>
          </div>
          <UiButton size="sm" variant="ghost" icon="eye" @click="open(d)">{{ t('nv.dg.report') }}</UiButton>
        </template>
        <div v-else class="dg-acts">
          <UiButton size="sm" variant="ghost" icon="clip" @click="copy(d.token!)">{{ t('nv.dg.copy') }}</UiButton>
          <UiButton v-if="canSend" size="sm" variant="ghost" icon="x" @click="cancel(d)">{{ t('nv.dg.cancel') }}</UiButton>
        </div>
      </li>
    </ul>
    <Teleport to="body">
      <div v-if="report" class="dg-over" role="dialog" :aria-label="t('nv.dg.report')">
        <div class="dg-bar"><b>{{ t('nv.dg.report') }}</b><UiButton size="sm" icon="x" @click="report = null; load()">{{ t('common.close') }}</UiButton></div>
        <DiagFrame :html="report.html" :title="t('nv.dg.report')" class="dg-frame" @result="onResult" />
      </div>
    </Teleport>
  </component>
</template>

<style scoped>
.dg-send { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-bottom: 10px }
.dg-list { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px }
.dg-row { border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; display: grid; gap: 6px }
.dg-top { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
.dg-lv { font-weight: 600 }
.dg-score { font-size: 20px; font-weight: 800; color: var(--navy, #1638c9); margin-right: 6px }
.dg-parts { display: flex; flex-wrap: wrap; gap: 4px 12px; font-size: 13px; color: var(--muted) }
.dg-diff { font-size: 13px }
.dg-diff .up { color: #2aa84a } .dg-diff .down { color: #e3262f }
.dg-acts { display: flex; gap: 6px; flex-wrap: wrap }
.dg-over { position: fixed; inset: 0; z-index: 300; background: var(--bg, #fff); display: flex; flex-direction: column }
.dg-bar { display: flex; justify-content: space-between; align-items: center; padding: 8px 16px; border-bottom: 1px solid var(--line) }
.dg-frame { flex: 1; min-height: 0 }
</style>
