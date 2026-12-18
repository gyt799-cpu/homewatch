<script setup>
import Icon from './Icon.vue'
defineProps({ title: String, width: { type: String, default: '560px' } })
const emit = defineEmits(['close'])
</script>

<template>
  <Teleport to="body">
    <div class="modal-mask" @mousedown.self="emit('close')">
      <div class="modal" :style="{ maxWidth: width }">
        <div class="modal-head">
          <h3>{{ title }}</h3>
          <button class="btn btn-ghost btn-icon btn-sm" @click="emit('close')"><Icon name="close" :size="16" /></button>
        </div>
        <div class="modal-body"><slot /></div>
        <div v-if="$slots.foot" class="modal-foot"><slot name="foot" /></div>
      </div>
    </div>
  </Teleport>
</template>
