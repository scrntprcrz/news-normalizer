import get from 'lodash-es/get'

export const suggestedPaths = [
  'brave.newsArticle.headline',
  'brave.newsArticle.description',
  'brave.newsArticle.articleBody',
  'brave.newsArticle.publisher.name',
  'brave.newsArticle.articleSection',
  'brave.nlp.topics',
  'brave.nlp.entities',
  'lightpanda.newsArticle.headline',
  'lightpanda.nlp.topics',
  'preferred.newsArticle.headline',
  'preferred.newsArticle.description',
  'preferred.nlp.topics',
  'preferred.nlp.entities',
  'mergedNlp.topics',
  'mergedNlp.entities',
  'node.label',
  'node.context',
  'node.articleRefs',
  'profile.role',
  'profile.sector',
  'profile.location',
  'profile.interests',
  'profile.description',
]

export function pathsFromText(value) {
  return [...new Set(value.split(/\r?\n|,/).map((part) => part.trim()).filter(Boolean))].slice(0, 20)
}

export function pathsToText(paths) {
  return (paths || []).join('\n')
}

function compactValue(value, maxCharacters) {
  if (typeof value === 'string') return value.slice(0, maxCharacters)
  if (Array.isArray(value)) {
    return value.slice(0, 20).map((item) => {
      if (!item || typeof item !== 'object') return item
      const relevant = ['label', 'text', 'type', 'score', 'confidence', 'name', 'title', 'articleSources', 'url']
      const picked = Object.fromEntries(relevant.filter((key) => item[key] !== undefined).map((key) => [key, item[key]]))
      return Object.keys(picked).length ? picked : item
    })
  }
  return value
}

export function projectDocument(document, paths, maxCharacters = 4800) {
  let available = maxCharacters
  const entries = []
  for (const path of paths || []) {
    if (available < 70) break
    const value = get(document, path)
    if (value === undefined || value === null || value === '') continue
    const compact = compactValue(value, Math.min(available, 1650))
    let rendered = typeof compact === 'string' ? compact : JSON.stringify(compact)
    if (!rendered || rendered === '[]' || rendered === '{}') continue
    rendered = rendered.slice(0, Math.min(available, 1650))
    entries.push({ path, value: rendered })
    available -= rendered.length
  }
  return entries
}

export function evidenceFromProjections(source, target, aEntries, bEntries) {
  return [
    `NODO A: ${source.label}`,
    ...aEntries.map(({ path, value }) => `A.${path}: ${value}`),
    `NODO B: ${target.label}`,
    ...bEntries.map(({ path, value }) => `B.${path}: ${value}`),
  ].join('\n')
}
