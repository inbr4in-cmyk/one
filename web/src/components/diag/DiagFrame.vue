<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

/** The school's placement test page in a sandboxed frame (no access to our site, cookies or storage).
 *  The page reports its result by postMessage; only messages of this frame are taken. */
const props = defineProps<{ html: string; title: string }>()
const emit = defineEmits<{ result: [record: Record<string, unknown>] }>()
const frame = ref<HTMLIFrameElement | null>(null)

function onMsg(e: MessageEvent) {
  if (!frame.value || e.source !== frame.value.contentWindow) return
  const m = e.data as { oe?: string; d?: unknown }
  if (m && m.oe === 'result' && m.d && typeof m.d === 'object') emit('result', m.d as Record<string, unknown>)
}
onMounted(() => window.addEventListener('message', onMsg))
onBeforeUnmount(() => window.removeEventListener('message', onMsg))
</script>

<template>
  <iframe ref="frame" class="df" :srcdoc="props.html" :title="props.title" sandbox="allow-scripts" referrerpolicy="no-referrer" />
</template>

<style scoped>
.df { display: block; width: 100%; height: 100%; border: 0; background: #fff }
</style>
