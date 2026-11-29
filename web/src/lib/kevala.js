import { api } from './api'
import { evidenceFromProjections, projectDocument } from './projection'

let enginePromise

export function loadLaya(onProgress) {
  if (!enginePromise) {
    enginePromise = import('kevala')
      .then(({ Kevala }) => Kevala.load({ model: 'laya', backend: 'wasm', onProgress }))
      .catch((error) => {
        enginePromise = null
        throw error
      })
  }
  return enginePromise
}

function normalizedProbability(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) throw new Error('Laya no devolvió una probabilidad válida.')
  return Math.min(1, Math.max(0, number))
}

export async function buildQuestionEvidence(source, target, question, documentCache = null) {
  const load = (id) => {
    if (!documentCache) return api.nodeData(id)
    if (!documentCache.has(id)) documentCache.set(id, api.nodeData(id))
    return documentCache.get(id)
  }
  const [sourceDocument, targetDocument] = await Promise.all([
    load(source.id), load(target.id),
  ])
  const sourcePaths = question.sourcePaths?.length ? question.sourcePaths : source.projectionPaths
  const targetPaths = question.targetPaths?.length ? question.targetPaths : target.projectionPaths
  const from = projectDocument(sourceDocument, sourcePaths, 3300)
  const to = projectDocument(targetDocument, targetPaths, 3300)
  if (!from.length) throw new Error(`Sin campos disponibles para A (${source.label}). Revisa sus rutas.`)
  if (!to.length) throw new Error(`Sin campos disponibles para B (${target.label}). Revisa sus rutas.`)
  return { evidence: evidenceFromProjections(source, target, from, to), from, to }
}

export async function evaluateQuestion(source, target, question, onProgress, documentCache = null) {
  const { evidence } = await buildQuestionEvidence(source, target, question, documentCache)
  const engine = await loadLaya(onProgress)
  const answerType = question.answerType || 'noul'
  const instructions = `${question.question} Contesta solo desde los campos proporcionados. Si no hay evidencia suficiente, evita asumir hechos externos.`
  const criteria = question.criteria && Object.keys(question.criteria).length ? question.criteria : undefined
  const result = await engine.decide(evidence, {
    relation: { type: answerType, instructions, ...(criteria ? { criteria } : {}) },
  })
  const answer = result.answers?.relation
  if (!answer) throw new Error('Laya no respondió a la pregunta.')
  if (answerType === 'noul') {
    const score = normalizedProbability(answer.noul)
    const threshold = question.threshold || 0.7
    const decision = score >= threshold ? 'supported' : 1 - score >= threshold ? 'not_supported' : 'uncertain'
    return { score, decision, chosenLabel: score >= 0.5 ? 'true' : 'false', probabilities: { true: score, false: 1 - score }, evidence, modelAnswer: answer }
  }
  if (answerType === 'choice') {
    const chosenLabel = String(answer.choice || '')
    const probabilities = answer.probabilities || {}
    if (!chosenLabel || probabilities[chosenLabel] === undefined) throw new Error('Laya no devolvió una opción con probabilidad.')
    const score = normalizedProbability(probabilities[chosenLabel])
    return { score, chosenLabel, probabilities, decision: score >= question.threshold ? 'classified' : 'uncertain', evidence, modelAnswer: answer }
  }
  const options = Array.isArray(criteria) ? criteria : Object.keys(criteria || {})
  if (options.length < 2) throw new Error('La escala necesita al menos dos niveles.')
  const ordinalScore = Number(answer.score)
  if (!Number.isFinite(ordinalScore)) throw new Error('Laya no devolvió un índice ordinal válido.')
  const probabilities = answer.probabilities || {}
  const chosenIndex = Math.min(options.length - 1, Math.max(0, Math.round(ordinalScore)))
  const chosenLabel = options[chosenIndex]
  const selectedProbability = normalizedProbability(probabilities[chosenLabel] ?? 0)
  return {
    score: selectedProbability,
    chosenLabel,
    probabilities,
    decision: selectedProbability >= question.threshold ? 'classified' : 'uncertain',
    evidence,
    modelAnswer: answer,
  }
}
