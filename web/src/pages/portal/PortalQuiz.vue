<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { UiButton, UiEmptyState, UiSkeleton } from '@/components/ui'
import { quizApi, type PlayerState } from '@/api/games'
import { usePortalStore } from '@/stores/portal'
import { nowMs } from '@/utils/clock'

/** The class quiz on the student's phone: the question, four big answers, the place after every question. */
const { t } = useI18n()
const route = useRoute()
const portal = usePortalStore()
const id = Number(route.params.id)
const st = ref<PlayerState | null>(null)
const gone = ref(false)
const sent = ref<number | null>(null)
const endsAt = ref(0)
const tick = ref(0)
let poll: ReturnType<typeof setInterval> | null = null
let clock: ReturnType<typeof setInterval> | null = null
const left = computed(() => { void tick.value; return st.value?.status === 'question' ? Math.max(0, Math.ceil((endsAt.value - nowMs()) / 1000)) : 0 })
const choice = computed(() => st.value?.choice ?? sent.value)

async function load() {
  const c = portal.child
  if (!c) return
  try {
    const prev = st.value
    const s = await quizApi.state(id, c.id)
    if (!prev || prev.q_index !== s.q_index) sent.value = null
    st.value = s
    endsAt.value = nowMs() + s.left_ms
    if (s.status === 'finished' && poll) { clearInterval(poll); poll = null }
  } catch {
    if (!st.value) gone.value = true
  }
}
async function answer(i: number) {
  const c = portal.child
  if (!c || !st.value || st.value.status !== 'question' || choice.value != null) return
  sent.value = i
  await quizApi.answer(id, c.id, i).catch(() => load())
}
onMounted(async () => {
  if (!portal.me) await portal.load()
  await load()
  poll = setInterval(load, 1000)
  clock = setInterval(() => tick.value++, 250)
})
onBeforeUnmount(() => { if (poll) clearInterval(poll); if (clock) clearInterval(clock) })
</script>

<template>
  <div class="qp">
    <UiEmptyState v-if="gone" large icon="alert" :title="t('nv.qz.gone')"><UiButton to="/portal/games">{{ t('nv.gm.toList') }}</UiButton></UiEmptyState>
    <div v-else-if="!st" class="card card-pad"><UiSkeleton :lines="5" /></div>

    <div v-else-if="st.status === 'lobby'" class="qp-wait">
      <div class="qp-pulse" />
      <h1>{{ st.title }}</h1>
      <p>{{ t('nv.qz.youIn') }}</p>
      <span class="qp-chip">{{ t('nv.qz.playersN', { n: st.players }) }}</span>
    </div>

    <template v-else-if="st.status === 'question' || st.status === 'reveal'">
      <div class="qp-top"><span>{{ st.q_index + 1 }} / {{ st.total }}</span><span v-if="st.status === 'question'" class="qp-time" :class="{ hot: left <= 5 }">{{ left }}</span><span>{{ st.score }}</span></div>
      <div class="qp-q">{{ st.question?.text }}</div>
      <div class="qp-opts">
        <button v-for="(o, i) in st.question?.options" :key="i" type="button" class="qp-opt" :class="[`c${i}`, { sel: choice === i, dim: choice != null && choice !== i && st.status === 'question', right: st.status === 'reveal' && st.question?.correct === i, wrong: st.status === 'reveal' && choice === i && st.question?.correct !== i, off: st.status === 'reveal' && st.question?.correct !== i }]" :disabled="st.status !== 'question' || choice != null" :data-testid="`qp-opt-${i}`" @click="answer(i)">
          <i>{{ 'ABCD'[i] }}</i><span>{{ o }}</span>
        </button>
      </div>
      <div v-if="st.status === 'question' && choice != null" class="qp-note">{{ t('nv.qz.sent') }}</div>
      <div v-if="st.status === 'reveal'" class="qp-res" :class="{ ok: (st.points ?? 0) > 0 }">
        <b>{{ (st.points ?? 0) > 0 ? `+${st.points}` : t(choice == null ? 'nv.qz.noAnswer' : 'nv.qz.wrong') }}</b>
        <span>{{ t('nv.qz.place', { n: st.place, of: st.players }) }}</span>
      </div>
    </template>

    <div v-else class="qp-fin">
      <div class="qp-medal" :class="`p${Math.min(st.place, 4)}`">{{ st.place }}</div>
      <h1>{{ t('nv.qz.yourPlace', { n: st.place }) }}</h1>
      <p>{{ t('nv.qz.scoreRight', { s: st.score, r: st.right, of: st.total }) }}</p>
      <ol class="qp-toplist"><li v-for="(p, i) in st.top" :key="i" :class="{ me: p.me }"><span>{{ i + 1 }}</span><b>{{ p.name }}</b><em>{{ p.score }}</em></li></ol>
      <UiButton variant="primary" size="lg" block to="/portal/games">{{ t('nv.gm.toList') }}</UiButton>
    </div>
  </div>
</template>

<style scoped>
.qp { max-width: 560px; margin: 0 auto }
.qp-wait, .qp-fin { border-radius: 22px; padding: 40px 20px; background: linear-gradient(160deg, #0a3a8f, var(--navy)); color: #fff; text-align: center; display: grid; gap: 10px; justify-items: center }
.qp-wait h1, .qp-fin h1 { font-family: var(--font-display); font-size: 22px; margin: 0; color: #fff }
.qp-wait p, .qp-fin p { margin: 0; opacity: .8 }
.qp-chip { padding: 6px 14px; border-radius: 999px; background: rgba(255, 255, 255, .14); font-weight: 600; font-size: 14px }
.qp-pulse { width: 56px; height: 56px; border-radius: 50%; background: var(--red); animation: qp-pulse 1.4s ease-in-out infinite }
@keyframes qp-pulse { 50% { transform: scale(1.25); opacity: .6 } }
.qp-top { display: flex; justify-content: space-between; align-items: center; font-weight: 700; color: var(--muted); margin-bottom: 12px }
.qp-time { width: 46px; height: 46px; border-radius: 50%; display: grid; place-items: center; background: var(--navy); color: #fff; font-family: var(--font-display); font-size: 18px }
.qp-time.hot { background: var(--red) }
.qp-q { border-radius: 16px; background: var(--surface); border: 1px solid var(--line); padding: 22px 16px; text-align: center; font-size: 20px; font-weight: 700; margin-bottom: 14px; color: var(--ink) }
.qp-opts { display: grid; gap: 10px }
.qp-opt { display: flex; align-items: center; gap: 12px; min-height: 64px; padding: 10px 14px; border-radius: 16px; border: 0; border-bottom: 4px solid rgba(0, 0, 0, .18); color: #fff; font-size: 17px; font-weight: 700; text-align: left; cursor: pointer; transition: transform .1s, opacity .2s }
.qp-opt i { width: 32px; height: 32px; border-radius: 9px; background: rgba(255, 255, 255, .22); display: grid; place-items: center; font-style: normal; flex: none }
.qp-opt:active { transform: translateY(2px) }
.c0 { background: var(--navy) } .c1 { background: var(--red) } .c2 { background: #1f8f5a } .c3 { background: #b9770a }
.qp-opt.dim, .qp-opt.off { opacity: .35 }
.qp-opt.sel { box-shadow: 0 0 0 3px var(--surface), 0 0 0 6px var(--ink) }
.qp-opt.right { opacity: 1; background: #1f8f5a }
.qp-opt.wrong { opacity: 1; background: var(--red) }
.qp-note { text-align: center; color: var(--muted); margin-top: 14px; font-weight: 600 }
.qp-res { margin-top: 14px; border-radius: 16px; padding: 14px; text-align: center; background: var(--red-100); color: var(--red-ink); display: grid; gap: 2px }
.qp-res.ok { background: var(--ok-bg); color: var(--ok) }
.qp-res b { font-family: var(--font-display); font-size: 22px }
.qp-medal { width: 96px; height: 96px; border-radius: 50%; display: grid; place-items: center; font-family: var(--font-display); font-size: 40px; font-weight: 800; background: rgba(255, 255, 255, .14) }
.qp-medal.p1 { background: radial-gradient(circle at 35% 30%, #ffd978, #f2a516); color: #7a4a00 }
.qp-medal.p2 { background: #d5dbe6; color: #3d4a61 }
.qp-medal.p3 { background: #d9a273; color: #5c3410 }
.qp-toplist { list-style: none; padding: 0; margin: 8px 0; width: 100%; display: grid; gap: 6px }
.qp-toplist li { display: flex; gap: 10px; align-items: center; padding: 10px 12px; border-radius: 12px; background: rgba(255, 255, 255, .1); text-align: left }
.qp-toplist li.me { background: rgba(255, 255, 255, .24) }
.qp-toplist span { width: 22px; opacity: .7 } .qp-toplist b { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap } .qp-toplist em { font-style: normal; font-weight: 700 }
@media (prefers-reduced-motion: reduce) { .qp-pulse { animation: none } }
</style>
