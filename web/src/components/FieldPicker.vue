<script setup>
import { computed, ref } from 'vue'
import { getAvailablePaths, pathPreview } from '../lib/rules'

const props = defineProps({ modelValue: { type: Array, default: () => [] }, document: { type: Object, default: () => ({}) }, label: String })
const emit = defineEmits(['update:modelValue'])
const search = ref('')
const manual = ref('')
const fields = computed(() => getAvailablePaths(props.document).filter((item) => item.path.toLowerCase().includes(search.value.toLowerCase())).slice(0, 40))
function toggle(path) {
  emit('update:modelValue', props.modelValue.includes(path) ? props.modelValue.filter((item) => item !== path) : [...props.modelValue, path].slice(0, 12))
}
function addManual() {
  const path = manual.value.trim()
  if (!path || props.modelValue.includes(path)) return
  toggle(path)
  manual.value = ''
}
</script>

<template>
  <div class="field-picker">
    <div class="flex justify-between gap-2 items-center mb-2"><span class="form-label !m-0">{{ label }}</span><span class="small-muted">{{ modelValue.length }} claves</span></div>
    <div class="picked-fields"><button v-for="path in modelValue" :key="path" class="picked-field" :title="pathPreview(document, path)" @click="toggle(path)">{{ path }} <span>×</span></button><span v-if="!modelValue.length" class="small-muted">Predeterminadas del nodo</span></div>
    <input v-model="search" class="input-dark mt-2" placeholder="Buscar campo: headline, topics…" />
    <div class="field-options"><button v-for="item in fields" :key="item.path" class="field-option" @click="toggle(item.path)"><span :class="{ 'text-[#a8b6ff]': modelValue.includes(item.path) }">{{ modelValue.includes(item.path) ? '☑' : '□' }}</span><span class="truncate" :title="item.display">{{ item.display }}</span></button><div v-if="!fields.length" class="small-muted px-2 py-2">No hay coincidencias. Puedes escribir una ruta manual.</div></div>
    <div class="flex gap-1 mt-2"><input v-model="manual" class="input-dark" placeholder="lodash.get: mergedNlp.topics" @keyup.enter="addManual" /><button class="secondary-button" @click="addManual">Añadir</button></div>
  </div>
</template>
