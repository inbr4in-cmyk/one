<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { UiButton, UiChip, UiEmptyState, UiIcon, UiSegmented, UiSkeleton } from '@/components/ui'
import { sayWord, vocabApi, type MyWords, type VocabQuestion, type VocabReview } from '@/api/vocab'
import { usePortalStore } from '@/stores/portal'
import { apiErr } from '@/utils/err'

/** The words of a homework (owner, 11.12.2026): cards with the transcription and the voice, the whole list, and a check taken once. */
const { t, locale } = useI18n()
const route = useRoute()
const portal = usePortalStore()
const hid = computed(() => Number(route.params.hid))
const tid = computed(() => Number(route.params.tid))
const data = ref<MyWords | null>(null)
const failed = ref(false)
const tab = ref<'learn' | 'list' | 'test'>('learn')
const kk = computed(() => locale.value === 'kk')
const tr = (w: { ru: string | null; kk: string | null }) => (kk.value ? w.kk || w.ru : w.ru || w.kk) ?? ''

// learning: «Знаю» takes the card out, «Повторить» sends it to the end of the pile
const pile = ref<number[]>([])
const shown = ref(false)
const card = computed(() => (data.value && pile.value.length ? data.value.words[pile.value[0]!] ?? null : null))
function restart() {
  pile.value = (data.value?.words ?? []).map((_, i) => i)
  shown.value = false
}
function step(know: boolean) {
  const [first, ...rest] = pile.value
  pile.value = know || first === undefined ? rest : [...rest, first]
  shown.value = false
  if (card.value) sayWord(card.value.en)
}

// the check: the questions come from the server without their keys
const canTake = computed(() => portal.me?.kind === 'student')
const qs = ref<VocabQuestion[] | null>(null)
const qi = ref(0)
const answers = ref<(number | null)[]>([])
const busy = ref(false)
const error = ref<string | null>(null)
const result = ref<{ score: number; total: number; review: VocabReview[] } | null>(null)
const q = computed(() => qs.value?.[qi.value] ?? null)
const optText = (o: { en?: string; ru?: string | null; kk?: string | null }) => o.en ?? tr({ ru: o.ru ?? null, kk: o.kk ?? null })

async function load() {
  const id = portal.child?.id
  data.value = null
  failed.value = false
  qs.value = null
  result.value = null
  if (!id) return
  try {
    const d = await vocabApi.mine(id, hid.value, tid.value)
    data.value = d
    if (d.done && d.review) result.value = { score: d.score ?? 0, total: d.total ?? d.review.length, review: d.review }
    restart()
  } catch {
    failed.value = true
  }
}
watch([() => portal.child?.id, hid, tid], load, { immediate: true })

async function begin() {
  const id = portal.child?.id
  if (!id) return
  busy.value = true
  error.value = null
  try {
    qs.value = (await vocabApi.start(id, hid.value, tid.value)).questions
    answers.value = qs.value.map(() => null)
    qi.value = 0
    if (q.value?.kind === 'audio') sayWord(q.value.say)
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
async function next() {
  const id = portal.child?.id
  if (!id || !qs.value) return
  if (qi.value < qs.value.length - 1) {
    qi.value++
    if (q.value?.kind === 'audio') sayWord(q.value.say)
    return
  }
  busy.value = true
  error.value = null
  try {
    result.value = await vocabApi.finish(id, hid.value, tid.value, answers.value)
    qs.value = null
    if (data.value) Object.assign(data.value, { done: true, score: result.value.score, total: result.value.total })
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
const tabs = computed(() => (['learn', 'list', 'test'] as const).map((v) => ({ value: v, label: t(`nv.vc.${v}`) })))
</script>

<template>
  <div class="ph">
    <div>
      <RouterLink to="/portal/homework" class="muted" style="font-size: 13px">‹ {{ t('nv.vc.back') }}</RouterLink>
      <h1>{{ data ? data.title : t('nv.vc.title') }}</h1>
      <p v-if="data">{{ data.level }} · {{ t('nv.vc.words', { n: data.count }) }}</p>
    </div>
  </div>
  <div v-if="!data && !failed" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <UiEmptyState v-else-if="failed || !data" icon="alert" :title="t('errors.generic')"><UiButton @click="load">{{ t('common.retry') }}</UiButton></UiEmptyState>
  <div v-else class="vc" data-testid="words-page">
    <UiSegmented v-if="!qs" v-model="tab" :options="tabs" :label="t('nv.vc.title')" />

    <template v-if="tab === 'learn' && !qs">
      <div v-if="card" class="card vc-card" data-testid="word-card">
        <span class="muted">{{ data.words.length - pile.length + 1 }} / {{ data.words.length }}</span>
        <div class="vc-word">{{ card.en }}</div>
        <div v-if="card.ipa" class="vc-ipa">{{ card.ipa }}</div>
        <div class="row-acts">
          <UiButton icon="listening" variant="primary" @click="sayWord(card.en)">{{ t('nv.vc.listen') }}</UiButton>
          <UiButton @click="sayWord(card.en, true)">{{ t('nv.vc.slow') }}</UiButton>
        </div>
        <template v-if="shown">
          <div class="vc-tr">{{ card.ru }}</div>
          <div v-if="card.kk" class="vc-tr kk">{{ card.kk }}</div>
          <div v-if="card.ex" class="muted">{{ card.ex }}</div>
        </template>
        <UiButton v-else variant="ghost" data-testid="word-show" @click="shown = true">{{ t('nv.vc.show') }}</UiButton>
        <div class="vc-two">
          <UiButton data-testid="word-again" @click="step(false)">{{ t('nv.vc.again') }}</UiButton>
          <UiButton variant="navy" data-testid="word-know" @click="step(true)">{{ t('nv.vc.know') }}</UiButton>
        </div>
      </div>
      <div v-else class="card vc-card">
        <UiIcon name="ok" :size="24" />
        <b>{{ t('nv.vc.allKnown') }}</b>
        <div class="row-acts"><UiButton @click="restart">{{ t('nv.vc.restart') }}</UiButton><UiButton variant="navy" @click="tab = 'test'">{{ t('nv.vc.test') }}</UiButton></div>
      </div>
    </template>

    <div v-else-if="tab === 'list' && !qs" class="card vc-list">
      <div v-for="(w, i) in data.words" :key="i" class="vc-row">
        <div class="grow"><b>{{ w.en }}</b> <span v-if="w.ipa" class="vc-ipa sm">{{ w.ipa }}</span><div class="muted">{{ [w.ru, w.kk].filter(Boolean).join(' · ') }}</div></div>
        <UiButton size="sm" variant="ghost" icon="listening" :aria-label="t('nv.vc.listen')" @click="sayWord(w.en)" />
      </div>
    </div>

    <template v-else>
      <div v-if="result" class="card vc-card" data-testid="words-result">
        <span class="muted">{{ t('nv.vc.result') }}</span>
        <div class="vc-score num">{{ result.score }} / {{ result.total }}</div>
        <div class="vc-review">
          <div v-for="(r, i) in result.review" :key="i" class="vc-row"><UiIcon :name="r.ok ? 'ok' : 'x'" :size="16" :class="r.ok ? 'okc' : 'redc'" /><div class="grow"><b>{{ r.en }}</b><div class="muted">{{ tr(r) }}</div></div></div>
        </div>
      </div>
      <div v-else-if="q && qs" class="card vc-card" data-testid="words-quiz">
        <span class="muted">{{ t('nv.vc.q', { n: qi + 1, m: qs.length }) }}</span>
        <div class="vc-bar"><i :style="{ width: `${((qi + (answers[qi] !== null ? 1 : 0)) / qs.length) * 100}%` }" /></div>
        <span>{{ t(`nv.vc.${q.kind}`) }}</span>
        <template v-if="q.kind === 'en2tr'"><div class="vc-word">{{ q.en }}</div><div v-if="q.ipa" class="vc-ipa">{{ q.ipa }}</div></template>
        <div v-else-if="q.kind === 'tr2en'" class="vc-word sm">{{ tr(q) }}</div>
        <UiButton v-else icon="listening" variant="primary" @click="sayWord(q.say)">{{ t('nv.vc.listen') }}</UiButton>
        <div class="vc-opts">
          <button v-for="(o, i) in q.options" :key="i" type="button" class="vc-opt" :class="{ on: answers[qi] === i }" :data-testid="`word-opt-${i}`" @click="answers[qi] = i">{{ optText(o) }}</button>
        </div>
        <p v-if="error" class="form-err" role="alert">{{ error }}</p>
        <UiButton variant="navy" :disabled="answers[qi] === null" :loading="busy" data-testid="word-next" @click="next">{{ qi === qs.length - 1 ? t('nv.vc.finish') : t('nv.vc.next') }}</UiButton>
      </div>
      <div v-else class="card vc-card">
        <UiIcon name="tests" :size="24" />
        <p class="m0">{{ t('nv.vc.startText', { n: data.questions }) }}</p>
        <UiChip v-if="data.started" tone="warn">{{ t('nv.vc.leave') }}</UiChip>
        <p v-if="error" class="form-err" role="alert">{{ error }}</p>
        <UiButton v-if="canTake" variant="primary" :loading="busy" data-testid="words-start" @click="begin">{{ t('nv.vc.start') }}</UiButton>
        <span v-else class="muted">{{ t('nv.vc.onlyStudent') }}</span>
      </div>
    </template>
  </div>
</template>

<style scoped>
.vc { display: flex; flex-direction: column; gap: 14px; max-width: 560px }
.vc-card { display: flex; flex-direction: column; align-items: center; text-align: center; gap: 12px; padding: 24px 18px }
.vc-word { font-family: var(--font-display); font-size: 30px; font-weight: 600; color: var(--navy); overflow-wrap: anywhere }
.vc-word.sm { font-size: 22px }
.vc-ipa { font-size: 19px; color: var(--muted); font-family: 'Noto Sans', 'Segoe UI', Arial, sans-serif }
.vc-ipa.sm { font-size: 13px }
.vc-tr { font-size: 18px; font-weight: 600 }
.vc-tr.kk { font-weight: 500; color: var(--muted) }
.vc-two { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; width: 100% }
.vc-list { padding: 6px 16px }
.vc-row { display: flex; align-items: center; gap: 10px; padding: 9px 0; border-top: 1px solid var(--line); text-align: left; width: 100% }
.vc-row:first-child { border-top: 0 }
.vc-row .grow { flex: 1; min-width: 0 }
.vc-row .muted { font-size: 13px }
.vc-score { font-family: var(--font-display); font-size: 40px; font-weight: 600; color: var(--navy) }
.vc-review { width: 100% }
.vc-bar { width: 100%; height: 6px; border-radius: 3px; background: var(--line); overflow: hidden }
.vc-bar i { display: block; height: 100%; background: var(--red, #bb1027) }
.vc-opts { display: flex; flex-direction: column; gap: 8px; width: 100% }
.vc-opt { text-align: left; padding: 12px 14px; border: 1.5px solid var(--line); border-radius: 12px; background: var(--surface); color: var(--ink); font: inherit; font-weight: 500; cursor: pointer }
.vc-opt.on { border-color: var(--navy); background: var(--navy-50) }
.okc { color: #14703f }
</style>
