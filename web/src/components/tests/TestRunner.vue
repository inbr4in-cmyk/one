<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiIcon, UiInput, UiSkeleton, UiTextarea } from '@/components/ui'
import OnceAudio from '@/components/tests/OnceAudio.vue'
import type { MyTestState, StageAnswers, TestOutline, TestStep } from '@/api/assessment'
import { nowMs } from '@/utils/clock'
import { apiErr } from '@/utils/err'

/**
 * Taking a test online: one question on the screen, one clock for the whole test (owner, 11.12.2026). The person opens
 * the tasks and questions in any order, goes back, leaves a question for later and ends the test himself; the clock
 * and the keys live on the server. Leaving the page (another tab, minimised window) annuls the attempt until it is restored. Text cannot be
 * copied. Speaking answers are recorded by the camera and kept on the server.
 */
export interface RunnerApi {
  state: () => Promise<MyTestState | null>
  begin: () => Promise<MyTestState>
  answer?: (questionId: number, answer: number[] | string) => Promise<MyTestState>
  save: (partId: string, answers: StageAnswers, step: TestStep) => Promise<MyTestState>
  video: (questionId: number, file: Blob) => Promise<MyTestState>
  leave: () => Promise<MyTestState>
  /** Only in the staff's trial run: with students the teacher restores */
  restore?: () => Promise<MyTestState>
}
const props = defineProps<{ api: RunnerApi; title?: string; outline?: TestOutline | null; exitTo?: string; resultTo?: (attemptId: number) => string }>()
const { t } = useI18n()

const st = ref<MyTestState | null>(null)
const missing = ref(false)
const busy = ref(false)
const error = ref<string | null>(null)
const tick = ref(nowMs())
let clock: ReturnType<typeof setInterval> | null = null
let poll: ReturnType<typeof setInterval> | null = null
let autosave: ReturnType<typeof setInterval> | null = null

const a = computed(() => st.value?.attempt ?? null)
const q = computed(() => st.value?.question ?? null)
const stage = computed(() => st.value?.stage ?? null)
const outline = computed(() => st.value?.outline ?? props.outline ?? null)
const running = computed(() => !st.value || st.value.status === 'running')
const taking = computed(() => !!st.value && st.value.status === 'running' && a.value?.status === 'in_progress' && (!!q.value || !!stage.value))
const view = computed(() => {
  if (missing.value) return 'missing'
  if (!st.value && !props.outline) return 'loading'
  if (a.value?.status === 'void') return 'void'
  if (a.value && (a.value.status === 'done' || a.value.status === 'needs_review' || a.value.status === 'partial')) return 'done'
  if (st.value?.status === 'finished') return 'over'
  if (taking.value) return stage.value ? 'stage' : 'test'
  return 'intro'
})
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
const until = (iso: string | null | undefined) => (iso ? Math.max(0, Math.ceil((new Date(iso).getTime() - tick.value) / 1000)) : null)
const leftS = computed(() => until(stage.value ? stage.value.ends_at : st.value?.ends_at))
const leftLabel = computed(() => (leftS.value === null ? '' : mmss(leftS.value)))
const dur = computed(() => {
  const d = a.value?.duration_sec
  return d == null ? '—' : t('nv.gt.min', { m: Math.floor(d / 60), s: d % 60 })
})

/* ---------- answers ---------- */
const ans = reactive<Record<string, number[] | string>>({})
const seen = reactive<Record<number, true>>({})
const confirm = ref(false)
let dirty = false
let stageId = ''
function take(s: MyTestState | null) {
  if (!s) return
  const sg = s.stage ?? null
  if (sg && sg.id !== stageId) {
    Object.keys(ans).forEach((k) => delete ans[k])
    for (const [k, v] of Object.entries(sg.draft)) if (typeof v === 'string' || Array.isArray(v)) ans[k] = v
    dirty = false
    qi.value = 0
    confirm.value = false
    if (sg.questions[0]) seen[sg.questions[0].id] = true
    window.scrollTo({ top: 0 })
  }
  stageId = sg?.id ?? ''
  st.value = s
}
async function load() {
  try {
    take(await props.api.state())
  } catch {
    if (!st.value && !props.outline) missing.value = true
  }
}
async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
  busy.value = true
  error.value = null
  try {
    return await fn()
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
    return undefined
  } finally {
    busy.value = false
  }
}
const begin = () => run(async () => take(await props.api.begin()))
/* ---------- a stage ---------- */
const isPicked = (id: number, i: number) => Array.isArray(ans[id]) && (ans[id] as number[]).includes(i)
function choose(id: number, kind: string, i: number) {
  const cur = Array.isArray(ans[id]) ? (ans[id] as number[]) : []
  ans[id] = kind === 'multi' ? (cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i]) : [i]
  dirty = true
}
const typed = (id: number) => (typeof ans[id] === 'string' ? (ans[id] as string) : '')
function type(id: number, v: string) {
  ans[id] = v
  dirty = true
}
/* one question on the screen (owner picked this design, 27.11.2026); the numbers lead to any question, the row above to any task */
const qi = ref(0)
const cur = computed(() => stage.value?.questions[qi.value] ?? null)
const lastQ = computed(() => !stage.value || qi.value >= stage.value.questions.length - 1)
const lastStage = computed(() => !stage.value || stage.value.index + 1 >= stage.value.total)
const answered = (id: number) => (Array.isArray(ans[id]) ? (ans[id] as number[]).length > 0 : typeof ans[id] === 'string' && (ans[id] as string).trim().length > 0)
const letter = (i: number) => String.fromCharCode(65 + i)
const locked = computed(() => busy.value || recording.value || uploading.value)
function go(i: number) {
  qi.value = i
  error.value = null
  confirm.value = false
  const x = stage.value?.questions[i]
  if (x) seen[x.id] = true
  saveStage()
}
const payload = (): StageAnswers => Object.fromEntries((stage.value?.questions ?? []).filter((x) => x.kind !== 'video').map((x) => [String(x.id), ans[x.id] ?? null]))
/** quiet saving while the person works */
function saveStage() {
  const sg = stage.value
  if (!sg || busy.value || !dirty || away) return
  dirty = false
  props.api.save(sg.id, payload(), {}).catch(() => (dirty = true))
}
async function step(s: TestStep) {
  const sg = stage.value
  if (!sg) return
  dirty = false
  if ((await run(async () => take(await props.api.save(sg.id, payload(), s)))) === undefined) dirty = true
}
async function jump(k: number) {
  if (!stage.value || locked.value || k === stage.value.index) return
  confirm.value = false
  await step({ goto: k })
}
async function prevQ() {
  if (qi.value > 0) return go(qi.value - 1)
  if (stage.value && stage.value.index > 0) await jump(stage.value.index - 1)
}
async function nextQ() {
  if (!lastQ.value) return go(qi.value + 1)
  if (!lastStage.value) return jump(stage.value!.index + 1)
  await askFinish()
}
async function askFinish() {
  if (locked.value) return
  await step({})
  confirm.value = true
}
async function finish() {
  await step({ finish: true })
  confirm.value = false
}
const doneHere = computed(() => (stage.value?.questions ?? []).filter((x) => (x.kind === 'video' ? !!stage.value?.draft[String(x.id)] : answered(x.id))).length)
const navRows = computed(() => (stage.value?.nav ?? []).map((n) => ({ ...n, done: n.index === stage.value!.index ? doneHere.value : n.done })))
/** what is still without an answer: question numbers in a plain test, tasks in a staged one */
const missingList = computed(() => {
  const sg = stage.value
  if (!sg) return ''
  if (sg.total === 1) {
    const nums = sg.questions.map((x, i) => (answered(x.id) ? 0 : i + 1)).filter(Boolean)
    return nums.length > 40 ? `${nums.slice(0, 40).join(', ')}…` : nums.join(', ')
  }
  return navRows.value.filter((n) => n.done < n.count).map((n) => `${n.index + 1}. ${n.section ?? n.title ?? ''} (${n.count - n.done})`).join(', ')
})
const headLabel = computed(() => (view.value === 'stage' && stage.value && stage.value.total > 1 ? `${stage.value.section} · ${t('nv.gt.taskShort', { n: stage.value.index + 1, total: stage.value.total })}` : ''))
const barPct = computed(() => {
  if (view.value === 'done') return 100
  if (view.value !== 'stage') return 0
  const all = navRows.value.reduce((x, n) => x + n.count, 0)
  return all ? Math.round((navRows.value.reduce((x, n) => x + n.done, 0) / all) * 100) : 0
})
const videoQs = computed(() => (stage.value?.questions ?? []).filter((x) => x.kind === 'video'))
const isSpeaking = computed(() => videoQs.value.length > 0)
const vq = computed(() => videoQs.value.find((x) => !stage.value?.draft[String(x.id)]) ?? null)
const vNo = computed(() => (vq.value ? videoQs.value.indexOf(vq.value) + 1 : videoQs.value.length))

/* ---------- camera ---------- */
const stream = ref<MediaStream | null>(null)
const camError = ref<string | null>(null)
const preview = ref<HTMLVideoElement | null>(null)
let asking = false
async function openCamera() {
  camError.value = null
  asking = true
  try {
    stream.value = await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 640 }, height: { ideal: 480 }, facingMode: 'user' }, audio: true })
  } catch {
    camError.value = t('nv.gt.camDenied')
  } finally {
    // the browser's permission prompt takes the focus away: that is not leaving the test
    setTimeout(() => (asking = false), 600)
  }
}
watch([stream, preview], ([s, el]) => {
  if (el && s && el.srcObject !== s) el.srcObject = s
})
const recording = ref(false)
const uploading = ref(false)
const recLeft = ref(0)
let rec: MediaRecorder | null = null
let chunks: Blob[] = []
let finishAfter = false
function startRec() {
  if (!stream.value || !vq.value || recording.value) return
  const qid = vq.value.id
  const mime = ['video/webm;codecs=vp8,opus', 'video/webm', 'video/mp4'].find((m) => window.MediaRecorder?.isTypeSupported(m))
  if (!mime) return (camError.value = t('nv.gt.camUnsupported'))
  chunks = []
  rec = new MediaRecorder(stream.value, { mimeType: mime, videoBitsPerSecond: 450_000, audioBitsPerSecond: 48_000 })
  rec.ondataavailable = (e) => e.data.size && chunks.push(e.data)
  rec.onstop = async () => {
    recording.value = false
    uploading.value = true
    const file = new Blob(chunks, { type: mime.split(';')[0] })
    await run(async () => take(await props.api.video(qid, file)))
    uploading.value = false
    if (finishAfter) {
      finishAfter = false
      await finish()
    } else if (!vq.value && stage.value && !lastStage.value) await jump(stage.value.index + 1)
  }
  rec.start(1000)
  recording.value = true
  recLeft.value = stage.value?.seconds ?? 100
}
const stopRec = () => rec && rec.state !== 'inactive' && rec.stop()

/* ---------- time ---------- */
watch(leftS, (v) => {
  if (v !== 0 || !taking.value) return
  if (!stage.value) return void load()
  if (recording.value) {
    finishAfter = true
    stopRec()
  } else if (!uploading.value) finish().then(load)
})

/* ---------- leaving the page (owner 18.12.2026): back within a minute the test goes on; longer, it is annulled ---------- */
let away = false
function left() {
  if (!taking.value || asking || away) return
  away = true
  if (recording.value) {
    rec!.onstop = null
    stopRec()
    recording.value = false
  }
  const sg = stage.value
  const typed = sg && dirty ? props.api.save(sg.id, payload(), {}).catch(() => undefined) : Promise.resolve(undefined)
  stageId = ''
  typed.then(() => props.api.leave()).catch(() => undefined)
}
/** back on the page: the server says whether the test goes on */
function cameBack() {
  if (!away) return
  away = false
  void load()
}
const onHide = () => (document.visibilityState === 'hidden' ? left() : cameBack())
const restore = () => run(async () => take(await props.api.restore!()))
const block = (e: Event) => e.preventDefault()

onMounted(async () => {
  await load()
  document.addEventListener('visibilitychange', onHide)
  window.addEventListener('pagehide', left)
  window.addEventListener('focus', cameBack)
  clock = setInterval(() => {
    tick.value = nowMs()
    if (recording.value && --recLeft.value <= 0) stopRec()
  }, 1000)
  /* waits for the teacher: the start, a restore after annulment, the end */
  poll = setInterval(() => st.value && !taking.value && st.value.status !== 'finished' && view.value !== 'done' && view.value !== 'missing' && load(), 4000)
  autosave = setInterval(saveStage, 12000)
})
onBeforeUnmount(() => {
  left()
  document.removeEventListener('visibilitychange', onHide)
  window.removeEventListener('pagehide', left)
  window.removeEventListener('focus', cameBack)
  for (const x of [clock, poll, autosave]) if (x) clearInterval(x)
  stream.value?.getTracks().forEach((x) => x.stop())
})
</script>

<template>
  <div class="pt tr-nocopy" @copy="block" @cut="block" @paste="block" @contextmenu="block" @dragstart="block">
    <header class="tx-top">
      <span class="tx-logo" aria-hidden="true">1E</span><span class="tx-brand">ONE ENGLISH</span><span class="sp" />
      <span v-if="headLabel" class="tx-stage">{{ headLabel }}</span>
      <span v-if="(view === 'stage' || view === 'test') && leftLabel" class="tx-clock num" :class="{ low: (leftS ?? 0) < 60 }" role="timer"><UiIcon name="clock" :size="18" />{{ leftLabel }}</span>
    </header>
    <div class="tx-bar" role="progressbar" :aria-valuenow="barPct" aria-valuemin="0" aria-valuemax="100"><i :style="{ width: `${barPct}%` }" /></div>
    <main class="pt-main" :class="{ wide: view === 'stage' }">
      <section v-if="view === 'loading'" class="card pt-card"><UiSkeleton :lines="6" /></section>

      <section v-else-if="view === 'missing'" class="card pt-card pt-center">
        <UiIcon name="tests" :size="40" class="pt-big-ico" />
        <h1>{{ t('nv.gt.notYours') }}</h1>
        <UiButton v-if="exitTo" :to="exitTo">{{ t('nv.gt.toCabinet') }}</UiButton>
      </section>

      <section v-else-if="view === 'intro'" class="card pt-card">
        <h1>{{ st?.title ?? title }}</h1>
        <p class="pt-meta">
          <span><UiIcon name="clock" :size="16" />{{ t('nv.gt.introT', { n: outline?.minutes ?? st?.time_limit_min ?? 60 }) }}</span>
          <span v-if="st?.status === 'running' && !outline && leftLabel"><UiIcon name="clock" :size="16" />{{ t('nv.gt.left', { t: leftLabel }) }}</span>
        </p>
        <ol v-if="outline" class="tr-outline">
          <li v-for="(s, i) in outline.stages" :key="i"><span>{{ i + 1 }}. {{ s.section }}<template v-if="s.title && s.title !== s.section"> · {{ s.title }}</template></span></li>
        </ol>
        <ul class="tr-rules"><li>{{ t('nv.gt.rule1') }}</li><li>{{ t('nv.gt.rule2') }}</li><li>{{ t('nv.gt.rule3') }}</li></ul>
        <div v-if="outline?.camera" class="tr-cam-ask">
          <video v-if="stream" ref="preview" autoplay muted playsinline class="tr-video small" />
          <div class="grow"><b>{{ t('nv.gt.camTitle') }}</b>
            <span v-if="stream" class="tr-ok"><UiIcon name="ok" :size="16" />{{ t('nv.gt.camOk') }}</span>
            <UiButton v-else size="sm" icon="play" @click="openCamera">{{ t('nv.gt.camAllow') }}</UiButton>
          </div>
        </div>
        <p v-if="camError" class="form-err" role="alert">{{ camError }}</p>
        <p v-if="error" class="form-err" role="alert">{{ error }}</p>
        <UiButton v-if="running" variant="primary" size="lg" block icon-end="arrow" :loading="busy" :disabled="!!outline?.camera && !stream" @click="begin">{{ t('nv.gt.begin') }}</UiButton>
        <p v-else class="tr-wait" role="status"><UiIcon name="clock" :size="18" />{{ t('nv.gt.waitStart') }}</p>
      </section>

      <section v-else-if="view === 'stage' && stage" :key="stage.id" class="card pt-card tx-card" :aria-busy="busy">
        <nav v-if="stage.total > 1" class="tx-stages" :aria-label="t('nv.gt.tasks')">
          <button v-for="n in navRows" :key="n.index" type="button" :class="{ cur: n.index === stage.index, full: n.count > 0 && n.done >= n.count }" :disabled="locked" :aria-current="n.index === stage.index ? 'step' : undefined" data-testid="test-task" @click="jump(n.index)">
            <b class="num">{{ n.index + 1 }}</b><span>{{ n.section ?? n.title }}</span><small class="num">{{ n.done }}/{{ n.count }}</small>
          </button>
        </nav>
        <p v-if="a?.leaves && !api.restore" class="tr-left" role="alert">{{ t('nv.gt.leftWarn', { n: a.leaves, max: a.free_leaves ?? 5 }) }}</p>
        <h1 v-if="stage.title" class="tx-stitle">{{ stage.title }}</h1>
        <p v-if="stage.hint" class="muted pt-intro">{{ stage.hint }}</p>
        <div v-if="stage.words" class="tr-words"><span v-for="w in stage.words" :key="w">{{ w }}</span></div>
        <article v-if="stage.text" class="tr-text"><h2 v-if="stage.text_title">{{ stage.text_title }}</h2><p>{{ stage.text }}</p></article>
        <OnceAudio v-if="stage.audio && a" :key="stage.id" :src="stage.audio" :memo="`${a.id}:${stage.id}`" />

        <template v-if="isSpeaking">
          <p class="tr-more" data-testid="speak-more"><UiIcon name="mic" :size="18" />{{ t('nv.gt.speakMore') }}</p>
          <div v-if="vq" class="tr-speak">
            <p class="tr-vno">{{ t('nv.gt.qOf', { n: vNo, total: videoQs.length }) }}</p>
            <h2 class="tr-vq">{{ vq.text }}</h2>
            <video v-if="stream" ref="preview" autoplay muted playsinline class="tr-video" :class="{ rec: recording }" />
            <p v-if="camError" class="form-err" role="alert">{{ camError }}</p>
            <UiButton v-if="!stream" icon="play" @click="openCamera">{{ t('nv.gt.camAllow') }}</UiButton>
            <UiButton v-else-if="!recording && !uploading" variant="primary" size="lg" icon="play" @click="startRec">{{ t('nv.gt.recStart') }}</UiButton>
            <template v-else-if="recording">
              <p class="tr-rec num" role="timer"><i />{{ t('nv.gt.recLeft', { t: mmss(Math.max(0, recLeft)) }) }}</p>
              <UiButton variant="primary" size="lg" icon-end="arrow" @click="stopRec">{{ t('nv.gt.recStop') }}</UiButton>
            </template>
            <p v-else class="tr-wait" role="status"><UiIcon name="clock" :size="18" />{{ t('nv.gt.recSaving') }}</p>
          </div>
          <p v-else class="tr-ok"><UiIcon name="ok" :size="18" />{{ t('nv.gt.recAll') }}</p>
        </template>
        <template v-else-if="cur">
          <Transition name="tx-q" mode="out-in">
            <fieldset :key="cur.id" class="tx-q">
              <p class="tx-no">{{ t('nv.gt.qOf', { n: qi + 1, total: stage.questions.length }) }}</p>
              <legend>{{ cur.text }}</legend>
              <UiTextarea v-if="cur.kind === 'text'" :model-value="typed(cur.id)" :aria-label="cur.text" :rows="5" :maxlength="2000" autocomplete="off" spellcheck="false" @update:model-value="type(cur.id, String($event))" />
              <UiInput v-else-if="cur.kind === 'input'" :model-value="typed(cur.id)" :aria-label="cur.text" :maxlength="200" autocomplete="off" autocapitalize="off" spellcheck="false" @update:model-value="type(cur.id, String($event))" @keydown.enter.prevent="nextQ" />
              <div v-else class="tx-opts">
                <label v-for="(o, i) in cur.options" :key="i" class="tx-opt" :class="{ on: isPicked(cur.id, i) }">
                  <input :type="cur.kind === 'multi' ? 'checkbox' : 'radio'" :name="`q${cur.id}`" :checked="isPicked(cur.id, i)" @change="choose(cur.id, cur.kind, i)" />
                  <span class="tx-let" aria-hidden="true">{{ letter(i) }}</span>
                  <span class="tx-otext">{{ o }}</span>
                </label>
              </div>
            </fieldset>
          </Transition>
        </template>

        <p v-if="error" class="form-err" role="alert">{{ error }}</p>
        <div v-if="!isSpeaking" class="tx-nums">
          <button v-for="(x, n) in stage.questions" :key="x.id" type="button" class="num" :class="{ done: answered(x.id), skip: !answered(x.id) && seen[x.id] && n !== qi, cur: n === qi }" :aria-label="t('nv.gt.qOf', { n: n + 1, total: stage.questions.length })" :aria-current="n === qi ? 'step' : undefined" @click="go(n)">{{ n + 1 }}</button>
        </div>
        <div v-if="confirm" class="tx-confirm" role="alertdialog" data-testid="test-confirm">
          <b>{{ t('nv.gt.endAsk') }}</b>
          <span>{{ missingList ? t('nv.gt.finishLeft', { list: missingList }) : t('nv.gt.finishAll') }}</span>
          <div class="tx-confirm-b"><UiButton @click="confirm = false">{{ t('nv.gt.finishBack') }}</UiButton><UiButton variant="primary" :loading="busy" data-testid="test-finish-yes" @click="finish">{{ t('nv.gt.finishTest') }}</UiButton></div>
        </div>
        <div v-else class="tx-nav">
          <button v-if="!isSpeaking && (qi > 0 || stage.index > 0)" type="button" class="tx-back" :disabled="locked" data-testid="test-back" @click="prevQ"><span aria-hidden="true">←</span> {{ t('nv.gt.back') }}</button>
          <button type="button" class="tx-end" :disabled="locked" data-testid="test-finish" @click="askFinish">{{ t('nv.gt.finishTest') }}</button>
          <span class="sp" />
          <button v-if="!isSpeaking && !(lastQ && lastStage)" type="button" class="tx-next" :disabled="locked" data-testid="test-next" @click="nextQ">{{ lastQ ? t('nv.gt.nextStage') : cur && !answered(cur.id) ? t('nv.gt.skip') : t('nv.gt.next') }} <span aria-hidden="true">→</span></button>
          <button v-else-if="isSpeaking && !lastStage" type="button" class="tx-next" :disabled="locked" @click="jump(stage.index + 1)">{{ t('nv.gt.nextStage') }} <span aria-hidden="true">→</span></button>
        </div>
      </section>

      <section v-else-if="view === 'void'" class="card pt-card pt-center" role="alert">
        <span class="pt-done-ico tr-red"><UiIcon name="lock" :size="40" /></span>
        <h1>{{ t('nv.gt.voidTitle') }}</h1>
        <p class="muted">{{ api.restore ? t('nv.gt.voidTrial') : t('nv.gt.voidText') }}</p>
        <UiButton v-if="api.restore && st?.status === 'running'" variant="primary" :loading="busy" @click="restore">{{ t('nv.gt.restore') }}</UiButton>
      </section>

      <section v-else class="card pt-card pt-center">
        <span class="pt-done-ico"><UiIcon name="trophy" :size="40" /></span>
        <h1>{{ t('nv.gt.doneTitle') }}</h1>
        <div v-if="a && a.status === 'done'" class="pt-res">
          <div><small>{{ t('nv.gt.yourScore') }}</small><b class="num">{{ a.score }} / {{ a.max_score }}</b></div>
          <div><small>{{ t('nv.gt.yourTime') }}</small><b class="num">{{ dur }}</b></div>
        </div>
        <p v-else-if="a && a.status === 'partial'" class="muted" data-testid="test-partial">{{ t('nv.gt.partialText') }}</p>
        <p v-else-if="a" class="muted">{{ t('nv.gt.reviewText') }}</p>
        <UiButton v-if="a && resultTo" variant="primary" :to="resultTo(a.id)">{{ t('nv.gt.seeAnswers') }}</UiButton>
        <UiButton v-if="exitTo" :to="exitTo">{{ t('nv.gt.toCabinet') }}</UiButton>
      </section>
    </main>
  </div>
</template>

<style scoped>
.tr-more { display: flex; align-items: center; gap: 8px; margin: 0 0 10px; padding: 10px 12px; border-radius: 12px; background: var(--navy-50); color: var(--accent-ink); font-weight: 600 }
.tr-left { margin: 0 0 10px; padding: 8px 12px; border-radius: 10px; background: var(--red-100); color: var(--red-ink); font-size: 13px }
/* «Вариант 1»: light, one question on the screen */
.tx-top { display: flex; align-items: center; gap: 12px; padding: 14px 28px; background: var(--surface) }
.tx-logo { width: 38px; height: 38px; display: grid; place-items: center; border-radius: 10px; background: var(--navy); color: #fff; font-family: 'Unbounded'; font-weight: 700; font-size: 15px; letter-spacing: -.04em }
.tx-brand { font-family: 'Playfair Display', serif; font-weight: 800; letter-spacing: .08em; font-size: 14px; color: var(--navy) }
.tx-stage { color: var(--muted); font-size: 14.5px }
.tx-clock { display: inline-flex; align-items: center; gap: 6px; padding: 8px 16px; border-radius: 999px; background: var(--navy-50); color: var(--navy); font-family: 'Unbounded'; font-weight: 600; font-size: 17px; transition: background .3s ease, color .3s ease }
.tx-clock.low { background: var(--red); color: #fff; animation: tx-pulse 1s ease-in-out infinite }
@keyframes tx-pulse { 50% { transform: scale(1.05) } }
.tx-bar { height: 5px; background: var(--line) }
.tx-bar i { display: block; height: 100%; background: var(--red); border-radius: 0 3px 3px 0; transition: width .5s cubic-bezier(.2,.8,.2,1) }
.tx-card { border-radius: 24px; padding: 40px 44px 36px; display: grid; gap: 18px }
.tx-stitle { font-size: 15px; font-family: inherit; font-weight: 600; color: var(--muted); margin: 0 }
.tx-q { border: 0; padding: 0; margin: 0; min-width: 0; display: grid; gap: 0 }
.tx-no { margin: 0 0 10px; font-size: 13px; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: var(--red-ink) }
.tx-q legend { float: left; width: 100%; padding: 0; margin: 0 0 22px; font-family: 'Unbounded'; font-weight: 600; font-size: 26px; line-height: 1.3; letter-spacing: -.01em; color: var(--navy); white-space: pre-wrap }
.tx-q legend + * { clear: both }
.tx-opts { display: grid; gap: 12px }
.tx-opt { position: relative; display: flex; align-items: center; gap: 14px; padding: 14px 18px; border: 1.5px solid var(--line); border-radius: 14px; background: var(--surface); cursor: pointer; font-size: 17px;
  transition: border-color .18s ease, background .18s ease, transform .18s cubic-bezier(.2,.8,.2,1), box-shadow .18s ease }
.tx-opt input { position: absolute; opacity: 0; pointer-events: none }
.tx-opt:hover { border-color: var(--navy-600); transform: translateY(-1px) }
.tx-opt:active { transform: scale(.995) }
.tx-opt:has(input:focus-visible) { outline: 2px solid var(--navy-600); outline-offset: 2px }
.tx-let { flex: none; width: 34px; height: 34px; display: grid; place-items: center; border-radius: 50%; background: var(--navy-50); color: var(--muted); font-weight: 700; font-size: 13px; transition: background .18s ease, color .18s ease, transform .25s cubic-bezier(.3,1.6,.5,1) }
.tx-opt.on { border-color: var(--navy); background: var(--navy-50); box-shadow: 0 6px 18px -14px var(--navy) }
.tx-opt.on .tx-let { background: var(--navy); color: #fff; transform: scale(1.08) }
.tx-otext { min-width: 0; overflow-wrap: anywhere }
.tx-nav { display: flex; align-items: center; gap: 16px; margin-top: 10px }
.tx-dots { display: flex; flex-wrap: wrap; align-items: center; gap: 8px }
.tx-dots :is(i, button) { width: 10px; height: 10px; padding: 0; border: 0; border-radius: 999px; background: var(--line); transition: width .3s cubic-bezier(.2,.8,.2,1), background .2s ease }
.tx-dots button { cursor: pointer }
.tx-dots .done { background: var(--navy) }
.tx-dots .cur { width: 28px; background: var(--red) }
.tx-next { border: 0; border-radius: 14px; background: var(--red); color: #fff; font: inherit; font-weight: 700; font-size: 17px; padding: 15px 34px; cursor: pointer; white-space: nowrap;
  transition: transform .18s cubic-bezier(.2,.8,.2,1), box-shadow .18s ease, background .18s ease }
.tx-back, .tx-end { border: 1.5px solid var(--line); border-radius: 14px; background: var(--surface); color: var(--navy); font: inherit; font-weight: 600; font-size: 15px; padding: 13px 20px; cursor: pointer; white-space: nowrap }
.tx-end { color: var(--muted) }
:is(.tx-back, .tx-end):hover { border-color: var(--navy-600) }
:is(.tx-back, .tx-end):disabled { opacity: .6; cursor: default }
.tx-stages { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 4px; scrollbar-width: thin }
.tx-stages button { flex: none; display: inline-flex; align-items: center; gap: 8px; padding: 8px 12px; border: 1.5px solid var(--line); border-radius: 12px; background: var(--surface); color: var(--ink); font: inherit; font-size: 13.5px; cursor: pointer }
.tx-stages button b { width: 22px; height: 22px; display: grid; place-items: center; border-radius: 50%; background: var(--navy-50); color: var(--navy); font-size: 12px }
.tx-stages button small { color: var(--muted); font-size: 12px }
.tx-stages button.full b { background: var(--navy); color: #fff }
.tx-stages button.cur { border-color: var(--red); box-shadow: 0 0 0 1px var(--red) }
.tx-stages button:disabled { cursor: default; opacity: .7 }
.tx-nums { display: flex; flex-wrap: wrap; gap: 6px }
.tx-nums button { min-width: 34px; height: 34px; padding: 0 6px; border: 1.5px solid var(--line); border-radius: 10px; background: var(--surface); color: var(--muted); font: inherit; font-size: 13px; font-weight: 600; cursor: pointer }
.tx-nums .done { background: var(--navy); border-color: var(--navy); color: #fff }
.tx-nums .skip { border-color: var(--warn, #d9911a); color: var(--warn, #b97509); border-style: dashed }
.tx-nums .cur { border-color: var(--red); box-shadow: 0 0 0 1px var(--red); color: var(--red-ink) }
.tx-nums .cur.done { color: #fff }
.tx-confirm { display: grid; gap: 8px; padding: 16px; border: 1.5px solid var(--red); border-radius: 14px; background: var(--red-100) }
.tx-confirm-b { display: flex; flex-wrap: wrap; gap: 10px; justify-content: flex-end }
.tx-next span { display: inline-block; transition: transform .2s ease }
.tx-next:hover { background: var(--red-600); box-shadow: 0 10px 22px -12px var(--red); transform: translateY(-1px) }
.tx-next:hover span { transform: translateX(4px) }
.tx-next:disabled { opacity: .6; cursor: default; transform: none }
.tx-q-enter-active { transition: opacity .24s ease, transform .24s cubic-bezier(.2,.8,.2,1) }
.tx-q-leave-active { transition: opacity .12s ease }
.tx-q-enter-from { opacity: 0; transform: translateX(18px) }
.tx-q-leave-to { opacity: 0 }
@media (max-width: 640px) {
  .tx-top { padding: 10px 14px; gap: 8px } .tx-brand { display: none } .tx-stage { font-size: 12.5px } .tx-clock { font-size: 14px; padding: 6px 12px }
  .tx-card { padding: 22px 18px 20px; border-radius: 20px } .tx-q legend { font-size: 20px; margin-bottom: 16px } .tx-opt { padding: 12px 14px; font-size: 16px }
  .tx-nav { flex-wrap: wrap; gap: 10px } .tx-nav .sp { display: none } .tx-next { width: 100%; order: -1 } .tx-back, .tx-end { flex: 1 }
}
@media (prefers-reduced-motion: reduce) { .tx-opt, .tx-let, .tx-next, .tx-bar i, .tx-dots :is(i, button), .tx-q-enter-active { transition: none } .tx-clock.low { animation: none } }
.tr-nocopy { -webkit-user-select: none; user-select: none; -webkit-touch-callout: none }
.tr-nocopy :is(input, textarea) { -webkit-user-select: text; user-select: text }
.pt-main.wide { max-width: 820px }
.tr-clock { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 999px; background: color-mix(in srgb, var(--side-ink) 14%, transparent); color: var(--side-ink); font-weight: 700; font-size: 16px }
.tr-clock.low { background: var(--red); color: #fff }
.tr-outline { margin: 0; padding: 0; list-style: none; border: 1px solid var(--line); border-radius: 12px; overflow: hidden }
.tr-outline li { display: flex; justify-content: space-between; gap: 12px; padding: 8px 12px; font-size: 14px }
.tr-outline li + li { border-top: 1px solid var(--line) }
.tr-rules { margin: 0; padding-left: 20px; display: grid; gap: 4px; font-weight: 600 }
.tr-wait { margin: 0; display: flex; align-items: center; gap: 8px; color: var(--muted) }
.tr-red { background: var(--red-100); color: var(--red-ink) }
.tr-cam-ask { display: flex; align-items: center; gap: 12px; padding: 12px; border: 1px solid var(--line); border-radius: 12px }
.tr-cam-ask .grow { display: grid; gap: 6px; justify-items: start }
.tr-ok { display: inline-flex; align-items: center; gap: 6px; color: var(--ok); font-weight: 600 }
.tr-video { width: 100%; max-width: 420px; aspect-ratio: 4 / 3; border-radius: 14px; background: #000; object-fit: cover; transform: scaleX(-1) }
.tr-video.small { width: 96px; border-radius: 10px }
.tr-video.rec { outline: 3px solid var(--red) }
.tr-words { display: flex; flex-wrap: wrap; gap: 6px; padding: 12px; border-radius: 12px; background: var(--navy-50); border: 1px solid var(--line) }
.tr-words span { padding: 4px 10px; border-radius: 999px; background: var(--surface); border: 1px solid var(--line); font-weight: 600; font-size: 14px }
.tr-text { padding: 14px 16px; border-radius: 12px; background: var(--navy-50); border: 1px solid var(--line) }
.tr-text h2 { margin: 0 0 8px; font-size: 16px }
.tr-text p { margin: 0; white-space: pre-wrap; line-height: 1.55 }
.tr-audio { width: 100% }
.tr-q { padding-top: 4px }
.tr-q :deep(legend), .tr-q legend { font-size: 15.5px; margin-bottom: 8px }
.tr-n { color: var(--muted) }
.pt-opts.row { display: flex; flex-wrap: wrap }
.pt-opts.row .pt-opt { flex: 1 1 140px }
.tr-noback { font-size: 12.5px }
.tr-speak { display: grid; gap: 12px; justify-items: center; text-align: center }
.tr-vno { margin: 0; color: var(--muted); font-size: 13px }
.tr-vq { margin: 0; font-size: 20px; line-height: 1.35 }
.tr-rec { margin: 0; display: inline-flex; align-items: center; gap: 8px; font-weight: 700; color: var(--red-ink) }
.tr-rec i { width: 10px; height: 10px; border-radius: 50%; background: var(--red); animation: tr-blink 1s infinite }
@keyframes tr-blink { 50% { opacity: .2 } }
</style>
