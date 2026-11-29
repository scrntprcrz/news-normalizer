<script setup>
import { reactive, watch, ref, computed } from 'vue'
import { Check, ChevronDown, GripVertical, Plus, Trash2, X } from 'lucide-vue-next'
import FieldPicker from './FieldPicker.vue'
import { copy, defaultRuleSet } from '../lib/rules'

const props = defineProps({ initial: Object, sourceDocument: { type: Object, default: () => ({}) }, targetDocument: { type: Object, default: () => ({}) }, title: String })
const emit = defineEmits(['save', 'cancel'])
const draft = reactive(defaultRuleSet())
const editingIndex = ref(0)
const error = ref('')
const newOption = ref('')
const editing = computed(() => draft.rules[editingIndex.value])
const criteriaEntries = computed(() => editing.value?.type === 'score'
  ? (Array.isArray(editing.value.criteria) ? editing.value.criteria : Object.keys(editing.value.criteria || {})).map((label) => ({ key: label, description: label }))
  : Object.entries(Array.isArray(editing.value?.criteria) ? Object.fromEntries(editing.value.criteria.map((label) => [label, label])) : (editing.value?.criteria || {})).map(([key, description]) => ({ key, description })))

watch(() => props.initial, (initial) => {
  Object.assign(draft, copy(initial || defaultRuleSet()))
  editingIndex.value = 0
  error.value = ''
}, { immediate: true })

function addRule() {
  const used = new Set(draft.rules.map((rule) => rule.id))
  let index = draft.rules.length + 1
  while (used.has(`pregunta_${index}`)) index += 1
  draft.rules.push({ id: `pregunta_${index}`, type: 'noul', instructions: '¿Se cumple esta condición según la evidencia de A y B?', criteria: {}, sourcePaths: [], targetPaths: [], threshold: 0.65, weight: 1, required: false, accept: ['true'] })
  editingIndex.value = draft.rules.length - 1
}
function removeRule(index) {
  if (draft.rules.length <= 1) return
  draft.rules.splice(index, 1)
  editingIndex.value = Math.min(editingIndex.value, draft.rules.length - 1)
}
function changeType(rule, type) {
  rule.type = type
  if (type === 'noul') { rule.criteria = {}; rule.accept = ['true'] }
  if (type === 'choice') { rule.criteria = { relacionado: 'relación sustentada en evidencia', sin_relacion: 'no hay evidencia suficiente' }; rule.accept = ['relacionado'] }
  if (type === 'score') { rule.criteria = ['ninguno', 'bajo', 'medio', 'alto']; rule.accept = ['medio', 'alto'] }
}
function setOption(index, field, value) {
  const entries = criteriaEntries.value.map((entry) => ({ ...entry }))
  entries[index][field] = value
  if (editing.value.type === 'score') editing.value.criteria = entries.map((entry) => entry.key).filter(Boolean)
  else editing.value.criteria = Object.fromEntries(entries.filter((entry) => entry.key).map((entry) => [entry.key, entry.description]))
  editing.value.accept = editing.value.accept.filter((name) => (editing.value.type === 'score' ? editing.value.criteria : Object.keys(editing.value.criteria)).includes(name))
}
function addOption() {
  const key = newOption.value.trim().replace(/\s+/g, '_')
  if (!key) return
  const options = editing.value.type === 'score' ? editing.value.criteria : Object.keys(editing.value.criteria)
  if (options.includes(key)) return
  if (editing.value.type === 'score') editing.value.criteria = [...editing.value.criteria, key]
  else editing.value.criteria = { ...editing.value.criteria, [key]: key }
  newOption.value = ''
}
function removeOption(index) {
  if (criteriaEntries.value.length <= 2) return
  const remaining = criteriaEntries.value.filter((_, current) => current !== index)
  if (editing.value.type === 'score') editing.value.criteria = remaining.map((entry) => entry.key)
  else editing.value.criteria = Object.fromEntries(remaining.map(({ key, description }) => [key, description]))
  editing.value.accept = editing.value.accept.filter((key) => remaining.some((entry) => entry.key === key))
}
function toggleAccept(key) {
  editing.value.accept = editing.value.accept.includes(key) ? editing.value.accept.filter((item) => item !== key) : [...editing.value.accept, key]
}
function moveRule(index, direction) {
  const target = index + direction
  if (target < 0 || target >= draft.rules.length) return
  const [item] = draft.rules.splice(index, 1)
  draft.rules.splice(target, 0, item)
  editingIndex.value = target
}
function save() {
  error.value = ''
  if (!draft.name?.trim()) { error.value = 'Ponle nombre a la plantilla.'; return }
  if (new Set(draft.rules.map((rule) => rule.id)).size !== draft.rules.length) { error.value = 'Cada pregunta necesita un identificador diferente.'; return }
  for (const rule of draft.rules) {
    if (rule.instructions.trim().length < 8) { error.value = `Completa la pregunta ${rule.id}.`; return }
    if (rule.type !== 'noul' && criteriaKeys(rule).length < 2) { error.value = `Configura las opciones de ${rule.id}.`; return }
    if (rule.type !== 'noul' && !rule.accept.length) { error.value = `Selecciona al menos una respuesta que permite pasar en ${rule.id}.`; return }
  }
  emit('save', copy(draft))
}
function criteriaKeys(rule) { return Array.isArray(rule.criteria) ? rule.criteria : Object.keys(rule.criteria || {}) }
</script>

<template>
  <div class="rule-editor">
    <div class="flex items-start justify-between gap-4 mb-4"><div><div class="eyebrow">BANCO DE PREGUNTAS · SYSTEM ONE</div><h2 class="text-xl font-bold mt-1">{{ title || 'Editar plantilla de preguntas' }}</h2><p class="small-muted mt-1">Las reglas se evalúan individualmente con Laya sobre los campos seleccionados.</p></div><button class="icon-action" @click="emit('cancel')"><X :size="18" /></button></div>
    <div class="grid md:grid-cols-[1fr_2fr] gap-3">
      <div><label class="form-label">Nombre del conjunto</label><input v-model="draft.name" class="input-dark" /><label class="form-label">Qué investiga</label><textarea v-model="draft.description" class="input-dark min-h-19" /></div>
      <div class="grid grid-cols-2 gap-x-3 gap-y-1"><div><label class="form-label">Regla de paso</label><select v-model="draft.mode" class="input-dark"><option value="weighted">Ponderada + obligatorias</option><option value="all">Todas deben pasar</option><option value="any">Alguna debe pasar</option></select></div><div><label class="form-label">Umbral de la unión</label><div class="range-field"><input v-model.number="draft.passThreshold" type="range" min=".05" max=".99" step=".01" /><strong>{{ Math.round(draft.passThreshold * 100) }}%</strong></div></div><div class="col-span-2"><label class="form-label">Peso visual / importancia de esta unión (independiente de probabilidad)</label><div class="range-field"><input v-model.number="draft.weight" type="range" min=".1" max="3" step=".1" /><strong>×{{ Number(draft.weight).toFixed(1) }}</strong></div></div></div>
    </div>
    <div class="grid grid-cols-2 gap-3 mt-3"><div><label class="form-label">Categoría del banco</label><input v-model="draft.category" class="input-dark" placeholder="Política, Empresas, Geopolítica..." /></div><div><label class="form-label">Etiquetas de búsqueda</label><input :value="(draft.tags || []).join(', ')" class="input-dark" placeholder="politica, izquierda, país" @change="draft.tags = $event.target.value.split(',').map((tag) => tag.trim()).filter(Boolean).slice(0, 18)" /></div></div>
    <label class="flex gap-2 items-center text-xs text-[#c0cde3] mt-3"><input v-model="draft.autoAssignArticles" type="checkbox" /> Asignar automáticamente como plantilla disponible a todas las noticias, incluidas las nuevas</label>
    <div class="section-heading mt-4">Preguntas de la plantilla · {{ draft.rules.length }}</div>
    <div class="rule-tabs"><button v-for="(rule, index) in draft.rules" :key="rule.id" class="rule-tab" :class="{ active: editingIndex === index }" @click="editingIndex = index"><GripVertical :size="13" /><span class="truncate">{{ index + 1 }}. {{ rule.id }}</span><span class="rule-type">{{ rule.type }}</span></button><button class="secondary-button" @click="addRule"><Plus :size="14" /> Otra pregunta</button></div>
    <div v-if="editing" class="editor-rule-card">
      <div class="flex flex-wrap gap-3 justify-between items-center"><div class="flex gap-2 items-center"><span class="eyebrow">PREGUNTA {{ editingIndex + 1 }}</span><input v-model="editing.id" class="input-dark !w-44" placeholder="id_pregunta" /></div><div class="flex items-center gap-1"><button class="icon-action" :disabled="editingIndex === 0" @click="moveRule(editingIndex, -1)">↑</button><button class="icon-action" :disabled="editingIndex === draft.rules.length - 1" @click="moveRule(editingIndex, 1)">↓</button><button class="icon-action !text-red-300" :disabled="draft.rules.length <= 1" @click="removeRule(editingIndex)"><Trash2 :size="15" /></button></div></div>
      <div class="grid md:grid-cols-[1fr_180px] gap-3"><div><label class="form-label">Pregunta / instrucciones a Laya</label><textarea v-model="editing.instructions" class="input-dark min-h-21" placeholder="¿$GET_KEY está relacionado con $A?" /></div><div><label class="form-label">Tipo de respuesta</label><select :value="editing.type" class="input-dark" @change="changeType(editing, $event.target.value)"><option value="noul">noul · Sí / no</option><option value="choice">choice · Opciones</option><option value="score">score · Escala</option></select><div class="small-muted mt-2">Puedes usar $A, $B, $GET_KEY y expresiones como rutas A/B.</div></div></div>
      <div v-if="editing.type !== 'noul'" class="mt-3"><div class="form-label">Opciones y respuestas que habilitan el paso</div><div v-for="(item, index) in criteriaEntries" :key="index" class="option-row"><input :value="item.key" class="input-dark !w-36" @change="setOption(index, 'key', $event.target.value)" /><input v-if="editing.type === 'choice'" :value="item.description" class="input-dark flex-1" @change="setOption(index, 'description', $event.target.value)" /><label class="flex gap-2 items-center text-xs"><input type="checkbox" :checked="editing.accept.includes(item.key)" @change="toggleAccept(item.key)" /> Pasa</label><button class="icon-action" @click="removeOption(index)"><X :size="13" /></button></div><div class="flex gap-2 mt-2"><input v-model="newOption" class="input-dark" placeholder="Nueva opción" @keyup.enter="addOption" /><button class="secondary-button" @click="addOption">Agregar</button></div></div>
      <div v-else class="flex items-center gap-4 mt-3 text-xs text-[#c0cde3]"><span>Respuestas admitidas:</span><label class="flex gap-2 items-center"><input type="checkbox" :checked="editing.accept.includes('true')" @change="toggleAccept('true')" /> True</label><label class="flex gap-2 items-center"><input type="checkbox" :checked="editing.accept.includes('false')" @change="toggleAccept('false')" /> False</label></div>
      <div class="grid md:grid-cols-2 gap-3 mt-3"><FieldPicker v-model="editing.sourcePaths" :document="sourceDocument" label="Datos A · desde el nodo origen" /><FieldPicker v-model="editing.targetPaths" :document="targetDocument" label="Datos B · desde el nodo destino" /></div>
      <div class="grid md:grid-cols-[1fr_1fr_auto] items-end gap-4 mt-4"><div><div class="flex justify-between"><label class="form-label">Umbral de esta pregunta</label><span class="small-muted mt-3">{{ Math.round(editing.threshold * 100) }}%</span></div><input v-model.number="editing.threshold" type="range" min=".05" max=".99" step=".01" class="w-full accent-indigo-400" /></div><div><div class="flex justify-between"><label class="form-label">Peso en la combinación</label><span class="small-muted mt-3">×{{ editing.weight }}</span></div><input v-model.number="editing.weight" type="range" min=".1" max="5" step=".1" class="w-full accent-indigo-400" /></div><label class="flex gap-2 items-center text-xs mb-2"><input v-model="editing.required" type="checkbox" /> Obligatoria</label></div>
    </div>
    <div v-if="error" class="error-box mt-3">{{ error }}</div>
    <div class="flex justify-between items-center gap-3 mt-4"><div class="small-muted">El resultado se guarda como hipótesis; no reemplaza los datos extraídos.</div><div class="flex gap-2"><button class="secondary-button" @click="emit('cancel')">Cancelar</button><button class="primary-button" @click="save"><Check :size="15" /> Guardar plantilla</button></div></div>
  </div>
</template>
