<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { UiButton, UiCard, UiEmptyState, UiInput, UiModal, UiPrompt, UiSkeleton } from '@/components/ui'
import { quizApi, type QuizGameRow, type QuizQuestion, type QuizRow, type ReadyQuiz } from '@/api/games'
import { useToastStore } from '@/stores/toast'
import { dmy, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Class quiz (owner, 28.11.2026): the teacher's own quizzes, ready sets on English, and starting a live game. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const router = useRouter()
const toast = useToastStore()
const items = ref<QuizRow[] | null>(null)
const ready = ref<ReadyQuiz[]>([])
const games = ref<QuizGameRow[]>([])
const starting = ref<string | null>(null)

async function load() {
  const [l, g] = await Promise.all([quizApi.list().catch(() => null), quizApi.games().catch(() => [])])
  items.value = l?.items ?? []
  ready.value = l?.ready ?? []
  games.value = g
}
onMounted(load)

async function start(body: { quiz_id?: number; ready?: string }) {
  starting.value = body.ready ?? String(body.quiz_id)
  try {
    const g = await quizApi.startGame(body)
    router.push(`/quiz/games/${g.id}`)
  } catch { /* toast */ } finally {
    starting.value = null
  }
}

// ---- editor
const blank = (): QuizQuestion => ({ text: '', options: ['', '', '', ''], correct: 0, seconds: 20 })
const open = ref(false)
const saving = ref(false)
const form = reactive<{ id: number | null; title: string; topic: string; questions: QuizQuestion[] }>({ id: null, title: '', topic: '', questions: [blank()] })
const paste = ref('')
const pasteOpen = ref(false)
const removing = ref<QuizRow | null>(null)

async function edit(src?: { id?: number; ready?: string }) {
  Object.assign(form, { id: null, title: '', topic: '', questions: [blank()] })
  if (src?.id || src?.ready) {
    const q = src.id ? await quizApi.get(src.id).catch(() => null) : await quizApi.ready(src.ready!).catch(() => null)
    if (!q) return
    Object.assign(form, { id: src.id ?? null, title: q.title, topic: q.topic ?? '', questions: q.questions.map((x) => ({ ...x, options: [...x.options, '', '', ''].slice(0, 4) })) })
  }
  open.value = true
}
/** Rows copied from Excel: question, up to four answers, the number of the right one. */
function addPasted() {
  const rows = paste.value.split(/\r?\n/).map((l) => l.split('\t').map((c) => c.trim())).filter((r) => r[0] && r.length >= 3)
  const add: QuizQuestion[] = []
  for (const r of rows) {
    const last = Number(r[r.length - 1])
    const hasNum = Number.isInteger(last) && last >= 1 && last <= 4
    const options = (hasNum ? r.slice(1, -1) : r.slice(1)).slice(0, 4)
    if (options.filter(Boolean).length < 2) continue
    add.push({ text: r[0]!, options: [...options, '', '', ''].slice(0, 4), correct: hasNum ? last - 1 : 0, seconds: 20 })
  }
  if (!add.length) return toast.error(t('nv.qz.pasteNone'))
  form.questions = [...form.questions.filter((q) => q.text.trim()), ...add]
  paste.value = ''
  pasteOpen.value = false
}
async function save() {
  const questions = form.questions.filter((q) => q.text.trim()).map((q) => {
    const options = q.options.map((o) => o.trim())
    const kept = options.filter(Boolean)
    return { text: q.text.trim(), options: kept, correct: Math.max(0, kept.indexOf(options[q.correct] ?? '')), seconds: q.seconds }
  })
  if (!form.title.trim() || !questions.length) return toast.error(t('nv.qz.needTitle'))
  saving.value = true
  try {
    const body = { title: form.title, topic: form.topic || null, questions }
    if (form.id) await quizApi.update(form.id, body)
    else await quizApi.create(body)
    open.value = false
    await load()
  } catch { /* toast */ } finally {
    saving.value = false
  }
}
async function remove() {
  if (!removing.value) return
  await quizApi.remove(removing.value.id).catch(() => null)
  removing.value = null
  load()
}
</script>

<template>
  <div class="ph"><h1>{{ t('nav.quiz') }}</h1><span class="sp" /><UiButton variant="primary" icon="plus" data-testid="qz-new" @click="edit()">{{ t('nv.qz.new') }}</UiButton></div>
  <div v-if="!items" class="card card-pad"><UiSkeleton :lines="5" /></div>
  <template v-else>
    <UiCard :title="t('nv.qz.mine')" icon="tests">
      <UiEmptyState v-if="!items.length" icon="tests" :title="t('nv.qz.none')" />
      <div v-for="q in items" :key="q.id" class="qz-row">
        <div class="grow"><b>{{ q.title }}</b><small>{{ [q.topic, t('nv.qz.questionsN', { n: q.count }), q.mine ? null : q.owner].filter(Boolean).join(' · ') }}</small></div>
        <UiButton size="sm" variant="ghost" icon="edit" :aria-label="t('common.edit')" @click="edit({ id: q.id })" />
        <UiButton v-if="q.mine" size="sm" variant="ghost" icon="delete" :aria-label="t('common.delete')" @click="removing = q" />
        <UiButton size="sm" variant="primary" icon="play" :loading="starting === String(q.id)" :disabled="!q.count" @click="start({ quiz_id: q.id })">{{ t('nv.qz.start') }}</UiButton>
      </div>
    </UiCard>
    <UiCard :title="t('nv.qz.ready')" icon="book" style="margin-top: 16px">
      <div class="qz-ready">
        <div v-for="r in ready" :key="r.code" class="qz-tile">
          <b>{{ r.title }}</b><small>{{ r.topic }} · {{ t('nv.qz.questionsN', { n: r.count }) }}</small>
          <div class="qz-acts">
            <UiButton size="sm" variant="primary" icon="play" :loading="starting === r.code" :data-testid="`qz-ready-${r.code}`" @click="start({ ready: r.code })">{{ t('nv.qz.start') }}</UiButton>
            <UiButton size="sm" @click="edit({ ready: r.code })">{{ t('nv.qz.copy') }}</UiButton>
          </div>
        </div>
      </div>
    </UiCard>
    <UiCard v-if="games.length" :title="t('nv.qz.history')" icon="history" style="margin-top: 16px">
      <RouterLink v-for="g in games" :key="g.id" :to="`/quiz/games/${g.id}`" class="qz-row link">
        <div class="grow"><b>{{ g.title }}</b><small>{{ dmy(g.created_at, loc) }} {{ hm(g.created_at, loc) }} · {{ t('nv.qz.playersN', { n: g.players }) }}</small></div>
        <span class="qz-st" :class="g.status">{{ t(`nv.qz.st.${g.status}`) }}</span>
      </RouterLink>
    </UiCard>
  </template>

  <UiModal v-model:open="open" :title="form.id ? t('nv.qz.editTitle') : t('nv.qz.new')" wide>
    <div class="qz-form">
      <UiInput v-model="form.title" :label="t('nv.qz.title')" :maxlength="160" data-testid="qz-title" />
      <UiInput v-model="form.topic" :label="t('nv.qz.topic')" :maxlength="80" />
    </div>
    <div v-for="(q, n) in form.questions" :key="n" class="qz-q">
      <div class="qz-qhead"><b>{{ n + 1 }}</b><input v-model="q.text" class="qz-in grow" maxlength="300" :placeholder="t('nv.qz.question')" :data-testid="`qz-q-${n}`" />
        <select v-model.number="q.seconds" class="qz-in" :aria-label="t('nv.qz.seconds')"><option v-for="s in [10, 20, 30, 45, 60]" :key="s" :value="s">{{ s }} {{ t('nv.qz.sec') }}</option></select>
        <UiButton size="sm" variant="ghost" icon="x" :aria-label="t('common.delete')" :disabled="form.questions.length < 2" @click="form.questions.splice(n, 1)" />
      </div>
      <div class="qz-opts">
        <label v-for="(_, i) in q.options" :key="i" class="qz-opt" :class="{ on: q.correct === i }">
          <input v-model="q.correct" type="radio" :name="`qz-c-${n}`" :value="i" :aria-label="t('nv.qz.correct')" />
          <input v-model="q.options[i]" class="qz-in grow" maxlength="120" :placeholder="`${t('nv.qz.option')} ${'ABCD'[i]}`" :data-testid="`qz-o-${n}-${i}`" />
        </label>
      </div>
    </div>
    <div class="qz-more">
      <UiButton icon="plus" @click="form.questions.push(blank())">{{ t('nv.qz.addQuestion') }}</UiButton>
      <UiButton icon="file" @click="pasteOpen = !pasteOpen">{{ t('nv.qz.fromExcel') }}</UiButton>
    </div>
    <div v-if="pasteOpen" class="qz-paste">
      <small class="muted">{{ t('nv.qz.pasteHow') }}</small>
      <textarea v-model="paste" class="qz-in" rows="5" />
      <UiButton size="sm" variant="navy" :disabled="!paste.trim()" @click="addPasted">{{ t('nv.qz.pasteAdd') }}</UiButton>
    </div>
    <template #footer>
      <UiButton @click="open = false">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :loading="saving" data-testid="qz-save" @click="save">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
  <UiPrompt :open="!!removing" :title="t('nv.qz.removeQ', { t: removing?.title ?? '' })" :confirm-label="t('common.delete')" danger @update:open="removing = null" @confirm="remove" />
</template>

<style scoped>
.qz-row { display: flex; align-items: center; gap: 8px; padding: 10px 0; border-bottom: 1px solid var(--line); color: inherit; text-decoration: none }
.qz-row:last-child { border-bottom: 0 }
.qz-row b, .qz-tile b { display: block }
.qz-row small, .qz-tile small { color: var(--muted); font-size: 13px }
.qz-ready { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 12px }
.qz-tile { border: 1px solid var(--line); border-radius: 14px; padding: 14px; display: grid; gap: 4px; background: var(--surface) }
.qz-acts { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap }
.qz-st { font-size: 12px; font-weight: 600; padding: 3px 10px; border-radius: 999px; background: var(--ok-bg); color: var(--ok) }
.qz-st.finished { background: color-mix(in srgb, var(--line) 60%, transparent); color: var(--muted) }
.qz-form { display: grid; grid-template-columns: 2fr 1fr; gap: 12px; margin-bottom: 14px }
.qz-q { border: 1px solid var(--line); border-radius: 14px; padding: 12px; margin-bottom: 10px; display: grid; gap: 10px }
.qz-qhead { display: flex; gap: 8px; align-items: center }
.qz-qhead > b { width: 26px; height: 26px; border-radius: 8px; background: var(--navy); color: #fff; display: grid; place-items: center; font-size: 13px; flex: none }
.qz-in { height: 38px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); color: var(--ink); padding: 0 10px; font: inherit; min-width: 0 }
textarea.qz-in { height: auto; padding: 8px 10px; width: 100%; font-family: var(--font-mono, monospace); font-size: 13px }
.qz-opts { display: grid; grid-template-columns: 1fr 1fr; gap: 8px }
.qz-opt { display: flex; gap: 8px; align-items: center; padding: 4px 8px; border-radius: 12px; border: 1px solid transparent }
.qz-opt.on { border-color: var(--ok); background: var(--ok-bg) }
.qz-more { display: flex; gap: 8px; flex-wrap: wrap }
.qz-paste { display: grid; gap: 8px; margin-top: 10px; justify-items: start }
@media (max-width: 640px) { .qz-form, .qz-opts { grid-template-columns: 1fr } .qz-qhead { flex-wrap: wrap } }
</style>
