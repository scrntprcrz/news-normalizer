import test from 'node:test'
import assert from 'node:assert/strict'
import { focusNeighborhood, visibleGraphEdges } from '../src/lib/graphView.js'

const articleA = { id: 'article:a', kind: 'article', label: 'Estado de excepción A', publisher: 'Diario A' }
const articleB = { id: 'article:b', kind: 'article', label: 'Estado de excepción B', publisher: 'Diario B' }
const topic = { id: 'topic:estado', kind: 'topic', label: 'Estado de excepción' }
const unrelated = { id: 'article:other', kind: 'article', label: 'Deportes' }
const nodes = [articleA, articleB, topic, unrelated]
const edges = [
  { id: 'observation:a', source: articleA.id, target: topic.id, kind: 'observation' },
  { id: 'observation:b', source: articleB.id, target: topic.id, kind: 'observation' },
  { id: 'overlap:a:b', source: articleA.id, target: articleB.id, kind: 'overlap' },
]
const visibility = { article: true, topic: true, entity: true, custom: true }
const enabled = { observation: true, overlap: true, question: true }

test('La noticia muestra tema y otra noticia que lo comparte', () => {
  const ids = focusNeighborhood({ nodes, edges, anchor: articleA.id, visibility })
  assert.deepEqual(new Set(ids), new Set([articleA.id, articleB.id, topic.id]))
  assert.equal(visibleGraphEdges({ edges, nodeIds: new Set(ids), visibility: enabled }).length, 3)
})

test('Desde el topic se muestran las noticias asociadas', () => {
  const ids = focusNeighborhood({ nodes, edges, anchor: topic.id, visibility })
  assert.deepEqual(new Set(ids), new Set([topic.id, articleA.id, articleB.id]))
})

test('La vista no inventa conexiones ni rellena con noticias independientes', () => {
  const ids = focusNeighborhood({ nodes, edges: [], anchor: topic.id, visibility })
  assert.deepEqual(ids, [topic.id])
})

test('Los filtros solo ocultan las líneas, no eliminan las relaciones persistidas', () => {
  const shown = visibleGraphEdges({ edges, nodeIds: new Set(nodes.map((node) => node.id)),
    visibility: { observation: false, overlap: true, question: true } })
  assert.deepEqual(shown.map((edge) => edge.id), ['overlap:a:b'])
})

test('Las preguntas no desplazan todos los topics de una noticia', () => {
  const manyQuestions = Array.from({ length: 9 }, (_, index) => ({
    id: `question:${index}`, source: articleA.id, target: `custom:${index}`, kind: 'question',
  }))
  const extras = Array.from({ length: 9 }, (_, index) => ({ id: `custom:${index}`, kind: 'custom', label: `Pregunta ${index}` }))
  const ids = focusNeighborhood({ nodes: [...nodes, ...extras], edges: [...edges, ...manyQuestions],
    anchor: articleA.id, visibility, limit: 8 })
  assert.ok(ids.includes(topic.id))
  assert.ok(ids.includes(articleB.id))
})
