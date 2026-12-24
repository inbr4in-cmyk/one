<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiCheck, UiInput, UiSkeleton, UiTextarea } from '@/components/ui'
import { hiringApi, type HireSettings } from '@/api/hiring'
import { useAuthStore } from '@/stores/auth'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Hiring settings: refusal reasons, candidate texts, numbering, retention, the HR document templates (the school's own). */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const auth = useAuthStore()
const toast = useToastStore()
const s = ref<HireSettings | null>(null)
const reasons = ref('')
const hireFields = ref('')
const file = ref<HTMLInputElement | null>(null)
const kind = ref('')
const busy = ref(false)
const KINDS = { hire_order: 'Приказ о приёме на работу', labour_contract: 'Трудовой договор' } as const
const fieldsText = computed(() => (s.value?.fields ?? []).map((f) => `{{ ${f} }}`).join(' '))
const MSG = ['invite_ru', 'invite_kk', 'reject_ru', 'reject_kk', 'offer_ru', 'offer_kk']
async function load() {
  s.value = await hiringApi.settings()
  reasons.value = s.value.reject_reasons.join('\n')
  hireFields.value = s.value.hire_fields.join('\n')
}
onMounted(load)
async function save() {
  if (!s.value) return
  busy.value = true
  try {
    const out = await hiringApi.saveSettings({
      reject_reasons: reasons.value.split('\n').map((x) => x.trim()).filter(Boolean), hire_fields: hireFields.value.split('\n').map((x) => x.trim()).filter(Boolean),
      messages: s.value.messages, numbering: s.value.numbering, retention_days: s.value.retention_days,
      ...(auth.user?.roles?.includes('owner') ? { hire_by_branch_admin: s.value.hire_by_branch_admin } : {}),
    })
    s.value = { ...s.value, ...out }
    toast.ok(t('hr.set.saved'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
function pick(k: string) {
  kind.value = k
  file.value?.click()
}
async function upload(e: Event) {
  const x = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (!x || !kind.value) return
  try {
    await hiringApi.template(kind.value, x)
    toast.ok(t('hr.docs.tplOk'))
    await load()
  } catch (er) {
    toast.error(apiErr(er) ?? t('errors.generic'))
  }
}
</script>

<template>
  <UiSkeleton v-if="!s" :lines="6" />
  <div v-else class="stack">
    <UiCard>
      <div class="pad stack">
        <b>{{ t('hr.docs.tpl') }}</b>
        <div v-for="(name, k) in KINDS" :key="k" class="tplrow">
          <div class="grow"><b>{{ name }}</b>
            <span v-if="s.templates[k]">{{ t('hr.docs.tplNow', { v: s.templates[k]!.version, n: s.templates[k]!.name }) }} · {{ dmy(s.templates[k]!.uploaded_at, loc) }}</span>
            <span v-else class="redc">{{ t('hr.docs.tplNone') }}</span></div>
          <UiButton size="sm" icon="attach" @click="pick(k)">{{ t('hr.docs.tplUpload') }}</UiButton>
        </div>
        <small>{{ t('hr.docs.fields') }}: {{ fieldsText }}</small>
      </div>
    </UiCard>
    <UiCard>
      <div class="pad stack">
        <UiTextarea v-model="reasons" :label="t('hr.set.reasons')" :rows="6" :maxlength="5000" />
        <UiTextarea v-model="hireFields" :label="t('hr.set.hireFields')" :rows="3" :maxlength="2000" />
        <div class="grid2">
          <UiInput v-model="s.numbering.hire_order" :label="`${KINDS.hire_order}: ${t('hr.set.fmt')}`" :maxlength="30" />
          <UiInput v-model="s.numbering.labour_contract" :label="`${KINDS.labour_contract}: ${t('hr.set.fmt')}`" :maxlength="30" />
          <UiInput :model-value="String(s.retention_days)" @update:model-value="(x: string) => (s!.retention_days = Number(x) || 0)" type="number" :min="0" :label="t('hr.set.retention')" />
        </div>
        <UiCheck v-if="auth.user?.roles?.includes('owner')" v-model="s.hire_by_branch_admin" :label="t('hr.set.byAdmin')" />
        <b>{{ t('hr.set.msgs') }}</b>
        <UiTextarea v-for="m in MSG" :key="m" v-model="s.messages[m]" :label="`${t(`hr.card.msgKind.${m.split('_')[0]}`)} (${m.split('_')[1]})`" :rows="2" :maxlength="1000" />
        <UiButton variant="primary" :loading="busy" @click="save">{{ t('hr.card.save') }}</UiButton>
      </div>
    </UiCard>
    <input ref="file" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" hidden @change="upload" />
  </div>
</template>

<style scoped>
.pad { padding: 14px 16px }
.tplrow { display: flex; gap: 12px; align-items: center; flex-wrap: wrap }
.tplrow .grow { display: grid; gap: 2px; min-width: 200px }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px }
small { color: var(--muted, #667); word-break: break-word }
</style>
