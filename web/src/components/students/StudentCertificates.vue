<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiChip, UiIcon, UiPrompt } from '@/components/ui'
import { certApi, type Cert } from '@/api/certificates'
import { academicsApi, type StudentLevelRow } from '@/api/academics'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'
import { apiErr } from '@/utils/err'

/** Student card → «Тесты»: the certificates issued after a passed Final Test (owner's ТЗ, 17.12.2026). */
const props = defineProps<{ studentId: number; portal?: boolean }>()
const { t, locale } = useI18n()
const levels = ref<StudentLevelRow[]>([])
const items = ref<Cert[]>([])
const canManage = ref(false)
const busy = ref(0)
const revoking = ref<Cert | null>(null)
const err = ref<string | null>(null)

async function load() {
  try {
    if (props.portal) {
      items.value = (await certApi.portal(props.studentId)).items
    } else {
      const r = await certApi.list(props.studentId)
      items.value = r.items
      canManage.value = r.can_manage
      levels.value = await academicsApi.studentLevels(props.studentId).catch(() => [])
    }
  } catch {
    items.value = []
  }
}
onMounted(load)

async function pdf(c: Cert) {
  busy.value = c.id
  try {
    await (props.portal ? certApi.portalPdf(c) : certApi.pdf(c))
  } finally {
    busy.value = 0
  }
}
async function refresh(c: Cert) {
  busy.value = c.id
  try {
    Object.assign(c, await certApi.refreshName(c.id))
  } finally {
    busy.value = 0
  }
}
async function revoke(reason: string) {
  const c = revoking.value
  if (!c) return
  err.value = null
  try {
    Object.assign(c, await certApi.revoke(c.id, reason))
    revoking.value = null
  } catch (e) {
    err.value = apiErr(e)
  }
}
</script>

<template>
  <div v-if="levels.length" class="certs" data-testid="finished-levels">
    <h3 class="certs-h"><UiIcon name="level" :size="18" />{{ t('nv.glv.finished') }}</h3>
    <div v-for="l in levels" :key="`${l.group_id}-${l.level_id}`" class="list-row">
      <div class="grow">
        <b>{{ l.level }}</b>
        <span><RouterLink :to="`/groups/${l.group_id}`">{{ l.group }}</RouterLink> · {{ t('nv.glv.done') }} {{ dmy(l.finished_on, locale as Locale) }}</span>
      </div>
      <UiChip v-if="l.certificate_id" tone="ok" small icon="certificate">{{ t('nv.glv.cert') }}</UiChip>
    </div>
  </div>
  <div v-if="items.length" class="certs" data-testid="certificates">
    <h3 class="certs-h"><UiIcon name="certificate" :size="18" />{{ t('nv.cert.title') }}</h3>
    <div v-for="c in items" :key="c.id" class="list-row" :class="{ off: c.revoked_at }">
      <span class="cert-code">{{ c.level_code || '—' }}</span>
      <div class="grow">
        <b>{{ c.student_name }} · {{ c.level_name }}</b>
        <span>{{ t('nv.cert.score', { s: c.score, m: c.max_score }) }} · {{ t('nv.cert.issued', { d: c.issue_date }) }}<template v-if="c.revoke_reason"> · {{ c.revoke_reason }}</template></span>
      </div>
      <UiChip v-if="c.revoked_at" tone="warn" small>{{ t('nv.cert.revoked') }}</UiChip>
      <template v-else>
        <UiButton size="sm" icon="dl" :loading="busy === c.id" @click="pdf(c)">{{ t('nv.cert.download') }}</UiButton>
        <UiButton v-if="canManage" size="sm" variant="ghost" icon="ref" :title="t('nv.cert.refresh')" :aria-label="t('nv.cert.refresh')" @click="refresh(c)" />
        <UiButton v-if="canManage" size="sm" variant="ghost" icon="x" :title="t('nv.cert.revoke')" :aria-label="t('nv.cert.revoke')" @click="revoking = c" />
      </template>
    </div>
    <UiPrompt :open="!!revoking" :title="t('nv.cert.revoke')" :label="t('nv.cert.reason')" :confirm-label="t('nv.cert.revoke')" reason required danger :error="err"
              @update:open="(v: boolean) => !v && (revoking = null)" @confirm="revoke" />
  </div>
</template>

<style scoped>
.certs { padding: 12px 18px 4px; border-bottom: 1px solid var(--line) }
.certs-h { display: flex; align-items: center; gap: 8px; margin: 0 0 6px; font-size: 15px }
.cert-code { min-width: 44px; text-align: center; background: var(--red); color: #fff; border-radius: 999px; padding: 3px 10px; font-weight: 700; font-size: 13px }
.off { opacity: .6 }
</style>
