import { useState, useEffect, useRef } from 'react'
import { fetchPages, fetchPage, findPage } from '../api'
import MarkdownRenderer from './MarkdownRenderer'

const SECTION_STYLE = {
  concepts:    { color: 'text-kosh-indigo dark:text-blue-300', icon: '◆' },
  entities:    { color: 'text-kosh-kumkum dark:text-red-300', icon: '●' },
  comparisons: { color: 'text-kosh-neem dark:text-emerald-300', icon: '◐' },
  qa:          { color: 'text-kosh-lotus dark:text-purple-300', icon: '?' },
  answers:     { color: 'text-kosh-brass dark:text-amber-300', icon: '★' },
}

export default function WikiBrowser({ selectedPage, onSelectPage }) {
  const [sections, setSections] = useState({})
  const [collapsed, setCollapsed] = useState({})
  const [search, setSearch] = useState('')
  const [pageContent, setPageContent] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [sidebarOpen, setSidebarOpen] = useState(true)
  // Track last-requested page to avoid races
  const pendingRef = useRef(null)

  useEffect(() => {
    fetchPages()
      .then(data => setSections(data.sections))
      .catch(e => console.error('Failed to load pages:', e))
  }, [])

  useEffect(() => {
    if (!selectedPage?.name) return
    const key = `${selectedPage.section ?? ''}:${selectedPage.name}`

    if (selectedPage.section) {
      loadPage(selectedPage.section, selectedPage.name, key)
    } else {
      // section not known — try each section via findPage
      pendingRef.current = key
      setLoading(true)
      setError(null)
      findPage(selectedPage.name)
        .then(data => {
          if (pendingRef.current !== key) return
          setPageContent(data)
        })
        .catch(e => {
          if (pendingRef.current !== key) return
          setError(e.message)
        })
        .finally(() => {
          if (pendingRef.current === key) setLoading(false)
        })
    }
  }, [selectedPage])

  async function loadPage(section, name, key) {
    const reqKey = key ?? `${section}:${name}`
    pendingRef.current = reqKey
    setLoading(true)
    setError(null)
    try {
      const data = await fetchPage(section, name)
      if (pendingRef.current !== reqKey) return
      setPageContent({ section, name, ...data })
    } catch (e) {
      if (pendingRef.current === reqKey) setError(e.message)
    } finally {
      if (pendingRef.current === reqKey) setLoading(false)
    }
  }

  function handlePageClick(section, name) {
    onSelectPage({ section, name })
  }

  function handleWikilinkClick(name) {
    // Find the section for this link from loaded sections
    for (const [section, entries] of Object.entries(sections)) {
      if (entries.find(e => e.name === name)) {
        onSelectPage({ section, name })
        return
      }
    }
    // Section unknown — let WikiBrowser resolve it
    onSelectPage({ name })
  }

  // Filter sidebar entries by search query
  const filteredSections = {}
  const q = search.toLowerCase()
  for (const [section, entries] of Object.entries(sections)) {
    filteredSections[section] = q
      ? entries.filter(e =>
          e.name.toLowerCase().includes(q) ||
          e.summary.toLowerCase().includes(q)
        )
      : entries
  }

  return (
    <div className="flex flex-1 min-h-0">
      {/* Sidebar */}
      <aside
        className={`flex-shrink-0 overflow-hidden transition-[width] duration-200 border-r
          border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900 flex flex-col
          ${sidebarOpen ? 'w-72' : 'w-0'}`}
      >
        {/* Search */}
        <div className="p-3 border-b border-stone-200 dark:border-stone-800">
          <input
            type="search"
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search pages…"
            className="w-full px-3 py-2 text-sm border border-stone-200 dark:border-stone-700
              bg-paper dark:bg-paper-dark focus:outline-none focus:border-stone-400 dark:focus:border-stone-500"
          />
        </div>

        {/* Section tree */}
        <nav className="flex-1 overflow-y-auto p-2 space-y-1">
          {Object.entries(filteredSections).map(([section, entries]) => {
            const style = SECTION_STYLE[section] ?? SECTION_STYLE.concepts
            const isCollapsed = collapsed[section]
            return (
              <div key={section}>
                <button
                  onClick={() => setCollapsed(c => ({ ...c, [section]: !c[section] }))}
                  className={`w-full flex items-center justify-between px-2 py-1.5 text-left
                    text-[11px] font-semibold uppercase tracking-wider
                    hover:bg-stone-100 dark:hover:bg-stone-800 ${style.color}`}
                >
                  <span>{style.icon} {section} ({entries.length})</span>
                  <span className="opacity-60">{isCollapsed ? '▸' : '▾'}</span>
                </button>

                {!isCollapsed && entries.map(entry => (
                  <button
                    key={entry.name}
                    onClick={() => handlePageClick(section, entry.name)}
                    title={entry.summary}
                    className={`w-full text-left px-3 py-2 text-sm border-l-[3px] transition-colors
                      hover:bg-stone-50 dark:hover:bg-stone-900/80
                      ${pageContent?.name === entry.name
                        ? 'border-stone-900 dark:border-stone-100 bg-stone-50 dark:bg-stone-900/50 font-medium'
                        : 'border-transparent'
                      }`}
                  >
                    <div className="truncate">{entry.name.replace(/-/g, ' ')}</div>
                    <div className="text-xs text-stone-400 dark:text-stone-500 truncate">{entry.summary}</div>
                  </button>
                ))}

                {!isCollapsed && entries.length === 0 && (
                  <p className="px-3 py-1 text-xs text-stone-400 italic">No pages</p>
                )}
              </div>
            )
          })}
        </nav>
      </aside>

      {/* Sidebar toggle */}
      <button
        type="button"
        onClick={() => setSidebarOpen(o => !o)}
        className="flex-shrink-0 w-6 flex items-center justify-center
          border-r border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900
          text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 hover:bg-stone-50 dark:hover:bg-stone-800 text-xs transition-colors"
        title={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
      >
        {sidebarOpen ? '◀' : '▶'}
      </button>

      {/* Main content */}
      <main className="flex-1 min-h-0 overflow-y-auto bg-paper dark:bg-paper-dark">
        {loading && (
          <div className="flex items-center justify-center h-full text-stone-400 text-sm">
            Loading…
          </div>
        )}

        {error && (
          <div className="p-8 text-red-500 text-sm">{error}</div>
        )}

        {!loading && !error && pageContent && (
          <article className="max-w-3xl mx-auto px-6 py-10">
            {/* Page header */}
            <div className="mb-8 pb-6 border-b border-stone-200 dark:border-stone-800">
              <h2 className="font-serif text-3xl font-semibold tracking-tight text-stone-900 dark:text-stone-50 mb-3">
                {pageContent.frontmatter.title}
              </h2>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-stone-500 dark:text-stone-400">
                <span className={`font-medium ${SECTION_STYLE[pageContent.section]?.color}`}>
                  {pageContent.frontmatter.type}
                </span>
                <span>confidence: {pageContent.frontmatter.confidence}</span>
                <span>updated: {pageContent.frontmatter.updated}</span>
              </div>

              {pageContent.frontmatter.tags.length > 0 && (
                <div className="flex flex-wrap gap-1 mt-2">
                  {pageContent.frontmatter.tags.map(tag => (
                    <span
                      key={tag}
                      className="px-2 py-0.5 border border-stone-200 dark:border-stone-700 text-xs text-stone-600 dark:text-stone-300"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              )}

              {pageContent.frontmatter.related.length > 0 && (
                <div className="mt-3 text-xs">
                  <span className="text-stone-400 mr-1">Related:</span>
                  <div className="mt-1 flex flex-col gap-1">
                    {pageContent.frontmatter.related.map((r, i) => {
                      // r is either a plain string "[[name]]" or {page: "[[name]]", context: "..."}
                      const raw = typeof r === 'string' ? r : (r.page ?? '')
                      const context = typeof r === 'object' ? (r.context ?? '') : ''
                      const name = raw.replace(/\[\[|\]\]/g, '')
                      return (
                        <div key={i} className="flex items-start gap-1.5">
                          <button
                            onClick={() => handleWikilinkClick(name)}
                            className="text-stone-800 dark:text-stone-200 underline underline-offset-2 decoration-stone-300 dark:decoration-stone-600 hover:decoration-stone-700 dark:hover:decoration-stone-400 whitespace-nowrap"
                          >
                            {name}
                          </button>
                          {context && (
                            <span className="text-stone-400 dark:text-stone-500 italic leading-tight">
                              — {context}
                            </span>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}
            </div>

            <MarkdownRenderer
              html={pageContent.html}
              onWikilinkClick={handleWikilinkClick}
            />
          </article>
        )}

        {!loading && !error && !pageContent && (
          <div className="flex flex-col items-center justify-center h-full text-stone-400 select-none px-6 text-center">
            <p className="font-serif text-lg font-medium text-stone-600 dark:text-stone-400 tracking-tight">
              Your Kosh
            </p>
            <p className="text-sm mt-3 text-stone-400 dark:text-stone-500 font-sans">Select a page from the sidebar</p>
          </div>
        )}
      </main>
    </div>
  )
}
