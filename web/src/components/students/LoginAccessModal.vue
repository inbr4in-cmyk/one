<script setup lang="ts">
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiInput, UiModal } from '@/components/ui'
import { studentsApi } from '@/api/students'
import { useToastStore } from '@/stores/toast'

/** Owner, 21.12.2026: a student without his own phone signs in with a login and a password from the school.
 *  The password is shown once; «Новый пароль» makes another one and the old one stops working. */
const props = defineProps<{ studentId: number; login: string | null }>()
const emit = defineEmits<{ done: [login: string] }>()
const open = defineModel<boolean>('open', { required: true })
const { t } = useI18n()
const toast = useToastStore()
const login = ref('')
const result = ref<{ login: string; password: string } | null>(null)
const busy = ref(false)

watch(open, (v) => {
  if (v) {
    login.value = props.login ?? ''
    result.value = null
  }
})

async function submit() {
  busy.value = true
  try {
    result.value = await studentsApi.loginAccess(props.studentId, login.value.trim() || null)
    emit('done', result.value.login)
  } catch {
    /* the reason is shown as a toast */
  } finally {
    busy.value = false
  }
}

async function copy() {
  if (!result.value) return
  try {
    await navigator.clipboard.writeText(`${t('nv.la.login')}: ${result.value.login}\n${t('nv.la.password')}: ${result.value.password}`)
    toast.ok(t('nv.la.copied'))
  } catch {
    /* no clipboard: the values are on the screen */
  }
}
</script>

<template>
  <UiModal v-model:open="open" :title="t('nv.la.title')">
    <div v-if="result" class="stack">
      <div class="pair"><span>{{ t('nv.la.login') }}</span><b>{{ result.login }}</b></div>
      <div class="pair"><span>{{ t('nv.la.password') }}</span><b>{{ result.password }}</b></div>
      <p class="warn">{{ t('nv.la.once') }}</p>
    </div>
    <form v-else id="la-form" class="stack" @submit.prevent="submit">
      <UiInput v-model="login" :label="t('nv.la.login')" :placeholder="t('nv.la.auto')" :maxlength="32" autocomplete="off" />
    </form>
    <template #footer>
      <template v-if="result">
        <UiButton icon="clip" @click="copy">{{ t('nv.la.copy') }}</UiButton>
        <UiButton variant="navy" @click="open = false">{{ t('common.close') }}</UiButton>
      </template>
      <template v-else>
        <UiButton @click="open = false">{{ t('common.cancel') }}</UiButton>
        <UiButton type="submit" form="la-form" variant="navy" :loading="busy">{{ props.login ? t('nv.la.newPassword') : t('nv.la.create') }}</UiButton>
      </template>
    </template>
  </UiModal>
</template>

<style scoped>
.stack { display: grid; gap: 12px; }
.pair { display: flex; justify-content: space-between; gap: 12px; padding: 10px 12px; border: 1px solid var(--line, #e5e7eb); border-radius: 10px; }
.pair b { font-family: ui-monospace, monospace; font-size: 17px; letter-spacing: 0.5px; }
.warn { margin: 0; color: var(--red, #c8102e); font-size: 13px; }
</style>
