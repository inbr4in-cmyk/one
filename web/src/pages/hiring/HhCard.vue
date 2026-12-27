<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiCheck, UiInput, UiSelect, UiTextarea } from '@/components/ui'
import { hhApi, type HhState, type HhVacancy } from '@/api/hiring'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** hh.kz for «Найм» (owner 27.12.2026): the owner enters the app's keys himself, connects, links our vacancies. */
const { t, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const s = ref<HhState | null>(null)
const secret = ref('')
const busy = ref(false)
const hhVacs = ref<HhVacancy[]>([])
const options = computed(() => {
  const known = new Map(hhVacs.value.map((v) => [v.id, `${v.name}${v.area ? ` · ${v.area}` : ''}`]))
  for (const v of s.value?.vacancies ?? []) if (v.hh_id && !known.has(v.hh_id)) known.set(v.hh_id, `hh.kz ${v.hh_id}`)
  return [{ value: '', label: t('hr.hh.none') }, ...[...known].map(([value, label]) => ({ value, label }))]
})

async function run<T>(f: () => Promise<T>): Promise<T | undefined> {
  busy.value = true
  try {
    return await f()
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  s.value = (await run(hhApi.state)) ?? null
})
async function save() {
  if (!s.value) return
  const out = await run(() => hhApi.save({ client_id: s.value!.client_id, ...(secret.value ? { client_secret: secret.value } : {}), ...s.value!.answer }))
  if (out) {
    s.value = out
    secret.value = ''
    toast.ok(t('hr.set.saved'))
  }
}
async function connect() {
  await save()
  const r = await run(hhApi.connect)
  if (r) window.location.href = r.url
}
async function disconnect() {
  const out = await run(hhApi.disconnect)
  if (out) s.value = out
}
async function loadVacs() {
  hhVacs.value = (await run(hhApi.vacancies)) ?? []
}
async function link(id: number, hh: string) {
  const out = await run(() => hhApi.link(id, hh || null))
  if (out) s.value = out
}
async function sync() {
  const r = await run(hhApi.sync)
  if (!r) return
  s.value = r.state
  if (r.error) toast.error(r.error)
  else toast.ok(t('hr.hh.added', { n: r.added ?? 0 }))
}
</script>

<template>
  <UiCard v-if="s">
    <div class="pad stack">
      <b>{{ t('hr.hh.title') }} · {{ s.connected ? t('hr.hh.connected', { n: s.employer_name || s.employer_id || '' }) : t('hr.hh.notConnected') }}</b>
      <div class="grid2">
        <UiInput v-model="s.client_id" :label="t('hr.hh.clientId')" :maxlength="128" autocomplete="off" />
        <UiInput v-model="secret" type="password" :label="`${t('hr.hh.secret')}${s.secret_set ? ` (${t('hr.hh.secretSet')})` : ''}`" :maxlength="256" autocomplete="new-password" />
      </div>
      <small>{{ t('hr.hh.redirect') }}: {{ s.redirect_uri }}</small>
      <div class="tplrow">
        <UiButton size="sm" variant="primary" :loading="busy" :disabled="!s.client_id || (!s.secret_set && !secret)" @click="connect">{{ s.connected ? t('hr.hh.reconnect') : t('hr.hh.connect') }}</UiButton>
        <UiButton v-if="s.connected" size="sm" :loading="busy" @click="sync">{{ t('hr.hh.sync') }}</UiButton>
        <UiButton v-if="s.connected" size="sm" variant="ghost" @click="disconnect">{{ t('hr.hh.disconnect') }}</UiButton>
      </div>
      <small v-if="s.last_poll">{{ t('hr.hh.lastPoll') }}: {{ dmy(s.last_poll, loc) }} {{ hm(s.last_poll, loc) }}</small>
      <small v-if="s.last_error" class="err">{{ s.last_error }}</small>
      <template v-if="s.connected">
        <UiButton size="sm" variant="ghost" :loading="busy" @click="loadVacs">{{ t('hr.hh.load') }}</UiButton>
        <div v-for="v in s.vacancies" :key="v.id" class="tplrow">
          <span class="grow">{{ v.title }}</span>
          <UiSelect :model-value="v.hh_id ?? ''" :options="options" :label="t('hr.hh.link')" @update:model-value="(x: string) => link(v.id, x)" />
        </div>
      </template>
      <UiCheck v-model="s.answer.invite" :label="t('hr.hh.invite')" />
      <UiTextarea v-if="s.answer.invite" v-model="s.answer.invite_text" :label="t('hr.hh.inviteText')" :rows="2" :maxlength="2000" />
      <UiCheck v-model="s.answer.reject" :label="t('hr.hh.reject')" />
      <UiTextarea v-if="s.answer.reject" v-model="s.answer.reject_text" :label="t('hr.hh.rejectText')" :rows="2" :maxlength="2000" />
      <UiButton size="sm" :loading="busy" @click="save">{{ t('hr.card.save') }}</UiButton>
    </div>
  </UiCard>
</template>

<style scoped>
.pad { padding: 14px 16px }
.tplrow { display: flex; gap: 12px; align-items: center; flex-wrap: wrap }
.grow { flex: 1; min-width: 200px }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px }
small { color: var(--muted, #667); word-break: break-word }
.err { color: var(--danger, #c0392b) }
</style>
