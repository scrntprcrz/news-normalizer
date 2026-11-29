<script setup>
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { VueFlow, MarkerType, useVueFlow } from '@vue-flow/core'
import Fuse from 'fuse.js'
import { Background } from '@vue-flow/background'
import { Controls } from '@vue-flow/controls'
import { MiniMap } from '@vue-flow/minimap'
import { Activity, ArrowLeftRight, ArrowRight, BookOpen, Check, ChevronRight, Copy, Database, FileJson2, Filter, GitBranch, Layers3, Link2, ListChecks, LoaderCircle, Maximize, Network, Play, Plus, RefreshCcw, Search, Settings2, Tags, Trash2, X } from 'lucide-vue-next'
import GraphNode from './components/GraphNode.vue'
import RuleSetEditor from './components/RuleSetEditor.vue'
import FieldPicker from './components/FieldPicker.vue'
import { api, ruleApi, flowApi } from './lib/api'
import { evaluateQuestion } from './lib/kevala'
import { copy, defaultRuleSet, evaluateRuleSet, getAvailablePaths, pathPreview } from './lib/rules'
import { pathsFromText, pathsToText } from './lib/projection'
import { focusNeighborhood, visibleGraphEdges } from './lib/graphView'

const graph = reactive({ nodes: [], edges: [], ruleSets: [], templates: [], counts: {} })
const search = ref('')
const sidebarTab = ref('explore')
const bankQuery = ref('')
const bankCategory = ref('Todas')
const flowSummary = ref({ routes: [], runs: {} })
const flowLimit = ref(15)
const inspectorTab = ref('summary')
const visibleTypes = reactive({ article: true, topic: true, entity: true, custom: true })
const visibleEdges = reactive({ observation: true, overlap: true, question: true, route: true, flowrun: true })
const view = ref('focus')
const approvedOnly = ref(false)
const selectedNodeId = ref(null)
const selectedEdgeId = ref(null)
const selectedDocument = ref(null)
const nodePaths = ref([])
const modal = ref('')
const packAction = ref('')
const packDraft = ref(defaultRuleSet())
const packId = ref('')
const modalSourceDocument = ref({})
const modalTargetDocument = ref({})
const modalSource = ref('')
const modalTarget = ref('')
const editingRelationId = ref('')
const relationBatch = ref(false)
const targetKind = ref('article')
const autoEvaluate = ref(false)
const batchProgress = reactive({ done: 0, total: 0 })
const stopBatch = ref(false)
const nodeDraft = reactive({ label: '', description: '', jsonText: '', pathsText: '' })
const editingNode = ref('')
const error = ref('')
const notice = ref('')
const connected = ref(false)
const isLoading = ref(false)
const isEvaluating = ref(false)
const isBatchRunning = ref(false)
const modelMessage = ref('Laya listo para cargar bajo demanda')
const localFocusPositions = reactive({})
const { fitView, setCenter } = useVueFlow({ id: 'osint-graph-v11' })
let socket
let reconnectTimer
let refreshTimer

const nodesById = computed(() => new Map(graph.nodes.map((node) => [node.id, node])))
const selectedNode = computed(() => nodesById.value.get(selectedNodeId.value))
const selectedEdge = computed(() => graph.edges.find((edge) => edge.id === selectedEdgeId.value))
const articles = computed(() => graph.nodes.filter((node) => node.kind === 'article'))
const personalNodes = computed(() => graph.nodes.filter((node) => node.kind === 'custom'))
const bankCategories = computed(() => ['Todas', ...new Set(graph.ruleSets.map((pack) => pack.category || 'Personalizadas'))])
const filteredBanks = computed(() => {
  const banks = graph.ruleSets.filter((pack) => bankCategory.value === 'Todas' || (pack.category || 'Personalizadas') === bankCategory.value)
  if (!bankQuery.value.trim()) return banks
  const searcher = new Fuse(banks, { threshold: 0.34, ignoreLocation: true, ignoreDiacritics: true, keys: [
    { name: 'name', weight: 0.46 }, { name: 'category', weight: 0.24 },
    { name: 'tags', weight: 0.24 }, { name: 'description', weight: 0.06 },
  ] })
  return searcher.search(bankQuery.value).map((match) => match.item)
})
const groupedBanks = computed(() => bankCategories.value.filter((category) => category !== 'Todas').map((category) => ({ category, items: filteredBanks.value.filter((pack) => (pack.category || 'Personalizadas') === category) })).filter((group) => group.items.length))
const terminalMatches = computed(() => selectedNode.value?.flowRole === 'terminal'
  ? flowSummary.value.routes.filter((route) => route.target === selectedNodeId.value).flatMap((route) => route.matches || []) : [])
const terminalArticles = computed(() => terminalMatches.value.map((match) => ({...match, node: nodesById.value.get(match.articleId)})).filter((entry) => entry.node))
const filteredArticles = computed(() => articles.value.filter((node) => `${node.label} ${node.publisher}`.toLowerCase().includes(search.value.trim().toLowerCase())))
const relevantEdges = computed(() => selectedNodeId.value ? graph.edges.filter((edge) => edge.source === selectedNodeId.value || edge.target === selectedNodeId.value) : [])
const candidateTargets = computed(() => graph.nodes.filter((node) => node.id !== modalSource.value && (targetKind.value === 'all' || node.kind === targetKind.value)).slice(0, 80))
const selectedFields = computed(() => getAvailablePaths(selectedDocument.value || {}).slice(0, 90))
const baseFocusId = computed(() => selectedNodeId.value || selectedEdge.value?.source || personalNodes.value[0]?.id || filteredArticles.value[0]?.id)
const focusedNodeIds = computed(() => {
  if (view.value === 'all') return graph.nodes.filter((node) => visibleTypes[node.kind] &&
    (node.kind !== 'article' || filteredArticles.value.some((article) => article.id === node.id))).map((node) => node.id)
  return focusNeighborhood({
    nodes: graph.nodes, edges: graph.edges, anchor: baseFocusId.value,
    visibility: visibleTypes, query: search.value, limit: 8,
  })
})
const focusNodeLayout = computed(() => {
  const mapped = {}
  const anchor = baseFocusId.value
  mapped[anchor] = { x: 440, y: 350 }
  const left = []
  const right = []
  for (const id of focusedNodeIds.value.filter((item) => item !== anchor)) {
    const incoming = graph.edges.some((edge) => edge.source === id && edge.target === anchor)
    if (incoming) left.push(id)
    else right.push(id)
  }
  for (const [index, id] of left.entries()) mapped[id] = { x: 50, y: 90 + index * 164 }
  for (const [index, id] of right.entries()) mapped[id] = { x: 835, y: 90 + index * 164 }
  return mapped
})
const flowNodes = computed(() => focusedNodeIds.value.map((id) => {
  const node = nodesById.value.get(id)
  return {
    id, type: 'osint', data: node, selected: selectedNodeId.value === id,
    position: view.value === 'focus' ? localFocusPositions[id] || focusNodeLayout.value[id] || { x: 440, y: 300 } : node.position,
    draggable: true,
  }
}))
const flowIds = computed(() => new Set(flowNodes.value.map((node) => node.id)))
const flowEdges = computed(() => visibleGraphEdges({
  edges: graph.edges, nodeIds: flowIds.value, visibility: visibleEdges, approvedOnly: approvedOnly.value,
}).map((edge) => {
  const question = edge.kind === 'question' || edge.kind === 'flowrun'
  const passed = edge.status === 'accepted' || edge.status === 'model_suggested' || edge.status === 'supported'
  const blocked = edge.status === 'rejected' || edge.status === 'model_rejected' || edge.status === 'not_supported'
  const color = edge.kind === 'route' ? (edge.count ? '#67d7bc' : '#67768e') : edge.kind === 'observation' ? '#55d4bf' : edge.kind === 'overlap' ? '#e8b86f'
    : passed ? '#4ed7af' : blocked ? '#df7b84' : '#a99cff'
  const score = typeof edge.score === 'number' ? ` · ${Math.round(edge.score * 100)}%` : ''
  return {
    id: edge.id, source: edge.source, target: edge.target, type: 'smoothstep', selectable: true,
    label: edge.kind === 'route' ? `${edge.matchValue} · ${edge.count || 0}` : question ? `${edge.question?.slice(0, 24) || 'Evaluación'}${score}` : undefined,
    markerEnd: question ? { type: MarkerType.ArrowClosed, color } : undefined,
    animated: passed && !edge.reviewed,
    style: { stroke: color, strokeWidth: edge.kind === 'route' ? 2 + Math.min(edge.count || 0, 7) * .35 : question ? 2.5 + Math.max(0, Number(edge.weight || 0)) * 1.3 : edge.kind === 'overlap' ? 2.3 : 2,
      opacity: question ? 1 : .82, strokeDasharray: !edge.reviewed && question ? '5 4' : undefined },
    labelStyle: { fill: '#dce8ff', fontSize: 11 }, labelBgStyle: { fill: '#132033' },
  }
}))

function percent(value) { return typeof value === 'number' ? `${Math.round(value * 100)}%` : 'Pendiente' }
function flash(text) { notice.value = text; setTimeout(() => { if (notice.value === text) notice.value = '' }, 6500) }
function rulePackPayload(pack) {
  return { name: pack.name, description: pack.description || '', category: pack.category || 'Personalizadas', tags: pack.tags || [], autoAssignArticles: Boolean(pack.autoAssignArticles), rules: pack.rules,
    passThreshold: Number(pack.passThreshold), weight: Number(pack.weight), mode: pack.mode }
}
async function reloadGraph() {
  isLoading.value = true
  try {
    const [result, flow] = await Promise.all([api.graph(150), flowApi.routes()])
    flowSummary.value = flow
    Object.assign(graph, { nodes: result.nodes || [], edges: result.edges || [], ruleSets: result.ruleSets || [], templates: result.templates || [], counts: result.counts || {} })
    if (selectedNodeId.value && !nodesById.value.has(selectedNodeId.value)) selectedNodeId.value = null
    if (selectedEdgeId.value && !graph.edges.some((edge) => edge.id === selectedEdgeId.value)) selectedEdgeId.value = null
    error.value = ''
  } catch (cause) { error.value = cause.message }
  finally { isLoading.value = false }
}
function queueRefresh() { clearTimeout(refreshTimer); refreshTimer = setTimeout(reloadGraph, 350) }
function connectEvents() {
  const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
  socket = new WebSocket(`${protocol}//${location.host}/ws/queue`)
  socket.onopen = () => { connected.value = true }
  socket.onmessage = queueRefresh
  socket.onclose = () => { connected.value = false; reconnectTimer = setTimeout(connectEvents, 2600) }
}
async function selectNode(id) {
  selectedNodeId.value = id
  selectedEdgeId.value = null
  inspectorTab.value = 'summary'
  selectedDocument.value = null
  const node = nodesById.value.get(id)
  nodePaths.value = copy(node?.projectionPaths || [])
  if (view.value === 'focus') await fitCanvas()
  try { selectedDocument.value = await api.nodeData(id) }
  catch (cause) { error.value = cause.message }
}
function selectArticle(id) { selectNode(id); if (view.value === 'all') { const node = nodesById.value.get(id); if (node) setCenter(node.position.x + 120, node.position.y + 40, { zoom: 0.85, duration: 350 }) } }
async function selectEdge(id) { selectedEdgeId.value = id; selectedNodeId.value = null; inspectorTab.value = 'summary'; selectedDocument.value = null; if (view.value === 'focus') await fitCanvas() }
function deselect() { selectedEdgeId.value = null; selectedNodeId.value = null; selectedDocument.value = null }
function dragBank(event, pack) { event.dataTransfer?.setData('application/x-osint-rule-set', pack.id); event.dataTransfer.effectAllowed = 'copy' }
async function attachBank(nodeId, packId) {
  try {
    const pack = graph.ruleSets.find((item) => item.id === packId)
    if (!pack) throw new Error('No se encontró la plantilla en el banco.')
    await ruleApi.attach(nodeId, packId, rulePackPayload(pack))
    await reloadGraph()
    await selectNode(nodeId)
    inspectorTab.value = 'rules'
    flash(`«${pack.name}» añadida al nodo. Puedes editar sus preguntas.`)
  } catch (cause) { error.value = cause.message }
}
async function setDefaultBank(pack, enabled) {
  try {
    await ruleApi.setAutomatic(pack.id, enabled)
    await reloadGraph()
    flash(enabled ? `«${pack.name}» queda disponible por defecto en todas las noticias.` : `«${pack.name}» deja de asignarse por defecto.`)
  } catch (cause) { error.value = cause.message }
}
async function createPresetFlow(name) {
  try {
    const result = await flowApi.createPreset(name)
    await reloadGraph()
    await selectNode(result.processorId)
    view.value = 'focus'
    await fitCanvas()
    flash('Circuito creado: entradas, procesador y salidas. Pulsa «Evaluar noticias» en el inspector.')
  } catch (cause) { error.value = cause.message }
}
async function evaluateFlowProcessor() {
  const processor = selectedNode.value
  const pack = processor?.ruleSets?.find((item) => item.id === processor?.flow?.ruleSetId)
    || graph.ruleSets.find((item) => item.id === processor?.flow?.ruleSetId)
  if (!processor || processor.flowRole !== 'processor' || !pack) { error.value = 'Procesador o plantilla no disponible.'; return }
  const candidates = articles.value.slice(0, Math.min(100, Math.max(1, flowLimit.value)))
  if (!candidates.length) { error.value = 'No hay noticias disponibles.'; return }
  stopBatch.value = false
  isBatchRunning.value = true
  batchProgress.done = 0
  batchProgress.total = candidates.length
  const cache = new Map()
  for (const article of candidates) {
    if (stopBatch.value) break
    try {
      const result = await evaluateRuleSet(processor, article, pack, (progress) => { modelMessage.value = `Laya · ${progress?.stage || 'evaluando'}` }, cache)
      await flowApi.saveRun({ processorId: processor.id, articleId: article.id, ruleSetId: pack.id, result })
    } catch (cause) { error.value = `No se pudo evaluar «${article.label}»: ${cause.message}` }
    batchProgress.done++
  }
  isBatchRunning.value = false
  await reloadGraph()
  await selectNode(processor.id)
  flash(`Procesadas ${batchProgress.done} noticias. Selecciona una salida para consultar las coincidencias.`)
}
function bankClick(pack) {
  if (selectedNode.value) attachBank(selectedNode.value.id, pack.id)
  else openPack('new-relation', pack)
}
async function openPack(action, pack = null, source = null, target = null, relationId = '') {
  packAction.value = action
  packDraft.value = copy(pack || defaultRuleSet())
  packId.value = pack?.id || ''
  editingRelationId.value = relationId
  modalSource.value = source || selectedNodeId.value || selectedEdge.value?.source || ''
  modalTarget.value = target || selectedEdge.value?.target || ''
  relationBatch.value = false
  autoEvaluate.value = false
  modal.value = 'pack'
}
function addNewBank() { openPack('bank-create', defaultRuleSet()) }
async function savePack(payload) {
  try {
    const data = rulePackPayload(payload)
    if (packAction.value === 'bank-create') {
      const result = await ruleApi.createBank(data)
      await reloadGraph()
      flash('Plantilla guardada en el banco.')
      packId.value = result.id
    } else if (packAction.value === 'bank-edit') {
      await ruleApi.editBank(packId.value, data)
      await reloadGraph()
      flash('Plantilla global actualizada. Los nodos conservan sus copias.')
    } else if (packAction.value === 'attached-edit') {
      await ruleApi.attach(modalSource.value, packId.value, data)
      await reloadGraph()
      await selectNode(modalSource.value)
      inspectorTab.value = 'rules'
      flash('Preguntas del nodo actualizadas.')
    } else if (packAction.value === 'relation-edit') {
      await ruleApi.editRelation(editingRelationId.value, { ...data, ruleSetId: packId.value || 'custom' })
      if (!modalSource.value || !modalTarget.value || modalSource.value === modalTarget.value) throw new Error('Selecciona dos nodos diferentes.')
      await ruleApi.rebindRelation(editingRelationId.value, { source: modalSource.value, target: modalTarget.value })
      await reloadGraph()
      selectEdge(`question:${editingRelationId.value}`)
      flash('Relación actualizada; evalúala de nuevo con Laya.')
    } else {
      if (!modalSource.value) throw new Error('Selecciona el nodo A.')
      if (!relationBatch.value && (!modalTarget.value || modalSource.value === modalTarget.value)) throw new Error('Selecciona otro nodo B.')
      const options = { ...data, ruleSetId: packId.value || 'custom', source: modalSource.value }
      const response = relationBatch.value
        ? await ruleApi.createBatch({ ...options, targets: candidateTargets.value.map((node) => node.id) })
        : await ruleApi.createRelation({ ...options, target: modalTarget.value })
      await reloadGraph()
      if (relationBatch.value) {
        flash(`Creadas ${response.count} uniones. Todas están pendientes de evaluación.`)
        if (autoEvaluate.value) await evaluateMultiple(response.ids)
      } else { selectEdge(`question:${response.id}`); flash('Relación creada. Pulsa Evaluar para usar Laya.') }
    }
    modal.value = ''
  } catch (cause) { error.value = cause.message }
}
async function editEdge(edge) {
  if (edge.answerType === 'bundle') {
    await openPack('relation-edit', { id: edge.ruleSetId, name: edge.question, description: '', rules: edge.rules, passThreshold: edge.threshold, weight: edge.influence, mode: edge.mode }, edge.source, edge.target, edge.id.replace('question:', ''))
    return
  }
  await openPack('new-relation', { ...defaultRuleSet(), name: edge.question, rules: [{ id: 'pregunta_1', type: edge.answerType || 'noul', instructions: edge.question, criteria: edge.criteria || {}, sourcePaths: edge.sourcePaths || [], targetPaths: edge.targetPaths || [], threshold: edge.threshold, weight: edge.influence || 1, required: true, accept: edge.answerType === 'noul' ? ['true'] : Object.keys(edge.criteria || {}) }] }, edge.source, edge.target)
  flash('La relación antigua se conserva; puedes crear una versión con múltiples reglas.')
}
function connectNodes(connection) {
  const source = nodesById.value.get(connection.source)
  openPack('new-relation', source?.ruleSets?.[0] || graph.ruleSets[0] || defaultRuleSet(), connection.source, connection.target)
}
async function evaluateEdge(edge, refresh = true, cache = null) {
  const source = nodesById.value.get(edge.source)
  const target = nodesById.value.get(edge.target)
  if (!source || !target) throw new Error('No se encontraron los dos nodos.')
  isEvaluating.value = true
  const onProgress = (progress) => { modelMessage.value = `Laya · ${typeof progress === 'string' ? progress : progress?.stage || progress?.phase || 'evaluando'}` }
  try {
    let result
    if (edge.answerType === 'bundle') {
      result = await evaluateRuleSet(source, target, { rules: edge.rules, passThreshold: edge.threshold, mode: edge.mode, weight: edge.influence }, onProgress, cache)
      await ruleApi.saveResult(edge.id.slice(9), result)
    } else {
      result = await evaluateQuestion(source, target, edge, onProgress, cache)
      await api.saveDecision(edge.id.slice(9), result)
    }
    if (refresh) { await reloadGraph(); selectEdge(edge.id) }
    modelMessage.value = 'Evaluación guardada, pendiente de revisión'
    return result
  } finally { isEvaluating.value = false }
}
async function evaluateSelected() {
  try { if (selectedEdge.value) await evaluateEdge(selectedEdge.value) }
  catch (cause) { error.value = `Laya: ${cause.message}` }
}
async function evaluateMultiple(ids) {
  stopBatch.value = false
  isBatchRunning.value = true
  batchProgress.done = 0
  batchProgress.total = ids.length
  const cache = new Map()
  for (const id of ids) {
    if (stopBatch.value) break
    const edge = graph.edges.find((item) => item.id === `question:${id}`)
    if (edge) try { await evaluateEdge(edge, false, cache) } catch (cause) { error.value = cause.message }
    batchProgress.done += 1
  }
  await reloadGraph()
  isBatchRunning.value = false
  flash(`Evaluadas ${batchProgress.done} de ${batchProgress.total} relaciones.`)
}
async function cascadeFromNode() {
  if (!selectedNodeId.value) return
  const origin = selectedNodeId.value
  const pending = [{ id: origin, depth: 0 }]
  const visited = new Set()
  const cache = new Map()
  stopBatch.value = false
  isBatchRunning.value = true
  batchProgress.done = 0
  batchProgress.total = 40
  let passed = 0
  let failed = 0
  try {
    while (pending.length && batchProgress.done < 40 && !stopBatch.value) {
      const current = pending.shift()
      if (current.depth >= 3) continue
      const source = nodesById.value.get(current.id)
      if (!source?.ruleSets?.length) continue
      const observations = graph.edges.filter((edge) => edge.kind === 'observation' &&
        (edge.source === current.id || edge.target === current.id))
        .map((edge) => edge.source === current.id ? edge.target : edge.source)
      const existingChildren = graph.edges.filter((edge) => edge.kind === 'question' && edge.source === current.id)
        .map((edge) => edge.target)
      const targets = [...new Set([...observations, ...existingChildren])]
        .filter((id) => id !== current.id && nodesById.value.has(id))
      if (!targets.length && source.kind === 'custom') {
        targets.push(...articles.value.slice(0, 20).map((article) => article.id))
      }
      for (const pack of source.ruleSets) {
        for (const target of targets.slice(0, 30)) {
          if (stopBatch.value || batchProgress.done >= 40) break
          const key = `${current.id}:${target}:${pack.id}`
          if (visited.has(key)) continue
          visited.add(key)
          try {
            const existing = graph.edges.find((edge) => edge.kind === 'question' &&
              edge.source === current.id && edge.target === target && edge.ruleSetId === pack.id)
            const identifier = existing?.id.slice(9) || (await ruleApi.createRelation({
              ...rulePackPayload(pack), ruleSetId: pack.id, source: current.id, target,
            })).id
            const edge = existing || {
              id: `question:${identifier}`, source: current.id, target, answerType: 'bundle',
              rules: pack.rules, threshold: pack.passThreshold, influence: pack.weight,
              mode: pack.mode, ruleSetId: pack.id,
            }
            const result = await evaluateEdge(edge, false, cache)
            batchProgress.done += 1
            if (result.decision === 'supported') {
              passed += 1
              pending.push({ id: target, depth: current.depth + 1 })
            } else failed += 1
          } catch (cause) {
            failed += 1
            error.value = `Una relación no pudo evaluarse: ${cause.message}`
          }
        }
      }
    }
    await reloadGraph()
    flash(batchProgress.done
      ? `Cadena: ${passed} enlaces pasaron, ${failed} bloqueados o inciertos. La propagación se detuvo en los que no pasaron.`
      : 'Asigna primero una plantilla a este nodo. La cadena se forma con sus temas, menciones y enlaces existentes.')
  } finally { isBatchRunning.value = false }
}

async function review(edge, accepted) {
  try { await api.review(edge.id.slice(9), accepted); await reloadGraph(); selectEdge(edge.id) }
  catch (cause) { error.value = cause.message }
}
async function deleteEdge(edge) {
  if (!confirm('¿Eliminar esta relación? Los datos de las noticias no se borrarán.')) return
  try { await api.deleteQuestion(edge.id.slice(9)); deselect(); await reloadGraph() }
  catch (cause) { error.value = cause.message }
}
async function detachPack(node, pack) {
  if (!confirm(`¿Quitar «${pack.name}» de este nodo? Las relaciones ya creadas se conservan.`)) return
  try { await ruleApi.detach(node.id, pack.id); await reloadGraph(); await selectNode(node.id); inspectorTab.value = 'rules' }
  catch (cause) { error.value = cause.message }
}
function openNode(node = null) {
  editingNode.value = node?.kind === 'custom' ? node.id : ''
  nodeDraft.label = node?.label || ''
  nodeDraft.description = node?.description || ''
  nodeDraft.jsonText = JSON.stringify(node?.document || { role: 'Harinero', sector: 'Producción de harina', interests: ['trigo', 'electricidad', 'transporte'], location: 'Ecuador' }, null, 2)
  nodeDraft.pathsText = pathsToText(node?.projectionPaths || ['profile.role', 'profile.sector', 'profile.interests', 'profile.location'])
  modal.value = 'node'
}
async function saveNode() {
  try {
    const document = JSON.parse(nodeDraft.jsonText)
    if (!document || typeof document !== 'object' || Array.isArray(document)) throw new Error('El JSON del nodo debe ser un objeto.')
    const payload = { label: nodeDraft.label, description: nodeDraft.description, document, projectionPaths: pathsFromText(nodeDraft.pathsText) }
    const result = editingNode.value ? await api.updateNode(editingNode.value, payload) : await api.createNode(payload)
    modal.value = ''
    await reloadGraph()
    await selectNode(result.id)
    flash('Nodo guardado.')
  } catch (cause) { error.value = cause.message }
}
async function deleteNode(node) {
  if (!confirm('¿Borrar el nodo libre y sus relaciones?')) return
  try { await api.deleteNode(node.id); deselect(); await reloadGraph() }
  catch (cause) { error.value = cause.message }
}
async function saveNodePaths() {
  if (!selectedNode.value || !nodePaths.value.length) return
  try { await api.updateProjection(selectedNodeId.value, nodePaths.value); await reloadGraph(); flash('Campos de entrada guardados.') }
  catch (cause) { error.value = cause.message }
}
async function moveNodes(event) {
  const moved = event.nodes?.length ? event.nodes : event.node ? [event.node] : []
  if (view.value === 'focus') { for (const node of moved) localFocusPositions[node.id] = { ...node.position }; return }
  try { await api.savePositions(moved.map((node) => ({ id: node.id, ...node.position }))) }
  catch (cause) { error.value = cause.message }
}
async function fitCanvas() { await nextTick(); fitView({ padding: .26, maxZoom: .95, duration: 300 }) }
async function copyCurrentJSON() {
  try { await navigator.clipboard.writeText(JSON.stringify(selectedDocument.value, null, 2)); flash('JSON copiado.') }
  catch { error.value = 'No se pudo copiar al portapapeles.' }
}
watch([modalSource, modalTarget, modal, relationBatch, targetKind], async ([source, target, current]) => {
  if (current !== 'pack') return
  const actualTarget = relationBatch.value ? candidateTargets.value[0]?.id : target
  const [sourceData, targetData] = await Promise.all([
    source ? api.nodeData(source).catch(() => ({})) : {},
    actualTarget ? api.nodeData(actualTarget).catch(() => ({})) : {},
  ])
  if (modal.value === 'pack' && modalSource.value === source) {
    modalSourceDocument.value = sourceData
    modalTargetDocument.value = targetData
  }
})
function onNodeClick({ node }) { selectNode(node.id) }
function onEdgeClick({ edge }) { selectEdge(edge.id) }
onMounted(async () => { await reloadGraph(); await fitCanvas(); connectEvents() })
onUnmounted(() => { clearTimeout(reconnectTimer); clearTimeout(refreshTimer); if (socket) { socket.onclose = null; socket.close() } })
</script>

<template>
  <div class="app-shell">
    <nav class="side-nav" aria-label="Navegación principal">
      <div class="brand-symbol"><Network :size="20" /></div>
      <a class="nav-link active" href="/results" title="Grafo OSINT"><GitBranch :size="20" /></a>
      <a class="nav-link" href="/" title="Cola de noticias"><Layers3 :size="20" /></a>
      <a class="nav-link" href="/import" title="Importar HTML"><FileJson2 :size="20" /></a>
      <div class="flex-1" /><a class="nav-link" href="/docs" title="API"><Settings2 :size="19" /></a>
    </nav>
    <div class="workspace">
      <header class="header">
        <div class="min-w-0"><div class="eyebrow">NEWS NORMALIZER / INVESTIGACIÓN</div><div class="header-title">Grafo de <span class="text-[#a5b4ff]">relaciones</span></div><div class="header-subtitle">Las menciones y temas compartidos se conectan automáticamente · usa Laya para comprobar hipótesis</div></div>
        <div class="flex items-center gap-2 shrink-0"><span class="status-chip hidden xl:flex"><span class="green-dot" />{{ connected ? 'En vivo' : 'Sin conexión' }}</span><button class="header-button" @click="reloadGraph"><RefreshCcw :size="14" :class="{ 'animate-spin': isLoading }" /> Actualizar</button><button class="header-button" @click="openNode()"><Plus :size="14" /> Nodo libre</button><button class="primary-button" @click="openPack('new-relation', selectedNode?.ruleSets?.[0] || graph.ruleSets[0] || defaultRuleSet())"><Link2 :size="14" /> Conectar nodos</button></div>
      </header>
      <main class="main-area">
        <aside class="left-panel">
          <div class="panel-top !pb-3"><div class="sidebar-tabs"><button :class="{ active: sidebarTab === 'explore' }" @click="sidebarTab = 'explore'"><Search :size="14" /> Explorar</button><button :class="{ active: sidebarTab === 'bank' }" @click="sidebarTab = 'bank'"><BookOpen :size="14" /> Banco</button></div></div>
          <template v-if="sidebarTab === 'explore'">
            <div class="panel-top !pt-3"><div class="flex justify-between"><span class="panel-title">Noticias y nodos</span><span class="small-muted">{{ graph.nodes.length }} totales</span></div><div class="relative mt-3"><Search :size="15" class="absolute top-3 left-3 text-[#7589aa]" /><input v-model="search" class="input-dark !pl-9" placeholder="Buscar noticia o medio" /></div><div class="section-heading">Capas visibles</div><div class="flex flex-wrap gap-1.5"><button v-for="item in [{ id: 'article', label: 'Noticias' }, { id: 'topic', label: 'Topics NLP' }, { id: 'entity', label: 'Entidades' }, { id: 'custom', label: 'Mis nodos' }]" :key="item.id" class="filter-pill" :class="{ enabled: visibleTypes[item.id] }" @click="visibleTypes[item.id] = !visibleTypes[item.id]">{{ item.label }}</button></div><div class="section-heading">Conexiones</div><div class="flex gap-1.5 flex-wrap"><button v-for="item in [{ id: 'question', label: 'Preguntas' }, { id: 'observation', label: 'Menciones' }, { id: 'overlap', label: 'Compartidos' }]" :key="item.id" class="filter-pill" :class="{ enabled: visibleEdges[item.id] }" @click="visibleEdges[item.id] = !visibleEdges[item.id]">{{ item.label }}</button></div><button class="secondary-button w-full mt-3" @click="sidebarTab = 'bank'"><BookOpen :size="14" /> Banco de preguntas ({{ graph.ruleSets.length }})</button></div>
            <div class="news-list"><div class="eyebrow px-3 pt-3 pb-2">NODOS PERSONALES</div><button v-for="node in personalNodes" :key="node.id" class="news-item" :class="{ active: selectedNodeId === node.id }" @click="selectNode(node.id)"><div class="news-heading">{{ node.label }}</div><div class="news-meta">{{ node.ruleSets?.length || 0 }} plantillas · {{ node.description?.slice(0, 75) }}</div></button><div class="eyebrow px-3 pt-4 pb-2">NOTICIAS · {{ filteredArticles.length }}</div><button v-for="article in filteredArticles" :key="article.id" class="news-item" :class="{ active: selectedNodeId === article.id }" @click="selectArticle(article.id)"><div class="news-index">{{ article.publisher }}</div><div class="news-heading">{{ article.label }}</div><div class="news-meta">{{ (article.date || '').slice(0, 10) }} · {{ article.sources?.join(' + ') }}</div></button></div>
          </template>
          <template v-else>
            <div class="panel-top !pt-3"><div class="flex justify-between items-center"><span class="panel-title">Banco de preguntas</span><button class="secondary-button !py-1.5" @click="addNewBank"><Plus :size="14" /> Crear</button></div><p class="small-muted mt-3 leading-5">Arrastra una plantilla sobre un nodo del canvas o selecciónalo y pulsa «Añadir».</p></div>
            <div class="panel-top !pt-1"><div class="relative"><Search :size="15" class="absolute top-3 left-3 text-[#7589aa]" /><input v-model="bankQuery" class="input-dark !pl-9" placeholder="Buscar: política, derecha, Nvidia…" /></div><div class="flex flex-wrap gap-1.5 mt-3"><button v-for="category in bankCategories" :key="category" class="filter-pill" :class="{ enabled: bankCategory === category }" @click="bankCategory = category">{{ category }}</button></div><div class="section-heading">Circuitos de clasificación</div><div class="flex flex-wrap gap-1.5"><button class="secondary-button !py-1.5" @click="createPresetFlow('politica')">Política → 5 salidas</button><button class="secondary-button !py-1.5" @click="createPresetFlow('nvidia')">NVIDIA → 5 salidas</button><button class="secondary-button !py-1.5" @click="createPresetFlow('paises')">Países → 4 salidas</button></div><p class="small-muted mt-2">Se crea un procesador con preguntas y destinos sin preguntas. Laya evalúa al pulsar Ejecutar.</p></div>
            <div class="news-list space-y-2"><div v-for="group in groupedBanks" :key="group.category"><div class="eyebrow px-3 py-3">{{ group.category }} · {{ group.items.length }}</div><div v-for="pack in group.items" :key="pack.id" class="bank-card" draggable="true" @dragstart="dragBank($event, pack)"><div class="eyebrow flex gap-2 items-center"><ListChecks :size="13" /> {{ pack.category }} · {{ pack.rules.length }} preguntas</div><div class="news-heading mt-2">{{ pack.name }}</div><div class="small-muted mt-2 leading-5">{{ pack.description }}</div><div class="flex flex-wrap gap-1 mt-2"><span v-for="tag in (pack.tags || []).slice(0, 6)" :key="tag" class="source-chip rule-chip">#{{ tag }}</span></div><label class="flex gap-2 items-center text-xs mt-3"><input type="checkbox" :checked="pack.autoAssignArticles" @change="setDefaultBank(pack, $event.target.checked)" /> Predeterminada en noticias</label><div class="flex gap-2 mt-3"><button class="secondary-button !py-1.5" @click="bankClick(pack)">{{ selectedNode ? 'Añadir al nodo' : 'Crear unión' }}</button><button class="secondary-button !py-1.5" @click="openPack('bank-edit', pack)">Editar</button></div></div></div></div>
          </template>
          <div class="sidebar-footer"><span class="green-dot" /> SQLite local · Laya WASM · original intacto</div>
        </aside>
        <section class="canvas-pane" aria-label="Grafo visual de noticias">
          <div class="canvas-toolbar"><div class="flex flex-wrap items-center gap-2"><span class="stat-tag"><strong>{{ graph.counts.articles || 0 }}</strong> noticias</span><span class="stat-tag"><strong>{{ graph.counts.questions || 0 }}</strong> preguntas</span><span class="stat-tag"><strong>{{ graph.edges.filter((edge) => edge.kind === 'observation').length }}</strong> menciones</span><span class="stat-tag"><strong>{{ flowEdges.length }}</strong> líneas visibles</span><span class="stat-tag"><strong>{{ focusedNodeIds.length }}</strong> visibles</span></div><div class="flex gap-2"><div class="segmented"><button :class="{ active: view === 'focus' }" @click="view = 'focus'; fitCanvas()">Enfoque</button><button :class="{ active: view === 'all' }" @click="view = 'all'; fitCanvas()">Todos</button></div><button class="header-button" @click="fitCanvas"><Maximize :size="14" /> Encajar</button></div></div>
          <VueFlow id="osint-graph-v11" :nodes="flowNodes" :edges="flowEdges" :min-zoom=".2" :max-zoom="2.5" :nodes-draggable="true" :nodes-connectable="true" @connect="connectNodes" @node-click="onNodeClick" @edge-click="onEdgeClick" @pane-click="deselect" @node-drag-stop="moveNodes"><template #node-osint="props"><GraphNode :data="props.data" :selected="props.selected" @drop-rule-set="(id) => attachBank(props.id, id)" /></template><Background variant="dots" :gap="25" :size="1" color="#29364c" /><Controls position="bottom-left" :show-interactive="false" /><MiniMap v-if="view === 'all'" position="bottom-right" :node-color="(node) => ({ article: '#7194ff', topic: '#a688e6', entity: '#52c4ac', custom: '#e4ad67' })[node.data?.kind]" mask-color="rgba(7,12,21,.78)" /></VueFlow>
          <div class="canvas-hint"><span class="dot-legend positive" /> Relación que pasa <span class="dot-legend negative" /> No pasa <span class="dot-legend unknown" /> Pendiente <span class="hidden xl:inline">· Arrastra una plantilla del banco al nodo · Conecta puntos para crear una unión</span></div>
        </section>
        <aside class="right-panel">
          <div class="panel-top"><div class="eyebrow">INSPECTOR · {{ selectedEdge ? 'UNIÓN' : selectedNode ? 'NODO' : 'INICIO' }}</div><div class="panel-title mt-1">{{ selectedEdge ? 'Preguntas y evidencia' : selectedNode ? 'Información y relaciones' : 'Selecciona algo del grafo' }}</div></div>
          <div class="inspector-scroll" v-if="selectedNode">
            <div class="detail-hero"><div class="eyebrow">{{ selectedNode.kind }} · {{ selectedNode.sources?.join(' + ') }}</div><h3>{{ selectedNode.label }}</h3><p class="detail-description">{{ selectedNode.description || selectedNode.context?.slice(0, 180) }}</p></div>
            <div class="inspector-tabs"><button v-for="tab in [{ id: 'summary', label: 'Resumen' }, { id: 'rules', label: 'Preguntas' }, { id: 'fields', label: 'Claves' }, { id: 'relations', label: 'Uniones' }, { id: 'json', label: 'JSON' }]" :key="tab.id" :class="{ active: inspectorTab === tab.id }" @click="inspectorTab = tab.id">{{ tab.label }}</button></div>
            <template v-if="inspectorTab === 'summary'"><div v-if="selectedNode.flowRole === 'processor'" class="detail-card"><div class="eyebrow">PROCESADOR · {{ selectedNode.flow.category }}</div><div class="news-heading mt-2">Plantilla: {{ graph.ruleSets.find((pack) => pack.id === selectedNode.flow.ruleSetId)?.name }}</div><div class="small-muted mt-2">Los artículos se evalúan en Brave mediante Laya WASM. Solo las respuestas que superan las condiciones llegan a las salidas. Los resultados quedan en SQLite.</div><label class="form-label">Noticias a procesar</label><input type="number" min="1" max="100" v-model.number="flowLimit" class="input-dark" /><button class="primary-button w-full mt-3" :disabled="isBatchRunning" @click="evaluateFlowProcessor"><Play :size="14" /> Evaluar noticias por este circuito</button></div><div v-if="selectedNode.flowRole === 'terminal'" class="detail-card"><div class="eyebrow">DESTINO VISUAL · SIN PREGUNTAS</div><div class="metric-big">{{ terminalMatches.length }}</div><div class="small-muted">Noticias que llegaron tras superar reglas y umbral</div><button v-for="entry in terminalArticles" :key="entry.articleId" class="news-item" @click="selectArticle(entry.articleId)"><div class="news-heading">{{ entry.node.label }}</div><div class="news-meta">{{ percent(entry.probability) }} · {{ entry.node.publisher }}</div></button></div><div class="detail-card"><div class="eyebrow">TUS CAPAS DE DATOS</div><div class="detail-value mt-2">{{ selectedNode.sources?.join(' y ') || 'Objeto personalizado / NLP' }}</div><div class="small-muted mt-2">{{ selectedNode.ruleSets?.length || 0 }} plantillas asignadas · {{ relevantEdges.length }} relaciones registradas</div></div><div class="section-heading">Siguiente acción</div><button v-if="selectedNode.flowRole !== 'terminal'" class="primary-button w-full" @click="inspectorTab = 'rules'"><ListChecks :size="15" /> Configurar preguntas del nodo</button><button v-if="selectedNode.flowRole !== 'terminal'" class="secondary-button w-full mt-2" @click="openPack('new-relation', selectedNode.ruleSets?.[0] || graph.ruleSets[0] || defaultRuleSet(), selectedNode.id)"><Link2 :size="14" /> Crear relación</button><button v-if="selectedNode.flowRole !== 'terminal'" class="secondary-button w-full mt-2" @click="cascadeFromNode"><Play :size="14" /> Evaluar y propagar a vecinos</button><button v-if="selectedNode.kind === 'custom'" class="secondary-button w-full mt-2" @click="openNode(selectedNode)"><Settings2 :size="14" /> Editar mi nodo</button></template>
            <template v-if="inspectorTab === 'rules'"><div class="flex justify-between items-center"><div class="section-heading !my-3">Preguntas asignadas</div><button class="secondary-button !py-1.5" @click="sidebarTab = 'bank'"><Plus :size="13" /> Banco</button></div><div v-if="selectedNode.flowRole === 'terminal'" class="tip-box">Este destino es visual: no evalúa preguntas. Solo recibe noticias que han superado el procesador anterior.</div><div v-if="!selectedNode.ruleSets?.length && selectedNode.flowRole !== 'terminal'" class="tip-box">Este nodo todavía no tiene preguntas. Abre «Banco», arrastra una plantilla aquí o pulsa «Añadir al nodo».</div><div v-for="pack in selectedNode.ruleSets" :key="pack.id" class="detail-card"><div class="flex justify-between items-start gap-2"><div><div class="news-heading">{{ pack.name }}</div><div class="small-muted mt-1">{{ pack.rules.length }} preguntas · {{ pack.mode }} · paso {{ percent(pack.passThreshold) }} {{ pack.autoAssigned ? '· Predeterminada' : '' }}</div></div><button v-if="!pack.autoAssigned" class="icon-action" @click="detachPack(selectedNode, pack)"><Trash2 :size="14" /></button></div><div class="mt-2 space-y-1"><div v-for="rule in pack.rules" :key="rule.id" class="rule-mini"><span>{{ rule.type }}</span>{{ rule.instructions.slice(0, 86) }}</div></div><div class="flex gap-2 mt-3"><button class="secondary-button !py-1.5" @click="openPack('attached-edit', pack, selectedNode.id)">Editar preguntas</button><button class="primary-button !py-1.5" @click="openPack('new-relation', pack, selectedNode.id)">Usar en unión</button></div></div><button class="secondary-button w-full mt-3" @click="addNewBank"><Plus :size="14" /> Crear nueva plantilla</button></template>
            <template v-if="inspectorTab === 'fields'"><div class="section-heading">Campos predeterminados del nodo</div><p class="small-muted leading-5 mb-2">Marca qué claves del JSON se usarán al crear preguntas nuevas. Cada pregunta también puede tener sus propias claves.</p><FieldPicker v-model="nodePaths" :document="selectedDocument || {}" label="Datos de entrada" /><button class="primary-button w-full mt-3" @click="saveNodePaths"><Check :size="15" /> Guardar campos</button><div class="section-heading">Vista previa</div><div v-for="path in nodePaths.slice(0, 8)" :key="path" class="detail-card"><div class="small-muted">{{ path }}</div><div class="text-xs mt-1 break-words">{{ pathPreview(selectedDocument || {}, path) }}</div></div></template>
            <template v-if="inspectorTab === 'relations'"><div class="section-heading">Conexiones de este nodo</div><div v-if="!relevantEdges.length" class="tip-box">No hay conexiones observadas ni preguntas para este nodo. Revisa sus topics NLP o crea una pregunta.</div><button v-for="edge in relevantEdges" :key="edge.id" class="news-item !border-[#293a52]" @click="selectEdge(edge.id)"><div class="news-heading">{{ nodesById.get(edge.source === selectedNode.id ? edge.target : edge.source)?.label }}</div><div class="news-meta">{{ edge.kind === 'question' ? percent(edge.score) + ' · ' + edge.status : edge.kind === 'overlap' ? `Tema compartido: ${(edge.topics || []).join(', ')}` : `Mención NLP · ${edge.articleSources?.join(' + ') || 'artículo'}` }} <ChevronRight :size="12" /></div></button></template>
            <template v-if="inspectorTab === 'json'"><button class="secondary-button" @click="copyCurrentJSON"><Copy :size="14" /> Copiar documento</button><pre class="json-view mt-3">{{ JSON.stringify(selectedDocument, null, 2) }}</pre></template>
          </div>
          <div class="inspector-scroll" v-else-if="selectedEdge">
            <div class="detail-hero"><div class="eyebrow">{{ selectedEdge.kind === 'question' ? 'PREGUNTAS ENTRE NODOS' : 'CONEXIÓN AUTOMÁTICA' }}</div><h3>{{ nodesById.get(selectedEdge.source)?.label }}</h3><p class="detail-description">↓ {{ nodesById.get(selectedEdge.target)?.label }}</p></div>
            <template v-if="selectedEdge.kind === 'question'"><div class="grid grid-cols-2 gap-2 mt-3"><div class="detail-card"><div class="eyebrow">Puntuación de paso</div><div class="metric-big">{{ percent(selectedEdge.score) }}</div></div><div class="detail-card"><div class="eyebrow">Peso de unión</div><div class="metric-big">×{{ selectedEdge.influence }}</div></div></div><div class="detail-card"><div class="eyebrow">ESTADO</div><div class="news-heading mt-1">{{ selectedEdge.status }}</div><div class="small-muted mt-1">Umbral conjunto {{ percent(selectedEdge.threshold) }} · {{ selectedEdge.mode || selectedEdge.answerType }}</div></div><div class="section-heading">{{ selectedEdge.rules?.length ? 'Resultados por pregunta' : 'Pregunta original' }}</div><template v-if="selectedEdge.rules?.length"><div v-for="rule in selectedEdge.rules" :key="rule.id" class="detail-card"><div class="flex justify-between items-start"><span class="eyebrow">{{ rule.id }} · {{ rule.type }} {{ rule.required ? '· OBLIGATORIA' : '' }}</span><span class="small-muted">Peso ×{{ rule.weight }}</span></div><div class="detail-value mt-2">{{ rule.instructions }}</div><div v-if="selectedEdge.ruleResults?.find((item) => item.id === rule.id)" class="rule-outcome"><strong>{{ percent(selectedEdge.ruleResults.find((item) => item.id === rule.id)?.score) }}</strong> · {{ selectedEdge.ruleResults.find((item) => item.id === rule.id)?.label || 'Sin respuesta' }} · {{ selectedEdge.ruleResults.find((item) => item.id === rule.id)?.pass ? 'Pasa' : 'No pasa' }}</div></div></template><div v-else class="detail-card">{{ selectedEdge.question }}</div><button class="primary-button w-full mt-3" :disabled="isEvaluating" @click="evaluateSelected"><Play :size="14" /> {{ isEvaluating ? 'Evaluando…' : 'Evaluar con Laya' }}</button><button class="secondary-button w-full mt-2" @click="editEdge(selectedEdge)"><Settings2 :size="14" /> Editar preguntas de esta unión</button><div class="flex gap-2 mt-2"><button class="secondary-button flex-1" @click="review(selectedEdge, true)">Aceptar</button><button class="secondary-button flex-1" @click="review(selectedEdge, false)">Rechazar</button></div><details class="mt-3"><summary class="section-heading cursor-pointer">Evidencia y respuesta original</summary><pre class="json-view">{{ selectedEdge.evidence }}</pre><pre class="json-view mt-2">{{ JSON.stringify(selectedEdge.modelAnswer, null, 2) }}</pre></details><button class="secondary-button danger-button w-full mt-3" @click="deleteEdge(selectedEdge)"><Trash2 :size="14" /> Borrar unión</button></template>
            <template v-else-if="selectedEdge.kind === 'route'"><div class="detail-card mt-3"><div class="eyebrow">RUTA DE CLASIFICACIÓN</div><div class="news-heading mt-2">Cuando {{ selectedEdge.ruleId }} = {{ selectedEdge.matchValue }}</div><div class="metric-big">{{ selectedEdge.count || 0 }} noticias</div><p class="small-muted">La salida solo reúne noticias que superaron el umbral y las condiciones obligatorias.</p></div><button v-for="entry in selectedEdge.matches || []" :key="entry.articleId" class="news-item" @click="selectArticle(entry.articleId)">{{ nodesById.get(entry.articleId)?.label }} · {{ percent(entry.probability) }}</button></template><template v-else><div class="detail-card mt-3">Relación encontrada en los JSON: {{ selectedEdge.label }}. {{ selectedEdge.topics?.join(', ') }}</div><button v-if="selectedEdge.kind === 'observation' || selectedEdge.kind === 'overlap'" class="primary-button w-full mt-3" @click="openPack('new-relation', graph.ruleSets[0] || defaultRuleSet(), selectedEdge.source, selectedEdge.target)">Transformar en preguntas</button></template>
          </div>
          <div v-else class="inspector-scroll"><div class="detail-hero"><div class="eyebrow">EMPIEZA POR AQUÍ</div><h3>Investiga con preguntas</h3><p class="detail-description">Selecciona una noticia a la izquierda o un nodo del canvas. El panel mostrará sus datos, preguntas y conexiones.</p></div><div class="section-heading">Tres acciones</div><div class="step-card">1. Selecciona nodo A.</div><div class="step-card">2. Arrastra una plantilla del banco y ajusta sus preguntas.</div><div class="step-card">3. Las menciones aparecen solas. Conecta A → B solo para comprobar hipótesis con Laya.</div></div>
        </aside>
      </main>
      <footer class="bottom-status"><span>Las puntuaciones del modelo indican apoyo a una hipótesis; no confirman hechos políticos o causales.</span><span>{{ isBatchRunning ? `En proceso: ${batchProgress.done}/${batchProgress.total}` : modelMessage }}</span></footer>
    </div>
    <div v-if="modal === 'pack'" class="modal-backdrop" @click.self="modal = ''"><div class="pack-modal"><div v-if="['new-relation','relation-edit'].includes(packAction)" class="modal-flow-controls"><div class="eyebrow">CONSTRUIR RELACIÓN · A → B</div><div class="grid md:grid-cols-2 gap-3 mt-2"><div><label class="form-label">Nodo A / origen</label><select v-model="modalSource" class="input-dark" ><option value="">Selecciona origen</option><option v-for="node in graph.nodes" :key="node.id" :value="node.id">{{ node.label }}</option></select></div><div v-if="!relationBatch"><label class="form-label">Nodo B / destino</label><select v-model="modalTarget" class="input-dark" ><option value="">Selecciona destino</option><option v-for="node in graph.nodes.filter((item) => item.id !== modalSource)" :key="node.id" :value="node.id">{{ node.label }}</option></select></div><div v-else><label class="form-label">Destinos del lote</label><select v-model="targetKind" class="input-dark"><option value="article">Noticias</option><option value="topic">Topics</option><option value="entity">Entidades</option><option value="custom">Nodos propios</option><option value="all">Todos</option></select><div class="small-muted mt-1">Hasta {{ candidateTargets.length }} relaciones, secuenciales.</div></div></div><div v-if="packAction !== 'relation-edit'" class="flex gap-5 items-center mt-3 flex-wrap"><label class="flex items-center gap-2 text-xs"><input v-model="relationBatch" type="checkbox" /> Cruzar contra un conjunto</label><label v-if="relationBatch" class="flex items-center gap-2 text-xs"><input v-model="autoEvaluate" type="checkbox" /> Evaluar después de crear</label></div></div><RuleSetEditor :key="`${packAction}:${packId}:${editingRelationId}`" :initial="packDraft" :source-document="modalSourceDocument" :target-document="modalTargetDocument" :title="packAction === 'relation-edit' ? 'Editar preguntas de la unión' : packAction === 'attached-edit' ? 'Preguntas de este nodo' : 'Editor de preguntas'" @cancel="modal = ''" @save="savePack" /></div></div>
    <div v-if="modal === 'node'" class="modal-backdrop" @click.self="modal = ''"><div class="node-modal"><div class="flex justify-between"><h2 class="text-lg font-bold">{{ editingNode ? 'Editar nodo personal' : 'Crear nodo personal' }}</h2><button class="icon-action" @click="modal = ''"><X :size="17" /></button></div><label class="form-label">Nombre</label><input v-model="nodeDraft.label" class="input-dark" /><label class="form-label">Descripción</label><input v-model="nodeDraft.description" class="input-dark" /><label class="form-label">Documento JSON</label><textarea v-model="nodeDraft.jsonText" class="input-dark min-h-44 font-mono text-xs" /><label class="form-label">Campos por defecto</label><textarea v-model="nodeDraft.pathsText" class="input-dark min-h-20 font-mono text-xs" /><div class="flex justify-end gap-2 mt-4"><button class="secondary-button" @click="modal = ''">Cancelar</button><button class="primary-button" @click="saveNode">Guardar</button></div><button v-if="editingNode" class="secondary-button danger-button mt-3" @click="deleteNode(selectedNode)">Eliminar nodo</button></div></div>
    <div v-if="isBatchRunning" class="batch-progress"><LoaderCircle :size="16" class="animate-spin" /> Evaluando {{ batchProgress.done }}/{{ batchProgress.total }} <button class="secondary-button !py-1.5" @click="stopBatch = true">Detener al finalizar actual</button></div>
    <div v-if="error" class="error-box fixed bottom-12 right-5 z-50 max-w-md flex gap-3"><span>{{ error }}</span><button @click="error = ''"><X :size="14" /></button></div>
    <div v-if="notice" class="notice" @click="notice = ''">{{ notice }} · cerrar</div>
  </div>
</template>
