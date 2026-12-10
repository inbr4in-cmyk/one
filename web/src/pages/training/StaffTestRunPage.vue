<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { UiButton, UiCard, UiChip, UiEmptyState, UiPrompt, UiSkeleton } from '@/components/ui'
import { staffTestsApi, type StItem, type StPaper } from '@/api/stafftests'
import { apiErr } from '@/utils/err'
import { nowMs } from '@/utils/clock'

const { t } = useI18n()
const route = useRoute()
const id = computed(() => Number(route.params.id))
const head = ref<StItem | null>(null)
const paper = ref<StPaper | null>(null)
const answers = reactive<Record<string, number | string>>({})
const loading = ref(true)
const error = ref<string | null>(null)
const busy = ref(false)
const asking = ref(false)
const left = ref<number | null>(null)
const LETTERS = 'ABCDEFGH'
let tick: number | undefined
let dirty = false
let lastSave = 0

const filled = (q: { id: string }) => answers[q.id] !== undefined && String(answers[q.id]).trim() !== ''
const answered = computed(() => paper.value?.questions.filter(filled).length ?? 0)
const clock = computed(() => {
  if (left.value === null) return ''
  const s = Math.max(0, left.value)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
})

function take(p: StPaper) {
  paper.value = p
  for (const k of Object.keys(answers)) delete answers[k]
  Object.assign(answers, p.answers)
  window.clearInterval(tick)
  if (p.status === 'in_progress') tick = window.setInterval(beat, 1000)
  beat()
}
async function beat() {
  const p = paper.value
  if (!p || p.status !== 'in_progress') return
  if (p.deadline) {
    left.value = Math.round((new Date(p.deadline).getTime() - nowMs()) / 1000)
    if (left.value <= 0) return finish()
  }
  if (dirty && nowMs() - lastSave > 5000) {
    dirty = false
    lastSave = nowMs()
    staffTestsApi.save(p.id, { ...answers }).catch(() => (dirty = true))
  }
}
function set(qid: string, v: number | string) {
  answers[qid] = v
  dirty = true
}
async function begin() {
  busy.value = true
  error.value = null
  try {
    take(await staffTestsApi.start(id.value))
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
async function finish() {
  const p = paper.value
  if (!p || busy.value) return
  window.clearInterval(tick)
  busy.value = true
  try {
    take(await staffTestsApi.finish(p.id, { ...answers }))
    asking.value = false
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
    tick = window.setInterval(beat, 1000)
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  const list = await staffTestsApi.list().catch(() => null)
  head.value = list?.items.find((x) => x.id === id.value) ?? null
  const mine = head.value?.mine
  // an attempt that is going on or is over is shown at once; a new one starts by the button
  if (mine && (mine.status === 'in_progress' || !head.value?.can_start)) await begin().catch(() => undefined)
  if (mine && mine.status !== 'in_progress' && !paper.value) error.value = null
  loading.value = false
})
onBeforeUnmount(() => {
  window.clearInterval(tick)
  const p = paper.value
  if (p?.status === 'in_progress' && dirty) staffTestsApi.save(p.id, { ...answers }).catch(() => undefined)
})
</script>

<template>
  <UiCard v-if="loading"><UiSkeleton :lines="6" /></UiCard>
  <UiEmptyState v-else-if="!head" large icon="tests" :title="t('errors.notFound')"><UiButton to="/training?tab=exams">{{ t('training.st.toList') }}</UiButton></UiEmptyState>

  <template v-else-if="!paper">
    <nav class="crumbs" :aria-label="t('common.breadcrumbs')"><RouterLink to="/training?tab=exams">{{ t('nav.training') }}</RouterLink> / <span>{{ head.title }}</span></nav>
    <div class="ph"><div><h1>{{ head.title }}</h1><p>{{ t('training.st.info', { q: head.questions, max: head.max_score }) }}<template v-if="head.minutes"> · {{ t('training.st.minutes', { n: head.minutes }) }}</template></p></div></div>
    <UiCard>
      <p v-if="head.description" class="pre st-intro">{{ head.description }}</p>
      <p v-if="head.mine?.status === 'done'" class="muted">{{ t('training.st.yourScore') }}: <b>{{ t('training.st.result', { score: head.mine.score, max: head.mine.max_score }) }}</b></p>
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
      <UiButton v-if="head.can_start" variant="primary" size="lg" :loading="busy" @click="begin">{{ t('training.st.begin') }}</UiButton>
    </UiCard>
  </template>

  <template v-else-if="paper.status === 'in_progress'">
    <div class="st-top">
      <div class="grow"><b>{{ paper.title }}</b><span v-if="paper.variant" class="muted"> · {{ t('training.st.variant') }} {{ paper.variant }}</span>
        <div class="muted st-small">{{ t('training.st.answered', { n: answered, total: paper.questions.length }) }}</div></div>
      <UiChip v-if="paper.deadline" :tone="left !== null && left < 120 ? 'red' : 'info'" icon="clock">{{ t('training.st.timeLeft') }} {{ clock }}</UiChip>
      <UiButton variant="primary" @click="asking = true">{{ t('training.st.finish') }}</UiButton>
    </div>
    <p v-if="error" class="form-err" role="alert">{{ error }}</p>
    <UiCard v-for="(q, n) in paper.questions" :key="q.id" class="st-q">
      <p class="st-qt"><b>{{ n + 1 }}.</b> <span class="pre">{{ q.text }}</span> <span class="muted st-small">({{ q.points }})</span></p>
      <div v-if="q.kind === 'single'" class="st-opts" role="radiogroup">
        <button v-for="(o, i) in q.options" :key="i" type="button" class="st-o" role="radio" :aria-checked="answers[q.id] === i" @click="set(q.id, i)">
          <span class="st-l">{{ LETTERS[i] }}</span><span>{{ o }}</span>
        </button>
      </div>
      <textarea v-else class="st-ta" rows="6" maxlength="8000" :placeholder="t('training.st.yourAnswer')" :value="String(answers[q.id] ?? '')" @input="set(q.id, ($event.target as HTMLTextAreaElement).value)" />
    </UiCard>
    <div class="toolbar"><span class="sp" /><UiButton variant="primary" size="lg" @click="asking = true">{{ t('training.st.finish') }}</UiButton></div>
    <UiPrompt v-model:open="asking" :title="t('training.st.finishTitle')" :text="t('training.st.finishText', { n: paper.questions.length - answered })" :confirm-label="t('training.st.finish')" :busy="busy" @confirm="finish" />
  </template>

  <template v-else>
    <nav class="crumbs" :aria-label="t('common.breadcrumbs')"><RouterLink to="/training?tab=exams">{{ t('nav.training') }}</RouterLink> / <span>{{ paper.title }}</span></nav>
    <UiCard>
      <div class="st-done">
        <h2>{{ t('training.st.doneTitle') }}</h2>
        <template v-if="paper.status === 'done'">
          <p class="st-score num">{{ paper.score }} <span class="muted">/ {{ paper.max_score }}</span></p>
          <p v-if="paper.scale" class="muted pre">{{ paper.scale }}</p>
          <p v-if="paper.comment" class="pre"><b>{{ t('training.st.comment') }}:</b> {{ paper.comment }}</p>
        </template>
        <p v-else class="muted">{{ t('training.st.doneWait') }}</p>
        <UiButton to="/training?tab=exams">{{ t('training.st.toList') }}</UiButton>
      </div>
    </UiCard>
  </template>
</template>

<style scoped>
.st-top { position: sticky; top: calc(var(--top-h, 64px) + 8px); z-index: 5; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; padding: 12px 16px; margin-bottom: 14px; background: var(--surface); border: 1px solid var(--line); border-radius: 12px }
.st-small { font-size: 12.5px }
.st-intro { margin-top: 0 }
.st-q { margin-bottom: 12px }
.st-qt { margin: 0 0 12px; line-height: 1.45 }
.st-opts { display: flex; flex-direction: column; gap: 8px }
.st-o { display: flex; gap: 12px; align-items: center; text-align: left; padding: 11px 14px; border: 1px solid var(--line); border-radius: 10px; background: var(--surface); color: var(--ink); font-size: 14.5px; transition: border-color var(--t-fast) var(--ease-out), background var(--t-fast) var(--ease-out) }
.st-o:hover { border-color: var(--navy-600) }
.st-o[aria-checked="true"] { border-color: var(--btn-navy); background: color-mix(in srgb, var(--btn-navy) 9%, var(--surface)) }
.st-l { flex: none; width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center; font-weight: 700; font-size: 13px; background: var(--bg); border: 1px solid var(--line) }
.st-o[aria-checked="true"] .st-l { background: var(--btn-navy); border-color: var(--btn-navy); color: #fff }
.st-ta { width: 100%; border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; background: var(--surface); color: var(--ink); font: inherit; resize: vertical }
.st-done { display: flex; flex-direction: column; gap: 10px; align-items: flex-start }
.st-done h2 { margin: 0 }
.st-score { font-size: 40px; font-weight: 800; margin: 0 }
.sp { flex: 1 }
</style>
