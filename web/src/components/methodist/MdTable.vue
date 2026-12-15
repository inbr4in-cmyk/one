<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiEmptyState } from '@/components/ui'
import type { MdList, MdRow } from '@/api/methodist'

/** A list of the methodist dashboard: search by name, sort by any column, scroll sideways on a phone. */
const props = defineProps<{ list: MdList; limit?: number }>()
const emit = defineEmits<{ (e: 'row', r: MdRow): void; (e: 'more'): void; (e: 'excel'): void }>()
const { t } = useI18n()
const qtext = ref('')
const sortKey = ref<string | null>(null)
const desc = ref(false)

function val(r: MdRow, k: string): string | number {
  const v = r[k]
  if (typeof v === 'number') return v
  if (typeof v === 'string') {
    const d = /^(\d{2})\.(\d{2})\.(\d{4})/.exec(v)
    return d ? `${d[3]}${d[2]}${d[1]}${v.slice(10)}` : v.toLowerCase()
  }
  return ''
}
const rows = computed(() => {
  let out = props.list.rows
  const s = qtext.value.trim().toLowerCase()
  if (s) out = out.filter((r) => props.list.cols.some((c) => String(r[c.key] ?? '').toLowerCase().includes(s)))
  if (sortKey.value) {
    const k = sortKey.value
    out = [...out].sort((a, b) => {
      const x = val(a, k), y = val(b, k)
      const c = typeof x === 'number' && typeof y === 'number' ? x - y : String(x).localeCompare(String(y), 'ru')
      return desc.value ? -c : c
    })
  }
  return out
})
const shown = computed(() => (props.limit ? rows.value.slice(0, props.limit) : rows.value))
function sort(k: string) {
  if (sortKey.value === k) desc.value = !desc.value
  else { sortKey.value = k; desc.value = false }
}
const cell = (v: unknown) => (v === null || v === undefined || v === '' ? '—' : String(v))
</script>

<template>
  <div class="mdt">
    <div v-if="!limit" class="mdt-bar">
      <input v-model="qtext" class="inp" type="search" :placeholder="t('nv.md.search')" :aria-label="t('nv.md.search')" />
      <span class="mdt-n">{{ rows.length }}</span>
      <UiButton size="sm" icon="dl" @click="emit('excel')">Excel</UiButton>
    </div>
    <p v-if="!list.rows.length && limit" class="mdt-e">{{ t('nv.md.empty') }}</p>
    <UiEmptyState v-else-if="!list.rows.length" icon="check" :title="t('nv.md.empty')" />
    <div v-else class="mdt-scroll">
      <table class="tbl">
        <thead>
          <tr>
            <th v-for="c in list.cols" :key="c.key">
              <button type="button" class="mdt-h" @click="sort(c.key)">{{ c.title }}<span v-if="sortKey === c.key">{{ desc ? ' ↓' : ' ↑' }}</span></button>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(r, i) in shown" :key="i" :class="{ red: r._red, yellow: r._yellow, click: !!r._link }" @click="emit('row', r)">
            <td v-for="c in list.cols" :key="c.key">{{ cell(r[c.key]) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="limit && rows.length > limit" class="mdt-more">
      <UiButton size="sm" variant="ghost" @click="emit('more')">{{ t('nv.md.all', { n: rows.length }) }}</UiButton>
    </div>
  </div>
</template>

<style scoped>
.mdt-bar { display: flex; gap: 8px; align-items: center; margin-bottom: 10px }
.mdt-bar .inp { flex: 1; min-width: 0 }
.mdt-n { color: var(--muted); font-size: 13px; font-variant-numeric: tabular-nums }
.mdt-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch }
.mdt-scroll table { min-width: 560px; width: 100% }
.mdt-h { background: none; border: 0; padding: 0; font: inherit; color: inherit; cursor: pointer; text-align: left; white-space: nowrap }
tr.click { cursor: pointer }
tr.click:hover td { background: var(--navy-50) }
tr.red td:first-child { box-shadow: inset 3px 0 0 var(--red) }
tr.red td { color: var(--red) }
tr.yellow td:first-child { box-shadow: inset 3px 0 0 var(--warn) }
.mdt-e { color: var(--muted); font-size: 13px; margin: 0 }
.mdt-more { display: flex; justify-content: center; padding-top: 6px }
</style>
