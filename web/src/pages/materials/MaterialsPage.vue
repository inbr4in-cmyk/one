<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { UiButton, UiCard, UiEmptyState, UiField, UiIcon, UiInput, UiModal, UiSkeleton } from '@/components/ui'
import { libraryApi, type LibFile, type LibFolder, type LibPage } from '@/api/library'
import { useToastStore } from '@/stores/toast'
import { apiErr } from '@/utils/err'

/**
 * «Материалы» (owner, 03.12.2026): folders and files like on a computer. Any staff member creates folders and uploads
 * files or a whole folder; audio, video, PDF and pictures open on the page instead of being downloaded.
 */
const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const toast = useToastStore()

const folderId = computed(() => Number(route.query.folder) || null)
const page = ref<LibPage | null>(null)
const q = ref('')
const failed = ref(false)
let seq = 0
async function load() {
  const n = ++seq
  try {
    const r = await libraryApi.page(q.value.trim() ? null : folderId.value, q.value.trim())
    if (n === seq) page.value = r
    failed.value = false
  } catch {
    if (n === seq && !page.value) failed.value = true
  }
}
onMounted(load)
watch(folderId, () => {
  q.value = ''
  page.value = null
  load()
})
let typing: ReturnType<typeof setTimeout> | null = null
watch(q, () => {
  if (typing) clearTimeout(typing)
  typing = setTimeout(load, 300)
})
const open = (id: number | null) => router.push({ path: '/materials', query: id ? { folder: id } : {} })

const size = (n: number) => (n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(1)} ГБ` : n >= 1024 ** 2 ? `${(n / 1024 ** 2).toFixed(1)} МБ` : `${Math.max(1, Math.round(n / 1024))} КБ`)
const icon = (k: LibFile['kind']) => (k === 'audio' ? 'listening' : k === 'video' ? 'video' : k === 'image' ? 'image' : k === 'pdf' ? 'book' : 'file')

/* ---------- a folder: create, rename ---------- */
const nameOpen = ref(false)
const nf = reactive<{ mode: 'new' | 'folder' | 'file'; id: number; name: string; ext: string }>({ mode: 'new', id: 0, name: '', ext: '' })
const busy = ref(false)
const error = ref<string | null>(null)
function askName(mode: 'new' | 'folder' | 'file', item?: LibFolder | LibFile) {
  const ext = mode === 'file' && item ? `.${(item as LibFile).ext}` : ''
  const name = item ? (ext && item.name.toLowerCase().endsWith(ext) ? item.name.slice(0, -ext.length) : item.name) : ''
  Object.assign(nf, { mode, id: item?.id ?? 0, name, ext })
  error.value = null
  nameOpen.value = true
}
async function saveName() {
  if (!nf.name.trim()) return (error.value = t('nv.lib.needName'))
  busy.value = true
  error.value = null
  try {
    if (nf.mode === 'new') await libraryApi.folder(folderId.value, nf.name)
    else if (nf.mode === 'folder') await libraryApi.renameFolder(nf.id, nf.name)
    else await libraryApi.renameFile(nf.id, nf.name)
    nameOpen.value = false
    await load()
  } catch (e) {
    error.value = apiErr(e) ?? t('errors.generic')
  } finally {
    busy.value = false
  }
}
async function removeFolder(f: LibFolder) {
  if (!window.confirm(t('nv.lib.delFolderAsk', { name: f.name }))) return
  await libraryApi.removeFolder(f.id).then(load).catch(() => undefined)
}
async function removeFile(f: LibFile) {
  if (!window.confirm(t('nv.lib.delFileAsk', { name: f.name }))) return
  await libraryApi.removeFile(f.id).then(load).catch(() => undefined)
}

/* ---------- upload: files or a whole folder, one after another, each in pieces ---------- */
interface Job { name: string; file: File; folder: number | null; rel: string[]; sent: number; state: 'wait' | 'run' | 'done' | 'fail'; error?: string }
const jobs = ref<Job[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const dirInput = ref<HTMLInputElement | null>(null)
const running = ref(false)
let stop: AbortController | null = null
const doneN = computed(() => jobs.value.filter((j) => j.state === 'done').length)
const failN = computed(() => jobs.value.filter((j) => j.state === 'fail').length)
const totalBytes = computed(() => jobs.value.reduce((s, j) => s + j.file.size, 0))
const sentBytes = computed(() => jobs.value.reduce((s, j) => s + (j.state === 'done' ? j.file.size : j.sent), 0))
const pct = computed(() => (totalBytes.value ? Math.floor((sentBytes.value / totalBytes.value) * 100) : 0))

function picked(e: Event) {
  const input = e.target as HTMLInputElement
  const exts = new Set(page.value?.exts ?? [])
  const max = page.value?.max_size ?? 0
  let skipped = 0
  for (const file of Array.from(input.files ?? [])) {
    const ext = file.name.split('.').pop()?.toLowerCase() ?? ''
    if (!exts.has(ext) || !file.size || file.size > max || file.name.startsWith('.')) {
      skipped++
      continue
    }
    /* a folder picked on the computer keeps its sub-folders */
    const rel = (file.webkitRelativePath || '').split('/').slice(0, -1).filter(Boolean)
    jobs.value.push({ name: file.name, file, folder: folderId.value, rel, sent: 0, state: 'wait' })
  }
  input.value = ''
  if (skipped) toast.error(t('nv.lib.skipped', { n: skipped }))
  run()
}
const made = new Map<string, number>()
async function folderFor(j: Job): Promise<number | null> {
  let parent = j.folder
  let path = String(parent ?? 0)
  for (const name of j.rel) {
    path += `/${name.trim().toLowerCase()}`
    let id = made.get(path)
    if (!id) {
      id = (await libraryApi.folder(parent, name)).id
      made.set(path, id)
    }
    parent = id
  }
  return parent
}
async function sendOne(j: Job, signal: AbortSignal) {
  const target = await folderFor(j)
  const up = await libraryApi.begin(target, j.name, j.file.size)
  let offset = 0
  let tries = 0
  while (offset < j.file.size) {
    if (signal.aborted) throw new Error('stopped')
    try {
      const r = await libraryApi.piece(up.id, offset, j.file.slice(offset, offset + up.piece), signal)
      offset = r.received
      j.sent = offset
      tries = 0
      if (r.ready) return
    } catch (e) {
      /* a dropped connection: wait and go on from where the server stopped */
      if (signal.aborted || ++tries > 5 || apiErr(e)) throw e
      await new Promise((ok) => setTimeout(ok, 1500 * tries))
    }
  }
}
async function run() {
  if (running.value) return
  running.value = true
  stop = new AbortController()
  try {
    for (;;) {
      const j = jobs.value.find((x) => x.state === 'wait')
      if (!j || stop.signal.aborted) break
      j.state = 'run'
      try {
        await sendOne(j, stop.signal)
        j.state = 'done'
      } catch (e) {
        j.state = 'fail'
        j.error = apiErr(e) ?? t('nv.lib.failed')
      }
      if (doneN.value % 5 === 0) load()
    }
  } finally {
    running.value = false
    await load()
  }
}
function cancel() {
  stop?.abort()
  jobs.value = jobs.value.filter((j) => j.state === 'done' || j.state === 'fail')
}
const clearJobs = () => (jobs.value = [])
const leaving = (e: BeforeUnloadEvent) => running.value && e.preventDefault()
onMounted(() => window.addEventListener('beforeunload', leaving))
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', leaving)
  stop?.abort()
})

/* ---------- viewing on the page ---------- */
const viewing = ref<LibFile | null>(null)
const viewOpen = computed({ get: () => !!viewing.value, set: (v) => !v && (viewing.value = null) })
const media = computed(() => (page.value?.files ?? []).filter((f) => f.kind === viewing.value?.kind))
function step(d: number) {
  const list = media.value
  const i = list.findIndex((f) => f.id === viewing.value?.id)
  const next = list[i + d]
  if (next) viewing.value = next
}
function show(f: LibFile) {
  if (f.kind === 'doc') return window.open(f.url, '_blank', 'noopener')
  viewing.value = f
}
</script>

<template>
  <div class="grid">
    <UiCard>
      <div class="lib-head">
        <nav class="lib-path" :aria-label="t('nav.materials')">
          <button type="button" class="lib-crumb" @click="open(null)">{{ t('nav.materials') }}</button>
          <template v-for="p in page?.path ?? []" :key="p.id"><UiIcon name="arrow" :size="14" class="muted" /><button type="button" class="lib-crumb" @click="open(p.id)">{{ p.name }}</button></template>
        </nav>
        <span class="sp" />
        <UiButton icon="plus" @click="askName('new')">{{ t('nv.lib.newFolder') }}</UiButton>
        <UiButton variant="primary" icon="up" @click="fileInput?.click()">{{ t('nv.lib.upload') }}</UiButton>
        <UiButton icon="up" @click="dirInput?.click()">{{ t('nv.lib.uploadFolder') }}</UiButton>
        <input ref="fileInput" type="file" multiple hidden @change="picked" />
        <input ref="dirInput" type="file" webkitdirectory multiple hidden @change="picked" />
      </div>
      <UiInput v-model="q" type="search" :placeholder="t('nv.lib.search')" :aria-label="t('nv.lib.search')" class="lib-search" />

      <div v-if="jobs.length" class="lib-up" role="status">
        <div class="lib-up-top">
          <b>{{ running ? t('nv.lib.uploading', { n: doneN, m: jobs.length }) : t('nv.lib.uploaded', { n: doneN, m: jobs.length }) }}</b>
          <span class="num muted">{{ size(sentBytes) }} / {{ size(totalBytes) }}</span>
          <span class="sp" />
          <UiButton v-if="running" size="sm" variant="ghost" @click="cancel">{{ t('nv.lib.stop') }}</UiButton>
          <UiButton v-else size="sm" variant="ghost" @click="clearJobs">{{ t('common.close') }}</UiButton>
        </div>
        <div class="lib-bar" aria-hidden="true"><i :style="{ width: pct + '%' }" /></div>
        <p v-if="running" class="m0 muted lib-now">{{ jobs.find((j) => j.state === 'run')?.name }}</p>
        <ul v-if="failN" class="lib-fails"><li v-for="j in jobs.filter((x) => x.state === 'fail')" :key="j.name + j.rel.join('/')">{{ j.name }}: {{ j.error }}</li></ul>
      </div>
    </UiCard>

    <UiCard flush>
      <div v-if="!page && !failed" class="card-pad"><UiSkeleton :lines="6" /></div>
      <UiEmptyState v-else-if="failed" icon="alert" :title="t('errors.generic')" />
      <UiEmptyState v-else-if="page && !page.folders.length && !page.files.length" icon="notebook" :title="q ? t('nv.lib.nothing') : t('nv.lib.empty')" />
      <div v-else-if="page" class="lib-list">
        <div v-for="f in page.folders" :key="`d${f.id}`" class="lib-row">
          <button type="button" class="lib-main" @click="open(f.id)">
            <span class="lib-ico dir"><UiIcon name="archive" :size="20" /></span>
            <span class="grow"><b>{{ f.name }}</b><small>{{ t('nv.lib.items', { n: f.items }) }}</small></span>
          </button>
          <template v-if="f.mine">
            <UiButton size="sm" variant="ghost" icon="pencil" :aria-label="t('nv.lib.rename')" @click="askName('folder', f)" />
            <UiButton size="sm" variant="ghost" icon="delete" :aria-label="t('nv.lib.del')" @click="removeFolder(f)" />
          </template>
        </div>
        <div v-for="f in page.files" :key="`f${f.id}`" class="lib-row">
          <button type="button" class="lib-main" @click="show(f)">
            <span class="lib-ico" :class="f.kind"><UiIcon :name="icon(f.kind)" :size="20" /></span>
            <span class="grow"><b>{{ f.name }}</b><small>{{ size(f.size) }}<template v-if="f.by"> · {{ f.by }}</template></small></span>
          </button>
          <template v-if="f.mine">
            <UiButton size="sm" variant="ghost" icon="pencil" :aria-label="t('nv.lib.rename')" @click="askName('file', f)" />
            <UiButton size="sm" variant="ghost" icon="delete" :aria-label="t('nv.lib.del')" @click="removeFile(f)" />
          </template>
        </div>
      </div>
    </UiCard>
  </div>

  <UiModal v-model:open="nameOpen" :title="nf.mode === 'new' ? t('nv.lib.newFolder') : t('nv.lib.rename')">
    <form class="stack" @submit.prevent="saveName">
      <UiField :label="t('nv.lib.name')"><UiInput v-model="nf.name" :maxlength="120" :aria-label="t('nv.lib.name')" autofocus /></UiField>
      <p v-if="error" class="form-err m0" role="alert">{{ error }}</p>
    </form>
    <template #footer="{ close }">
      <UiButton variant="ghost" @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="primary" :loading="busy" @click="saveName">{{ t('common.save') }}</UiButton>
    </template>
  </UiModal>

  <UiModal v-model:open="viewOpen" :title="viewing?.name" wide>
    <div v-if="viewing" class="lib-view" @contextmenu.prevent>
      <audio v-if="viewing.kind === 'audio'" :key="viewing.id" :src="viewing.url" controls autoplay controlsList="nodownload" class="lib-audio" @ended="step(1)" />
      <video v-else-if="viewing.kind === 'video'" :key="viewing.id" :src="viewing.url" controls autoplay playsinline controlsList="nodownload" disablePictureInPicture class="lib-video" />
      <img v-else-if="viewing.kind === 'image'" :src="viewing.url" :alt="viewing.name" class="lib-img" />
      <iframe v-else-if="viewing.kind === 'pdf'" :src="`${viewing.url}#toolbar=0&navpanes=0`" :title="viewing.name" class="lib-pdf" />
    </div>
    <template v-if="viewing && media.length > 1" #footer>
      <UiButton variant="ghost" :disabled="media[0]?.id === viewing.id" @click="step(-1)">← {{ t('nv.lib.prev') }}</UiButton>
      <span class="sp" />
      <UiButton variant="ghost" :disabled="media[media.length - 1]?.id === viewing.id" @click="step(1)">{{ t('nv.lib.next') }} →</UiButton>
    </template>
  </UiModal>
</template>

<style scoped>
.lib-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap }
.lib-path { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; min-width: 0 }
.lib-crumb { border: 0; background: none; padding: 4px 6px; border-radius: 8px; font: inherit; font-weight: 600; color: var(--ink); cursor: pointer }
.lib-crumb:hover { background: var(--navy-50) }
.lib-search { margin-top: 12px; max-width: 360px }
.lib-up { margin-top: 14px; padding: 12px 14px; border-radius: 12px; background: var(--navy-50); display: grid; gap: 8px }
.lib-up-top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap }
.lib-bar { height: 8px; border-radius: 999px; background: var(--surface); border: 1px solid var(--line); overflow: hidden }
.lib-bar i { display: block; height: 100%; background: var(--navy-600); transition: width .3s }
.lib-now { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.lib-fails { margin: 0; padding-left: 18px; color: var(--red-ink); font-size: 13px }
.lib-row { display: flex; align-items: center; gap: 4px; padding: 0 10px 0 0; border-bottom: 1px solid var(--line) }
.lib-row:last-child { border-bottom: 0 }
.lib-row:hover { background: var(--navy-50) }
.lib-main { flex: 1; min-width: 0; display: flex; align-items: center; gap: 12px; padding: 10px 14px; border: 0; background: none; font: inherit; color: var(--ink); text-align: left; cursor: pointer }
.lib-main .grow { min-width: 0; display: grid }
.lib-main b { font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap }
.lib-main small { color: var(--muted); font-size: 12.5px }
.lib-ico { width: 38px; height: 38px; flex: none; border-radius: 10px; display: grid; place-items: center; background: var(--navy-50); color: var(--accent-ink) }
.lib-ico.dir { background: var(--warn-bg, var(--navy-50)); color: var(--warn, var(--accent-ink)) }
.lib-ico.video, .lib-ico.pdf { background: var(--red-100); color: var(--red-ink) }
.lib-view { display: grid; place-items: center; user-select: none }
.lib-audio { width: 100% }
.lib-video { width: 100%; max-height: 70dvh; border-radius: 12px; background: #000 }
.lib-img { max-width: 100%; max-height: 70dvh; border-radius: 12px }
.lib-pdf { width: 100%; height: 75dvh; border: 0; border-radius: 12px }
</style>
