<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { UiButton, UiCard, UiInput } from '@/components/ui'
import { authApi } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'
import { useToastStore } from '@/stores/toast'

/** The cabinet opens with the birth date until the person makes an own password (owner, 10.12.2026). */
const { t } = useI18n()
const auth = useAuthStore()
const toast = useToastStore()
const oldPw = ref('')
const newPw = ref('')
const repeat = ref('')
const busy = ref(false)
const tried = ref(false)
const own = computed(() => auth.user?.own_password !== false)
const errors = computed(() => ({
  old: !oldPw.value ? t(own.value ? 'login.passwordRequired' : 'login.birthRequired') : null,
  new: newPw.value.length < 6 ? t('nv.pp.short') : null,
  repeat: repeat.value !== newPw.value ? t('security.passwordMismatch') : null,
}))

async function submit() {
  tried.value = true
  if (errors.value.old || errors.value.new || errors.value.repeat) return
  busy.value = true
  try {
    await authApi.changePassword(oldPw.value, newPw.value)
    toast.ok(t('nv.pp.done'))
    oldPw.value = newPw.value = repeat.value = ''
    tried.value = false
    await auth.fetchMe()
  } catch {
    /* the reason is shown as a toast */
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <UiCard id="own-password" icon="lock" :title="t(own ? 'security.password' : 'nv.pp.title')">
    <form class="stack" novalidate @submit.prevent="submit">
      <UiInput v-model="oldPw" type="password" :label="t(own ? 'security.oldPassword' : 'nv.pp.birth')" :placeholder="own ? undefined : t('login.birthPlaceholder')" autocomplete="current-password" :error="tried ? errors.old : null" />
      <UiInput v-model="newPw" type="password" :label="t('security.newPassword')" autocomplete="new-password" :error="tried ? errors.new : null" />
      <UiInput v-model="repeat" type="password" :label="t('security.repeatPassword')" autocomplete="new-password" :error="tried ? errors.repeat : null" />
      <div><UiButton type="submit" variant="navy" :loading="busy">{{ t('nv.pp.save') }}</UiButton></div>
    </form>
  </UiCard>
</template>
