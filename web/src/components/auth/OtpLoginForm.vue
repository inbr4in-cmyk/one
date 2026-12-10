<script setup lang="ts">
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import UiButton from '@/components/ui/UiButton.vue'
import UiInput from '@/components/ui/UiInput.vue'
import UiPhoneInput from '@/components/ui/UiPhoneInput.vue'
import { useAuthStore, type LoginStep } from '@/stores/auth'
import { isCompletePhone } from '@/utils/phone'

/** Students and parents (owner, 10.12.2026): the phone and the birth date as ДДММГГГГ, or the own password. No code is sent. */
const emit = defineEmits<{ done: [step: LoginStep] }>()
const auth = useAuthStore()
const { t } = useI18n()

const phone = ref('')
const password = ref('')
const busy = ref(false)
const tried = ref(false)

async function submit() {
  tried.value = true
  if (!isCompletePhone(phone.value) || !password.value.trim() || busy.value) return
  busy.value = true
  try {
    emit('done', await auth.loginPortal(phone.value, password.value.trim()))
  } catch {
    password.value = ''
    tried.value = false
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <form class="stack" novalidate @submit.prevent="submit">
    <UiPhoneInput v-model="phone" :label="t('login.phone')" autofocus :error="tried && !isCompletePhone(phone) ? t('login.phoneInvalid') : null" />
    <UiInput
      v-model="password"
      type="password"
      :label="t('login.birthPassword')"
      :placeholder="t('login.birthPlaceholder')"
      :hint="t('login.birthHint')"
      autocomplete="current-password"
      data-testid="portal-password"
      :error="tried && !password.trim() ? t('login.birthRequired') : null"
    />
    <UiButton type="submit" variant="primary" size="lg" block :loading="busy">{{ t('login.submit') }}</UiButton>
  </form>
</template>
