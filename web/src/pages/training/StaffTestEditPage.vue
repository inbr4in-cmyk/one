<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { UiButton, UiCard, UiCheck, UiEmptyState, UiField, UiInput, UiSkeleton, UiTextarea } from '@/components/ui'
import { adminApi, type Role } from '@/api/admin'
import { staffTestsApi, type StBody, type StQuestion, type StVariant } from '@/api/stafftests'
import { useAuthStore } from '@/stores/auth'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const toast = useToastStore()
const id = computed(() => (route.params.id ? Number(route.params.id) : null))
const loading = ref(true)
const notFound = ref(false)
const roles = ref<Role[]>([])
const taken = ref(0)
const busy = ref(false)
const error = ref<string | null>(null)
const at = ref(0)
const form = reactive<Omit<StBody, 'minutes' | 'description' | 'scale'> & { minutes: string; description: string; scale: string }>({
  title: '', description: '', scale: '', role_codes: [], minutes: '', is_published: false, variants: [{ name: '', questions: [] }],
})
const cur = computed<StVariant>(() => form.variants[Math.min(at.value, form.variants.length - 1)] ?? form.variants[0]!)
const LETTERS = 'ABCDEFGH'
const blank = (kind: StQuestion['kind']): StQuestion =>
  kind === 'single' ? { kind, text: '', options: ['', '', '', ''], correct: null, points: 1, rubric: null } : { kind, text: '', options: [], correct: null, points: 10, rubric: '' }
const total = (v: StVariant) => v.questions.reduce((s, q) => s + (Number(q.points) || 0), 0)

onMounted(async () => {
  if (auth.can('roles.view')) roles.value = (await adminApi.roles().catch(() => [])).filter((r) => !r.archived_at && !['student', 'parent'].includes(r.code))
  if (id.value) {
    try {
      const x = await staffTestsApi.full(id.value)
      Object.assign(form, { title: x.title, description: x.description ?? '', scale: x.scale ?? '', role_codes: x.role_codes, minutes: x.minutes ? String(x.minutes) : '', is_published: x.is_published, variants: x.variants })
      taken.value = x.taken
    } catch {
      notFound.value = true
    }
  }
  loading.value = false
})
const toggle = (code: string) => (form.role_codes = form.role_codes.includes(code) ? form.role_codes.filter((c) => c !== code) : [...form.role_codes, code])
function addVariant(copy: boolean) {
  const src = cur.value
  form.variants.push({ name: '', questions: copy ? src.questions.map((q) => ({ ...q, id: undefined, options: [...q.options] })) : [] })
  at.value = form.variants.length - 1
}
function dropVariant() {
  form.variants.splice(at.value, 1)
  at.value = Math.max(0, at.value - 1)
}
function dropOption(q: StQuestion, i: number) {
  q.options.splice(i, 1)
  if (q.correct === i) q.correct = null
  else if (q.correct !== null && q.correct > i) q.correct -= 1
}
async function save() {
  error.value = form.title.trim().length < 3 ? t('training.st.needTitle') : form.variants.some((v) => !v.questions.length) ? t('training.st.needQuestions') : null
  if (error.value) return
  const m = Number(form.minutes)
  const body: StBody = {
    title: form.title.trim(), description: form.description.trim() || null, scale: form.scale.trim() || null, role_codes: form.role_codes,
    minutes: m > 0 ? Math.round(m) : null, is_published: form.is_published,
    variants: form.variants.map((v) => ({ name: v.name.trim(), questions: v.questions.map((q) => ({ ...q, points: Math.max(1, Math.round(Number(q.points) || 1)), rubric: q.rubric?.trim() || null })) })),
  }
  busy.value = true
  try {
    if (id.value) await staffTestsApi.update(id.value, body)
    else await staffTestsApi.create(body)
    toast.ok(t('training.st.saved'))
    router.push('/training?tab=exams')
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiEmptyState v-if="notFound" large icon="tests" :title="t('errors.notFound')"><UiButton to="/training?tab=exams">{{ t('training.st.toList') }}</UiButton></UiEmptyState>
  <UiCard v-else-if="loading"><UiSkeleton :lines="8" /></UiCard>
  <template v-else>
    <nav class="crumbs" :aria-label="t('common.breadcrumbs')"><RouterLink to="/training?tab=exams">{{ t('nav.training') }}</RouterLink> / <span>{{ id ? form.title : t('training.st.newTitle') }}</span></nav>
    <div class="ph">
      <div><h1>{{ id ? t('training.st.editTitle') : t('training.st.newTitle') }}</h1></div>
      <span class="sp" />
      <UiButton variant="primary" icon="ok" :loading="busy" @click="save">{{ t('common.save') }}</UiButton>
    </div>
    <p v-if="taken" class="alert">{{ t('training.st.takenWarn', { n: taken }) }}</p>
    <p v-if="error" class="form-err" role="alert">{{ error }}</p>

    <UiCard>
      <div class="stack">
        <UiInput v-model="form.title" :label="t('training.st.name')" :maxlength="255" />
        <UiTextarea v-model="form.description" :label="t('training.st.intro')" :rows="2" :maxlength="8000" />
        <UiTextarea v-model="form.scale" :label="t('training.st.scale')" :placeholder="t('training.st.scalePh')" :rows="2" :maxlength="4000" />
        <div class="st-two">
          <UiInput v-model="form.minutes" type="number" inputmode="numeric" :min="1" :label="t('training.st.time')" :placeholder="t('training.st.noTime')" />
          <UiCheck v-model="form.is_published" :label="t('training.st.publish')" />
        </div>
        <UiField :label="t('training.st.roles')">
          <div class="chips-row">
            <button v-for="r in roles" :key="r.id" type="button" class="tgl" :aria-pressed="form.role_codes.includes(r.code)" @click="toggle(r.code)">{{ r.name }}</button>
            <span v-if="!form.role_codes.length" class="muted st-note">{{ t('training.st.everyone') }}</span>
          </div>
        </UiField>
      </div>
    </UiCard>

    <div class="toolbar st-bar">
      <button v-for="(v, i) in form.variants" :key="i" type="button" class="tgl" :aria-pressed="at === i" @click="at = i">{{ v.name || `${t('training.st.variant')} ${i + 1}` }} · {{ total(v) }}</button>
      <UiButton size="sm" icon="plus" @click="addVariant(false)">{{ t('training.st.addVariant') }}</UiButton>
      <UiButton v-if="cur.questions.length" size="sm" variant="ghost" @click="addVariant(true)">{{ t('training.st.copyVariant') }}</UiButton>
    </div>

    <UiCard v-if="form.variants.length > 1">
      <div class="st-two">
        <UiInput v-model="cur.name" :label="t('training.st.variantName')" placeholder="A" :maxlength="40" />
        <UiButton variant="ghost" danger icon="delete" @click="dropVariant">{{ t('training.st.removeVariant') }}</UiButton>
      </div>
    </UiCard>

    <UiCard v-for="(q, n) in cur.questions" :key="n" class="st-q">
      <div class="st-qh">
        <b>{{ t('training.st.question', { n: n + 1 }) }}</b>
        <span class="muted">{{ t(`training.st.${q.kind}`) }}</span>
        <span class="sp" />
        <label class="st-pts">{{ t('training.st.points') }}<input v-model.number="q.points" type="number" min="1" max="100" class="st-num" /></label>
        <UiButton size="sm" variant="ghost" danger icon="delete" :aria-label="t('training.st.removeQuestion')" @click="cur.questions.splice(n, 1)" />
      </div>
      <UiTextarea v-model="q.text" :placeholder="t('training.st.qText')" :rows="2" :maxlength="4000" />
      <template v-if="q.kind === 'single'">
        <div v-for="(_, i) in q.options" :key="i" class="st-opt">
          <button type="button" class="tgl sm" :aria-pressed="q.correct === i" :title="t('training.st.right')" @click="q.correct = i">{{ LETTERS[i] }}</button>
          <input v-model="q.options[i]" class="st-in" :placeholder="t('training.st.option', { n: i + 1 })" maxlength="1000" />
          <UiButton v-if="q.options.length > 2" size="sm" variant="ghost" icon="delete" :aria-label="t('common.remove')" @click="dropOption(q, i)" />
        </div>
        <div><UiButton v-if="q.options.length < 8" size="sm" variant="ghost" icon="plus" @click="q.options.push('')">{{ t('training.st.addOption') }}</UiButton></div>
      </template>
      <UiTextarea v-else :model-value="q.rubric ?? ''" @update:model-value="q.rubric = $event" :label="t('training.st.rubric')" :rows="3" :maxlength="4000" />
    </UiCard>

    <div class="toolbar">
      <UiButton icon="plus" @click="cur.questions.push(blank('single'))">{{ t('training.st.addQuestion') }}</UiButton>
      <UiButton icon="plus" @click="cur.questions.push(blank('text'))">{{ t('training.st.addTask') }}</UiButton>
      <span class="sp" />
      <UiButton variant="primary" icon="ok" :loading="busy" @click="save">{{ t('common.save') }}</UiButton>
    </div>
  </template>
</template>

<style scoped>
.st-two { display: flex; gap: 16px; align-items: flex-end; flex-wrap: wrap }
.st-two > :first-child { flex: 1; min-width: 200px }
.st-note { font-size: 13px; align-self: center }
.st-bar { margin-top: 16px }
.st-q { margin-bottom: 12px }
.st-q :deep(.card-body), .st-q { display: flex; flex-direction: column; gap: 10px }
.st-qh { display: flex; gap: 10px; align-items: center; flex-wrap: wrap }
.st-pts { display: flex; gap: 8px; align-items: center; font-size: 13px; color: var(--muted) }
.st-num { width: 64px; height: 32px; border: 1px solid var(--line); border-radius: 8px; padding: 0 8px; background: var(--surface); color: var(--ink) }
.st-opt { display: flex; gap: 8px; align-items: center }
.st-in { flex: 1; min-width: 0; height: 36px; border: 1px solid var(--line); border-radius: 8px; padding: 0 10px; background: var(--surface); color: var(--ink) }
.sp { flex: 1 }
</style>
