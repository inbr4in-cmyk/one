<script setup lang="ts">
import type { DocRun } from '@/api/school'

/** A line of a Word file: plain, bold and italic pieces, links open in a new tab. */
defineProps<{ runs: DocRun[] }>()
</script>

<template>
  <template v-for="(r, i) in runs" :key="i">
    <a v-if="r.href" :href="r.href" target="_blank" rel="noopener noreferrer" class="doc-link">{{ r.text }}</a>
    <b v-else-if="r.b">{{ r.text }}</b>
    <i v-else-if="r.i">{{ r.text }}</i>
    <template v-else>{{ r.text }}</template>
  </template>
</template>
