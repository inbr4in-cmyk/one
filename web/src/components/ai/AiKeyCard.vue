<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiField, UiInput, UiSegmented } from '@/components/ui'
import { assistantApi, type AiConfig, type AiSettings } from '@/api/assistant'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'

/** Settings, the owner only: «ИИ и ключ Claude». The key is write-only (only its last 4 signs come back); one key for
 * the night bot and the «ИИ-помощник»; a monthly spend cap stops both. */
const { t } = useI18n()
const toast = useToastStore()
const s = ref<AiSettings | null>(null)
const cfg = ref<AiConfig | null>(null)
const key = ref('')
const busy = ref<string | null>(null)

function apply(r: AiSettings) {
  s.value = r
  cfg.value = { ...r.config }
}
onMounted(async () => {
  try { apply(await assistantApi.settings()) } catch { s.value = null } // not the owner: no card
})
async function run(what: string, fn: () => Promise<AiSettings>, ok: string) {
  busy.value = what
  try {
    apply(await fn())
    toast.ok(ok)
    key.value = ''
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    busy.value = null
  }
}
function saveKey() {
  const k = key.value.trim()
  run('key', () => assistantApi.setKey(k), t('nv.aik.keySaved'))
}
function saveCfg() {
  const c = cfg.value
  if (c) run('cfg', () => assistantApi.saveSettings(c), t('common.saved'))
}
const models = computed(() => (['haiku', 'sonnet', 'opus'] as const).map((v) => ({ value: v, label: t(`nv.aik.mdl.${v}`) })))
const usd = (v: number | undefined) => '$' + (v ?? 0).toFixed(2)
</script>

<template>
  <UiCard v-if="s && cfg" :title="t('nv.aik.title')" data-testid="ai-key-card">
    <div class="stack">
      <div class="set-row">
        <div class="grow"><b>{{ t('nv.aik.key') }}</b></div>
        <UiChip small :tone="s.key.set ? 'ok' : 'warn'">
          {{ s.key.set ? (s.key.where === 'server' ? t('nv.aik.onServer') : t('nv.aik.keyOn', { tail: s.key.tail })) : t('nv.aik.keyOff') }}
        </UiChip>
      </div>
      <form class="ai-row" @submit.prevent="saveKey">
        <UiInput v-model="key" type="password" :placeholder="t('nv.aik.keyPh')" :maxlength="300" :label="t('nv.aik.key')" />
        <UiButton type="submit" variant="navy" :loading="busy === 'key'" :disabled="key.trim().length < 20">{{ t('common.save') }}</UiButton>
        <UiButton v-if="s.key.where === 'settings'" type="button" variant="ghost" :loading="busy === 'del'" @click="run('del', assistantApi.delKey, t('nv.aik.keyDel'))">{{ t('nv.aik.del') }}</UiButton>
      </form>
      <UiField :label="t('nv.aik.model')"><UiSegmented v-model="cfg.assistant_model" :options="models" :label="t('nv.aik.model')" size="sm" /></UiField>
      <div class="ai-row">
        <UiInput :model-value="String(cfg.month_cap_usd)" type="number" :min="1" :max="1000" :label="t('nv.aik.cap')" @update:model-value="cfg.month_cap_usd = Number($event)" />
        <UiInput :model-value="String(cfg.assistant_daily)" type="number" :min="1" :max="500" :label="t('nv.aik.daily')" @update:model-value="cfg.assistant_daily = Number($event)" />
        <UiButton variant="navy" :loading="busy === 'cfg'" @click="saveCfg">{{ t('common.save') }}</UiButton>
      </div>
      <div class="set-row"><div class="grow"><b>{{ t('nv.aik.spent', { m: s.month }) }}</b></div><b class="num">{{ usd(s.spent) }} / {{ usd(s.config.month_cap_usd) }}</b></div>
      <div v-for="u in [...s.usage].reverse()" :key="u.month" class="set-row muted">
        <div class="grow">{{ u.month }}</div>
        <span>{{ t('nv.aik.bot') }} {{ usd(u.bot) }} · {{ t('nv.aik.helper') }} {{ usd(u.assistant) }} · {{ t('nv.aik.calls', { n: u.calls ?? 0 }) }}</span>
      </div>
    </div>
  </UiCard>
</template>

<style scoped>
.ai-row { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end }
.ai-row > :first-child { flex: 1; min-width: 200px }
</style>
