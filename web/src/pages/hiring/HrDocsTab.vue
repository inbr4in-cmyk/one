<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiEmptyState, UiInput, UiSkeleton } from '@/components/ui'
import { hiringApi, type HrDoc } from '@/api/hiring'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Кадровые документы» (ТЗ 11): the order of hire and the labour contract of each new employee, the signed scans. */
defineEmits<{ open: [id: number] }>()
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const toast = useToastStore()
const items = ref<HrDoc[] | null>(null)
const file = ref<HTMLInputElement | null>(null)
const target = ref<number | null>(null)
const voiding = ref<number | null>(null)
const reason = ref('')
const FIELD: Record<string, string> = {
  employee_name: 'hr.f.name', employee_document: 'hr.dec.doc', employee_iin: 'hr.dec.iin', employee_address: 'hr.dec.address',
  position: 'hr.dec.position', branch_name: 'hr.f.branch', hire_date: 'hr.dec.start', employer_name: 'nv.ct.tpl', director: 'nv.ct.tpl',
}
const load = async () => (items.value = await hiringApi.docs())
onMounted(load)
const tone = (s: string): 'ok' | 'info' | 'warn' | undefined => (s === 'signed' ? 'ok' : s === 'ready' ? 'info' : s === 'void' ? undefined : 'warn')
function pick(id: number) {
  target.value = id
  file.value?.click()
}
async function upload(e: Event) {
  const x = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (!x || !target.value) return
  try {
    await hiringApi.uploadScan(target.value, x)
    await load()
  } catch (er) {
    toast.error(apiErr(er) ?? t('errors.generic'))
  }
}
async function doVoid(id: number) {
  try {
    await hiringApi.voidDoc(id, reason.value.trim())
    voiding.value = null
    reason.value = ''
    await load()
  } catch (er) {
    toast.error(apiErr(er) ?? t('errors.generic'))
  }
}
const missingText = (d: HrDoc) => [...new Set(d.missing.map((m) => (m === 'employer_name' || m === 'director' ? 'ИП / директор' : t(FIELD[m] ?? m))))].join(', ')
</script>

<template>
  <UiCard flush>
    <UiSkeleton v-if="!items" :lines="5" style="padding: 18px" />
    <UiEmptyState v-else-if="!items.length" icon="file" :title="t('hr.docs.none')" />
    <div v-else class="card-b">
      <div v-for="d in items" :key="d.id" class="list-row">
        <div class="grow">
          <b>{{ d.kind_name }} № {{ d.number }} · <a href="#" @click.prevent="d.candidate_id && $emit('open', d.candidate_id)">{{ d.employee }}</a></b>
          <span>{{ d.doc_date ? dmy(d.doc_date, loc) : '—' }} · {{ d.position }} · {{ refs.branchName(d.branch_id ?? 0) }}
            <template v-if="d.missing.length && d.status !== 'signed' && d.status !== 'void'"> · {{ t('hr.docs.need') }} {{ missingText(d) }}</template>
            <template v-if="d.void_reason"> · {{ d.void_reason }}</template></span>
          <div v-if="voiding === d.id" class="voidrow">
            <UiInput v-model="reason" :label="t('hr.docs.voidReason')" :maxlength="500" />
            <UiButton size="sm" :disabled="reason.trim().length < 3" @click="doVoid(d.id)">{{ t('hr.docs.void') }}</UiButton>
          </div>
        </div>
        <UiChip small :tone="tone(d.status)">{{ t(`hr.docs.st.${d.status}`) }}</UiChip>
        <UiButton v-if="d.has_template" size="sm" variant="ghost" icon="dl" @click="hiringApi.pdf(d)">{{ t('hr.docs.pdf') }}</UiButton>
        <UiButton v-if="d.has_scan" size="sm" variant="ghost" icon="file" @click="hiringApi.scan(d)">{{ t('hr.docs.scan') }}</UiButton>
        <UiButton v-if="d.status !== 'void' && d.status !== 'signed'" size="sm" variant="ghost" icon="attach" @click="pick(d.id)">{{ t('hr.docs.uploadScan') }}</UiButton>
        <UiButton v-if="d.status !== 'void'" size="sm" variant="ghost" @click="voiding = voiding === d.id ? null : d.id">{{ t('hr.docs.void') }}</UiButton>
      </div>
    </div>
    <input ref="file" type="file" accept=".pdf,.jpg,.jpeg,.png" hidden @change="upload" />
  </UiCard>
</template>

<style scoped>
.voidrow { display: flex; gap: 8px; align-items: end; margin-top: 6px }
</style>
