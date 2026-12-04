<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { UiButton, UiChip, UiEmptyState, UiField, UiIcon, UiInput, UiModal, UiPrompt, UiSegmented, UiSelect, UiSkeleton, UiTextarea } from '@/components/ui'
import { schoolApi, type NewsItem } from '@/api/school'
import { apiErr } from '@/utils/err'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'
import { useToastStore } from '@/stores/toast'
import { dayLabel, hm } from '@/utils/dates'
import type { Locale } from '@/i18n'

/** «Новости и объявления» (owner, 04.12.2026): the admin writes, everyone it is for gets a notification and reads it
 *  here: staff on the site, students and parents in the cabinet and the app. */
type Kind = 'news' | 'announcement'
const { t, locale } = useI18n()
const route = useRoute()
const auth = useAuthStore()
const refs = useRefsStore()
const toast = useToastStore()
const loc = computed(() => locale.value as Locale)
const items = ref<NewsItem[] | null>(null)
const canCreate = ref(false)
const filter = ref<'all' | Kind>('all')
const more = ref(false)
const PAGE = 50

const filters = computed(() => [
  { value: 'all' as const, label: t('nv.sch.all') }, { value: 'news' as const, label: t('nv.sch.news') },
  { value: 'announcement' as const, label: t('nv.sch.announcements') },
])
async function load(append = false) {
  const before = append ? items.value?.[items.value.length - 1]?.id : null
  const r = await schoolApi.news({ kind: filter.value === 'all' ? null : filter.value, before_id: before }).catch(() => null)
  canCreate.value = !!r?.can_create
  items.value = append ? [...(items.value ?? []), ...(r?.items ?? [])] : r?.items ?? []
  more.value = (r?.items.length ?? 0) >= PAGE
}
watch(filter, () => {
  items.value = null
  load()
})
onMounted(async () => {
  await load()
  // opened from a notification: the post is brought into view
  const id = Number(route.query.id)
  if (id) nextTick(() => document.getElementById(`news-${id}`)?.scrollIntoView({ block: 'center' }))
})
const focus = computed(() => Number(route.query.id) || null)

// ---- writing ----
const editor = ref(false)
const editing = ref<NewsItem | null>(null)
const busy = ref(false)
const error = ref<string | null>(null)
const form = reactive({ kind: 'news' as Kind, title: '', body: '', audience: 'all' as NewsItem['audience'], branch_id: 0 })
const kinds = computed(() => [{ value: 'news' as const, label: t('nv.sch.kind.news') }, { value: 'announcement' as const, label: t('nv.sch.kind.announcement') }])
const audiences = computed(() => (['all', 'staff', 'clients'] as const).map((value) => ({ value, label: t(`nv.sch.aud.${value}`) })))
const branches = computed(() => [{ value: 0, label: t('nv.sch.everyBranch') }, ...refs.branches.map((b) => ({ value: b.id, label: b.name }))])

function open(n: NewsItem | null) {
  editing.value = n
  error.value = null
  Object.assign(form, n ? { kind: n.kind, title: n.title, body: n.body, audience: n.audience, branch_id: n.branch_id ?? 0 }
    : { kind: 'news', title: '', body: '', audience: 'all', branch_id: 0 })
  if (auth.isStaff) refs.load()
  editor.value = true
}
async function save() {
  error.value = form.title.trim().length < 2 || !form.body.trim() ? t('nv.sch.fill') : null
  if (error.value) return
  busy.value = true
  try {
    if (editing.value) {
      await schoolApi.newsEdit(editing.value.id, { kind: form.kind, title: form.title.trim(), body: form.body.trim() })
      toast.ok(t('common.saved'))
    } else {
      const r = await schoolApi.newsAdd({ kind: form.kind, title: form.title.trim(), body: form.body.trim(), audience: form.audience, branch_id: form.branch_id || null })
      toast.ok(t('nv.sch.sent', { n: r.notified }))
    }
    editor.value = false
    await load()
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
const removing = ref<NewsItem | null>(null)
const removeOpen = computed({ get: () => !!removing.value, set: (v) => { if (!v) removing.value = null } })
async function remove() {
  if (!removing.value) return
  busy.value = true
  try {
    await schoolApi.newsRemove(removing.value.id)
    removing.value = null
    await load()
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="ph">
    <div><h1>{{ t('nav.news') }}</h1></div>
    <span class="sp" />
    <UiButton v-if="canCreate" variant="primary" icon="plus" @click="open(null)">{{ t('nv.sch.write') }}</UiButton>
  </div>
  <div class="toolbar"><UiSegmented v-model="filter" :options="filters" :label="t('nav.news')" size="sm" /></div>

  <div v-if="!items" class="card" style="padding: 18px"><UiSkeleton :lines="6" /></div>
  <UiEmptyState v-else-if="!items.length" large icon="bell" :title="t('nv.sch.newsEmpty')" />
  <div v-else class="nw">
    <article v-for="n in items" :id="`news-${n.id}`" :key="n.id" class="nw-card" :class="[n.kind, { focus: focus === n.id }]">
      <div class="nw-ico" aria-hidden="true"><UiIcon :name="n.kind === 'announcement' ? 'bell' : 'note'" :size="20" /></div>
      <div class="nw-b">
        <div class="nw-meta">
          <UiChip :tone="n.kind === 'announcement' ? 'red' : 'info'" small>{{ t(`nv.sch.kind.${n.kind}`) }}</UiChip>
          <span>{{ dayLabel(n.published_at, loc, { day: 'numeric', month: 'long', year: 'numeric' }) }} · {{ hm(n.published_at, loc) }}</span>
          <span v-if="n.branch">· {{ n.branch }}</span>
          <span v-if="auth.isStaff && n.audience !== 'all'">· {{ t(`nv.sch.aud.${n.audience}`) }}</span>
        </div>
        <h2>{{ n.title }}</h2>
        <p class="pre">{{ n.body }}</p>
        <div v-if="n.author || n.can_edit" class="nw-foot">
          <span v-if="n.author" class="muted">{{ n.author }}</span>
          <span class="sp" />
          <template v-if="n.can_edit">
            <UiButton size="sm" variant="ghost" icon="pencil" @click="open(n)">{{ t('common.edit') }}</UiButton>
            <UiButton size="sm" variant="ghost" icon="delete" @click="removing = n">{{ t('nv.sch.del') }}</UiButton>
          </template>
        </div>
      </div>
    </article>
    <UiButton v-if="more" block @click="load(true)">{{ t('common.more') }}</UiButton>
  </div>

  <UiModal v-model:open="editor" :title="editing ? t('common.edit') : t('nv.sch.write')">
    <form id="news-form" class="stack" novalidate @submit.prevent="save">
      <UiField :label="t('nv.sch.what')"><UiSegmented v-model="form.kind" :options="kinds" :label="t('nv.sch.what')" size="sm" /></UiField>
      <UiInput v-model="form.title" :label="t('nv.sch.title')" :maxlength="200" autofocus />
      <UiTextarea v-model="form.body" :label="t('nv.sch.text')" :rows="7" :maxlength="8000" />
      <div v-if="!editing" class="grid" style="grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px">
        <UiField :label="t('nv.sch.forWhom')"><UiSelect v-model="form.audience" :options="audiences" :label="t('nv.sch.forWhom')" block /></UiField>
        <UiField :label="t('branch.label')"><UiSelect v-model="form.branch_id" :options="branches" :label="t('branch.label')" block /></UiField>
      </div>
      <p v-if="error" class="form-err m0" role="alert">{{ error }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="navy" type="submit" form="news-form" :loading="busy">{{ editing ? t('common.save') : t('nv.sch.publish') }}</UiButton>
    </template>
  </UiModal>
  <UiPrompt v-model:open="removeOpen" :title="t('nv.sch.removeTitle')" :text="removing?.title" :confirm-label="t('nv.sch.del')" danger :busy="busy" @confirm="remove" />
</template>

<style scoped>
.nw { display: grid; gap: 12px; max-width: 860px }
.nw-card { display: flex; gap: 14px; padding: 18px 20px; background: var(--surface); border: 1px solid var(--line); border-radius: 16px; box-shadow: var(--shadow); border-left: 4px solid var(--navy-600) }
.nw-card.announcement { border-left-color: var(--red) }
.nw-card.focus { outline: 2px solid var(--accent-ink); outline-offset: 2px }
.nw-ico { flex: none; width: 40px; height: 40px; border-radius: 12px; display: grid; place-items: center; background: var(--navy-100); color: var(--accent-ink) }
.nw-card.announcement .nw-ico { background: var(--red-100); color: var(--red-ink) }
.nw-b { min-width: 0; flex: 1 }
.nw-meta { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12.5px; color: var(--muted) }
.nw-b h2 { margin: 8px 0 6px; font-family: var(--font-display); font-size: 17px; letter-spacing: -.01em; overflow-wrap: anywhere }
.nw-b p { margin: 0; line-height: 1.6; overflow-wrap: anywhere }
.nw-foot { display: flex; align-items: center; gap: 6px; margin-top: 10px; font-size: 12.5px }
@media (max-width: 560px) { .nw-ico { display: none } .nw-card { padding: 14px } }
</style>
