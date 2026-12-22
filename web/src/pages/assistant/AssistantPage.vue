<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiSkeleton, UiTextarea } from '@/components/ui'
import { assistantApi, type AssistantMsg, type AssistantState } from '@/api/assistant'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'

/** «ИИ-помощник» (owner, 22.12.2026): a chat about the programme. Claude reads only what the asker himself may see. */
const { t } = useI18n()
const toast = useToastStore()
const state = ref<AssistantState | null>(null)
interface Turn extends AssistantMsg { reads?: string[]; cost?: number | null }
const chat = ref<Turn[]>([])
const draft = ref('')
const asking = ref(false)
const box = ref<HTMLElement | null>(null)

onMounted(async () => { state.value = await assistantApi.state() })
const scroll = () => nextTick(() => box.value?.scrollTo({ top: box.value.scrollHeight }))
async function ask() {
  const text = draft.value.trim()
  if (!text || asking.value) return
  chat.value.push({ role: 'user', text })
  draft.value = ''
  asking.value = true
  await scroll()
  try {
    const r = await assistantApi.chat(chat.value.slice(-40).map((m) => ({ role: m.role, text: m.text })))
    chat.value.push({ role: 'assistant', text: r.text, reads: r.reads, cost: r.cost })
  } catch (e) {
    chat.value.pop()
    draft.value = text
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    asking.value = false
    await scroll()
  }
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    ask()
  }
}
</script>

<template>
  <div class="page stack">
    <div class="ph">
      <h1>{{ t('nav.assistant') }}</h1><span class="sp" />
      <UiChip v-if="state && (!state.ready || state.over_cap)" small tone="warn">{{ state.ready ? t('nv.aik.overCap') : t('nv.aik.keyOff') }}</UiChip>
    </div>
    <UiSkeleton v-if="!state" :lines="4" />
    <UiCard v-else>
      <div ref="box" class="as-chat" data-testid="assistant-chat">
        <div v-for="(m, i) in chat" :key="i" class="as-msg" :class="m.role">
          <div class="as-bubble">{{ m.text }}</div>
          <div v-if="m.reads?.length || m.cost" class="as-meta">
            <template v-if="m.reads?.length">{{ t('nv.aik.read') }}: {{ [...new Set(m.reads)].join(', ') }}</template>
            <template v-if="m.cost"> · ${{ m.cost.toFixed(3) }}</template>
          </div>
        </div>
        <div v-if="asking" class="as-msg assistant"><div class="as-bubble muted">…</div></div>
      </div>
      <form class="as-send" @submit.prevent="ask">
        <UiTextarea v-model="draft" :placeholder="t('nv.aik.askPh')" :rows="2" :maxlength="4000" :disabled="asking" @keydown="onKey" />
        <UiButton type="submit" variant="primary" icon="arrow" :loading="asking" :disabled="!state.ready || state.over_cap">{{ t('nv.bot.send') }}</UiButton>
        <UiButton type="button" variant="ghost" :disabled="asking || !chat.length" @click="chat = []">{{ t('nv.bot.reset') }}</UiButton>
      </form>
    </UiCard>
  </div>
</template>

<style scoped>
.as-chat { display: flex; flex-direction: column; gap: 10px; min-height: 320px; max-height: 65vh; overflow-y: auto; padding: 12px; border-radius: 12px; background: var(--paper) }
.as-msg { display: flex; flex-direction: column; max-width: min(720px, 90%) }
.as-msg.user { align-self: flex-end; align-items: flex-end }
.as-msg.assistant { align-self: flex-start }
.as-bubble { padding: 9px 12px; border-radius: 14px; white-space: pre-wrap; word-break: break-word; background: var(--surface); border: 1px solid var(--line) }
.as-msg.user .as-bubble { background: var(--navy); color: #fff; border-color: var(--navy) }
.as-meta { font-size: 12px; color: var(--muted); margin-top: 4px }
.as-send { display: flex; gap: 8px; margin-top: 12px; align-items: flex-end }
.as-send > :first-child { flex: 1 }
@media (max-width: 640px) { .as-send { flex-wrap: wrap } }
</style>
