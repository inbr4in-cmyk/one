<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiInput, UiSwitch } from '@/components/ui'
import { capiApi, type CapiConfig, type CapiKind, type CapiState } from '@/api/capi'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dayLabel, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Settings, the owner only: «Meta CAPI». The token is write-only (its last 4 signs come back). */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const s = ref<CapiState | null>(null)
const cfg = ref<CapiConfig | null>(null)
const token = ref('')
const busy = ref<string | null>(null)
const kinds: CapiKind[] = ['lead', 'trial_booked', 'trial_done', 'purchase']

function apply(r: CapiState) {
  s.value = r
  cfg.value = { ...r.config }
}
onMounted(async () => {
  try { apply(await capiApi.state()) } catch { s.value = null } // not the owner: no card
})
async function run(what: string, fn: () => Promise<CapiState>, ok: string) {
  busy.value = what
  try {
    apply(await fn())
    toast.ok(ok)
    token.value = ''
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = null
  }
}
function save(enabled?: boolean) {
  const c = cfg.value
  if (!c) return
  const next = { ...c, enabled: enabled ?? c.enabled }
  run('cfg', () => capiApi.save(next), t('common.saved'))
}
function saveToken() {
  const v = token.value.trim()
  run('token', () => capiApi.setToken(v), t('nv.capi.tokenSaved'))
}
async function check() {
  busy.value = 'check'
  try {
    const r = await capiApi.check()
    if (r.ok) toast.ok(t('nv.capi.checkOk'))
    else toast.error(r.error ?? t('errors.generic'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = null
  }
}
const hasErrors = computed(() => (s.value?.recent ?? []).some((r) => r.status === 'error'))
const when = (iso: string) => `${dayLabel(iso, loc.value, { day: 'numeric', month: 'short' })}, ${hm(iso, loc.value)}`
const tone = (st: string) => (st === 'sent' ? 'ok' : st === 'error' ? 'red' : 'warn') as 'ok' | 'red' | 'warn'
</script>

<template>
  <UiCard v-if="s && cfg" :title="t('nv.capi.title')" data-testid="capi-card">
    <div class="stack">
      <div class="set-row">
        <div class="grow"><b>{{ t('nv.capi.on') }}</b></div>
        <UiSwitch :model-value="cfg.enabled" :label="t('nv.capi.on')" :disabled="busy === 'cfg'" @update:model-value="save($event)" />
      </div>
      <div class="cp-row">
        <UiInput v-model="cfg.dataset_id" :label="t('nv.capi.dataset')" inputmode="numeric" :maxlength="20" />
        <UiInput v-model="cfg.test_code" :label="t('nv.capi.testCode')" :maxlength="40" />
        <UiButton variant="navy" :loading="busy === 'cfg'" @click="save()">{{ t('common.save') }}</UiButton>
      </div>
      <div class="set-row">
        <div class="grow"><b>{{ t('nv.capi.token') }}</b></div>
        <UiChip small :tone="s.token.set ? 'ok' : 'warn'">{{ s.token.set ? t('nv.capi.tokenOn', { tail: s.token.tail }) : t('nv.capi.tokenOff') }}</UiChip>
      </div>
      <form class="cp-row" @submit.prevent="saveToken">
        <UiInput v-model="token" type="password" :label="t('nv.capi.token')" :maxlength="600" />
        <UiButton type="submit" variant="navy" :loading="busy === 'token'" :disabled="token.trim().length < 30">{{ t('common.save') }}</UiButton>
        <UiButton v-if="s.token.set" type="button" variant="ghost" :loading="busy === 'del'" @click="run('del', capiApi.delToken, t('nv.capi.tokenDel'))">{{ t('nv.capi.del') }}</UiButton>
      </form>
      <div class="cp-row">
        <UiButton variant="ghost" :loading="busy === 'check'" :disabled="!s.token.set || !s.config.dataset_id" @click="check">{{ t('nv.capi.check') }}</UiButton>
        <UiButton v-if="hasErrors" variant="ghost" :loading="busy === 'retry'" @click="run('retry', capiApi.retry, t('nv.capi.retried'))">{{ t('nv.capi.retry') }}</UiButton>
      </div>
      <div class="cp-stats">
        <div v-for="k in kinds" :key="k" class="cp-stat">
          <span class="muted">{{ t(`nv.capi.k.${k}`) }}</span>
          <b class="num">{{ s.stats[k]?.sent ?? 0 }}</b>
          <small v-if="s.stats[k]?.error" class="cp-err">{{ t('nv.capi.errN', { n: s.stats[k].error }) }}</small>
        </div>
      </div>
      <div v-for="r in s.recent" :key="r.id" class="set-row cp-line">
        <div class="grow">
          <b>{{ t(`nv.capi.k.${r.kind}`) }}</b> · {{ r.lead ?? '—' }}<template v-if="r.kind === 'purchase'"> · {{ r.value.toLocaleString('ru-RU') }} ₸</template>
          <div v-if="r.error" class="cp-err">{{ r.error }}</div>
        </div>
        <span class="muted num">{{ when(r.sent_at ?? r.event_time) }}</span>
        <UiChip small :tone="tone(r.status)">{{ t(`nv.capi.st.${r.status}`) }}</UiChip>
      </div>
    </div>
  </UiCard>
</template>

<style scoped>
.cp-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end }
.cp-row > :first-child { flex: 1; min-width: 200px }
.cp-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 10px }
.cp-stat { display: flex; flex-direction: column; gap: 2px; padding: 10px 12px; border: 1px solid var(--line, #e3e7ef); border-radius: 10px }
.cp-err { color: var(--red, #d8232a); font-size: 12px }
.cp-line { font-size: 13px }
</style>
