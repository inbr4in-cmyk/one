<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip } from '@/components/ui'
import { diagApi, type DiagKind, type DiagTemplate } from '@/api/diagnostics'
import { useToastStore } from '@/stores/toast'

/** «Диагностика уровня»: the two school test pages (kids, adults) are uploaded here as .html files. */
const { t } = useI18n()
const toast = useToastStore()
const rows = ref<DiagTemplate[]>([])
const busy = ref<DiagKind | null>(null)

async function load() { rows.value = await diagApi.templates().catch(() => []) }
async function pick(kind: DiagKind, e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0]
  ;(e.target as HTMLInputElement).value = ''
  if (!f) return
  busy.value = kind
  try { await diagApi.upload(kind, f); toast.ok(t('nv.dg.loaded')); await load() } catch { /* toast from http */ } finally { busy.value = null }
}
const clickFile = (k: DiagKind) => (document.getElementById(`dt-${k}`) as HTMLInputElement | null)?.click()
onMounted(load)
</script>

<template>
  <UiCard :title="t('nv.dg.tplTitle')" icon="level-test" data-testid="diag-templates">
    <div class="dt">
      <div v-for="r in rows" :key="r.kind" class="dt-row">
        <b>{{ r.name }}</b>
        <UiChip :tone="r.loaded ? 'ok' : 'warn'" small>{{ r.loaded ? t('nv.dg.tplOn', { n: r.levels.length }) : t('nv.dg.tplOff') }}</UiChip>
        <span v-if="r.loaded" class="muted dt-lv">{{ r.levels.map((l) => l.name).join(' · ') }}</span>
        <input :id="`dt-${r.kind}`" type="file" accept=".html,text/html" hidden @change="pick(r.kind, $event)" />
        <UiButton size="sm" icon="attach" :loading="busy === r.kind" @click="clickFile(r.kind)">{{ r.loaded ? t('nv.dg.tplReplace') : t('nv.dg.tplLoad') }}</UiButton>
      </div>
    </div>
  </UiCard>
</template>

<style scoped>
.dt { display: grid; gap: 10px }
.dt-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center }
.dt-lv { font-size: 13px; flex-basis: 100% }
</style>
