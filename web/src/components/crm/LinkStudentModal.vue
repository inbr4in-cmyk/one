<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiAvatar, UiButton, UiInput, UiModal } from '@/components/ui'
import StudentPicker from '@/components/students/StudentPicker.vue'
import { crmApi } from '@/api/crm'
import { useAuthStore } from '@/stores/auth'
import { useRefsStore } from '@/stores/refs'

/** «Существующий ученик»: pick the student this lead or chat really is, then confirm. Who has no students section
 * (the sales department) searches through CRM: students of his branches by name or phone, names only. */
const props = defineProps<{ busy?: boolean; preset?: { id: number; full_name: string } | null }>()
const open = defineModel<boolean>('open', { required: true })
const emit = defineEmits<{ confirm: [number] }>()
const { t } = useI18n()
const auth = useAuthStore()
const refs = useRefsStore()
const who = ref<{ id: number; full_name: string } | null>(null)
const q = ref('')
const found = ref<{ id: number; full_name: string; branch_id: number }[]>([])
let timer: ReturnType<typeof setTimeout> | undefined
let seq = 0

watch(open, (v) => v && ((who.value = props.preset ?? null), (q.value = ''), (found.value = [])))
watch(q, (v) => {
  clearTimeout(timer)
  if (v.trim().length < 2) return void (found.value = [])
  timer = setTimeout(async () => {
    const my = ++seq
    const rows = await crmApi.studentSearch(v.trim()).catch(() => [])
    if (my === seq) found.value = rows
  }, 250)
})
</script>

<template>
  <UiModal v-model:open="open" :title="t('nv.link.title')">
    <div class="stack">
      <template v-if="who">
        <div class="who2 who-box">
          <UiAvatar :name="who.full_name" size="sm" />
          <b class="grow">{{ who.full_name }}</b>
          <UiButton size="sm" variant="ghost" @click="who = null">{{ t('common.edit') }}</UiButton>
        </div>
        <p class="muted m0">{{ t('nv.link.confirm') }}</p>
      </template>
      <StudentPicker v-else-if="auth.can('students.view')" @pick="(s) => (who = { id: s.id, full_name: s.full_name })" />
      <div v-else class="picker">
        <UiInput v-model="q" type="search" icon="search" :placeholder="t('nv.crmx.searchPh')" autofocus />
        <div class="picker-list" role="listbox">
          <button v-for="s in found" :key="s.id" type="button" role="option" class="list-row pick" @click="who = { id: s.id, full_name: s.full_name }">
            <UiAvatar :name="s.full_name" size="sm" />
            <div class="grow"><b>{{ s.full_name }}</b><span>{{ refs.branchName(s.branch_id) }}</span></div>
          </button>
          <p v-if="q.trim().length >= 2 && !found.length" class="muted m0" style="padding: 10px 2px">{{ t('common.nothingFound') }}</p>
        </div>
      </div>
    </div>
    <template #footer="{ close }">
      <UiButton @click="close">{{ t('common.cancel') }}</UiButton>
      <UiButton variant="navy" icon="users" :loading="busy" :disabled="!who" @click="who && emit('confirm', who.id)">{{ t('nv.link.do') }}</UiButton>
    </template>
  </UiModal>
</template>
