<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiEmptyState, UiField, UiInput, UiPrompt, UiSelect, UiSkeleton } from '@/components/ui'
import { refsApi, type StudyRef } from '@/api/references'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Журнал справок» (owner's ТЗ, 17.12.2026): every справка with its number, status, scan upload and voiding. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const toast = useToastStore()
const items = ref<StudyRef[] | null>(null)
const canVoid = ref(false)
const canLegal = ref(false)
const legal = reactive({ ip_name: '', director: '' })
const f = reactive({ q: '', branch_id: 0, date_from: '', date_to: '', status: '' })
const voiding = ref<StudyRef | null>(null)
const uploading = ref(0)
const file = ref<HTMLInputElement | null>(null)
const target = ref<StudyRef | null>(null)

async function load() {
  const r = await refsApi.journal({ q: f.q.trim() || undefined, branch_id: f.branch_id || null, date_from: f.date_from || undefined,
                                     date_to: f.date_to || undefined, status: f.status || undefined })
  items.value = r.items
  canVoid.value = r.can_void
  canLegal.value = r.can_legal
  Object.assign(legal, r.legal)
}
onMounted(() => {
  refs.load()
  load()
})
let tm: ReturnType<typeof setTimeout> | undefined
watch(f, () => {
  clearTimeout(tm)
  tm = setTimeout(load, 300)
})
const branchOptions = computed(() => [{ value: 0, label: t('nv.calls.all') }, ...refs.branches.map((b) => ({ value: b.id, label: b.name }))])
const statusOptions = computed(() => [{ value: '', label: t('nv.calls.all') }, ...(['review', 'sign', 'ready', 'void'] as const).map((s) => ({ value: s, label: t(`nv.ref.st.${s}`) }))])

async function saveLegal() {
  try {
    Object.assign(legal, await refsApi.legal(legal.ip_name.trim(), legal.director.trim()))
    toast.ok(t('common.saved'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  }
}
function pick(r: StudyRef) {
  target.value = r
  file.value?.click()
}
async function upload(e: Event) {
  const x = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  const r = target.value
  if (!x || !r) return
  uploading.value = r.id
  try {
    Object.assign(r, await refsApi.upload(r.id, x))
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  } finally {
    uploading.value = 0
  }
}
async function doVoid(reason: string) {
  if (!voiding.value) return
  Object.assign(voiding.value, await refsApi.void(voiding.value.id, reason))
  voiding.value = null
}
</script>

<template>
  <div class="page stack">
    <h1 class="page-title">{{ t('nv.ref.journal') }}</h1>
    <UiCard v-if="canLegal">
      <form class="rj-legal" @submit.prevent="saveLegal">
        <UiInput v-model="legal.ip_name" :label="t('nv.ref.ipName')" :maxlength="200" placeholder="ИП «…»" />
        <UiInput v-model="legal.director" :label="t('nv.ref.director')" :maxlength="200" />
        <UiButton type="submit" variant="primary">{{ t('nv.ref.save') }}</UiButton>
      </form>
    </UiCard>
    <div class="rj-f">
      <UiInput v-model="f.q" :label="t('nv.ref.search')" :maxlength="60" />
      <UiField v-if="refs.branches.length > 1" :label="t('nv.cert.branch')"><UiSelect v-model="f.branch_id" :options="branchOptions" :label="t('nv.cert.branch')" block /></UiField>
      <UiInput v-model="f.date_from" type="date" :label="t('nv.ref.from')" />
      <UiInput v-model="f.date_to" type="date" :label="t('nv.ref.to')" />
      <UiField :label="t('nv.ref.status')"><UiSelect v-model="f.status" :options="statusOptions" :label="t('nv.ref.status')" block /></UiField>
    </div>
    <UiCard flush>
      <UiSkeleton v-if="!items" :lines="5" style="padding: 18px" />
      <UiEmptyState v-else-if="!items.length" icon="file" :title="t('nv.ref.none')" />
      <div v-else class="card-b">
        <div v-for="r in items" :key="r.id" class="list-row" data-testid="ref-row">
          <div class="grow">
            <b>{{ r.number ?? '—' }} · <RouterLink :to="`/students/${r.student_id}`">{{ r.student }}</RouterLink></b>
            <span>{{ dmy(r.created_at, loc) }} · {{ refs.branchName(r.branch_id) }} · {{ r.purpose }} · {{ t(`nv.ref.by.${r.created_kind}`) }}<template v-if="r.created_by">: {{ r.created_by }}</template><template v-if="r.review_note"> · {{ r.review_note }}</template><template v-if="r.void_reason"> · {{ r.void_reason }}</template></span>
          </div>
          <UiChip small :tone="r.status === 'ready' ? 'ok' : r.status === 'void' ? undefined : 'warn'">{{ t(`nv.ref.st.${r.status}`) }}</UiChip>
          <UiButton v-if="r.number && r.status !== 'void'" size="sm" variant="ghost" icon="dl" @click="refsApi.pdf(r.id)">{{ t('nv.ref.pdf') }}</UiButton>
          <UiButton v-if="r.status === 'sign'" size="sm" icon="attach" :loading="uploading === r.id" @click="pick(r)">{{ t('nv.ref.upload') }}</UiButton>
          <UiButton v-if="r.has_scan" size="sm" variant="ghost" icon="file" @click="refsApi.scan(r.id)">{{ t('nv.ref.scan') }}</UiButton>
          <UiButton v-if="canVoid && r.status !== 'void'" size="sm" variant="ghost" icon="x" :aria-label="t('nv.ref.void')" :title="t('nv.ref.void')" @click="voiding = r" />
        </div>
      </div>
    </UiCard>
    <input ref="file" type="file" accept="application/pdf,image/jpeg,image/png" hidden @change="upload" />
    <UiPrompt :open="!!voiding" :title="t('nv.ref.void')" :label="t('nv.ref.voidReason')" :confirm-label="t('nv.ref.void')" reason required danger
              @update:open="(v: boolean) => !v && (voiding = null)" @confirm="doVoid" />
  </div>
</template>

<style scoped>
.rj-legal { display: grid; grid-template-columns: 1fr 1fr auto; gap: 12px; align-items: end; padding: 14px 16px }
.rj-f { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px }
@media (max-width: 640px) { .rj-legal { grid-template-columns: 1fr } }
</style>
