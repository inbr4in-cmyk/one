<script setup lang="ts">
// «Обратная связь»: what the teachers wrote about the child each month (owner, 21.12.2026).
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiCard, UiEmptyState, UiSkeleton } from '@/components/ui'
import { portalApi, type PortalTeacherNote } from '@/api/portal'
import { usePortalStore } from '@/stores/portal'
import { dmy } from '@/utils/dates'
import type { Locale } from '@/i18n'

const { t, locale } = useI18n()
const portal = usePortalStore()
const loc = computed(() => locale.value as Locale)
const rows = ref<PortalTeacherNote[] | null>(null)
const sid = computed(() => portal.child?.id ?? null)

watch(sid, async (id) => {
  rows.value = null
  rows.value = id ? await portalApi.teacherNotes(id).catch(() => []) : []
}, { immediate: true })
</script>

<template>
  <UiCard v-if="!rows"><UiSkeleton :lines="4" /></UiCard>
  <UiCard v-else-if="!rows.length"><UiEmptyState icon="chat" :title="t('nv.tn.empty')" /></UiCard>
  <template v-else>
    <UiCard v-for="r in rows" :key="r.id" style="margin-bottom: 12px">
      <div class="tn-h"><b>{{ r.teacher }}</b><span class="muted">{{ dmy(r.given_on, loc) }}</span></div>
      <p class="tn-t">{{ r.text }}</p>
    </UiCard>
  </template>
</template>

<style scoped>
.tn-h { display: flex; justify-content: space-between; gap: 12px; }
.tn-t { margin: 8px 0 0; white-space: pre-wrap; line-height: 1.5; }
</style>
