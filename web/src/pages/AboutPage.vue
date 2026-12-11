<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiEmptyState, UiIcon, UiInput, UiModal, UiPrompt, UiSkeleton } from '@/components/ui'
import DocRuns from '@/components/school/DocRuns.vue'
import { schoolApi, type AboutDoc, type DocBlock, type DocRun } from '@/api/school'
import { apiErr } from '@/utils/err'
import { useToastStore } from '@/stores/toast'

/** «О нас» (owner, 04.12.2026): the school's Word files drawn in the school's own look. The admin uploads a .docx,
 *  the page shows its headings, text, lists, tables and links. */
const { t } = useI18n()
const toast = useToastStore()
const docs = ref<AboutDoc[] | null>(null)
const socials = ref<{ kind: string; url: string }[]>([])
const socialName: Record<string, string> = { telegram: 'Telegram', instagram: 'Instagram', tiktok: 'TikTok' }
const canEdit = ref(false)
const current = ref<number | null>(null)
const busy = ref(false)
const addInput = ref<HTMLInputElement | null>(null)
const swapInput = ref<HTMLInputElement | null>(null)
const removing = ref(false)
const renaming = ref(false)
const newTitle = ref('')

async function load() {
  const r = await schoolApi.about().catch(() => null)
  docs.value = r?.docs ?? []
  socials.value = r?.socials ?? []
  canEdit.value = !!r?.can_edit
  if (!docs.value.some((d) => d.id === current.value)) current.value = docs.value[0]?.id ?? null
}
onMounted(load)

const doc = computed(() => docs.value?.find((d) => d.id === current.value) ?? null)

interface Section { title: string | null; blocks: Exclude<DocBlock, { t: 'h' }>[] }
/** The first heading is the page's title, the lines under it its lead; every next heading opens a section. */
const view = computed(() => {
  const d = doc.value
  if (!d) return null
  const blocks = [...d.blocks]
  let title = d.title
  if (blocks[0]?.t === 'h') title = (blocks.shift() as { text: string }).text
  const lead: DocRun[][] = []
  while (blocks[0]?.t === 'p' && lead.length < 2 && blocks.some((b) => b.t === 'h')) lead.push((blocks.shift() as { runs: DocRun[] }).runs)
  const sections: Section[] = []
  for (const b of blocks) {
    if (b.t === 'h') sections.push({ title: b.text, blocks: [] })
    else {
      if (!sections.length) sections.push({ title: null, blocks: [] })
      sections[sections.length - 1]!.blocks.push(b)
    }
  }
  return { title, lead, sections }
})
/** «Миссия: …» — a paragraph that opens with a bold label is drawn as a labelled fact */
const label = (runs: DocRun[]) => (runs.length > 1 && runs[0]!.b && !runs[0]!.href ? runs[0]!.text.replace(/[:：]\s*$/, '') : null)
const onlyLabel = (runs: DocRun[]) => runs.length === 1 && !!runs[0]!.b && !runs[0]!.href

async function send(e: Event, replace: boolean) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  busy.value = true
  try {
    const d = replace && doc.value ? await schoolApi.aboutReplace(doc.value.id, file) : await schoolApi.aboutAdd(file)
    current.value = d.id
    await load()
    toast.ok(t('nv.sch.saved'))
  } catch (err) {
    toast.error(apiErr(err) ?? t('errors.generic'))
  } finally {
    busy.value = false
  }
}
async function remove() {
  if (!doc.value) return
  busy.value = true
  try {
    await schoolApi.aboutRemove(doc.value.id)
    removing.value = false
    await load()
  } finally {
    busy.value = false
  }
}
function openRename() {
  newTitle.value = doc.value?.title ?? ''
  renaming.value = true
}
async function rename() {
  if (!doc.value || !newTitle.value.trim()) return
  busy.value = true
  try {
    await schoolApi.aboutRename(doc.value.id, newTitle.value.trim())
    renaming.value = false
    await load()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('nav.about') }}</h1></div>
    <span class="sp" />
    <div v-if="canEdit" class="ab-act">
      <UiButton v-if="doc" icon="pencil" :disabled="busy" @click="openRename">{{ t('nv.sch.rename') }}</UiButton>
      <UiButton v-if="doc" icon="transfer" :disabled="busy" @click="swapInput?.click()">{{ t('nv.sch.replace') }}</UiButton>
      <UiButton v-if="doc" icon="delete" :disabled="busy" @click="removing = true">{{ t('nv.sch.del') }}</UiButton>
      <UiButton variant="primary" icon="up" :disabled="busy" @click="addInput?.click()">{{ t('nv.sch.upload') }}</UiButton>
      <input ref="addInput" type="file" accept=".docx" hidden @change="send($event, false)" />
      <input ref="swapInput" type="file" accept=".docx" hidden @change="send($event, true)" />
    </div>
  </div>

  <div v-if="docs && docs.length > 1" class="ab-tabs" role="tablist">
    <button v-for="d in docs" :key="d.id" type="button" role="tab" :aria-selected="d.id === current" :class="{ on: d.id === current }" @click="current = d.id">{{ d.title }}</button>
  </div>

  <div v-if="socials.length" class="ab-soc" data-testid="about-socials">
    <b>{{ t('nv.fz.socials') }}</b>
    <a v-for="x in socials" :key="x.kind" :href="x.url" target="_blank" rel="noopener noreferrer" class="btn">{{ socialName[x.kind] ?? x.kind }}</a>
  </div>

  <div v-if="!docs" class="card" style="padding: 18px"><UiSkeleton :lines="8" /></div>
  <UiEmptyState v-else-if="!view" large icon="file" :title="t('nv.sch.aboutEmpty')" />
  <article v-else class="ab">
    <header class="ab-hero">
      <div class="ab-mark" aria-hidden="true"><span>1</span><i>E</i></div>
      <div class="ab-hero-t">
        <span class="ab-kicker">One English · Innovation in Learning</span>
        <h2>{{ view.title }}</h2>
        <p v-for="(l, i) in view.lead" :key="i"><DocRuns :runs="l" /></p>
      </div>
    </header>

    <section v-for="(s, si) in view.sections" :key="si" class="ab-sec">
      <div v-if="s.title" class="ab-sec-h"><span class="ab-no">{{ String(si + 1).padStart(2, '0') }}</span><h3>{{ s.title }}</h3></div>
      <template v-for="(b, bi) in s.blocks" :key="bi">
        <template v-if="b.t === 'p'">
          <h4 v-if="onlyLabel(b.runs)" class="ab-sub">{{ b.runs[0]!.text.replace(/[:：]\s*$/, '') }}</h4>
          <div v-else-if="label(b.runs)" class="ab-fact"><span>{{ label(b.runs) }}</span><p><DocRuns :runs="b.runs.slice(1)" /></p></div>
          <p v-else class="ab-p"><DocRuns :runs="b.runs" /></p>
        </template>
        <component :is="b.ordered ? 'ol' : 'ul'" v-else-if="b.t === 'list'" class="ab-list" :class="{ num: b.ordered }">
          <li v-for="(it, ii) in b.items" :key="ii"><UiIcon v-if="!b.ordered" name="check" :size="16" /><span v-else class="n">{{ ii + 1 }}</span><div><DocRuns :runs="it" /></div></li>
        </component>
        <div v-else-if="b.t === 'table'" class="ab-cards">
          <div v-for="(row, ri) in b.rows.slice(1)" :key="ri" class="ab-card">
            <template v-for="(cell, ci) in row" :key="ci">
              <b v-if="ci === 0" class="ab-card-t"><DocRuns :runs="cell" /></b>
              <div v-else class="ab-card-r"><span>{{ (b.rows[0]?.[ci] ?? []).map((r) => r.text).join('') }}</span><div><DocRuns :runs="cell" /></div></div>
            </template>
          </div>
        </div>
      </template>
    </section>
  </article>

  <UiPrompt v-model:open="removing" :title="t('nv.sch.removeTitle')" :text="doc?.title" :confirm-label="t('nv.sch.del')" danger :busy="busy" @confirm="remove" />
  <UiModal v-model:open="renaming" :title="t('nv.sch.rename')">
    <form id="about-rename" class="stack" @submit.prevent="rename">
      <UiInput v-model="newTitle" :label="t('nv.sch.title')" :maxlength="200" autofocus />
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="navy" type="submit" form="about-rename" :loading="busy" :disabled="!newTitle.trim()">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.ab-soc { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 14px }
.ab { max-width: 980px; display: grid; gap: 16px }
.ab-act { display: flex; gap: 8px; flex-wrap: wrap }
.ab-tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px }
.ab-tabs button { border: 1px solid var(--line); background: var(--surface); color: var(--ink); border-radius: 999px; padding: 7px 14px; font: inherit; font-weight: 600; cursor: pointer }
.ab-tabs button.on { background: var(--btn-navy); border-color: var(--btn-navy); color: var(--on-accent) }
.ab-hero { position: relative; overflow: hidden; display: flex; gap: 22px; align-items: center; padding: 30px 28px; border-radius: 20px; color: #fff;
  background: radial-gradient(120% 140% at 100% 0%, var(--navy-600) 0%, var(--navy) 55%); box-shadow: var(--shadow) }
.ab-hero::after { content: ''; position: absolute; right: -60px; bottom: -90px; width: 260px; height: 260px; border-radius: 50%; border: 34px solid var(--red); opacity: .9 }
.ab-hero::before { content: ''; position: absolute; left: 0; top: 0; bottom: 0; width: 6px; background: var(--red) }
.ab-mark { flex: none; width: 92px; height: 92px; border-radius: 22px; background: #fff; display: grid; place-items: center; grid-auto-flow: column; gap: 1px; font-family: var(--font-display); font-weight: 700; font-size: 40px; line-height: 1; position: relative; z-index: 1 }
.ab-mark span { color: #012169 }
.ab-mark i { color: #C8102E; font-style: normal }
.ab-hero-t { position: relative; z-index: 1; min-width: 0 }
.ab-kicker { font-size: 12px; letter-spacing: .14em; text-transform: uppercase; opacity: .78 }
.ab-hero h2 { margin: 8px 0 6px; font-family: var(--font-display); font-size: clamp(22px, 3.4vw, 32px); line-height: 1.15; letter-spacing: -.02em }
.ab-hero p { margin: 0; opacity: .86; max-width: 60ch }
.ab-sec { background: var(--surface); border: 1px solid var(--line); border-radius: 18px; padding: 22px 24px; box-shadow: var(--shadow); display: grid; gap: 14px }
.ab-sec-h { display: flex; align-items: baseline; gap: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--line) }
.ab-no { font-family: var(--font-display); font-weight: 700; font-size: 15px; color: var(--red-ink) }
.ab-sec-h h3 { margin: 0; font-family: var(--font-display); font-size: 19px; letter-spacing: -.01em }
.ab-p { margin: 0; line-height: 1.65; max-width: 75ch; white-space: pre-line }
.ab-sub { margin: 4px 0 -4px; font-size: 13px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted) }
.ab-fact { display: grid; grid-template-columns: 170px 1fr; gap: 14px; padding: 12px 14px; border-radius: 12px; background: var(--navy-50); border-left: 3px solid var(--red) }
.ab-fact span { font-weight: 700; color: var(--accent-ink) }
.ab-fact p { margin: 0; line-height: 1.6 }
.ab-list { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px }
.ab-list li { display: flex; gap: 10px; align-items: flex-start; padding: 11px 13px; border: 1px solid var(--line); border-radius: 12px; line-height: 1.45 }
.ab-list li .ico { flex: none; margin-top: 2px; color: var(--ok) }
.ab-list li .n { flex: none; width: 22px; height: 22px; border-radius: 50%; background: var(--btn-navy); color: var(--on-accent); font-size: 12px; font-weight: 700; display: grid; place-items: center }
.ab-list li div { min-width: 0; overflow-wrap: anywhere }
.ab-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px }
.ab-card { border: 1px solid var(--line); border-radius: 14px; padding: 16px; display: grid; gap: 10px; background: linear-gradient(180deg, var(--navy-50), var(--surface) 70%) }
.ab-card-t { font-family: var(--font-display); font-size: 16px }
.ab-card-r { display: grid; gap: 2px }
.ab-card-r span { font-size: 12px; color: var(--muted) }
.ab :deep(.doc-link) { color: var(--accent-ink); font-weight: 600; text-decoration: underline; text-underline-offset: 3px; overflow-wrap: anywhere }
.ab-hero :deep(.doc-link) { color: #fff }
@media (max-width: 640px) {
  .ab-hero { flex-direction: column; align-items: flex-start; padding: 22px 18px }
  .ab-mark { width: 64px; height: 64px; font-size: 28px; border-radius: 16px }
  .ab-sec { padding: 16px }
  .ab-fact { grid-template-columns: 1fr; gap: 4px }
}
</style>
