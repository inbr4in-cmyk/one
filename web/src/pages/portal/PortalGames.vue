<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { UiButton, UiIcon, UiSkeleton } from '@/components/ui'
import { gamesApi, quizApi, type GameCode, type GameResult, type GameRound, type GamesHub } from '@/api/games'
import { usePortalStore } from '@/stores/portal'
import { nowMs } from '@/utils/clock'

/** English word games (owner, 28.11.2026): the words and the coins live on the server, this page only shows and asks. */
const { t } = useI18n()
const router = useRouter()
const portal = usePortalStore()
const child = computed(() => portal.child)
const hub = ref<GamesHub | null>(null)
const round = ref<GameRound | null>(null)
const result = ref<GameResult | null>(null)
const busy = ref(false)
const GAMES: { code: GameCode; tag: string; cls: string }[] = [
  { code: 'scramble', tag: 'Ab', cls: 'g1' }, { code: 'pairs', tag: '⇄', cls: 'g2' },
  { code: 'search', tag: '▦', cls: 'g3' }, { code: 'daily', tag: '?', cls: 'g4' },
]

async function loadHub() {
  const c = child.value
  hub.value = c ? await gamesApi.hub(c.id).catch(() => null) : null
}
watch(() => child.value?.id, () => { round.value = result.value = null; loadHub() }, { immediate: true })

// ---- clock of a round
const startedAt = ref(0)
const tick = ref(0)
let timer: ReturnType<typeof setInterval> | null = null
const stopClock = () => { if (timer) clearInterval(timer); timer = null }
const elapsed = computed(() => { void tick.value; return Math.max(0, Math.floor((nowMs() - startedAt.value) / 1000)) })
const mmss = (s: number) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
onBeforeUnmount(stopClock)

async function play(game: GameCode) {
  const c = child.value
  if (!c || busy.value) return
  busy.value = true
  try {
    const r = await gamesApi.start(c.id, game)
    result.value = null
    round.value = r
    idx.value = Math.max(0, (r.items ?? []).findIndex((x) => x.done === null))
    picked.value = []; shown.value = null; selEn.value = selRu.value = null; wrongPair.value = null; from.value = null
    startedAt.value = nowMs()
    stopClock()
    timer = setInterval(() => tick.value++, 1000)
    if (r.finished) await loadHub()
  } finally {
    busy.value = false
  }
}
async function finish() {
  const r = round.value
  if (!r) return
  stopClock()
  result.value = await gamesApi.finish(r.id).catch(() => null)
  if (result.value && child.value) child.value.coins = result.value.balance
  if (!result.value) round.value = null
  loadHub()
}
function toHub() {
  stopClock()
  round.value = result.value = null
}

// ---- «Собери слово» and «Слово дня»
const idx = ref(0)
const picked = ref<number[]>([])
const shown = ref<{ ok: boolean; answer: string | null } | null>(null)
const item = computed(() => round.value?.items?.[idx.value] ?? null)
const typed = computed(() => picked.value.map((i) => item.value?.letters[i] ?? '').join(''))
const tap = (i: number) => { if (!shown.value && !picked.value.includes(i)) picked.value = [...picked.value, i] }
const untap = (pos: number) => { if (!shown.value) picked.value = picked.value.filter((_, k) => k !== pos) }
async function checkWord() {
  const r = round.value
  if (!r || !item.value || typed.value.length !== item.value.letters.length || busy.value) return
  busy.value = true
  try {
    const out = await gamesApi.check(r.id, { i: idx.value, answer: typed.value })
    round.value = out
    const it = out.items![idx.value]!
    if (it.done === null) { // «Слово дня»: another try
      shown.value = { ok: false, answer: null }
      setTimeout(() => { shown.value = null; picked.value = [] }, 900)
      return
    }
    shown.value = { ok: !!out.ok, answer: it.answer }
    setTimeout(() => {
      shown.value = null
      picked.value = []
      if (idx.value + 1 < out.total) idx.value++
      else finish()
    }, out.ok ? 700 : 1600)
  } finally {
    busy.value = false
  }
}

// ---- «Найди пару»
const selEn = ref<string | null>(null)
const selRu = ref<string | null>(null)
const wrongPair = ref<[string, string] | null>(null)
const foundRu = ref<string[]>([])
watch(() => round.value?.id, () => (foundRu.value = []))
async function pickPair(side: 'en' | 'ru', v: string) {
  const r = round.value
  if (!r || busy.value || wrongPair.value) return
  if (side === 'en') selEn.value = selEn.value === v ? null : v
  else selRu.value = selRu.value === v ? null : v
  if (!selEn.value || !selRu.value) return
  const [en, ru] = [selEn.value, selRu.value]
  busy.value = true
  try {
    const out = await gamesApi.check(r.id, { en, ru })
    round.value = out
    if (out.ok) {
      foundRu.value = [...foundRu.value, ru]
      selEn.value = selRu.value = null
      if (out.correct === out.total) setTimeout(finish, 500)
    } else {
      wrongPair.value = [en, ru]
      setTimeout(() => { wrongPair.value = null; selEn.value = selRu.value = null }, 600)
    }
  } finally {
    busy.value = false
  }
}

// ---- «Поиск слов»: tap the first letter, then the last one
const from = ref<[number, number] | null>(null)
const foundCells = ref<string[]>([])
const badCells = ref<string[]>([])
watch(() => round.value?.id, () => (foundCells.value = []))
const key = (r: number, c: number) => `${r}:${c}`
async function tapCell(r: number, c: number) {
  const g = round.value
  if (!g || busy.value) return
  if (!from.value) return void (from.value = [r, c])
  const [r0, c0] = from.value
  from.value = null
  if ((r !== r0 && c !== c0) || (r === r0 && c === c0)) return void (from.value = [r, c])
  const cells: number[][] = []
  if (r === r0) for (let x = Math.min(c0, c); x <= Math.max(c0, c); x++) cells.push([r, x])
  else for (let y = Math.min(r0, r); y <= Math.max(r0, r); y++) cells.push([y, c])
  busy.value = true
  try {
    const out = await gamesApi.check(g.id, { cells })
    round.value = out
    const keys = cells.map(([y, x]) => key(y!, x!))
    if (out.ok) {
      foundCells.value = [...foundCells.value, ...keys]
      if (out.correct === out.total) setTimeout(finish, 500)
    } else {
      badCells.value = keys
      setTimeout(() => (badCells.value = []), 500)
    }
  } finally {
    busy.value = false
  }
}

// ---- the class quiz: enter by the teacher's code
const code = ref('')
const joining = ref(false)
async function join() {
  const c = child.value
  if (!c || code.value.trim().length < 4) return
  joining.value = true
  try {
    const r = await quizApi.join(c.id, code.value.trim())
    router.push(`/portal/quiz/${r.game_id}`)
  } catch { /* the toast says why */ } finally {
    joining.value = false
  }
}
</script>

<template>
  <!-- reward -->
  <div v-if="result" class="gm-reward" data-testid="gm-reward">
    <div class="gm-coin" :class="{ off: !result.coins }">{{ result.coins ? `+${result.coins}` : result.won ? '✓' : '…' }}</div>
    <h1>{{ t(result.won ? 'nv.gm.won' : 'nv.gm.lost') }}</h1>
    <p v-if="result.won && !result.coins" class="gm-note">{{ t('nv.gm.capReached') }}</p>
    <div class="gm-stats">
      <div><b>{{ result.correct }}/{{ result.total }}</b><span>{{ t('nv.gm.right') }}</span></div>
      <div><b>{{ mmss(result.seconds) }}</b><span>{{ t('nv.gm.time') }}</span></div>
      <div><b>{{ result.earned_today }}/{{ result.per_day }}</b><span>{{ t('nv.gm.coinsToday') }}</span></div>
    </div>
    <UiButton v-if="round && round.game !== 'daily'" variant="primary" size="lg" block :loading="busy" @click="play(round.game)">{{ t('nv.gm.again') }}</UiButton>
    <button type="button" class="gm-back" @click="toHub">{{ t('nv.gm.toList') }}</button>
  </div>

  <!-- a round -->
  <div v-else-if="round" class="gm-play" :data-testid="`gm-${round.game}`">
    <div class="gm-head">
      <button type="button" class="gm-x" :aria-label="t('nv.gm.toList')" @click="toHub"><UiIcon name="arrow" :size="18" style="transform: rotate(180deg)" /></button>
      <h2>{{ t(`nv.gm.g.${round.game}`) }}</h2>
      <span class="gm-bal"><i />{{ hub?.coins ?? child?.coins ?? 0 }}</span>
    </div>

    <template v-if="(round.game === 'scramble' || round.game === 'daily') && round.finished">
      <div class="gm-card"><div class="gm-cap">{{ t('nv.gm.dailyDone') }}</div><div class="gm-word">{{ round.items?.[0]?.answer }}</div><div class="muted">{{ round.items?.[0]?.ru }}</div></div>
    </template>
    <template v-else-if="(round.game === 'scramble' || round.game === 'daily') && item">
      <div class="gm-bar"><i :style="{ width: `${(idx / round.total) * 100}%` }" /></div>
      <div class="gm-card">
        <div class="gm-cap">{{ round.game === 'daily' ? t('nv.gm.tries', { n: round.tries_left ?? 0 }) : t('nv.gm.translate', { n: idx + 1, of: round.total }) }}</div>
        <div class="gm-word">{{ item.ru }}</div>
      </div>
      <div class="gm-slots" :class="{ ok: shown?.ok, bad: shown && !shown.ok }">
        <button v-for="(_, k) in item.letters" :key="k" type="button" class="gm-slot" :class="{ on: k < picked.length }" @click="untap(k)">{{ typed[k] ?? '' }}</button>
      </div>
      <div v-if="shown && !shown.ok && shown.answer" class="gm-answer">{{ shown.answer }}</div>
      <div class="gm-tiles">
        <button v-for="(ch, i) in item.letters" :key="i" type="button" class="gm-tile" :disabled="picked.includes(i)" @click="tap(i)">{{ ch }}</button>
      </div>
      <UiButton variant="primary" size="lg" block :disabled="typed.length !== item.letters.length || !!shown" :loading="busy" @click="checkWord">{{ t('nv.gm.check') }}</UiButton>
    </template>

    <template v-else-if="round.game === 'pairs'">
      <div class="gm-meta"><span>{{ t('nv.gm.found') }} <b>{{ round.correct }} {{ t('nv.gm.of') }} {{ round.total }}</b></span><span><UiIcon name="clock" :size="14" /> <b>{{ mmss(elapsed) }}</b></span></div>
      <div class="gm-pairs">
        <div>
          <button v-for="w in round.left" :key="w" type="button" class="gm-pair" :class="{ sel: selEn === w, done: round.found?.includes(w), bad: wrongPair?.[0] === w }" :disabled="round.found?.includes(w)" @click="pickPair('en', w)">{{ w }}</button>
        </div>
        <div>
          <button v-for="w in round.right" :key="w" type="button" class="gm-pair ru" :class="{ sel: selRu === w, done: foundRu.includes(w), bad: wrongPair?.[1] === w }" :disabled="foundRu.includes(w)" @click="pickPair('ru', w)">{{ w }}</button>
        </div>
      </div>
    </template>

    <template v-else-if="round.game === 'search'">
      <div class="gm-meta"><span>{{ t('nv.gm.topic') }}: <b>{{ round.topic }}</b></span><span>{{ t('nv.gm.found') }} <b>{{ round.correct }} {{ t('nv.gm.of') }} {{ round.total }}</b></span></div>
      <div class="gm-grid" :style="{ gridTemplateColumns: `repeat(${round.grid?.length ?? 7}, 1fr)` }">
        <template v-for="(row, r) in round.grid" :key="r">
          <button v-for="(ch, c) in row.split('')" :key="c" type="button" class="gm-cell" :class="{ done: foundCells.includes(key(r, c)), sel: from?.[0] === r && from?.[1] === c, bad: badCells.includes(key(r, c)) }" @click="tapCell(r, c)">{{ ch }}</button>
        </template>
      </div>
      <div class="gm-chips"><span v-for="w in round.words" :key="w" :class="{ done: round.found?.includes(w) }">{{ w }}</span></div>
      <div class="muted gm-hint">{{ t('nv.gm.searchHow') }}</div>
    </template>
  </div>

  <!-- the list of games -->
  <div v-else class="gm-hub">
    <div class="ph"><h1>{{ t('nv.gm.title') }}</h1><span class="sp" /><span class="gm-bal"><i />{{ hub?.coins ?? child?.coins ?? 0 }}</span></div>
    <div v-if="!hub" class="card card-pad"><UiSkeleton :lines="5" /></div>
    <template v-else>
      <div class="gm-today">
        <span>{{ t('nv.gm.today') }}</span>
        <b>{{ t('nv.gm.todayN', { n: hub.earned_today, of: hub.per_day }) }}</b>
        <div class="gm-tbar"><i :style="{ width: `${Math.min(100, (hub.earned_today / Math.max(1, hub.per_day)) * 100)}%` }" /></div>
      </div>
      <button v-for="g in GAMES" :key="g.code" type="button" class="gm-item" :disabled="busy" :data-testid="`gm-start-${g.code}`" @click="play(g.code)">
        <span class="gm-ico" :class="g.cls">{{ g.tag }}</span>
        <span class="grow"><b>{{ t(`nv.gm.g.${g.code}`) }}</b><small>{{ t(`nv.gm.d.${g.code}`) }}</small></span>
        <span v-if="g.code === 'daily' && hub.daily_done" class="gm-plus done"><UiIcon name="ok" :size="16" /></span>
        <span v-else class="gm-plus">+{{ hub.reward[g.code] }}</span>
      </button>
      <form class="gm-quiz" @submit.prevent="join">
        <b>{{ t('nv.qz.joinTitle') }}</b>
        <div class="gm-join">
          <input v-model="code" inputmode="numeric" maxlength="8" :placeholder="t('nv.qz.code')" :aria-label="t('nv.qz.code')" data-testid="qz-code" />
          <UiButton variant="primary" type="submit" :loading="joining" :disabled="code.trim().length < 4">{{ t('nv.qz.join') }}</UiButton>
        </div>
      </form>
    </template>
  </div>
</template>

<style scoped>
.gm-bal { display: inline-flex; align-items: center; gap: 6px; padding: 4px 12px; border-radius: 999px; background: #fdf0d2; color: #6b4a00; font-weight: 700; font-size: 14px }
.gm-bal i { width: 14px; height: 14px; border-radius: 50%; background: #f2a516; box-shadow: inset 0 0 0 2px #ffd36b }
.gm-today { border-radius: 18px; padding: 18px; background: linear-gradient(135deg, var(--navy), #0a3a8f); color: #fff; display: grid; gap: 6px; margin-bottom: 14px }
.gm-today span { font-size: 13px; opacity: .8 }
.gm-today b { font-family: var(--font-display); font-size: 20px }
.gm-tbar, .gm-bar { height: 6px; border-radius: 3px; background: rgba(255, 255, 255, .22); overflow: hidden }
.gm-tbar i { display: block; height: 100%; background: #f2a516; border-radius: 3px; transition: width .4s }
.gm-item { width: 100%; display: flex; align-items: center; gap: 14px; text-align: left; padding: 14px; margin-bottom: 10px; border-radius: 16px; background: var(--surface); border: 1px solid var(--line); cursor: pointer; color: var(--ink); transition: transform .12s, box-shadow .12s }
.gm-item:hover { box-shadow: 0 4px 14px rgba(1, 34, 95, .08) }
.gm-item:active { transform: scale(.985) }
.gm-item b { display: block; font-size: 15px }
.gm-item small { color: var(--muted); font-size: 13px }
.gm-ico { width: 52px; height: 52px; border-radius: 14px; display: grid; place-items: center; color: #fff; font-weight: 800; font-size: 20px; flex: none }
.g1 { background: #2f6fed } .g2 { background: #1fa85a } .g3 { background: #9a55e8 } .g4 { background: #f2a516 }
.gm-plus { font-weight: 700; color: #8a5a00; font-size: 14px }
.gm-plus.done { color: var(--ok) }
.gm-quiz { margin-top: 18px; padding: 16px; border-radius: 16px; background: var(--surface); border: 1px dashed var(--line); display: grid; gap: 10px }
.gm-join { display: flex; gap: 8px }
.gm-join input { flex: 1; min-width: 0; height: 44px; border-radius: 12px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); padding: 0 14px; font-size: 20px; font-weight: 700; letter-spacing: .2em; text-align: center }
.gm-head { display: flex; align-items: center; gap: 12px; margin-bottom: 14px }
.gm-head h2 { flex: 1; margin: 0; font-family: var(--font-display); font-size: 18px }
.gm-x { width: 36px; height: 36px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); display: grid; place-items: center; cursor: pointer }
.gm-bar { background: var(--line); margin-bottom: 14px }
.gm-bar i { display: block; height: 100%; background: var(--red); border-radius: 3px; transition: width .3s }
.gm-card { border-radius: 16px; background: var(--surface); border: 1px solid var(--line); padding: 22px 16px; text-align: center; margin-bottom: 18px }
.gm-cap { font-size: 12px; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--red); margin-bottom: 6px }
.gm-word { font-family: var(--font-display); font-size: 26px; font-weight: 700; color: var(--navy) }
.gm-slots { display: flex; flex-wrap: wrap; justify-content: center; gap: 6px; margin-bottom: 10px; min-height: 46px }
.gm-slot { width: 34px; height: 44px; border-radius: 8px; border: 2px dashed var(--line); background: transparent; font-size: 18px; font-weight: 800; text-transform: uppercase; color: var(--navy); cursor: pointer }
.gm-slot.on { border-style: solid; border-color: var(--navy); background: var(--surface) }
.gm-slots.ok .gm-slot { border-color: var(--ok); background: var(--ok-bg); color: var(--ok) }
.gm-slots.bad .gm-slot { border-color: var(--red); background: var(--red-100); color: var(--red-ink) }
.gm-answer { text-align: center; font-weight: 800; letter-spacing: .12em; text-transform: uppercase; color: var(--ok); margin-bottom: 8px }
.gm-tiles { display: flex; flex-wrap: wrap; justify-content: center; gap: 10px; margin: 18px 0 22px }
.gm-tile { width: 52px; height: 56px; border-radius: 14px; border: 1px solid var(--line); border-bottom-width: 4px; background: var(--surface); font-size: 22px; font-weight: 800; text-transform: uppercase; color: var(--navy); cursor: pointer; transition: transform .1s }
.gm-tile:active { transform: translateY(2px) }
.gm-tile:disabled { opacity: .3; cursor: default }
.gm-meta { display: flex; justify-content: space-between; align-items: center; font-size: 14px; color: var(--muted); margin-bottom: 12px }
.gm-meta b { color: var(--ink) }
.gm-pairs { display: grid; grid-template-columns: 1fr 1fr; gap: 10px }
.gm-pairs > div { display: grid; gap: 10px; align-content: start }
.gm-pair { min-height: 54px; padding: 8px; border-radius: 14px; border: 1px solid var(--line); border-bottom-width: 4px; background: var(--surface); font-size: 16px; font-weight: 700; color: var(--ink); cursor: pointer; overflow-wrap: anywhere }
.gm-pair.ru { font-weight: 500; color: var(--muted) }
.gm-pair.sel { border-color: var(--navy); background: var(--navy-50, #eef2fb); color: var(--navy) }
.gm-pair.done { border-color: var(--ok); background: var(--ok-bg); color: var(--ok); opacity: .75; cursor: default }
.gm-pair.bad { border-color: var(--red); background: var(--red-100); color: var(--red-ink) }
.gm-grid { display: grid; gap: 5px; padding: 10px; border-radius: 16px; background: var(--surface); border: 1px solid var(--line); max-width: 420px; margin: 0 auto 14px }
.gm-cell { aspect-ratio: 1; border-radius: 9px; border: 0; background: color-mix(in srgb, var(--line) 45%, transparent); font-size: 17px; font-weight: 800; text-transform: uppercase; color: var(--navy); cursor: pointer; padding: 0 }
.gm-cell.sel { background: var(--navy); color: #fff }
.gm-cell.done { background: var(--ok-bg); color: var(--ok) }
.gm-cell.bad { background: var(--red-100); color: var(--red-ink) }
.gm-chips { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center }
.gm-chips span { padding: 6px 12px; border-radius: 999px; border: 1px solid var(--line); background: var(--surface); font-weight: 600; font-size: 14px }
.gm-chips span.done { background: var(--ok-bg); color: var(--ok); text-decoration: line-through; border-color: transparent }
.gm-hint { text-align: center; font-size: 13px; margin-top: 12px }
.gm-reward { border-radius: 22px; padding: 40px 20px 24px; background: linear-gradient(160deg, #0a3a8f, var(--navy)); color: #fff; text-align: center; display: grid; gap: 14px; justify-items: center }
.gm-reward h1 { font-family: var(--font-display); font-size: 24px; margin: 6px 0 0; color: #fff }
.gm-note { margin: 0; opacity: .8; font-size: 14px }
.gm-coin { width: 112px; height: 112px; border-radius: 50%; display: grid; place-items: center; background: radial-gradient(circle at 35% 30%, #ffd978, #f2a516); box-shadow: inset 0 0 0 8px #e0940e, 0 10px 30px rgba(0, 0, 0, .25); font-family: var(--font-display); font-size: 34px; font-weight: 800; color: #7a4a00; animation: gm-pop .5s cubic-bezier(.2, 1.4, .4, 1) }
.gm-coin.off { background: rgba(255, 255, 255, .14); box-shadow: none; color: #fff }
@keyframes gm-pop { from { transform: scale(.3); opacity: 0 } }
.gm-stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; width: 100%; margin: 6px 0 }
.gm-stats div { background: rgba(255, 255, 255, .1); border-radius: 14px; padding: 12px 4px; display: grid; gap: 2px }
.gm-stats b { font-family: var(--font-display); font-size: 20px }
.gm-stats span { font-size: 12px; opacity: .75 }
.gm-back { background: none; border: 0; color: #fff; font-weight: 600; cursor: pointer; padding: 8px }
@media (prefers-reduced-motion: reduce) { .gm-coin { animation: none } }
</style>
