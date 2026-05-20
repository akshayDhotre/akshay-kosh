import { useEffect, useRef, useState } from 'react'
import * as d3 from 'd3'
import { fetchGraph } from '../api'

// Muted, high-separation hues inspired by manuscript pigments.
// Distinct enough for the graph, but softer than default dashboard colors.
const NODE_COLOR = {
  concepts:    '#384f8f', // indigo
  entities:    '#9f3f2f', // kumkum / red earth
  comparisons: '#4f7156', // neem green
  qa:          '#7a4e86', // lotus violet
  answers:     '#a66f21', // brass
}

const GRAPH_THEME = {
  light: {
    bg: '#fbf7ed',
    dot: '#dfd2bd',
    edge: '#cfc1ab',
    edgeStrong: '#a89a86',
    label: '#6f675c',
    nodeStroke: '#fffaf2',
    panel: 'rgba(255, 252, 246, 0.86)',
  },
  dark: {
    bg: '#13120f',
    dot: '#302b24',
    edge: '#3a342d',
    edgeStrong: '#6b5f50',
    label: '#b8ad9d',
    nodeStroke: '#17140f',
    panel: 'rgba(28, 25, 20, 0.88)',
  },
}

export default function GraphView({ onSelectPage, darkMode = false }) {
  const containerRef = useRef(null)
  const svgRef = useRef(null)
  const simRef = useRef(null)
  const [graphData, setGraphData] = useState(null)
  const [tooltip, setTooltip] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    fetchGraph()
      .then(setGraphData)
      .catch(e => setError(e.message))
  }, [])

  useEffect(() => {
    if (!graphData || !svgRef.current) return
    renderGraph()
    // Cleanup simulation on unmount
    return () => simRef.current?.stop()
  }, [graphData, darkMode])

  function renderGraph() {
    const container = containerRef.current
    const width = container.clientWidth
    const height = container.clientHeight

    const isDark = darkMode
    const theme = isDark ? GRAPH_THEME.dark : GRAPH_THEME.light

    const svg = d3.select(svgRef.current)
      .attr('width', width)
      .attr('height', height)

    svg.selectAll('*').remove()

    const defs = svg.append('defs')
    const pattern = defs.append('pattern')
      .attr('id', 'graph-dot-grid')
      .attr('width', 24)
      .attr('height', 24)
      .attr('patternUnits', 'userSpaceOnUse')
    pattern.append('circle')
      .attr('cx', 1)
      .attr('cy', 1)
      .attr('r', 1)
      .attr('fill', theme.dot)
      .attr('opacity', isDark ? 0.45 : 0.65)

    svg.append('rect')
      .attr('width', width)
      .attr('height', height)
      .attr('fill', theme.bg)
    svg.append('rect')
      .attr('width', width)
      .attr('height', height)
      .attr('fill', 'url(#graph-dot-grid)')

    // Zoom + pan layer
    const g = svg.append('g')
    svg.call(
      d3.zoom()
        .scaleExtent([0.1, 5])
        .on('zoom', event => g.attr('transform', event.transform))
    )

    if (!graphData.nodes.length) {
      svg.append('text')
        .attr('x', width / 2).attr('y', height / 2)
        .attr('text-anchor', 'middle')
        .attr('fill', '#9ca3af').attr('font-size', 14)
        .text('No wiki pages yet — ingest some documents first.')
      return
    }

    // Deep-copy data so D3 can mutate x/y without touching state
    const nodes = graphData.nodes.map(n => ({ ...n }))
    const links = graphData.edges.map(e => ({ ...e }))

    // Force simulation
    const sim = d3.forceSimulation(nodes)
      .force('link', d3.forceLink(links).id(d => d.id).distance(110))
      .force('charge', d3.forceManyBody().strength(-310))
      .force('center', d3.forceCenter(width / 2, height / 2))
      .force('collision', d3.forceCollide(24))
    simRef.current = sim

    // Edges
    const link = g.append('g')
      .selectAll('line').data(links).join('line')
      .attr('stroke', theme.edge)
      .attr('stroke-opacity', isDark ? 0.7 : 0.9)
      .attr('stroke-width', 1.2)

    // Nodes
    const node = g.append('g')
      .selectAll('circle').data(nodes).join('circle')
      .attr('r', 9)
      .attr('fill', d => NODE_COLOR[d.type] ?? '#57534e')
      .attr('stroke', theme.nodeStroke)
      .attr('stroke-width', 2.5)
      .attr('paint-order', 'stroke')
      .style('cursor', 'pointer')
      .call(
        d3.drag()
          .on('start', (event, d) => {
            if (!event.active) sim.alphaTarget(0.3).restart()
            d.fx = d.x; d.fy = d.y
          })
          .on('drag', (event, d) => { d.fx = event.x; d.fy = event.y })
          .on('end', (event, d) => {
            if (!event.active) sim.alphaTarget(0)
            d.fx = null; d.fy = null
          })
      )
      .on('click', (_, d) => {
        onSelectPage?.({ name: d.id, section: d.type })
      })
      .on('mouseover', (event, d) => {
        d3.select(event.currentTarget)
          .attr('r', 14)
          .attr('stroke', theme.edgeStrong)
          .attr('stroke-width', 3)
        setTooltip({ name: d.id, type: d.type, x: event.clientX, y: event.clientY })
      })
      .on('mousemove', event => {
        setTooltip(t => t ? { ...t, x: event.clientX, y: event.clientY } : null)
      })
      .on('mouseout', event => {
        d3.select(event.currentTarget)
          .attr('r', 9)
          .attr('stroke', theme.nodeStroke)
          .attr('stroke-width', 2.5)
        setTooltip(null)
      })

    // Labels
    const label = g.append('g')
      .selectAll('text').data(nodes).join('text')
      .text(d => d.id.replace(/-/g, ' '))
      .attr('font-size', 10)
      .attr('fill', theme.label)
      .attr('text-anchor', 'middle')
      .attr('dy', 24)
      .style('pointer-events', 'none')
      .style('user-select', 'none')

    sim.on('tick', () => {
      link
        .attr('x1', d => d.source.x).attr('y1', d => d.source.y)
        .attr('x2', d => d.target.x).attr('y2', d => d.target.y)
      node.attr('cx', d => d.x).attr('cy', d => d.y)
      label.attr('x', d => d.x).attr('y', d => d.y)
    })
  }

  return (
    <div ref={containerRef} className="relative flex-1 min-h-0 bg-paper dark:bg-paper-dark">

      {error && (
        <div className="absolute inset-0 flex items-center justify-center text-red-500 text-sm">
          {error}
        </div>
      )}

      {/* Legend */}
      <div className="absolute top-4 right-4 z-10 bg-white/85 dark:bg-stone-900/85 border border-kosh-line/80 dark:border-stone-700/80 p-3 text-xs shadow-sm backdrop-blur-sm">
        {Object.entries(NODE_COLOR).map(([type, color]) => (
          <div key={type} className="flex items-center gap-2 mb-1 last:mb-0">
            <span className="w-2.5 h-2.5 flex-shrink-0 rounded-full ring-1 ring-black/10 dark:ring-white/15" style={{ backgroundColor: color }} />
            <span className="text-stone-600 dark:text-stone-300 capitalize">{type}</span>
          </div>
        ))}
      </div>

      {/* Controls hint */}
      <div className="absolute bottom-4 left-4 text-xs text-stone-400 dark:text-stone-500 pointer-events-none font-sans">
        Scroll to zoom · Drag to pan · Click a node to open the page
      </div>

      <svg ref={svgRef} className="w-full h-full" />

      {/* Hover tooltip */}
      {tooltip && (
        <div
          className="fixed z-20 bg-stone-950/95 dark:bg-stone-100/95 text-stone-50 dark:text-stone-900 text-xs px-2 py-1 pointer-events-none border border-stone-700 dark:border-stone-300 shadow-sm"
          style={{ left: tooltip.x + 14, top: tooltip.y - 10 }}
        >
          {tooltip.name}
          <span className="ml-1 opacity-60">({tooltip.type})</span>
        </div>
      )}
    </div>
  )
}
