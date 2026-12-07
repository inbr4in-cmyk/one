<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiPrompt } from '@/components/ui'
import { adminApi, type AiKey } from '@/api/admin'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** Settings, the owner only: «Доступ для Claude». A key makes an address for the owner's own AI assistant (a
 * connector); with it the assistant reads the programme and can change nothing. The address is shown once. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const keys = ref<AiKey[] | null>(null)
const max = ref(3)
const fresh = ref<string | null>(null)
const busy = ref(false)
const asking = ref<AiKey | null>(null)
const active = computed(() => (keys.value ?? []).filter((k) => k.active))

async function load() {
  try {
    const r = await adminApi.aiKeys()
    keys.value = r.items
    max.value = r.max
  } catch {
    keys.value = null // not the owner: the card is not shown
  }
}
onMounted(load)
async function create() {
  busy.value = true
  try {
    const r = await adminApi.aiKeyCreate('Claude')
    fresh.value = window.location.origin + r.path
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
async function copy() {
  if (!fresh.value) return
  try {
    await navigator.clipboard.writeText(fresh.value)
    toast.ok(t('nv.ai.copied'))
  } catch {
    toast.error(t('errors.generic'))
  }
}
async function revoke() {
  const k = asking.value
  if (!k) return
  busy.value = true
  try {
    await adminApi.aiKeyRevoke(k.id)
    asking.value = null
    fresh.value = null
    await load()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
const when = (iso: string | null) => (iso ? `${dmy(iso, loc.value)} ${hm(iso, loc.value)}` : '—')
</script>

<template>
  <UiCard v-if="keys" :title="t('nv.ai.title')" icon="key">
    <template #actions>
      <UiButton size="sm" variant="navy" icon="plus" :loading="busy" :disabled="active.length >= max" data-testid="ai-key-new" @click="create">{{ t('nv.ai.create') }}</UiButton>
    </template>
    <p class="muted m0">{{ t('nv.ai.about') }}</p>
    <div v-if="fresh" class="ai-new" role="status">
      <b>{{ t('nv.ai.once') }}</b>
      <div class="ai-url"><code data-testid="ai-key-url">{{ fresh }}</code><UiButton size="sm" icon="clip" @click="copy">{{ t('nv.ai.copy') }}</UiButton></div>
      <ol>
        <li>{{ t('nv.ai.s1') }}</li>
        <li>{{ t('nv.ai.s2') }}</li>
        <li>{{ t('nv.ai.s3') }}</li>
      </ol>
    </div>
    <div v-for="k in keys" :key="k.id" class="list-row">
      <div class="grow">
        <b>{{ k.name }}</b>
        <span>{{ t('nv.ai.made', { d: when(k.created_at) }) }} · {{ t('nv.ai.used', { d: when(k.last_used_at), n: k.calls }) }}</span>
      </div>
      <UiChip :tone="k.active ? 'ok' : undefined" small>{{ k.active ? t('nv.ai.on') : t('nv.ai.off') }}</UiChip>
      <UiButton v-if="k.active" size="sm" variant="ghost" danger @click="asking = k">{{ t('nv.ai.revoke') }}</UiButton>
    </div>
    <UiPrompt :open="asking !== null" :title="t('nv.ai.revokeTitle')" :text="t('nv.ai.revokeText')" :confirm-label="t('nv.ai.revoke')" danger :busy="busy" @update:open="(v) => !v && (asking = null)" @confirm="revoke" />
  </UiCard>
</template>

<style scoped>
.ai-new { margin: 12px 0; padding: 14px; border: 1px solid var(--navy); border-radius: 12px; background: var(--navy-50); display: grid; gap: 10px }
.ai-url { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
.ai-url code { flex: 1; min-width: 0; padding: 8px 10px; border-radius: 8px; background: var(--surface); border: 1px solid var(--line); font-size: 12.5px; overflow-wrap: anywhere; user-select: all }
.ai-new ol { margin: 0; padding-left: 20px; display: grid; gap: 4px; font-size: 13.5px }
</style>
