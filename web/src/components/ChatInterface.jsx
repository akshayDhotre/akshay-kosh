import { useState, useRef, useEffect } from 'react'
import { sendChat, saveAnswer } from '../api'
import MarkdownRenderer from './MarkdownRenderer'

const EXAMPLE_QUESTIONS = [
  'What is self-attention and why does it matter?',
  'When should I use RAG vs fine-tuning?',
  'What are the most important prompting techniques?',
]

export default function ChatInterface({ onNavigateToPage }) {
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const bottomRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, loading])

  async function handleSubmit(e) {
    e?.preventDefault()
    const question = input.trim()
    if (!question || loading) return

    setInput('')
    setMessages(prev => [...prev, { role: 'user', content: question }])
    setLoading(true)

    try {
      const result = await sendChat(question, false)
      setMessages(prev => [...prev, {
        role: 'assistant',
        question,
        content: result.answer,
        sources: result.sources ?? [],
        saved_as: result.saved_as ?? null,
        saved: false,
      }])
    } catch (e) {
      setMessages(prev => [...prev, { role: 'error', content: `Error: ${e.message}` }])
    } finally {
      setLoading(false)
      inputRef.current?.focus()
    }
  }

  async function handleSave(msgIndex) {
    const msg = messages[msgIndex]
    if (!msg || msg.saved) return
    try {
      const result = await saveAnswer(msg.question, msg.content, msg.sources ?? [])
      setMessages(prev => prev.map((m, i) => i === msgIndex ? { ...m, saved: true, saved_as: result.saved_as } : m))
    } catch (e) {
      console.error('Save failed:', e)
    }
  }

  function handleExampleClick(q) {
    setInput(q)
    inputRef.current?.focus()
  }

  return (
    <div className="flex flex-col flex-1 min-h-0">
      {/* Message list */}
      <div className="flex-1 min-h-0 overflow-y-auto px-4 py-6 space-y-5">
        {messages.length === 0 && (
          <div className="max-w-xl mx-auto text-center mt-12">
            <h2 className="font-serif text-xl font-semibold text-stone-800 dark:text-stone-100 tracking-tight mb-1">
              Ask your wiki
            </h2>
            <p className="text-sm text-stone-500 dark:text-stone-400 mb-8 font-sans">
              Answers come only from pages you compiled.
            </p>
            <div className="flex flex-col gap-2 text-left">
              {EXAMPLE_QUESTIONS.map(q => (
                <button
                  key={q}
                  type="button"
                  onClick={() => handleExampleClick(q)}
                  className="text-sm text-left px-4 py-3 border border-stone-200 dark:border-stone-700
                    bg-white dark:bg-stone-900 text-stone-700 dark:text-stone-200
                    hover:border-stone-400 dark:hover:border-stone-500 transition-colors font-sans"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg, i) => (
          <div key={i} className={`max-w-3xl mx-auto ${msg.role === 'user' ? 'flex justify-end' : ''}`}>

            {msg.role === 'user' && (
              <div className="max-w-xl px-4 py-3 border border-stone-900 dark:border-stone-600
                bg-stone-900 dark:bg-stone-800 text-stone-50 text-sm font-sans">
                {msg.content}
              </div>
            )}

            {msg.role === 'assistant' && (
              <div className="bg-white dark:bg-stone-900 border border-stone-200 dark:border-stone-800 px-5 py-4">
                <MarkdownRenderer markdown={msg.content} />

                {/* Source links */}
                {msg.sources.length > 0 && (
                  <div className="mt-4 pt-4 border-t border-stone-100 dark:border-stone-800 text-xs text-stone-500 dark:text-stone-400 font-sans">
                    Sources:{' '}
                    {msg.sources.map((s, si) => (
                      <span key={si}>
                        {si > 0 && ', '}
                        <button
                          type="button"
                          onClick={() => onNavigateToPage({ name: s })}
                          className="text-stone-800 dark:text-stone-200 underline underline-offset-2 decoration-stone-300 dark:decoration-stone-600"
                        >
                          {s}
                        </button>
                      </span>
                    ))}
                  </div>
                )}

                {/* Save to wiki */}
                <div className="mt-2">
                  {msg.saved ? (
                    <span className="text-xs text-stone-500 dark:text-stone-400">Saved to wiki</span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handleSave(i)}
                      className="text-xs text-stone-500 hover:text-stone-900 dark:text-stone-400 dark:hover:text-stone-100 underline underline-offset-2 decoration-stone-300"
                    >
                      Save to wiki
                    </button>
                  )}
                </div>
              </div>
            )}

            {msg.role === 'error' && (
              <div className="text-sm text-red-700 dark:text-red-400 px-2">{msg.content}</div>
            )}
          </div>
        ))}

        {/* Typing indicator */}
        {loading && (
          <div className="max-w-3xl mx-auto">
            <div className="inline-flex items-center gap-1.5 bg-white dark:bg-stone-900
              border border-stone-200 dark:border-stone-800 px-4 py-3">
              {[0, 150, 300].map(delay => (
                <span
                  key={delay}
                  className="w-1.5 h-1.5 bg-stone-400 dark:bg-stone-500 rounded-full animate-bounce"
                  style={{ animationDelay: `${delay}ms` }}
                />
              ))}
            </div>
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Input bar */}
      <div className="border-t border-stone-200 dark:border-stone-800 bg-white dark:bg-stone-900 p-4">
        <form onSubmit={handleSubmit} className="max-w-3xl mx-auto flex gap-3">
          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={e => setInput(e.target.value)}
            placeholder="Ask a question…"
            disabled={loading}
            className="flex-1 px-4 py-3 border border-stone-200 dark:border-stone-700
              bg-paper dark:bg-paper-dark focus:outline-none focus:border-stone-400 dark:focus:border-stone-500
              disabled:opacity-50 text-sm font-sans"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="px-5 py-3 bg-stone-900 dark:bg-stone-100 text-stone-50 dark:text-stone-900 text-sm font-medium font-sans
              hover:bg-stone-800 dark:hover:bg-stone-200 disabled:opacity-40 disabled:cursor-not-allowed transition-colors border border-stone-900 dark:border-stone-100"
          >
            Ask
          </button>
        </form>
      </div>
    </div>
  )
}
