<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiEmptyState, UiField, UiInput, UiSelect, UiSkeleton } from '@/components/ui'
import { contractsApi, type Contract, type ContractTemplate } from '@/api/contracts'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Договоры» (owner 17.12.2026): every student's contract, what is missing, the owner's Word template. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const refs = useRefsStore()
const toast = useToastStore()
const items = ref<Contract[] | null>(null)
const counts = ref<Record<string, number>>({})
const tpl = ref<ContractTemplate | null>(null)
const canManage = ref(false)
const busy = ref(false)
const file = ref<HTMLInputElement | null>(null)
const f = reactive({ q: '', branch_id: 0, status: '' })

async function load() {
  const r = await contractsApi.journal({ q: f.q.trim() || undefined, branch_id: f.branch_id || null, status: f.status || undefined })
  items.value = r.items
  counts.value = r.counts
  tpl.value = r.template
  canManage.value = r.can_manage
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
const statusOptions = computed(() => [{ value: '', label: t('nv.calls.all') },
  ...(['waiting', 'ready', 'signed', 'terminated'] as const).map((s) => ({ value: s, label: `${t(`nv.ct.st.${s}`)} · ${counts.value[s] ?? 0}` }))])
const tone = (s: string): 'ok' | 'info' | 'warn' | undefined => (s === 'signed' ? 'ok' : s === 'ready' ? 'info' : s === 'terminated' ? undefined : 'warn')

async function upload(e: Event) {
  const x = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (!x) return
  busy.value = true
  try {
    tpl.value = await contractsApi.template(x)
    toast.ok(t('nv.ct.tplOk', { v: tpl.value.version }))
    await load()
  } catch (er) {
    toast.error(apiErr(er) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="page stack">
    <h1 class="page-title">{{ t('nav.contracts') }}</h1>
    <UiCard v-if="canManage">
      <div class="cj-tpl">
        <div class="grow">
          <b>{{ t('nv.ct.tpl') }}</b>
          <span v-if="tpl">{{ t('nv.ct.tplNow', { v: tpl.version, n: tpl.name, d: dmy(tpl.uploaded_at, loc) }) }}</span>
          <span v-else class="redc">{{ t('nv.ct.tplNone') }}</span>
        </div>
        <UiButton icon="attach" :loading="busy" @click="file?.click()">{{ t('nv.ct.tplUpload') }}</UiButton>
      </div>
    </UiCard>
    <div class="cj-f">
      <UiInput v-model="f.q" :label="t('nv.ref.search')" :maxlength="60" />
      <UiField v-if="refs.branches.length > 1" :label="t('nv.cert.branch')"><UiSelect v-model="f.branch_id" :options="branchOptions" :label="t('nv.cert.branch')" block /></UiField>
      <UiField :label="t('nv.ref.status')"><UiSelect v-model="f.status" :options="statusOptions" :label="t('nv.ref.status')" block /></UiField>
    </div>
    <UiCard flush>
      <UiSkeleton v-if="!items" :lines="5" style="padding: 18px" />
      <UiEmptyState v-else-if="!items.length" icon="file" :title="t('nv.ct.none')" />
      <div v-else class="card-b">
        <div v-for="c in items" :key="c.id" class="list-row" data-testid="ct-row">
          <div class="grow">
            <b>№ {{ c.number }} · <RouterLink :to="`/students/${c.student_id}`">{{ c.student }}</RouterLink></b>
            <span>{{ c.contract_date ? dmy(c.contract_date, loc) : '—' }} · {{ refs.branchName(c.branch_id) }}<template v-if="c.missing.length"> · {{ t('nv.ct.need') }} {{ c.missing.map((m) => m.text).join(', ') }}</template></span>
          </div>
          <UiChip small :tone="tone(c.status)">{{ t(`nv.ct.st.${c.status}`) }}</UiChip>
          <UiButton v-if="tpl" size="sm" variant="ghost" icon="dl" @click="contractsApi.pdf(c.id)">{{ t('nv.ct.pdf') }}</UiButton>
          <UiButton v-if="c.has_scan" size="sm" variant="ghost" icon="file" @click="contractsApi.scan(c.id)">{{ t('nv.ct.scan') }}</UiButton>
        </div>
      </div>
    </UiCard>
    <input ref="file" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" hidden @change="upload" />
  </div>
</template>

<style scoped>
.cj-tpl { display: flex; gap: 12px; align-items: center; padding: 14px 16px; flex-wrap: wrap }
.cj-tpl .grow { display: grid; gap: 2px; min-width: 200px }
.cj-f { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px }
</style>
