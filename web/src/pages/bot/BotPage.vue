<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiChip, UiEmptyState, UiField, UiInput, UiSegmented, UiSelect, UiSkeleton, UiSwitch, UiTabs, UiTextarea } from '@/components/ui'
import { botApi, type TaskRule, type FaqItem, type BotConfig, type BotSessionRow, type BotState, type Pair } from '@/api/bot'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'
import { dmy, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Бот» (owner, 18.12.2026): out of working hours the bot answers Instagram and WhatsApp clients; the owner sets it up here. */
const { t, tm, locale } = useI18n()
const loc = computed(() => locale.value as Locale)
const toast = useToastStore()
const state = ref<BotState | null>(null)
const cfg = ref<BotConfig | null>(null)
const tab = ref<'set' | 'faq' | 'prompt' | 'test' | 'log'>('set')
const saving = ref(false)
const sessions = ref<BotSessionRow[] | null>(null)

async function load() {
  state.value = await botApi.get()
  cfg.value = JSON.parse(JSON.stringify(state.value.config))
}
onMounted(load)
async function save() {
  if (!cfg.value) return
  saving.value = true
  try {
    state.value = await botApi.save(cfg.value)
    cfg.value = JSON.parse(JSON.stringify(state.value.config))
    toast.ok(t('common.saved'))
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    saving.value = false
  }
}
const days = computed(() => tm('nv.bot.daysShort') as unknown as string[])
function toggleDay(d: number) {
  if (!cfg.value) return
  const s = new Set(cfg.value.days)
  if (s.has(d)) s.delete(d)
  else s.add(d)
  cfg.value.days = [...s].sort()
}
const modes = computed(() => (['off', 'test', 'on'] as const).map((v) => ({ value: v, label: t(`nv.bot.${v}`) })))
const models = computed(() => (['haiku', 'sonnet', 'opus'] as const).map((v) => ({ value: v, label: t(`nv.bot.mdl.${v}`) })))
const engines = computed(() => (['faq', 'ai'] as const).map((v) => ({ value: v, label: t(`nv.bot.eng.${v}`) })))

// ---- free mode: questions with keywords ----
const q = ref('')
const importing = ref(false)
const importText = ref('')
function addFaq() { cfg.value?.faq.unshift({ keys: '', ru: '', kk: '' }) }
function delFaq(i: number) { cfg.value?.faq.splice(i, 1) }
const shown = computed(() => {
  const list = (cfg.value?.faq ?? []).map((f, i) => ({ f, i }))
  const s = q.value.trim().toLowerCase()
  return s ? list.filter(({ f }) => `${f.keys} ${f.ru} ${f.kk}`.toLowerCase().includes(s)) : list
})
/** Blocks «Ключи: … / RU: … / KK: …» separated by a line «---». */
function parseFaq(text: string): FaqItem[] {
  const out: FaqItem[] = []
  for (const block of text.split(/^\s*-{3,}\s*$/m)) {
    const item: FaqItem = { keys: '', ru: '', kk: '' }
    let cur: keyof FaqItem | null = null
    for (const line of block.split(/\r?\n/)) {
      const m = line.match(/^\s*(Ключи|Keys|RU|KK|KZ)\s*:\s*(.*)$/i)
      if (m) {
        const k = (m[1] ?? '').toLowerCase()
        cur = k === 'ключи' || k === 'keys' ? 'keys' : k === 'ru' ? 'ru' : 'kk'
        item[cur] = (m[2] ?? '').trim()
      } else if (cur && line.trim()) item[cur] = `${item[cur]}\n${line.trim()}`.trim()
    }
    if (item.keys && (item.ru || item.kk)) out.push(item)
  }
  return out
}
function doImport(replace: boolean) {
  if (!cfg.value) return
  const items = parseFaq(importText.value)
  if (!items.length) { toast.error(t('nv.bot.importNone')); return }
  cfg.value.faq = replace ? items : [...cfg.value.faq, ...items]
  importing.value = false
  importText.value = ''
  toast.ok(t('nv.bot.imported', { n: items.length }))
}
const tos = computed(() => (['teacher', 'admin', 'manager', 'methodist'] as const).map((v) => ({ value: v, label: t(`nv.bot.toOpt.${v}`) })))
function delRule(i: number) { cfg.value?.task_rules.splice(i, 1) }
function addRule() { cfg.value?.task_rules.push({ when: '', to: 'teacher' } as TaskRule) }
const efforts = computed(() => (['low', 'medium', 'high'] as const).map((v) => ({ value: v, label: t(`nv.bot.eff.${v}`) })))
const tabs = computed(() => (cfg.value?.engine === 'ai' ? ['set', 'prompt', 'test', 'log'] as const : ['set', 'faq', 'test', 'log'] as const).map((v) => ({ value: v, label: t(`nv.bot.tabs.${v}`) })))
const nextOpen = computed(() => state.value ? `${dmy(state.value.next_open, loc.value)} ${hm(state.value.next_open, loc.value)}` : '')

// ---- the check chat: nothing is sent to anybody ----
interface Turn { role: 'in' | 'out'; text: string; data?: Pair[]; silent?: boolean }
const chat = ref<Turn[]>([])
const draft = ref('')
const asking = ref(false)
const box = ref<HTMLElement | null>(null)
async function ask() {
  const text = draft.value.trim()
  if (!text || asking.value) return
  chat.value.push({ role: 'in', text })
  draft.value = ''
  asking.value = true
  await nextTick(() => box.value?.scrollTo({ top: box.value.scrollHeight }))
  try {
    const r = await botApi.test(chat.value.filter((m) => !m.silent).map((m) => ({ role: m.role, text: m.text })))
    chat.value.push(r.text ? { role: 'out', text: r.text, data: r.data } : { role: 'out', text: t('nv.bot.silent'), silent: true, data: r.data })
  } catch (e) {
    toast.error(apiErr(e) ?? t('errors.generic'))
  } finally {
    asking.value = false
    await nextTick(() => box.value?.scrollTo({ top: box.value.scrollHeight }))
  }
}

async function openLog() {
  sessions.value = await botApi.sessions().catch(() => [])
}
function onTab(v: typeof tab.value) {
  tab.value = v
  if (v === 'log') openLog()
}
const stTone = (s: string) => (s === 'done' ? 'ok' : s === 'open' ? 'warn' : undefined)
</script>

<template>
  <div class="page stack">
    <h1 class="page-title">{{ t('nv.bot.title') }}</h1>
    <UiSkeleton v-if="!state || !cfg" :lines="6" />
    <template v-else>
      <UiCard>
        <div class="bt-status">
          <span>{{ t('nv.bot.key') }}: <UiChip small :tone="state.key_ready ? 'ok' : 'warn'">{{ state.key_ready ? t('nv.bot.keyOn') : t('nv.bot.keyOff') }}</UiChip></span>
          <span>{{ t('nv.bot.now') }}: <b>{{ state.working_now ? t('nv.bot.working') : t('nv.bot.night') }}</b></span>
          <span class="muted">{{ t('nv.bot.nextOpen', { when: nextOpen }) }}</span>
        </div>
      </UiCard>
      <UiTabs :model-value="tab" :items="tabs" @update:model-value="onTab" />

      <UiCard v-if="tab === 'set'">
        <form class="bt-form" @submit.prevent="save">
          <UiField :label="t('nv.bot.mode')"><UiSegmented v-model="cfg.mode" :options="modes" :label="t('nv.bot.mode')" /></UiField>
          <UiTextarea v-model="cfg.only" :label="t('nv.bot.only')" :placeholder="t('nv.bot.onlyPh')" :rows="2" :maxlength="1000" />
          <UiField :label="t('nv.bot.channels')">
            <div class="bt-row">
              <label class="bt-sw"><UiSwitch v-model="cfg.channels.instagram" label="Instagram" /> Instagram</label>
              <label class="bt-sw"><UiSwitch v-model="cfg.channels.whatsapp" label="WhatsApp" /> WhatsApp</label>
            </div>
          </UiField>
          <UiField :label="t('nv.bot.hours')">
            <div class="bt-row">
              <UiInput v-model="cfg.start" type="time" :label="t('nv.bot.start')" />
              <UiInput v-model="cfg.end" type="time" :label="t('nv.bot.end')" />
            </div>
          </UiField>
          <UiField :label="t('nv.bot.days')">
            <div class="bt-days">
              <button v-for="(d, i) in days" :key="i" type="button" class="bt-day" :class="{ on: cfg.days.includes(i) }" @click="toggleDay(i)">{{ d }}</button>
            </div>
          </UiField>
          <div class="bt-row">
            <UiInput :model-value="String(cfg.max_replies)" type="number" @update:model-value="cfg.max_replies = Number($event)" :min="1" :max="60" :label="t('nv.bot.maxReplies')" />
            <UiInput :model-value="String(cfg.delay)" type="number" @update:model-value="cfg.delay = Number($event)" :min="5" :max="600" :label="t('nv.bot.delay')" />
          </div>
          <UiField :label="t('nv.bot.engine')"><UiSegmented v-model="cfg.engine" :options="engines" :label="t('nv.bot.engine')" /></UiField>
          <template v-if="cfg.engine === 'faq'">
            <div class="bt-row">
              <UiInput v-model="cfg.greet_ru" :label="t('nv.bot.greetRu')" :maxlength="500" />
              <UiInput v-model="cfg.greet_kk" :label="t('nv.bot.greetKk')" :maxlength="500" />
            </div>
            <UiTextarea v-model="cfg.fallback_ru" :label="t('nv.bot.fallbackRu')" :rows="2" :maxlength="1000" />
            <UiTextarea v-model="cfg.fallback_kk" :label="t('nv.bot.fallbackKk')" :rows="2" :maxlength="1000" />
            <label class="bt-sw"><UiSwitch v-model="cfg.flow" :label="t('nv.bot.flow')" /> {{ t('nv.bot.flow') }}</label>
            <template v-if="cfg.flow">
              <div class="bt-two">
                <UiTextarea v-model="cfg.age_kids_ru" :label="t('nv.bot.ageKids') + ' RU'" :rows="3" :maxlength="1500" />
                <UiTextarea v-model="cfg.age_kids_kk" :label="t('nv.bot.ageKids') + ' KK'" :rows="3" :maxlength="1500" />
                <UiTextarea v-model="cfg.age_adult_ru" :label="t('nv.bot.ageAdult') + ' RU'" :rows="3" :maxlength="1500" />
                <UiTextarea v-model="cfg.age_adult_kk" :label="t('nv.bot.ageAdult') + ' KK'" :rows="3" :maxlength="1500" />
              </div>
            </template>
          </template>
          <template v-else>
          <UiField :label="t('nv.bot.model')"><UiSegmented v-model="cfg.model" :options="models" :label="t('nv.bot.model')" size="sm" /></UiField>
          <UiField :label="t('nv.bot.effort')"><UiSegmented v-model="cfg.effort" :options="efforts" :label="t('nv.bot.effort')" size="sm" /></UiField>
          <UiField :label="t('nv.bot.rules')">
            <div class="bt-rules">
              <div v-for="(r, i) in cfg.task_rules" :key="i" class="bt-row" data-testid="bot-rule">
                <UiInput v-model="r.when" :label="t('nv.bot.rule')" :placeholder="t('nv.bot.rulePh')" :maxlength="300" />
                <UiField :label="t('nv.bot.to')"><UiSelect v-model="r.to" :options="tos" :label="t('nv.bot.to')" /></UiField>
                <UiButton size="sm" variant="ghost" icon="x" :aria-label="t('nv.bot.del')" @click="delRule(i)" />
              </div>
              <div><UiButton size="sm" icon="plus" :disabled="cfg.task_rules.length >= 20" @click="addRule">{{ t('nv.bot.addRule') }}</UiButton></div>
            </div>
          </UiField>
          <label class="bt-sw"><UiSwitch v-model="cfg.reminders" :label="t('nv.bot.reminders')" /> {{ t('nv.bot.reminders') }}</label>
          <template v-if="cfg.reminders">
            <div class="bt-two">
              <UiTextarea v-model="cfg.remind_ru" :label="t('nv.bot.remindRu')" :rows="3" :maxlength="1000" />
              <UiTextarea v-model="cfg.remind_kk" :label="t('nv.bot.remindKk')" :rows="3" :maxlength="1000" />
            </div>
            <UiInput v-model="cfg.survey_url" :label="t('nv.bot.surveyUrl')" :maxlength="500" />
            <div v-if="cfg.survey_url" class="bt-two">
              <UiTextarea v-model="cfg.survey_ru" :label="t('nv.bot.surveyRu')" :rows="3" :maxlength="1000" />
              <UiTextarea v-model="cfg.survey_kk" :label="t('nv.bot.surveyKk')" :rows="3" :maxlength="1000" />
            </div>
          </template>
          </template>
          <div><UiButton type="submit" variant="primary" :loading="saving">{{ t('nv.bot.save') }}</UiButton></div>
        </form>
      </UiCard>

      <UiCard v-else-if="tab === 'faq'">
        <div class="bt-form bt-wide">
          <div class="bt-row">
            <UiInput v-model="q" :placeholder="t('nv.bot.search')" :maxlength="60" />
            <span class="muted">{{ t('nv.bot.count', { n: cfg.faq.length }) }}</span><span class="sp" />
            <UiButton size="sm" icon="attach" @click="importing = !importing">{{ t('nv.bot.import') }}</UiButton>
            <UiButton size="sm" icon="plus" @click="addFaq">{{ t('nv.bot.add') }}</UiButton>
            <UiButton size="sm" variant="primary" :loading="saving" @click="save">{{ t('nv.bot.save') }}</UiButton>
          </div>
          <div v-if="importing" class="bt-import">
            <UiTextarea v-model="importText" :label="t('nv.bot.importLabel')" :rows="10" placeholder="Ключи: цен, стои, баға, қанша&#10;RU: …&#10;KK: …&#10;---" />
            <div class="bt-row"><UiButton size="sm" @click="doImport(false)">{{ t('nv.bot.importAdd') }}</UiButton><UiButton size="sm" variant="ghost" @click="doImport(true)">{{ t('nv.bot.importReplace') }}</UiButton></div>
          </div>
          <p class="muted bt-note">{{ t('nv.bot.keysHelp') }}</p>
          <div v-for="{ f, i } in shown" :key="i" class="bt-faq" data-testid="bot-faq">
            <div class="bt-row"><UiInput v-model="f.keys" :label="t('nv.bot.keys')" :maxlength="500" /><UiButton size="sm" variant="ghost" icon="x" :aria-label="t('nv.bot.del')" @click="delFaq(i)" /></div>
            <div class="bt-two">
              <UiTextarea v-model="f.ru" label="RU" :rows="3" :maxlength="2000" />
              <UiTextarea v-model="f.kk" label="KK" :rows="3" :maxlength="2000" />
            </div>
          </div>
        </div>
      </UiCard>

      <UiCard v-else-if="tab === 'prompt'">
        <form class="bt-form" @submit.prevent="save">
          <UiTextarea v-model="cfg.prompt" :label="t('nv.bot.prompt')" :placeholder="t('nv.bot.promptPh')" :rows="24" :maxlength="40000" />
          <div class="bt-row"><span class="muted">{{ t('nv.bot.chars', { n: cfg.prompt.length }) }}</span><span class="sp" />
            <UiButton type="submit" variant="primary" :loading="saving">{{ t('nv.bot.save') }}</UiButton></div>
        </form>
      </UiCard>

      <UiCard v-else-if="tab === 'test'">
        <p class="muted bt-note">{{ t('nv.bot.testNote') }}</p>
        <div ref="box" class="bt-chat" data-testid="bot-chat">
          <div v-for="(m, i) in chat" :key="i" class="bt-msg" :class="[m.role, { silent: m.silent }]">
            <div class="bt-bubble">{{ m.text }}</div>
            <div v-if="m.data?.length" class="bt-data">{{ t('nv.bot.saved') }}: {{ m.data.map((p) => `${p.label}: ${p.value}`).join(' · ') }}</div>
          </div>
          <div v-if="asking" class="bt-msg out"><div class="bt-bubble muted">…</div></div>
        </div>
        <form class="bt-send" @submit.prevent="ask">
          <UiInput v-model="draft" :placeholder="t('nv.bot.testPh')" :maxlength="2000" :disabled="asking" />
          <UiButton type="submit" variant="primary" icon="arrow" :loading="asking" :disabled="!state.key_ready">{{ t('nv.bot.send') }}</UiButton>
          <UiButton type="button" variant="ghost" :disabled="asking || !chat.length" @click="chat = []">{{ t('nv.bot.reset') }}</UiButton>
        </form>
      </UiCard>

      <UiCard v-else flush>
        <UiSkeleton v-if="!sessions" :lines="5" style="padding: 18px" />
        <UiEmptyState v-else-if="!sessions.length" icon="chat" :title="t('nv.bot.none')" />
        <div v-else class="card-b">
          <div v-for="s in sessions" :key="s.id" class="list-row">
            <div class="grow">
              <b>{{ s.name ?? '—' }}</b>
              <span>{{ dmy(s.started_at, loc) }} {{ hm(s.started_at, loc) }} · {{ s.channel === 'whatsapp' ? 'WhatsApp' : 'Instagram' }} · {{ t('nv.bot.replies', { n: s.replies }) }}<template v-if="s.error"> · {{ t('nv.bot.err') }}</template></span>
              <span v-if="s.summary">{{ t('nv.bot.summary') }}: {{ s.summary }}</span>
              <span v-if="s.data.length" class="muted">{{ s.data.map((p) => `${p.label}: ${p.value}`).join(' · ') }}</span>
            </div>
            <UiChip small :tone="stTone(s.status)">{{ t(`nv.bot.st.${s.status}`) }}</UiChip>
            <RouterLink :to="`/inbox/${s.conversation_id}`" class="btn-link">{{ t('nv.bot.chat') }}</RouterLink>
            <RouterLink v-if="s.task_id" :to="`/tasks/${s.task_id}`" class="btn-link">{{ t('nv.bot.task') }}</RouterLink>
          </div>
        </div>
      </UiCard>
    </template>
  </div>
</template>

<style scoped>
.bt-status { display: flex; flex-wrap: wrap; gap: 8px 20px; align-items: center }
.bt-form { display: grid; gap: 16px; max-width: 760px }
.bt-row { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end }
.bt-row .sp { flex: 1 }
.bt-wide { max-width: none }
.bt-faq { display: grid; gap: 8px; padding: 12px; border: 1px solid var(--line); border-radius: 12px }
.bt-faq .bt-row > :first-child { flex: 1 }
.bt-two { display: grid; grid-template-columns: 1fr 1fr; gap: 8px }
.bt-import { display: grid; gap: 8px }
.bt-rules { display: grid; gap: 8px }
.bt-rules .bt-row > :first-child { flex: 1; min-width: 220px }
@media (max-width: 640px) { .bt-two { grid-template-columns: 1fr } }
.bt-sw { display: inline-flex; gap: 8px; align-items: center }
.bt-days { display: flex; flex-wrap: wrap; gap: 6px }
.bt-day { min-width: 44px; padding: 8px 10px; border-radius: 10px; border: 1px solid var(--line); background: var(--surface); color: inherit; cursor: pointer }
.bt-day.on { background: var(--navy); border-color: var(--navy); color: #fff }
.bt-note { margin: 0 0 10px }
.bt-chat { display: flex; flex-direction: column; gap: 10px; min-height: 240px; max-height: 60vh; overflow-y: auto; padding: 12px; border-radius: 12px; background: var(--paper) }
.bt-msg { display: flex; flex-direction: column; max-width: min(560px, 85%) }
.bt-msg.in { align-self: flex-end; align-items: flex-end }
.bt-msg.out { align-self: flex-start }
.bt-bubble { padding: 9px 12px; border-radius: 14px; white-space: pre-wrap; word-break: break-word; background: var(--surface); border: 1px solid var(--line) }
.bt-msg.in .bt-bubble { background: var(--navy); color: #fff; border-color: var(--navy) }
.bt-msg.silent .bt-bubble { font-style: italic; opacity: .7 }
.bt-data { font-size: 12px; color: var(--muted); margin-top: 4px }
.bt-send { display: flex; gap: 8px; margin-top: 12px; align-items: flex-end }
.bt-send > :first-child { flex: 1 }
.btn-link { font-size: 14px; white-space: nowrap }
@media (max-width: 640px) { .bt-send { flex-wrap: wrap } }
</style>
