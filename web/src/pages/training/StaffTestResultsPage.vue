<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { UiButton, UiCard, UiChip, UiEmptyState, UiModal, UiSkeleton, UiTextarea } from '@/components/ui'
import { staffTestsApi, type StHead, type StRow, type StSheet } from '@/api/stafftests'
import { useToastStore } from '@/stores/toast'
import { dmy, hm } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const route = useRoute()
const toast = useToastStore()
const id = computed(() => Number(route.params.id))
const test = ref<StHead | null>(null)
const rows = ref<StRow[] | null>(null)
const canReview = ref(false)
const notFound = ref(false)
const sheet = ref<StSheet | null>(null)
const open = computed({ get: () => !!sheet.value, set: (v) => { if (!v) sheet.value = null } })
const marks = reactive<Record<string, number | ''>>({})
const comment = ref('')
const busy = ref(false)
const error = ref<string | null>(null)
const LETTERS = 'ABCDEFGH'

async function load() {
  try {
    const r = await staffTestsApi.results(id.value)
    test.value = r.test
    rows.value = r.items
    canReview.value = r.can_review
  } catch {
    notFound.value = true
  }
}
onMounted(load)
async function show(r: StRow) {
  error.value = null
  const s = await staffTestsApi.sheet(r.id).catch(() => null)
  if (!s) return
  for (const k of Object.keys(marks)) delete marks[k]
  for (const q of s.questions) if (q.kind === 'text') marks[q.id] = q.mark ?? ''
  comment.value = s.comment ?? ''
  sheet.value = s
}
async function saveReview() {
  const s = sheet.value
  if (!s) return
  if (Object.values(marks).some((m) => m === '' || m === null)) {
    error.value = t('training.st.needMarks')
    return
  }
  busy.value = true
  try {
    await staffTestsApi.review(s.id, { marks: Object.fromEntries(Object.entries(marks).map(([k, v]) => [k, Number(v)])), comment: comment.value.trim() || null })
    toast.ok(t('training.st.reviewed'))
    sheet.value = null
    load()
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
async function retake(r: StRow) {
  await staffTestsApi.retake(r.id)
  toast.ok(t('training.st.retakeOn'))
  load()
}
const latest = (r: StRow) => rows.value?.find((x) => x.user_id === r.user_id)?.id === r.id
</script>

<template>
  <UiEmptyState v-if="notFound" large icon="tests" :title="t('errors.notFound')"><UiButton to="/training?tab=exams">{{ t('training.st.toList') }}</UiButton></UiEmptyState>
  <UiCard v-else-if="!rows || !test"><UiSkeleton :lines="6" /></UiCard>
  <template v-else>
    <nav class="crumbs" :aria-label="t('common.breadcrumbs')"><RouterLink to="/training?tab=exams">{{ t('nav.training') }}</RouterLink> / <span>{{ test.title }}</span></nav>
    <div class="ph"><div><h1>{{ t('training.st.results') }}</h1><p>{{ test.title }} · {{ t('training.st.info', { q: test.questions, max: test.max_score }) }}</p></div></div>
    <p v-if="test.scale" class="muted pre" style="margin-top: 0">{{ test.scale }}</p>
    <UiEmptyState v-if="!rows.length" icon="tests" :title="t('training.st.noResults')" />
    <UiCard v-else flush>
      <div class="scroll-x">
        <table class="tbl" style="min-width: 760px">
          <thead><tr><th>{{ t('training.st.who') }}</th><th>{{ t('training.st.when') }}</th><th>{{ t('training.st.variant') }}</th><th class="r">{{ t('training.st.auto') }}</th><th class="r">{{ t('training.st.total') }}</th><th /><th /></tr></thead>
          <tbody>
            <tr v-for="r in rows" :key="r.id">
              <td><b>{{ r.full_name }}</b><div class="muted" style="font-size: 12px">{{ r.position || '—' }}</div></td>
              <td class="num">{{ r.finished_at ? `${dmy(r.finished_at, loc)} ${hm(r.finished_at, loc)}` : '—' }}</td>
              <td>{{ r.variant || '—' }}</td>
              <td class="r num">{{ r.auto_score }}</td>
              <td class="r num"><b v-if="r.score !== null">{{ r.score }} / {{ r.max_score }}</b><span v-else class="muted">— / {{ r.max_score }}</span></td>
              <td><UiChip small :tone="r.status === 'done' ? 'ok' : 'warn'">{{ t(`training.st.status.${r.status}`) }}</UiChip></td>
              <td>
                <div class="row-actions" style="justify-content: flex-end">
                  <UiChip v-if="r.retake" small tone="info">{{ t('training.st.retakeOn') }}</UiChip>
                  <UiButton v-else-if="canReview && latest(r)" size="sm" variant="ghost" @click="retake(r)">{{ t('training.st.allowRetake') }}</UiButton>
                  <UiButton size="sm" :variant="r.status === 'needs_review' && canReview ? 'navy' : 'default'" @click="show(r)">{{ r.status === 'needs_review' && canReview ? t('training.st.check') : t('training.st.open') }}</UiButton>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </UiCard>
  </template>

  <UiModal v-model:open="open" wide :title="sheet ? `${sheet.full_name} · ${sheet.title}${sheet.variant ? ' · ' + sheet.variant : ''}` : ''">
    <div v-if="sheet" class="stack">
      <div v-for="(q, n) in sheet.questions" :key="q.id" class="rv">
        <p class="rv-q"><b>{{ n + 1 }}.</b> <span class="pre">{{ q.text }}</span></p>
        <template v-if="q.kind === 'single'">
          <div v-for="(o, i) in q.options" :key="i" class="rv-o" :class="{ ok: i === q.correct, bad: i === q.answer && i !== q.correct }">
            <span class="rv-l">{{ LETTERS[i] }}</span><span class="grow">{{ o }}</span>
            <span v-if="i === q.answer" class="rv-tag">{{ t('training.st.yourAnswer') }}</span>
          </div>
          <p v-if="q.answer === null || q.answer === undefined" class="muted rv-n">{{ t('training.st.noAnswer') }}</p>
        </template>
        <template v-else>
          <p class="rv-a pre" :class="{ muted: !q.answer }">{{ q.answer || t('training.st.noAnswer') }}</p>
          <p v-if="q.rubric" class="muted pre rv-n">{{ q.rubric }}</p>
          <label v-if="sheet.can_review" class="rv-m">{{ t('training.st.mark', { n: q.points }) }}
            <input v-model.number="marks[q.id]" type="number" min="0" :max="q.points" class="rv-num" />
          </label>
          <p v-else-if="q.mark !== null" class="rv-n"><b>{{ q.mark }} / {{ q.points }}</b></p>
        </template>
      </div>
      <UiTextarea v-if="sheet.can_review" v-model="comment" :label="t('training.st.comment')" :rows="2" :maxlength="4000" />
      <p v-else-if="sheet.comment" class="pre"><b>{{ t('training.st.comment') }}:</b> {{ sheet.comment }}</p>
      <p v-if="error" class="form-err" role="alert">{{ error }}</p>
    </div>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.close') }}</UiButton>
      <UiButton v-if="sheet?.can_review && sheet.questions.some((q) => q.kind === 'text')" variant="navy" :loading="busy" @click="saveReview">{{ t('training.st.saveReview') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.rv { padding-bottom: 12px; border-bottom: 1px solid var(--line) }
.rv:last-of-type { border-bottom: 0 }
.rv-q { margin: 0 0 8px; line-height: 1.45 }
.rv-o { display: flex; gap: 10px; align-items: center; padding: 6px 10px; border-radius: 8px; font-size: 14px }
.rv-o.ok { background: var(--ok-bg, color-mix(in srgb, var(--ok) 14%, transparent)) }
.rv-o.bad { background: color-mix(in srgb, var(--red) 12%, transparent) }
.rv-l { font-weight: 700; width: 20px }
.rv-tag { font-size: 12px; color: var(--muted) }
.rv-a { margin: 0; padding: 10px 12px; border: 1px solid var(--line); border-radius: 10px; background: var(--bg) }
.rv-n { margin: 6px 0 0; font-size: 13px }
.rv-m { display: flex; gap: 10px; align-items: center; margin-top: 8px; font-size: 13.5px; font-weight: 600 }
.rv-num { width: 72px; height: 34px; border: 1px solid var(--line); border-radius: 8px; padding: 0 8px; background: var(--surface); color: var(--ink) }
</style>
