<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { StudentState } from '@/api/reports'
import type { Locale } from '@/i18n'
import { dmy } from '@/utils/dates'

/** The student's status now and since when (owner, 12.12.2026): «Ушёл с 05.12.2026», «На паузе 01.12–31.12». */
const props = defineProps<{ r: StudentState }>()
const { t, te, locale } = useI18n()
const TONE: Record<string, string> = { left: 'red', frozen: 'info', waiting: 'warn', active: 'ok', finished: '', lead: '', trial: 'info' }
const label = computed(() => (props.r.status && te(`nv.rpst.st.${props.r.status}`) ? t(`nv.rpst.st.${props.r.status}`) : props.r.status ?? '—'))
const when = computed(() => {
  const l = locale.value as Locale
  if (props.r.status_since && props.r.status_until) return `${dmy(props.r.status_since, l)} – ${dmy(props.r.status_until, l)}`
  return props.r.status_since ? t('nv.rpst.since', { d: dmy(props.r.status_since, l) }) : ''
})
</script>

<template>
  <span class="sst"><span class="chip xs" :class="TONE[r.status ?? ''] ?? ''">{{ label }}</span><small v-if="when">{{ when }}</small></span>
</template>

<style scoped>
.sst { display: inline-flex; flex-direction: column; align-items: flex-start; gap: 3px; white-space: nowrap }
.sst small { font-size: 12px; color: var(--muted) }
</style>
