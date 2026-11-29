export function focusNeighborhood({ nodes, edges, anchor, visibility, query = '', limit = 8 }) {
  const byId = new Map(nodes.map((node) => [node.id, node]))
  if (!byId.has(anchor)) return []
  const term = query.trim().toLocaleLowerCase()
  const allowed = (id) => {
    const node = byId.get(id)
    if (!node || !visibility[node.kind]) return false
    if (!term || node.kind !== 'article') return true
    return `${node.label} ${node.publisher || ''}`.toLocaleLowerCase().includes(term)
  }
  const candidates = edges.filter((edge) => edge.source === anchor || edge.target === anchor).map((edge) => ({
    id: edge.source === anchor ? edge.target : edge.source,
    kind: edge.kind,
    importance: ['route', 'flowrun'].includes(edge.kind) ? 5 : edge.kind === 'question' ? 3 : edge.kind === 'overlap' ? 2 : 1,
  })).sort((left, right) => right.importance - left.importance)
  const selected = [anchor]
  const add = (id) => {
    if (selected.length >= limit || selected.includes(id) || !allowed(id)) return
    selected.push(id)
  }
  const includeKind = (kind, maximum) => {
    let added = 0
    for (const candidate of candidates) {
      if (candidate.kind !== kind || added >= maximum) continue
      const before = selected.length
      add(candidate.id)
      if (selected.length > before) added += 1
    }
  }
  includeKind('route', 6)
  includeKind('flowrun', 4)
  includeKind('overlap', 2)
  includeKind('observation', 3)
  includeKind('question', 2)
  const sharedContext = edges.filter((edge) => edge.kind === 'observation' &&
    selected.some((id) => id === edge.source || id === edge.target))
  for (const edge of sharedContext) add(selected.includes(edge.source) ? edge.target : edge.source)
  for (const candidate of candidates) add(candidate.id)
  const processors = selected.filter((id) => byId.get(id)?.flowRole === 'processor')
  for (const processor of processors) {
    for (const edge of edges.filter((item) => item.kind === 'flowrun' && item.target === processor)) add(edge.source)
  }
  return selected
}

export function visibleGraphEdges({ edges, nodeIds, visibility, approvedOnly = false }) {
  return edges.filter((edge) => {
    if (!visibility[edge.kind] || !nodeIds.has(edge.source) || !nodeIds.has(edge.target)) return false
    if (approvedOnly && edge.kind === 'question') {
      return edge.status === 'accepted' || edge.status === 'model_suggested'
    }
    return true
  })
}
