import { useState, useEffect, useRef } from 'react'
import WikiBrowser from './components/WikiBrowser'
import ChatInterface from './components/ChatInterface'
import GraphView from './components/GraphView'
import { fetchStats, fetchHealth } from './api'

const TABS = ['wiki', 'chat', 'graph']

function StatsPanel({ stats, onClose, panelRef }) {
  if (!stats) return null
  const byType = stats.by_type ?? {}
  const rows = [
    ['Concepts',    byType.concepts    ?? 0],
    ['Entities',    byType.entities    ?? 0],
    ['Comparisons', byType.comparisons ?? 0],
    ['QA pages',    byType.qa          ?? 0],
    ['Answers',     byType.answers     ?? 0],
  ]
  return (
    <div
      ref={panelRef}
      className="absolute right-0 top-10 z-30 w-72 border border-stone-200 dark:border-stone-700
        bg-white dark:bg-stone-900 text-sm p-4 shadow-md"
    >
      <div className="flex items-center justify-between mb-3">
        <span className="font-medium text-stone-800 dark:text-stone-100 tracking-wide uppercase text-[10px]">
          Wiki health
        </span>
        <button
          type="button"
          onClick={onClose}
          className="text-stone-400 hover:text-stone-700 dark:hover:text-stone-200 text-xs tabular-nums"
          aria-label="Close"
        >
          ✕
        </button>
      </div>

      {/* Page counts */}
      <table className="w-full text-xs mb-3">
        <tbody>
          {rows.map(([label, count]) => (
            <tr key={label} className="border-b border-stone-100 dark:border-stone-800 last:border-0">
              <td className="py-1 text-stone-500 dark:text-stone-400">{label}</td>
              <td className="py-1 text-right font-medium">{count}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {/* Metrics */}
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs mb-3">
        <span className="text-stone-500">Total words</span>
        <span className="text-right font-medium">{(stats.total_words ?? 0).toLocaleString()}</span>
        <span className="text-stone-500">Wikilinks</span>
        <span className="text-right font-medium">{stats.total_wikilinks ?? 0}</span>
        <span className="text-stone-500">Avg links / page</span>
        <span className="text-right font-medium">{stats.avg_links_per_page ?? 0}</span>
      </div>

      {/* Health indicators */}
      <div className="flex gap-2 flex-wrap mb-3">
        {(stats.orphan_pages ?? 0) > 0 && (
          <span className="px-2 py-0.5 border border-stone-200 dark:border-stone-600 text-stone-600 dark:text-stone-300 text-xs">
            {stats.orphan_pages} orphan{stats.orphan_pages !== 1 ? 's' : ''}
          </span>
        )}
        {(stats.stale_pages ?? 0) > 0 && (
          <span className="px-2 py-0.5 border border-stone-300 dark:border-stone-600 text-stone-700 dark:text-stone-300 text-xs">
            {stats.stale_pages} stale
          </span>
        )}
        {(stats.raw_sources_pending ?? 0) > 0 && (
          <span className="px-2 py-0.5 border border-stone-300 dark:border-stone-600 text-stone-600 dark:text-stone-400 text-xs">
            {stats.raw_sources_pending} pending
          </span>
        )}
        {!(stats.orphan_pages) && !(stats.stale_pages) && !(stats.raw_sources_pending) && (
          <span className="px-2 py-0.5 bg-stone-100 dark:bg-stone-800 text-stone-700 dark:text-stone-300 text-xs">
            healthy
          </span>
        )}
      </div>

      {/* Timestamps */}
      <div className="text-xs text-stone-400 dark:text-stone-500 space-y-0.5">
        {stats.last_ingest && <div>Last ingest: {stats.last_ingest}</div>}
        {stats.last_lint   && <div>Last lint: {stats.last_lint}</div>}
      </div>
    </div>
  )
}

export default function App() {
  const [activeTab, setActiveTab] = useState('wiki')
  const [stats, setStats] = useState(null)
  const [statsOpen, setStatsOpen] = useState(false)
  const [koshOwner, setKoshOwner] = useState('')
  // selectedPage: { section?: string, name: string } | null
  const [selectedPage, setSelectedPage] = useState(null)
  const [darkMode, setDarkMode] = useState(
    () => window.matchMedia('(prefers-color-scheme: dark)').matches
  )
  const statsPanelRef = useRef(null)
  const statsBtnRef = useRef(null)

  useEffect(() => {
    fetchStats().then(setStats).catch(() => null)
    fetchHealth().then(h => {
      if (h.kosh_owner) setKoshOwner(h.kosh_owner)
    }).catch(() => null)
  }, [])

  useEffect(() => {
    document.title = koshOwner
      ? `${koshOwner}'s Kosh`
      : 'Akshay Kosh'
  }, [koshOwner])

  useEffect(() => {
    document.documentElement.classList.toggle('dark', darkMode)
  }, [darkMode])


  // Close stats panel on outside click
  useEffect(() => {
    if (!statsOpen) return
    function handle(e) {
      if (
        statsPanelRef.current && !statsPanelRef.current.contains(e.target) &&
        statsBtnRef.current  && !statsBtnRef.current.contains(e.target)
      ) {
        setStatsOpen(false)
      }
    }
    document.addEventListener('mousedown', handle)
    return () => document.removeEventListener('mousedown', handle)
  }, [statsOpen])

  function navigateToPage(page) {
    setSelectedPage(page)
    setActiveTab('wiki')
  }

  const totalPages = stats?.total_pages ?? 0
  const totalWords = stats?.total_words ?? 0

  return (
    <div className="min-h-screen flex flex-col bg-paper dark:bg-paper-dark text-stone-900 dark:text-stone-100">
      {/* Top bar */}
      <header className="sticky top-0 z-20 border-b border-stone-200 dark:border-stone-800 bg-paper/95 dark:bg-paper-dark/95 backdrop-blur-sm">
        <div className="max-w-screen-xl mx-auto px-4 sm:px-6 min-h-[3.5rem] flex flex-col gap-3 py-3 sm:flex-row sm:items-center sm:justify-between sm:gap-4 sm:py-0 sm:h-16">

          {/* Title: English + Devanagari same size, bracketed */}
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 flex-shrink-0">
            <h1 className="font-serif text-lg font-semibold tracking-tight text-stone-900 dark:text-stone-50 m-0 leading-none">
              {koshOwner ? `${koshOwner}'s Kosh` : 'Akshay Kosh'}{' '}
              {!koshOwner && <span className="font-normal text-stone-500 dark:text-stone-400">(अक्षयकोश)</span>}
            </h1>
            {koshOwner && (
              <span className="font-sans text-[11px] font-medium uppercase tracking-[0.18em] text-stone-400 dark:text-stone-500 opacity-80">
                built with Akshay Kosh
              </span>
            )}
          </div>

          <div className="flex items-center justify-between gap-4 sm:justify-end flex-1 min-w-0">
            {/* Tabs — underline, no pill */}
            <nav className="flex gap-6 sm:gap-8" aria-label="Primary">
              {TABS.map(tab => (
                <button
                  key={tab}
                  type="button"
                  onClick={() => setActiveTab(tab)}
                  className={`pb-0.5 border-b-[2px] text-sm font-medium capitalize transition-colors -mb-px
                    ${activeTab === tab
                      ? 'border-stone-900 text-stone-900 dark:border-stone-100 dark:text-stone-50'
                      : 'border-transparent text-stone-500 hover:text-stone-800 dark:text-stone-400 dark:hover:text-stone-200'
                    }`}
                >
                  {tab}
                </button>
              ))}
            </nav>

            <div className="flex items-center gap-2 flex-shrink-0 relative">
              {stats && (
                <button
                  type="button"
                  ref={statsBtnRef}
                  onClick={() => setStatsOpen(o => !o)}
                  className={`hidden sm:inline-flex items-center gap-1.5 text-xs px-2 py-1 border transition-colors cursor-pointer tabular-nums
                    ${statsOpen
                      ? 'border-stone-900 dark:border-stone-300 text-stone-900 dark:text-stone-100 bg-white dark:bg-stone-900'
                      : 'border-stone-200 dark:border-stone-700 text-stone-500 dark:text-stone-400 hover:border-stone-400 dark:hover:border-stone-500'
                    }`}
                  title="Wiki stats"
                >
                  {totalPages} pages · {(totalWords / 1000).toFixed(0)}k words
                  {(stats.stale_pages > 0 || stats.orphan_pages > 0 || stats.raw_sources_pending > 0) && (
                    <span className="w-1 h-1 bg-stone-400 dark:bg-stone-500 ml-0.5" aria-hidden />
                  )}
                </button>
              )}
              {statsOpen && (
                <StatsPanel
                  stats={stats}
                  onClose={() => setStatsOpen(false)}
                  panelRef={statsPanelRef}
                />
              )}
              <button
                type="button"
                onClick={() => setDarkMode(d => !d)}
                className="p-1.5 text-stone-500 hover:text-stone-900 dark:text-stone-400 dark:hover:text-stone-100 border border-transparent hover:border-stone-300 dark:hover:border-stone-600 transition-colors"
                title={darkMode ? 'Light mode' : 'Dark mode'}
                aria-label={darkMode ? 'Switch to light mode' : 'Switch to dark mode'}
              >
                {darkMode ? (
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
                    <circle cx="12" cy="12" r="4" />
                    <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" strokeLinecap="round" />
                  </svg>
                ) : (
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
                    <path d="M21 14.5A8.5 8.5 0 0 1 9.5 3 8.5 8.5 0 1 0 21 14.5z" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                )}
              </button>
            </div>
          </div>
        </div>
      </header>

      <main className="flex-1 min-h-0 flex flex-col overflow-hidden">
        {activeTab === 'wiki' && (
          <WikiBrowser selectedPage={selectedPage} onSelectPage={setSelectedPage} />
        )}
        {activeTab === 'chat' && (
          <ChatInterface onNavigateToPage={navigateToPage} />
        )}
        {activeTab === 'graph' && (
          <GraphView onSelectPage={navigateToPage} darkMode={darkMode} />
        )}
      </main>
    </div>
  )
}
