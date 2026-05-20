import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

const PROSE =
  'prose prose-stone dark:prose-invert max-w-none prose-headings:font-serif ' +
  'prose-a:text-stone-800 dark:prose-a:text-stone-200 prose-a:underline prose-a:underline-offset-2 ' +
  'prose-a:decoration-stone-300 dark:prose-a:decoration-stone-600'

/**
 * Renders wiki page content as formatted markdown.
 *
 * Props:
 *   html       — pre-rendered HTML string from the server (preferred for wiki pages)
 *   markdown   — raw markdown string for client-side render (used in chat)
 *   onWikilinkClick(name) — called when a wikilink anchor is clicked
 *
 * Security note: html content originates from local wiki files compiled by
 * the user's own LLM runs. It never comes from untrusted external sources.
 */
export default function MarkdownRenderer({ html, markdown, onWikilinkClick }) {
  if (html) {
    function handleClick(e) {
      const anchor = e.target.closest('a')
      if (!anchor) return
      const href = anchor.getAttribute('href') || ''
      if (href.startsWith('/wiki/') && onWikilinkClick) {
        e.preventDefault()
        const parts = href.split('/')
        onWikilinkClick(parts[parts.length - 1])
      }
    }

    return (
      <div
        className={PROSE}
        dangerouslySetInnerHTML={{ __html: html }}
        onClick={handleClick}
      />
    )
  }

  if (markdown) {
    return (
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        className={PROSE}
      >
        {markdown}
      </ReactMarkdown>
    )
  }

  return null
}
