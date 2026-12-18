<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import BrandLogo from '@/components/layout/BrandLogo.vue'
import { UiEmptyState, UiSkeleton } from '@/components/ui'
import DiagFrame from '@/components/diag/DiagFrame.vue'
import { diagApi } from '@/api/diagnostics'

/** The client's one-time link to the placement test (owner, 18.12.2026). The test is the school's own page; when it
 *  finishes, the result goes to the platform once and the link closes. */
const { t } = useI18n()
const route = useRoute()
const token = computed(() => String(route.params.token ?? ''))
const state = ref<'loading' | 'missing' | 'done' | 'test'>('loading')
const html = ref('')
let sent = false

onMounted(async () => {
  const r = await diagApi.open(token.value).catch(() => null)
  if (!r) state.value = 'missing'
  else if (r.status === 'done' || !r.html) state.value = 'done'
  else { html.value = r.html; state.value = 'test' }
})
async function onResult(rec: Record<string, unknown>) {
  if (sent) return
  sent = true
  await diagApi.result(token.value, rec).catch(() => { sent = false })
}
</script>

<template>
  <div v-if="state === 'test'" class="dp-full"><DiagFrame :html="html" :title="t('nv.dg.title')" @result="onResult" /></div>
  <main v-else class="dp">
    <BrandLogo />
    <UiSkeleton v-if="state === 'loading'" :lines="4" />
    <UiEmptyState v-else-if="state === 'done'" icon="ok" :title="t('nv.dg.doneTitle')" />
    <UiEmptyState v-else icon="alert" :title="t('nv.dg.missing')" />
  </main>
</template>

<style scoped>
.dp-full { position: fixed; inset: 0 }
.dp { max-width: 520px; margin: 0 auto; padding: 32px 16px; display: grid; gap: 24px; justify-items: center }
</style>
