<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { UiButton, UiEmptyState, UiIcon, UiSkeleton } from '@/components/ui'
import { quizApi, type HostState } from '@/api/games'
import { nowMs } from '@/utils/clock'

/** The teacher's screen of a live quiz, made to be shown on the class board. */
const { t } = useI18n()
const route = useRoute()
const id = Number(route.params.id)
const st = ref<HostState | null>(null)
const gone = ref(false)
const busy = ref(false)
const endsAt = ref(0)
const tick = ref(0)
let poll: ReturnType<typeof setInterval> | null = null
let clock: ReturnType<typeof setInterval> | null = null
const left = computed(() => { void tick.value; return st.value?.status === 'question' ? Math.max(0, Math.ceil((endsAt.value - nowMs()) / 1000)) : 0 })
const last = computed(() => !!st.value && st.value.q_index + 1 >= st.value.total)
const maxCount = computed(() => Math.max(1, ...(st.value?.counts ?? [])))
const podium = computed(() => { const p = st.value?.players ?? []; return [p[1], p[0], p[2]].map((x, i) => (x ? { ...x, place: [2, 1, 3][i]! } : null)) })

function take(s: HostState) {
  st.value = s
  endsAt.value = nowMs() + s.left_ms
  if (s.status === 'finished' && poll) { clearInterval(poll); poll = null }
}
const load = () => quizApi.host(id).then(take).catch(() => { if (!st.value) gone.value = true })
async function next() {
  busy.value = true
  try { take(await quizApi.next(id)) } catch { /* toast */ } finally { busy.value = false }
}
async function stop() {
  busy.value = true
  try { take(await quizApi.finish(id)) } catch { /* toast */ } finally { busy.value = false }
}
onMounted(async () => {
  await load()
  if (st.value?.status !== 'finished') poll = setInterval(load, 1000)
  clock = setInterval(() => tick.value++, 250)
})
onBeforeUnmount(() => { if (poll) clearInterval(poll); if (clock) clearInterval(clock) })
</script>

<template>
  <UiEmptyState v-if="gone" large icon="alert" :title="t('nv.qz.gone')"><UiButton to="/quiz">{{ t('nav.quiz') }}</UiButton></UiEmptyState>
  <div v-else-if="!st" class="card card-pad"><UiSkeleton :lines="6" /></div>
  <div v-else class="qh" :data-status="st.status">
    <div class="qh-top">
      <RouterLink to="/quiz" class="qh-backlink"><UiIcon name="arrow" :size="16" style="transform: rotate(180deg)" /> {{ t('nav.quiz') }}</RouterLink>
      <b class="grow">{{ st.title }}</b>
      <span v-if="st.status !== 'lobby' && st.status !== 'finished'" class="qh-n">{{ st.q_index + 1 }} / {{ st.total }}</span>
      <UiButton v-if="st.status !== 'finished'" size="sm" variant="ghost" :disabled="busy" @click="stop">{{ t('nv.qz.stop') }}</UiButton>
    </div>

    <div v-if="st.status === 'lobby'" class="qh-lobby">
      <span>{{ t('nv.qz.enterCode') }}</span>
      <div class="qh-code" data-testid="qh-code">{{ st.code }}</div>
      <p>{{ t('nv.qz.where') }}</p>
      <div class="qh-players"><span v-for="p in st.players" :key="p.id">{{ p.name }}</span><em v-if="!st.players.length">{{ t('nv.qz.waiting') }}</em></div>
      <UiButton variant="primary" size="lg" :loading="busy" :disabled="!st.players.length" data-testid="qh-next" @click="next">{{ t('nv.qz.begin', { n: st.players.length }) }}</UiButton>
    </div>

    <template v-else-if="st.question && st.status !== 'finished'">
      <div class="qh-q">
        <div class="qh-timer" :class="{ hot: st.status === 'question' && left <= 5, done: st.status === 'reveal' }">{{ st.status === 'question' ? left : '✓' }}</div>
        <h1>{{ st.question.text }}</h1>
        <div class="qh-ans">{{ t('nv.qz.answeredN', { n: st.answered ?? 0, of: st.players.length }) }}</div>
      </div>
      <div class="qh-opts">
        <div v-for="(o, i) in st.question.options" :key="i" class="qh-opt" :class="[`c${i}`, { right: st.question.correct === i, off: st.status === 'reveal' && st.question.correct !== i }]">
          <i>{{ 'ABCD'[i] }}</i><span class="grow">{{ o }}</span>
          <template v-if="st.counts"><em>{{ st.counts[i] }}</em><div class="qh-cbar"><u :style="{ width: `${((st.counts[i] ?? 0) / maxCount) * 100}%` }" /></div></template>
        </div>
      </div>
      <div v-if="st.status === 'reveal'" class="qh-board">
        <div v-for="(p, i) in st.players.slice(0, 5)" :key="p.id"><span>{{ i + 1 }}</span><b>{{ p.name }}</b><em>{{ p.score }}</em></div>
      </div>
      <div class="qh-act"><UiButton variant="primary" size="lg" :loading="busy" data-testid="qh-next" @click="next">{{ t(st.status === 'question' ? 'nv.qz.showAnswer' : last ? 'nv.qz.results' : 'nv.qz.nextQ') }}</UiButton></div>
    </template>

    <div v-else class="qh-fin">
      <h1>{{ t('nv.qz.winners') }}</h1>
      <div class="qh-podium">
        <div v-for="(p, i) in podium" :key="i" class="qh-step" :class="p ? `p${p.place}` : 'none'">
          <template v-if="p"><b>{{ p.name }}</b><em>{{ p.score }}</em><div class="qh-block">{{ p.place }}</div></template>
        </div>
      </div>
      <div class="qh-board all">
        <div v-for="(p, i) in st.players" :key="p.id"><span>{{ i + 1 }}</span><b>{{ p.name }}</b><small>{{ t('nv.qz.rightN', { n: p.right, of: st.total }) }}</small><em>{{ p.score }}</em></div>
      </div>
      <UiButton to="/quiz" size="lg">{{ t('nv.qz.toQuizzes') }}</UiButton>
    </div>
  </div>
</template>

<style scoped>
.qh { border-radius: 22px; padding: 18px; background: linear-gradient(160deg, #0a3a8f, var(--navy)); color: #fff; min-height: calc(100dvh - 140px); display: flex; flex-direction: column; gap: 18px }
.qh-top { display: flex; align-items: center; gap: 12px; font-size: 14px }
.qh-backlink { color: #fff; opacity: .75; text-decoration: none; display: inline-flex; gap: 6px; align-items: center }
.qh-top :deep(.btn) { color: #fff }
.qh-n { padding: 4px 12px; border-radius: 999px; background: rgba(255, 255, 255, .14); font-weight: 700 }
.qh-lobby, .qh-fin { flex: 1; display: grid; justify-items: center; align-content: center; gap: 14px; text-align: center }
.qh-lobby > span { font-size: 18px; opacity: .8 }
.qh-code { font-family: var(--font-display); font-size: clamp(54px, 12vw, 120px); font-weight: 800; letter-spacing: .12em; background: #fff; color: var(--navy); border-radius: 22px; padding: 6px 28px; line-height: 1.15 }
.qh-lobby p { margin: 0; opacity: .75 }
.qh-players { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; max-width: 820px; min-height: 40px }
.qh-players span { padding: 8px 14px; border-radius: 999px; background: rgba(255, 255, 255, .14); font-weight: 600; animation: qh-in .3s ease-out }
.qh-players em { opacity: .6; font-style: normal }
@keyframes qh-in { from { transform: scale(.6); opacity: 0 } }
.qh-q { text-align: center; display: grid; justify-items: center; gap: 10px }
.qh-q h1 { font-family: var(--font-display); font-size: clamp(22px, 3.4vw, 40px); margin: 0; color: #fff; max-width: 1000px }
.qh-timer { width: 72px; height: 72px; border-radius: 50%; background: #fff; color: var(--navy); display: grid; place-items: center; font-family: var(--font-display); font-size: 28px; font-weight: 800 }
.qh-timer.hot { background: var(--red); color: #fff }
.qh-timer.done { background: #1f8f5a; color: #fff }
.qh-ans { opacity: .75; font-size: 14px }
.qh-opts { display: grid; grid-template-columns: 1fr 1fr; gap: 12px }
.qh-opt { position: relative; display: flex; align-items: center; gap: 12px; min-height: 76px; padding: 12px 16px; border-radius: 16px; font-size: clamp(16px, 2vw, 24px); font-weight: 700; border: 2px solid rgba(255, 255, 255, .25); overflow: hidden; transition: opacity .3s }
.qh-opt i { width: 36px; height: 36px; border-radius: 10px; background: rgba(255, 255, 255, .22); display: grid; place-items: center; font-style: normal; flex: none }
.qh-opt em { font-style: normal; font-family: var(--font-display) }
.c0 { background: #123d8f } .c1 { background: var(--red) } .c2 { background: #1f8f5a } .c3 { background: #b9770a }
.qh-opt.off { opacity: .35 }
.qh-opt.right { border-color: #fff; box-shadow: 0 0 0 3px rgba(255, 255, 255, .35) }
.qh-cbar { position: absolute; left: 0; right: 0; bottom: 0; height: 5px; background: rgba(0, 0, 0, .18) }
.qh-cbar u { display: block; height: 100%; background: #fff }
.qh-board { display: grid; gap: 6px; max-width: 560px; width: 100%; margin: 0 auto }
.qh-board > div { display: flex; gap: 12px; align-items: center; padding: 10px 14px; border-radius: 12px; background: rgba(255, 255, 255, .1) }
.qh-board span { width: 22px; opacity: .7 } .qh-board b { flex: 1; text-align: left } .qh-board em { font-style: normal; font-weight: 700 } .qh-board small { opacity: .7 }
.qh-act { display: flex; justify-content: center; margin-top: auto }
.qh-fin h1 { font-family: var(--font-display); color: #fff; margin: 0 }
.qh-podium { display: flex; align-items: flex-end; gap: 10px; justify-content: center }
.qh-step { width: min(28vw, 170px); display: grid; gap: 4px; justify-items: center }
.qh-step b { overflow-wrap: anywhere } .qh-step em { font-style: normal; opacity: .8 }
.qh-block { width: 100%; border-radius: 14px 14px 0 0; display: grid; place-items: center; font-family: var(--font-display); font-size: 34px; font-weight: 800 }
.p1 .qh-block { height: 130px; background: linear-gradient(#ffd978, #f2a516); color: #7a4a00 }
.p2 .qh-block { height: 95px; background: #d5dbe6; color: #3d4a61 }
.p3 .qh-block { height: 70px; background: #d9a273; color: #5c3410 }
@media (max-width: 640px) { .qh-opts { grid-template-columns: 1fr } }
@media (prefers-reduced-motion: reduce) { .qh-players span { animation: none } }
</style>
