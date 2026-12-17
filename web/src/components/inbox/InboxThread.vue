<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { stageRenamed } from '@/utils/stages'
import { UiAvatar, UiButton, UiIcon, UiSkeleton } from '@/components/ui'
import TemplateModal from '@/components/chat/TemplateModal.vue'
import { inboxApi, type Conversation, type InboxMessage } from '@/api/inbox'
import { ApiError } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import { useCountersStore } from '@/stores/counters'
import { useToastStore } from '@/stores/toast'
import { useRealtime } from '@/composables/useRealtime'
import { useAutoScroll } from '@/composables/useAutoScroll'
import { dayTitle, hm, withDays } from '@/utils/dates'
import { formatPhone } from '@/utils/phone'
import { safeUrl } from '@/utils/url'
import type { Locale } from '@/i18n'

/** One client dialog (Instagram / WhatsApp) with the composer: the «Входящие» page and the lead card in CRM. */
const props = defineProps<{ id: number | null; inDrawer?: boolean }>()
const emit = defineEmits<{ conv: [Conversation | null]; message: [InboxMessage, number]; changed: [] }>()
const { t, te, locale } = useI18n()
const router = useRouter()
const auth = useAuthStore()
const counters = useCountersStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)

const conv = ref<Conversation | null>(null)
const messages = ref<InboxMessage[]>([])
const msgsLoading = ref(false)
const hasMore = ref(false)
const text = ref('')
const sending = ref(false)
const tplOpen = ref(false)
const msgsEl = ref<HTMLElement | null>(null)
const { onScroll, toBottom, keepPosition } = useAutoScroll(msgsEl)

const canReply = computed(() => auth.can('inbox.reply'))
const thread = computed(() => withDays(messages.value))
const ch = (c: Conversation) => (c.channel === 'instagram' ? 'ig' : 'wa')
const nameOf = (c: Conversation) => c.student?.full_name ?? c.lead?.full_name ?? c.contact.name ?? (c.contact.username ? `@${c.contact.username}` : c.contact.phone ? formatPhone(c.contact.phone) : t('inbox.unknown'))
const stageLabel = (c: Conversation) => (c.lead?.stage_code && te(`crm.stage.${c.lead.stage_code}`) && !stageRenamed(c.lead.stage_code, c.lead.stage) ? t(`crm.stage.${c.lead.stage_code}`) : c.lead?.stage ?? '')

async function openConv(cid: number | null) {
  conv.value = null
  messages.value = []
  text.value = ''
  emit('conv', null)
  if (!cid) return
  msgsLoading.value = true
  try {
    const [c, m] = await Promise.all([inboxApi.get(cid), inboxApi.messages(cid)])
    if (props.id !== cid) return
    conv.value = c
    messages.value = m
    hasMore.value = m.length >= 50
    emit('conv', c)
    counters.refresh()
    toBottom(true)
  } catch {
    if (!props.inDrawer) router.replace('/inbox')
  } finally {
    msgsLoading.value = false
  }
}
watch(() => props.id, openConv, { immediate: true })

async function older() {
  const c = conv.value
  const first = messages.value[0]
  if (!c || !first) return
  const m = await inboxApi.messages(c.id, first.id).catch(() => [])
  hasMore.value = m.length >= 50
  keepPosition(() => (messages.value = [...m, ...messages.value]))
}

function pushMessage(m: InboxMessage) {
  if (messages.value.some((x) => x.id === m.id)) return
  messages.value = [...messages.value, m]
  toBottom(m.direction === 'out')
  if (conv.value) emit('message', m, conv.value.id)
}
async function send() {
  const c = conv.value
  const body = text.value.trim()
  if (!c || !body || sending.value) return
  sending.value = true
  try {
    pushMessage(await inboxApi.reply(c.id, body))
    text.value = ''
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) {
      c.in_window = false
      if (c.channel === 'whatsapp') tplOpen.value = true
      else toast.error(e.detail)
    } else toast.error(e instanceof ApiError && e.detail ? e.detail : t('errors.generic'))
  } finally {
    sending.value = false
  }
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    send()
  }
}

async function toggleStatus() {
  const c = conv.value
  if (!c) return
  conv.value = await inboxApi.patch(c.id, { status: c.status === 'open' ? 'closed' : 'open' })
  emit('conv', conv.value)
  emit('changed')
}

// Realtime: the open dialog pulls the new message.
useRealtime('inbox.message', async (e) => {
  const c = conv.value
  if (c && e.conversation_id === c.id) {
    const last = messages.value[messages.value.length - 1]
    const fresh = await inboxApi.messages(c.id).catch(() => [])
    fresh.filter((m) => !last || m.id > last.id).forEach(pushMessage)
    // a voice note or photo is stored a moment after its message: the link appears then
    fresh.forEach((m) => {
      const i = messages.value.findIndex((x) => x.id === m.id)
      if (i >= 0 && m.media_url && !messages.value[i]?.media_url) messages.value.splice(i, 1, m)
    })
    c.in_window = true
    counters.refresh()
  }
})
useRealtime('realtime.open', (e) => e.reconnect && conv.value && openConv(conv.value.id))
defineExpose({ pushMessage })

// Owner 15.12.2026: voice notes, photos and files in WhatsApp (linked by QR), like in the phone.
const canMedia = computed(() => conv.value?.channel === 'whatsapp' && !!conv.value.free_reply && canReply.value)
const fileInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const recording = ref(false)
const recSec = ref(0)
let rec: MediaRecorder | null = null
let recStream: MediaStream | null = null
let recTimer: ReturnType<typeof setInterval> | undefined
let recChunks: Blob[] = []
let recSend = false

async function sendBlob(blob: Blob, name: string, voice: boolean) {
  const c = conv.value
  if (!c) return
  uploading.value = true
  try {
    const m = await inboxApi.sendFile(c.id, blob, name, voice)
    pushMessage(m)
    if (m.status === 'failed') toast.error(t('inbox.failed'))
  } catch (e) {
    toast.error(e instanceof ApiError && e.detail ? e.detail : t('errors.generic'))
  } finally {
    uploading.value = false
  }
}
function onFile(e: Event) {
  const input = e.target as HTMLInputElement
  const f = input.files?.[0]
  input.value = ''
  if (f) sendBlob(f, f.name, false)
}
function stopTracks() {
  recStream?.getTracks().forEach((x) => x.stop())
  recStream = null
  clearInterval(recTimer)
  recording.value = false
}
async function startRec() {
  if (recording.value || uploading.value) return
  const mime = ['audio/ogg;codecs=opus', 'audio/webm;codecs=opus', 'audio/webm', 'audio/mp4'].find((m) => window.MediaRecorder?.isTypeSupported(m))
  if (!mime || !navigator.mediaDevices?.getUserMedia) return toast.error(t('nv.voice.noMic'))
  try {
    recStream = await navigator.mediaDevices.getUserMedia({ audio: true })
  } catch {
    return toast.error(t('nv.voice.noMic'))
  }
  recChunks = []
  recSend = false
  rec = new MediaRecorder(recStream, { mimeType: mime, audioBitsPerSecond: 32_000 })
  rec.ondataavailable = (ev) => ev.data.size && recChunks.push(ev.data)
  rec.onstop = () => {
    const type = (rec?.mimeType || mime).split(';')[0]
    stopTracks()
    if (!recSend || !recChunks.length) return
    const ext = type === 'audio/ogg' ? 'ogg' : type === 'audio/mp4' ? 'm4a' : 'webm'
    sendBlob(new Blob(recChunks, { type }), `voice.${ext}`, true)
  }
  rec.start(250)
  recording.value = true
  recSec.value = 0
  recTimer = setInterval(() => {
    recSec.value += 1
    if (recSec.value >= 300) finishRec(true) // five minutes at most
  }, 1000)
}
function finishRec(send: boolean) {
  recSend = send
  if (rec && rec.state !== 'inactive') rec.stop()
  else stopTracks()
}
watch(() => conv.value?.id, () => recording.value && finishRec(false))
onBeforeUnmount(() => recording.value && finishRec(false))
const recTime = computed(() => `${Math.floor(recSec.value / 60)}:${String(recSec.value % 60).padStart(2, '0')}`)

const statusIcon = (m: InboxMessage) => (m.status === 'failed' ? t('inbox.failed') : m.status === 'read' ? t('inbox.read') : '')
</script>

<template>
  <div class="ib-chat" :class="{ 'ib-drawer': inDrawer }">
    <template v-if="conv">
      <div class="hd">
        <UiButton v-if="!inDrawer" class="back-btn" size="sm" variant="ghost" icon="arrow" :aria-label="t('common.back')" to="/inbox" />
        <UiAvatar :name="nameOf(conv)" :channel="ch(conv)" />
        <div class="grow">
          <b>{{ nameOf(conv) }}</b>
          <span>{{ conv.channel === 'instagram' ? 'Instagram Direct' : 'WhatsApp' }}<template v-if="conv.contact.username"> · @{{ conv.contact.username }}</template><template v-if="conv.contact.phone"> · {{ formatPhone(conv.contact.phone) }}</template></span>
        </div>
        <span v-if="conv.lead" class="chip info hd-stage">{{ stageLabel(conv) }}</span>
        <UiButton v-if="!inDrawer && conv.lead && auth.can('crm.view')" class="hd-cta" size="sm" variant="primary" icon="crm" :aria-label="t('inbox.openLead')" :to="{ path: '/crm', query: { lead: conv.lead.id } }"><span class="cta-t">{{ t('inbox.openLead') }}</span></UiButton>
        <UiButton v-if="canReply" size="sm" variant="ghost" :icon="conv.status === 'open' ? 'archive' : 'inbox'" :title="conv.status === 'open' ? t('inbox.close') : t('inbox.reopen')" :aria-label="conv.status === 'open' ? t('inbox.close') : t('inbox.reopen')" @click="toggleStatus" />
      </div>
      <div ref="msgsEl" class="msgs" aria-live="polite" @scroll="onScroll">
        <button v-if="hasMore" type="button" class="day more-btn" @click="older">{{ t('chats.older') }}</button>
        <template v-for="m in thread" :key="m.id">
          <span v-if="m.newDay" class="day">{{ dayTitle(m.at, loc, t('chats.today'), t('chats.yesterday')) }}</span>
          <div class="b" :class="[m.direction, { failed: m.status === 'failed', tpl: m.kind === 'template' }]">
            <span v-if="m.kind === 'template'" class="by"><UiIcon name="zap" :size="14" /> {{ t('inbox.template') }}</span>
            <span v-if="m.direction === 'out' && m.sender_name" class="by">{{ m.sender_name }}</span>
            <a v-if="m.media_url && m.kind === 'image' && safeUrl(m.media_url)" :href="safeUrl(m.media_url)!" target="_blank" rel="noopener"><img :src="m.media_url" alt="" class="photo" loading="lazy" /></a>
            <audio v-else-if="m.kind === 'audio' && safeUrl(m.media_url)" :src="safeUrl(m.media_url)!" controls preload="metadata" class="vnote" />
            <span v-else-if="m.kind === 'audio'" class="by"><UiIcon name="mic" :size="14" /> {{ t('nv.voice.noFile') }}</span>
            <a v-else-if="safeUrl(m.media_url)" :href="safeUrl(m.media_url)!" target="_blank" rel="noopener" class="file"><span class="fi">{{ m.kind.toUpperCase().slice(0, 3) }}</span>{{ t('chats.file') }}</a>
            <span class="pre">{{ m.text }}</span>
            <time>{{ hm(m.at, loc) }}<template v-if="statusIcon(m)"> · {{ statusIcon(m) }}</template></time>
          </div>
        </template>
        <div v-if="!messages.length && !msgsLoading" class="sys"><UiIcon name="chat" :size="18" /><div>{{ t('inbox.noMessages') }}</div></div>
      </div>
      <div v-if="canReply" class="composer">
        <div v-if="!conv.in_window" class="window closed">
          <UiIcon name="clock" :size="16" />
          <span class="grow">{{ conv.channel === 'whatsapp' ? t('inbox.windowClosed') : t('inbox.windowClosedIg') }}</span>
          <UiButton v-if="conv.channel === 'whatsapp'" size="sm" variant="navy" icon="zap" @click="tplOpen = true">{{ t('inbox.sendTpl') }}</UiButton>
        </div>
        <div v-if="recording" class="cin rec-bar" role="status">
          <button type="button" class="iconbtn" :aria-label="t('common.cancel')" :title="t('common.cancel')" @click="finishRec(false)"><UiIcon name="x" /></button>
          <span class="rec-dot" aria-hidden="true" /><span class="grow">{{ t('nv.voice.recording') }} {{ recTime }}</span>
          <button type="button" class="send" :aria-label="t('chats.send')" @click="finishRec(true)"><UiIcon name="send" /></button>
        </div>
        <div v-else class="cin">
          <template v-if="canMedia">
            <input ref="fileInput" type="file" class="sr" accept="image/jpeg,image/png,application/pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,audio/*,video/mp4" @change="onFile" />
            <button type="button" class="iconbtn" :aria-label="t('chats.attach')" :title="t('chats.attach')" :disabled="uploading" @click="fileInput?.click()">
              <span v-if="uploading" class="spin" aria-hidden="true" /><UiIcon v-else name="clip" />
            </button>
          </template>
          <textarea v-model="text" rows="1" :placeholder="conv.channel === 'instagram' ? t('inbox.replyIg') : t('inbox.replyWa')" :aria-label="t('chats.message')" :disabled="!conv.in_window && conv.channel === 'instagram'" @keydown="onKey" />
          <button v-if="canMedia && !text.trim()" type="button" class="send" :aria-label="t('nv.voice.record')" :title="t('nv.voice.record')" :disabled="uploading" @click="startRec"><UiIcon name="mic" /></button>
          <button v-else type="button" class="send" :aria-label="t('chats.send')" :disabled="!text.trim() || sending" @click="send"><UiIcon name="send" /></button>
        </div>
        <div v-if="conv.in_window && !conv.free_reply" class="window"><UiIcon name="clock" :size="16" />{{ conv.channel === 'instagram' ? t('inbox.windowOpenIg') : t('inbox.windowOpen') }}</div>
      </div>
      <div v-else class="composer"><div class="window"><UiIcon name="lock" :size="16" />{{ t('inbox.readOnly') }}</div></div>
    </template>
    <div v-else-if="msgsLoading" class="msgs"><UiSkeleton :lines="5" /></div>
    <UiEmptyState v-else large icon="inbox" :title="t('inbox.pick')" :text="t('inbox.pickText')" />
    <TemplateModal v-model:open="tplOpen" :conversation="conv" @sent="pushMessage" />
  </div>
</template>
