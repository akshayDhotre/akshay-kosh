const BASE = '/api'

export async function fetchHealth() {
  const r = await fetch(`${BASE}/health`)
  if (!r.ok) throw new Error(`Health fetch failed: ${r.status}`)
  return r.json()
}

export async function fetchStats() {
  const r = await fetch(`${BASE}/wiki/stats`)
  if (!r.ok) throw new Error(`Stats fetch failed: ${r.status}`)
  return r.json()
}

export async function fetchPages() {
  const r = await fetch(`${BASE}/wiki/pages`)
  if (!r.ok) throw new Error(`Pages fetch failed: ${r.status}`)
  return r.json()
}

export async function fetchPage(section, name) {
  const r = await fetch(`${BASE}/wiki/pages/${section}/${name}`)
  if (!r.ok) throw new Error(`Page '${name}' not found (${r.status})`)
  return r.json()
}

export async function fetchGraph() {
  const r = await fetch(`${BASE}/wiki/graph`)
  if (!r.ok) throw new Error(`Graph fetch failed: ${r.status}`)
  return r.json()
}

export async function sendChat(question, save = false) {
  const r = await fetch(`${BASE}/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, save }),
  })
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }))
    throw new Error(err.detail || 'Chat request failed')
  }
  return r.json()
}

export async function saveAnswer(question, answer, sources = []) {
  const r = await fetch(`${BASE}/chat/save`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, answer, sources }),
  })
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }))
    throw new Error(err.detail || 'Save request failed')
  }
  return r.json()
}

/** Find which section a page belongs to by trying each section in order. */
export async function findPage(name) {
  const sections = ['concepts', 'entities', 'comparisons', 'qa', 'answers']
  for (const section of sections) {
    try {
      const data = await fetchPage(section, name)
      return { section, name, ...data }
    } catch {
      // try next section
    }
  }
  throw new Error(`Page not found: ${name}`)
}
