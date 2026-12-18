<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiCard, UiEmptyState, UiSkeleton } from '@/components/ui'
import LearningMap from '@/components/school/LearningMap.vue'
import { schoolApi, type LearningMapData } from '@/api/school'
import { usePortalStore } from '@/stores/portal'

/** «Моя карта»: where the student is on the way through the courses and when he finishes. */
const { t } = useI18n()
const portal = usePortalStore()
const data = ref<LearningMapData | null>(null)
const loaded = ref(false)

watch(() => portal.child?.id, async (id) => {
  data.value = null
  loaded.value = false
  if (!id) return
  data.value = await schoolApi.myMap(id).catch(() => null)
  loaded.value = true
}, { immediate: true })
</script>

<template>
  <div class="ph"><div><h1>{{ t('nv.sch.map.title') }}</h1><p v-if="portal.child">{{ portal.child.full_name }}</p></div></div>
  <UiCard>
    <UiSkeleton v-if="!loaded" :lines="6" />
    <UiEmptyState v-else-if="!data || !data.levels.length" icon="trend" :title="t('nv.sch.map.empty')" />
    <LearningMap v-else :data="data" portal />
  </UiCard>
</template>
