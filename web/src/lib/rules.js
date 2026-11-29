import get from 'lodash-es/get'
import { api } from './api'
import { buildQuestionEvidence, loadLaya } from './kevala'

export function copy(value) {
  return JSON.parse(JSON.stringify(value))
}

export function defaultRuleSet() {
  return {
    id: '', name: 'Nueva plantilla', description: '', category: 'Personalizadas', tags: [], autoAssignArticles: false, mode: 'weighted',
    passThreshold: 0.7, weight: 1,
    rules: [{ id: 'pregunta_1', type: 'noul', instructions: '¿B está relacionado con A según la evidencia?', criteria: {}, sourcePaths: [], targetPaths: [], threshold: 0.65, weight: 1, required: true, accept: ['true'] }],
  }
}

export function getAvailablePaths(document, prefix = '', depth = 0) {
  if (!document || typeof document !== 'object' || depth > 4) return []
  const paths = []
  for (const [key, value] of Object.entries(document)) {
    const path = prefix ? `${prefix}.${key}` : key
    if (Array.isArray(value)) {
      if (value.length) paths.push({ path, display: `${path} · ${value.length} elementos` })
      if (value[0] && typeof value[0] === 'object') {
        paths.push(...getAvailablePaths(value[0], `${path}[0]`, depth + 1))
      }
    } else if (value !== null && typeof value === 'object') {
      paths.push(...getAvailablePaths(value, path, depth + 1))
    } else if (value !== null && value !== '' && String(value).length < 18000) {
      paths.push({ path, display: `${path} · ${String(value).slice(0, 56)}` })
    }
  }
  return paths.slice(0, 180)
}

export function pathPreview(document, path) {
  const value = get(document, path)
  if (value === undefined || value === null) return 'Sin dato en este documento'
  return (typeof value === 'string' ? value : JSON.stringify(value)).slice(0, 430)
}

function scoreInRange(value) {
  const n = Number(value)
  return Number.isFinite(n) ? Math.max(0, Math.min(1, n)) : 0
}

export function substituteQuestion(instructions, source, target, from, to, documents) {
  const targetValues = to.map((entry) => entry.value).join(' | ').slice(0, 500)
  const replaced = instructions
    .replaceAll('$GET_KEY', targetValues)
    .replaceAll('$A', source.label)
    .replaceAll('$B', target.label)
  return replaced.replace(/\{\{(A|B)\.([^}]+)\}\}/g, (_, side, path) => {
    const value = get(side === 'A' ? documents.source : documents.target, path.trim())
    return value === undefined ? '[dato ausente]' : (typeof value === 'string' ? value : JSON.stringify(value)).slice(0, 400)
  })
}

export function ruleOutcome(rule, answer) {
  const options = Array.isArray(rule.criteria) ? rule.criteria : Object.keys(rule.criteria || {})
  if (rule.type === 'noul') {
    const truth = scoreInRange(answer.noul)
    const acceptFalse = rule.accept?.includes('false') && !rule.accept?.includes('true')
    const score = acceptFalse ? 1 - truth : truth
    return { score, pass: score >= rule.threshold, label: truth >= 0.5 ? 'true' : 'false', probabilities: { true: truth, false: 1 - truth } }
  }
  const probabilities = answer.probabilities || {}
  const label = rule.type === 'score' ? options[Math.min(options.length - 1, Math.max(0, Math.round(Number(answer.score) || 0)))] : String(answer.choice || '')
  const accepted = rule.accept?.length ? rule.accept : options.filter((option) => option !== 'other' && option !== 'otro' && option !== 'incierto')
  const score = scoreInRange(accepted.reduce((sum, option) => sum + Number(probabilities[option] || 0), 0))
  return { score, pass: accepted.includes(label) && score >= rule.threshold, label, probabilities }
}

export function aggregateRules(ruleSet, results) {
  const active = results.filter((item) => item.available)
  if (!active.length) return { score: 0, pass: false, decision: 'uncertain' }
  const weight = active.reduce((total, item) => total + Number(item.weight || 1), 0)
  const score = active.reduce((total, item) => total + item.score * Number(item.weight || 1), 0) / weight
  const required = results.every((item) => !item.required || (item.available && item.pass))
  const conditions = ruleSet.mode === 'all'
    ? active.length === results.length && active.every((item) => item.pass)
    : ruleSet.mode === 'any'
      ? active.some((item) => item.pass)
      : required
  const pass = required && conditions && score >= Number(ruleSet.passThreshold)
  const complete = active.length === results.length
  return { score: Number(score.toFixed(4)), pass, decision: !complete ? 'uncertain' : pass ? 'supported' : 'not_supported' }
}

export async function evaluateRuleSet(source, target, ruleSet, onProgress, documentCache = null) {
  const cache = documentCache || new Map()
  const load = (id) => {
    if (!cache.has(id)) cache.set(id, api.nodeData(id))
    return cache.get(id)
  }
  const [sourceDoc, targetDoc] = await Promise.all([load(source.id), load(target.id)])
  const engine = await loadLaya(onProgress)
  const groupedRules = new Map()
  for (const rule of ruleSet.rules) {
    const key = JSON.stringify([rule.sourcePaths?.length ? rule.sourcePaths : source.projectionPaths,
      rule.targetPaths?.length ? rule.targetPaths : target.projectionPaths])
    if (!groupedRules.has(key)) groupedRules.set(key, [])
    groupedRules.get(key).push(rule)
  }
  const outcomes = new Map()
  const evidences = []
  let processed = 0
  for (const rules of groupedRules.values()) {
    try {
      const { evidence, from, to } = await buildQuestionEvidence(source, target, rules[0], cache)
      const questions = Object.fromEntries(rules.map((rule) => {
        const instructions = substituteQuestion(rule.instructions, source, target, from, to,
          { source: sourceDoc, target: targetDoc })
        return [rule.id, { type: rule.type, instructions,
          ...(Object.keys(rule.criteria || {}).length ? { criteria: rule.criteria } : {}) }]
      }))
      onProgress?.({ stage: `Evaluando ${processed + 1}–${processed + rules.length} de ${ruleSet.rules.length}` })
      const result = await engine.decide(evidence, questions)
      evidences.push(`${rules.map((rule) => rule.id).join(', ')}: ${evidence.slice(0, 1700)}`)
      for (const rule of rules) {
        const answer = result.answers?.[rule.id]
        if (!answer) throw new Error(`No hubo respuesta para ${rule.id}`)
        const outcome = ruleOutcome(rule, answer)
        outcomes.set(rule.id, { id: rule.id, instructions: questions[rule.id].instructions,
          type: rule.type, weight: rule.weight, required: rule.required, threshold: rule.threshold,
          available: true, ...outcome, answer })
      }
    } catch (error) {
      for (const rule of rules) if (!outcomes.has(rule.id)) {
        outcomes.set(rule.id, { id: rule.id, instructions: rule.instructions, type: rule.type,
          weight: rule.weight, required: rule.required, available: false,
          pass: false, score: 0, error: error.message })
      }
    }
    processed += rules.length
  }
  const results = ruleSet.rules.map((rule) => outcomes.get(rule.id))
  const aggregated = aggregateRules(ruleSet, results)
  return {
    ...aggregated,
    chosenLabel: aggregated.pass ? 'pasa' : 'no_pasa',
    probabilities: { pasa: aggregated.score, no_pasa: 1 - aggregated.score },
    ruleResults: results,
    evidence: evidences.join('\n\n').slice(0, 14000),
    modelName: 'kevala/laya-wasm',
    modelAnswer: { mode: ruleSet.mode, passThreshold: ruleSet.passThreshold,
      ruleCount: ruleSet.rules.length, forwardPasses: groupedRules.size },
  }
}
