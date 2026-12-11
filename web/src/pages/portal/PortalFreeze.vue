<script setup lang="ts">
// The student or the parent asks for a freeze; the admin of the branch answers (owner, 11.12.2026).
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiInput, UiSkeleton, UiTextarea } from '@/components/ui'
import { freezeAskApi, type FreezeAsk } from '@/api/tasks'
import { usePortalStore } from '@/stores/portal'
import { dmy, todayIso } from '@/utils/dates'
import { apiErr } from '@/utils/err'
import type { Locale } from '@/i18n'

const { t, locale } = useI18n()
const portal = usePortalStore()
const loc = computed(() => locale.value as Locale)
const data = ref<{ request: FreezeAsk | null; max_days: number; can_ask: boolean } | null>(null)
const form = reactive({ from: todayIso(), to: '', reason: '' })
const busy = ref(false)
const error = ref<string | null>(null)
const sid = computed(() => portal.child?.id ?? null)
const pending = computed(() => data.value?.request?.status === 'pending')

async function load() {
  data.value = null
  if (sid.value) data.value = await freezeAskApi.mine(sid.value).catch(() => null)
}
watch(sid, load, { immediate: true })
async function send() {
  if (!sid.value || !form.to || form.reason.trim().length < 3) return
  busy.value = true
  error.value = null
  try {
    const r = await freezeAskApi.ask(sid.value, { starts_on: form.from, ends_on: form.to, reason: form.reason.trim() })
    data.value = { ...data.value!, request: r.request }
    form.reason = ''
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiCard v-if="!data"><UiSkeleton :lines="4" /></UiCard>
  <template v-else>
    <UiCard v-if="data.request" :title="t('nv.fz.card')" data-testid="freeze-state">
      <template #actions><UiChip :tone="data.request.status === 'approved' ? 'ok' : data.request.status === 'declined' ? 'red' : 'warn'">{{ t(`nv.fz.${data.request.status}`) }}</UiChip></template>
      <dl class="dl">
        <dt>{{ t('nv.fz.dates') }}</dt><dd>{{ dmy(data.request.starts_on, loc) }} – {{ dmy(data.request.ends_on, loc) }}</dd>
        <dt>{{ t('nv.fz.reason') }}</dt><dd>{{ data.request.reason }}</dd>
        <template v-if="data.request.answer"><dt>{{ t('nv.fz.answer') }}</dt><dd>{{ data.request.answer }}</dd></template>
      </dl>
    </UiCard>
    <UiCard v-if="!pending" :title="t('nv.fz.ask')" style="margin-top: 14px">
      <p v-if="!data.can_ask" class="muted">{{ t('nv.fz.none') }}</p>
      <form v-else class="stack" @submit.prevent="send">
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px">
          <UiInput v-model="form.from" type="date" :min="todayIso()" :label="t('nv.fz.from')" />
          <UiInput v-model="form.to" type="date" :min="form.from" :label="t('nv.fz.to')" :hint="t('nv.fz.max', { n: data.max_days })" />
        </div>
        <UiTextarea v-model="form.reason" :label="t('nv.fz.reason')" :rows="2" :maxlength="255" />
        <p v-if="error" class="form-err" role="alert">{{ error }}</p>
        <div><UiButton variant="primary" type="submit" :loading="busy" :disabled="!form.to || form.reason.trim().length < 3" data-testid="freeze-send">{{ t('nv.fz.send') }}</UiButton></div>
      </form>
    </UiCard>
  </template>
</template>
