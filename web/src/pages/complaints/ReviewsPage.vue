<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { UiButton, UiCard, UiChip, UiDrawer, UiEmptyState, UiInput, UiModal, UiSegmented, UiSelect, UiSkeleton, UiTextarea } from '@/components/ui'
import { reviewsApi, type GisReview, type ReviewStatus } from '@/api/compliance'
import TasksSwitch from '@/components/layout/TasksSwitch.vue'
import { useAuthStore } from '@/stores/auth'
import { useBranchStore } from '@/stores/branch'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { dmy, todayIso } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import { safeUrl } from '@/utils/url'
import type { Locale } from '@/i18n'

/** Reviews of the branches from 2GIS (owner, 10.12.2026): loaded by the button, each review once. */
const { t, locale } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const branch = useBranchStore()
const refs = useRefsStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)

const items = ref<GisReview[] | null>(null)
const canLoad = ref(false)
const canAdd = ref(false)
const addOpen = ref(false)
const adding = ref(false)
const addErr = ref<string | null>(null)
const nf = reactive({ branch_id: 0, author: '', rating: 5, body: '', posted_on: todayIso() })
const loading = ref(false)
const filter = ref<'open' | 'closed' | ''>('open')
const stars = ref<'' | 'low'>('')
const note = ref('')
const acting = ref<ReviewStatus | null>(null)
const error = ref<string | null>(null)
const problems = ref<string[]>([])

const filters = computed(() => (['open', 'closed', ''] as const).map((v) => ({ value: v, label: t(`reviews.filter.${v || 'all'}`) })))
const starOptions = computed(() => [{ value: '' as const, label: t('reviews.all') }, { value: 'low' as const, label: `★ ${t('reviews.low')}` }])
const shown = computed(() => (items.value ?? [])
  .filter((r) => branch.filterId === null || r.branch_id === branch.filterId)
  .filter((r) => (filter.value === 'open' ? r.status !== 'closed' : !filter.value || r.status === 'closed'))
  .filter((r) => !stars.value || r.rating <= 3))
const openId = computed(() => (route.params.id ? Number(route.params.id) : null))
const current = computed(() => items.value?.find((r) => r.id === openId.value) ?? null)
const drawer = computed({ get: () => openId.value !== null, set: (v) => !v && router.replace('/reviews') })
const TONE: Record<ReviewStatus, 'red' | 'warn' | undefined> = { new: 'red', in_work: 'warn', closed: undefined }
const starTone = (n: number) => (n <= 2 ? 'red' : n === 3 ? 'warn' : 'ok')
const link = (r: GisReview) => {
  const url = refs.branches.find((b) => b.id === r.branch_id)?.gis_url
  return safeUrl(url ? url.split('?')[0]!.replace(/\/tab\/reviews\/?$/, '') + '/tab/reviews' : null)
}

async function load() {
  const data = await reviewsApi.list().catch(() => null)
  items.value = data?.items ?? []
  canLoad.value = !!data?.can_load
  canAdd.value = !!data?.can_add
}
onMounted(() => {
  refs.load()
  load()
})
watch(openId, () => {
  note.value = current.value?.note ?? ''
  error.value = null
})

function openAdd() {
  Object.assign(nf, { branch_id: branch.filterId ?? refs.branches[0]?.id ?? 0, author: '', rating: 5, body: '', posted_on: todayIso() })
  addErr.value = null
  addOpen.value = true
}
async function add() {
  if (!nf.branch_id) return
  adding.value = true
  addErr.value = null
  try {
    const r = await reviewsApi.add({ branch_id: nf.branch_id, author: nf.author.trim(), rating: Number(nf.rating), body: nf.body.trim(), posted_on: nf.posted_on })
    items.value = [r, ...(items.value ?? [])].sort((a, b) => b.posted_at.localeCompare(a.posted_at))
    addOpen.value = false
    toast.ok(t('reviews.saved'))
  } catch (e) {
    addErr.value = apiErr(e) ?? t('errors.generic')
  } finally {
    adding.value = false
  }
}

async function sync() {
  loading.value = true
  problems.value = []
  try {
    const out = await reviewsApi.sync()
    problems.value = out.branches.filter((b) => b.error).map((b) => `${b.name}: ${b.error}`)
    await load()
    if (out.added) toast.ok(t('reviews.added', { n: out.added }))
    else if (!problems.value.length) toast.ok(t('reviews.none'))
  } catch (e) {
    problems.value = [apiErr(e) ?? t('errors.generic')]
  } finally {
    loading.value = false
  }
}

async function act(status: ReviewStatus) {
  const r = current.value
  if (!r) return
  acting.value = status
  error.value = null
  try {
    const next = await reviewsApi.act(r.id, status, note.value.trim() || null)
    items.value = items.value?.map((x) => (x.id === r.id ? next : x)) ?? null
    toast.ok(t('reviews.saved'))
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    acting.value = null
  }
}
</script>

<template>
  <TasksSwitch at="reviews" />
  <div class="ph">
    <div><h1>{{ t('nav.reviews') }}</h1></div>
    <span class="sp" />
    <UiButton v-if="canAdd" :variant="canLoad ? 'ghost' : 'primary'" icon="plus" data-testid="reviews-add" @click="openAdd">{{ t('reviews.add') }}</UiButton>
    <UiButton v-if="canLoad" variant="primary" icon="dl" :loading="loading" data-testid="reviews-load" @click="sync">{{ t('reviews.load') }}</UiButton>
  </div>
  <p v-for="p in problems" :key="p" class="alert warn" role="alert"><span>{{ p }}</span></p>
  <div class="toolbar">
    <UiSegmented v-model="filter" :options="filters" :label="t('complaints.filterLabel')" size="sm" />
    <UiSegmented v-model="stars" :options="starOptions" :label="t('reviews.rating')" size="sm" />
  </div>

  <UiCard flush>
    <div v-if="!items" class="card-pad"><UiSkeleton :lines="5" /></div>
    <UiEmptyState v-else-if="!shown.length" icon="flag" :title="t('reviews.empty')" />
    <div v-else class="card-b">
      <RouterLink v-for="r in shown" :key="r.id" :to="`/reviews/${r.id}`" class="list-row task-row" :class="{ done: r.status === 'closed' }">
        <UiChip :tone="starTone(r.rating)" small>★ {{ r.rating }}</UiChip>
        <div class="grow">
          <b>{{ r.author || t('reviews.noName') }}</b>
          <span class="rv-line">{{ r.body || t('reviews.noText') }}</span>
          <span>{{ refs.branchName(r.branch_id) }} · {{ dmy(r.posted_at, loc) }}</span>
        </div>
        <div class="task-side">
          <UiChip :tone="TONE[r.status]" small>{{ t(`reviews.status.${r.status}`) }}</UiChip>
        </div>
      </RouterLink>
    </div>
  </UiCard>

  <UiDrawer v-model:open="drawer" :title="current ? (current.author || t('reviews.noName')) : t('nav.reviews')">
    <UiEmptyState v-if="items && !current" icon="flag" :title="t('reviews.empty')" />
    <div v-else-if="current" class="stack">
      <div class="chips-row">
        <UiChip :tone="starTone(current.rating)">★ {{ current.rating }}</UiChip>
        <UiChip :tone="TONE[current.status]">{{ t(`reviews.status.${current.status}`) }}</UiChip>
      </div>
      <dl class="dl">
        <dt>{{ t('reviews.author') }}</dt><dd>{{ current.author || t('reviews.noName') }}</dd>
        <dt>{{ t('branch.label') }}</dt><dd>{{ refs.branchName(current.branch_id) || '—' }}</dd>
        <dt>{{ t('reviews.date') }}</dt><dd>{{ dmy(current.posted_at, loc) }}<template v-if="current.edited_at"> · {{ t('reviews.edited', { date: dmy(current.edited_at, loc) }) }}</template></dd>
      </dl>
      <div class="fb-answer"><p class="m0 pre">{{ current.body || t('reviews.noText') }}</p></div>
      <div v-if="current.reply">
        <span class="fb-meta">{{ t('reviews.reply') }}</span>
        <div class="fb-answer"><p class="m0 pre">{{ current.reply }}</p></div>
      </div>
      <a v-if="link(current)" :href="link(current)!" target="_blank" rel="noopener" class="rowlink">{{ t('reviews.open2gis') }}</a>
      <template v-if="auth.can('complaints.answer')">
        <UiTextarea v-model="note" :label="t('reviews.note')" :rows="4" :maxlength="8000" />
        <p v-if="error" class="form-err" role="alert">{{ error }}</p>
        <div class="row-acts" style="justify-content: flex-start">
          <UiButton v-if="current.status === 'new'" variant="navy" :loading="acting === 'in_work'" @click="act('in_work')">{{ t('reviews.take') }}</UiButton>
          <UiButton v-if="current.status !== 'closed'" variant="primary" :loading="acting === 'closed'" @click="act('closed')">{{ t('reviews.close') }}</UiButton>
          <UiButton v-else variant="ghost" :loading="acting === 'in_work'" @click="act('in_work')">{{ t('reviews.reopen') }}</UiButton>
        </div>
      </template>
      <div v-else-if="current.note">
        <span class="fb-meta">{{ t('reviews.note') }}</span>
        <div class="fb-answer"><p class="m0 pre">{{ current.note }}</p></div>
      </div>
    </div>
    <UiSkeleton v-else :lines="5" />
  </UiDrawer>

  <UiModal v-model:open="addOpen" :title="t('reviews.add')">
    <form id="review-form" class="stack" @submit.prevent="add">
      <div class="form-2">
        <UiSelect v-model="nf.branch_id" :label="t('branch.label')" :options="refs.branches.map((b) => ({ value: b.id, label: b.name }))" />
        <UiInput v-model="nf.posted_on" type="date" :label="t('reviews.date')" :max="todayIso()" />
      </div>
      <div class="form-2">
        <UiInput v-model="nf.author" :label="t('reviews.author')" :maxlength="255" />
        <UiSelect v-model="nf.rating" :label="t('reviews.rating')" :options="[5, 4, 3, 2, 1].map((n) => ({ value: n, label: `★ ${n}` }))" />
      </div>
      <UiTextarea v-model="nf.body" :label="t('reviews.text')" :rows="5" :maxlength="20000" />
      <p v-if="addErr" class="form-err" role="alert">{{ addErr }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="navy" type="submit" form="review-form" :loading="adding">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.rv-line { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; color: var(--ink); }
</style>
