<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiIcon } from '@/components/ui'

/**
 * Listening in a test (owner, 03.12.2026): the record is played once. No pause, no rewind, no second start. How far
 * it was heard is remembered for the attempt, so a restored attempt goes on from that second, not from the beginning.
 */
const props = defineProps<{ src: string; memo: string }>()
const { t } = useI18n()
const el = ref<HTMLAudioElement | null>(null)
const state = ref<'new' | 'playing' | 'stopped' | 'done'>('new')
const at = ref(0)
const total = ref(0)
const failed = ref(false)
const KEY = computed(() => `oe-heard:${props.memo}`)
const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
const pct = computed(() => (total.value ? Math.min(100, (at.value / total.value) * 100) : 0))

function keep(v: string) {
  try {
    localStorage.setItem(KEY.value, v)
  } catch {
    /* private mode */
  }
}
onMounted(() => {
  let v: string | null = null
  try {
    v = localStorage.getItem(KEY.value)
  } catch {
    /* nothing kept */
  }
  if (v === 'done') state.value = 'done'
  else if (v !== null && Number(v) >= 0) {
    at.value = Number(v)
    state.value = 'stopped'
  }
})
async function play() {
  const a = el.value
  if (!a || state.value === 'done' || state.value === 'playing') return
  failed.value = false
  try {
    if (at.value > 0) a.currentTime = at.value
    await a.play()
    state.value = 'playing'
    keep(String(a.currentTime))
  } catch {
    failed.value = true
  }
}
function onTime() {
  const a = el.value
  if (!a || state.value !== 'playing') return
  at.value = a.currentTime
  keep(String(a.currentTime))
}
function onEnd() {
  state.value = 'done'
  keep('done')
}
/** The system paused it (a call, headphones pulled out): it may only go on from here */
const onPause = () => state.value === 'playing' && !el.value?.ended && (state.value = 'stopped')
onBeforeUnmount(() => el.value?.pause())
</script>

<template>
  <div class="oa" :class="state">
    <audio ref="el" :src="src" preload="auto" @loadedmetadata="total = el?.duration ?? 0" @timeupdate="onTime" @ended="onEnd" @pause="onPause" @error="failed = true" />
    <p class="oa-rule"><UiIcon name="listening" :size="18" />{{ t('nv.gt.audioOnce') }}</p>
    <div class="oa-row">
      <UiButton v-if="state === 'new' || state === 'stopped'" variant="primary" icon="play" @click="play">{{ t(state === 'new' ? 'nv.gt.audioPlay' : 'nv.gt.audioGoOn') }}</UiButton>
      <b v-else-if="state === 'playing'" class="oa-live" role="status">{{ t('nv.gt.audioPlaying') }}</b>
      <b v-else class="oa-over" role="status">{{ t('nv.gt.audioDone') }}</b>
      <div class="oa-bar" aria-hidden="true"><i :style="{ width: (state === 'done' ? 100 : pct) + '%' }" /></div>
      <span v-if="total" class="num oa-time">{{ mmss(state === 'done' ? total : at) }} / {{ mmss(total) }}</span>
    </div>
    <p v-if="failed" class="form-err m0" role="alert">{{ t('nv.gt.audioFail') }}</p>
  </div>
</template>

<style scoped>
.oa { display: grid; gap: 10px; padding: 14px; border-radius: 14px; border: 1px solid var(--line); background: var(--navy-50) }
.oa-rule { margin: 0; display: flex; gap: 8px; align-items: flex-start; font-weight: 600; color: var(--accent-ink); font-size: 14.5px }
.oa-rule :deep(svg) { flex: none; margin-top: 1px }
.oa-row { display: flex; align-items: center; gap: 12px; flex-wrap: wrap }
.oa-bar { flex: 1; min-width: 120px; height: 8px; border-radius: 999px; background: var(--surface); border: 1px solid var(--line); overflow: hidden }
.oa-bar i { display: block; height: 100%; background: var(--navy-600); transition: width .3s linear }
.oa-time { font-size: 13px; color: var(--muted) }
.oa-live { color: var(--ok) }
.oa-over { color: var(--muted) }
</style>
