<script setup>
import { computed } from 'vue'
import { Handle, Position } from '@vue-flow/core'
import { Newspaper, Tags, Fingerprint, Link2, BriefcaseBusiness, ListChecks } from 'lucide-vue-next'

const props = defineProps({ data: { type: Object, required: true }, selected: Boolean })
const emit = defineEmits(['drop-rule-set'])
const icon = computed(() => ({ article: Newspaper, topic: Tags, entity: Fingerprint, custom: BriefcaseBusiness })[props.data.kind] || Link2)
const label = computed(() => ({ article: 'NOTICIA', topic: 'TOPIC', entity: props.data.entityType?.toUpperCase() || 'ENTIDAD', custom: props.data.flowRole === 'processor' ? 'PROCESADOR' : props.data.flowRole === 'terminal' ? 'DESTINO' : 'NODO LIBRE' })[props.data.kind])
function dropRuleSet(event) {
  event.preventDefault()
  event.stopPropagation()
  const identifier = event.dataTransfer?.getData('application/x-osint-rule-set')
  if (identifier) emit('drop-rule-set', identifier)
}
</script>

<template>
  <div class="graph-node" :class="[`node-${data.kind}`, { 'node-selected': selected, 'node-processor': data.flowRole === 'processor', 'node-terminal': data.flowRole === 'terminal' }]" @dragover.prevent @drop="dropRuleSet">
    <Handle type="target" :position="Position.Left" class="graph-handle" />
    <div class="node-head">
      <div class="node-icon"><component :is="icon" :size="15" /></div>
      <span class="node-category">{{ label }}</span>
      <span v-if="data.sources?.length" class="node-source">{{ data.sources.length }} fuente{{ data.sources.length > 1 ? 's' : '' }}</span>
    </div>
    <div class="node-title">{{ data.label }}</div>
    <div class="node-description" v-if="data.kind === 'article'">{{ data.publisher }} · {{ (data.date || '').slice(0, 10) }}</div>
    <div class="node-description" v-else-if="data.kind === 'custom'">{{ data.description }}</div>
    <div class="node-description" v-else>{{ data.articleCount || 0 }} noticias</div>
    <div class="node-footer">
      <span v-for="source in data.sources || []" :key="source" class="source-chip" :class="source">{{ source }}</span>
      <span v-if="data.ruleSets?.length" class="source-chip rule-chip"><ListChecks :size="11" /> {{ data.ruleSets.length }} plantilla{{ data.ruleSets.length > 1 ? 's' : '' }}</span>
    </div>
    <Handle type="source" :position="Position.Right" class="graph-handle" />
  </div>
</template>
