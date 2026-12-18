<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton } from '@/components/ui'
import { callsApi } from '@/api/crm'
import { useAuthStore } from '@/stores/auth'

/** «▶ Запись»: the talk's recording from Binotel, fetched on the press and played here (owner, 17.12.2026). */
const props = defineProps<{ callId?: number; ext?: string }>()
const { t } = useI18n()
const may = useAuthStore().can('calls.listen') // owner 18.12.2026: only the administrator listens
const src = ref<string | null>(null)
const busy = ref(false)
const err = ref(false)

async function play() {
  busy.value = true
  err.value = false
  try {
    const b = await callsApi.record(props.callId ? { call_id: props.callId } : { ext: props.ext })
    src.value = URL.createObjectURL(b)
  } catch {
    err.value = true
  } finally {
    busy.value = false
  }
}
onBeforeUnmount(() => src.value && URL.revokeObjectURL(src.value))
</script>

<template>
  <template v-if="!may" />
  <audio v-else-if="src" class="crec" :src="src" controls autoplay preload="auto" />
  <span v-else-if="err" class="muted crec-err">{{ t('nv.calls.noRecord') }}</span>
  <UiButton v-else size="sm" variant="ghost" icon="play" :loading="busy" data-testid="call-record" @click.stop="play">{{ t('nv.calls.record') }}</UiButton>
</template>

<style scoped>
.crec { height: 32px; max-width: 260px; vertical-align: middle }
.crec-err { font-size: 12px }
</style>
