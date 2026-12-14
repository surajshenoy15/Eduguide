// Minimal, safe Markdown: **bold**, _italic_, `code`, links, bullet and numbered lists.
import React from 'react'
function inline(text, keyBase) {
  const parts = text.split(/(\[[^\]\n]{1,200}\]\(https?:\/\/[^\s)]{1,500}\)|\*\*[^*]+\*\*|`[^`]+`|_[^_]+_)/g)
  return parts.map((p, i) => {
    const k = keyBase + '-' + i
    const link = p.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/)
    if (link) return <a key={k} href={link[2]} target="_blank" rel="noopener noreferrer">{link[1]}</a>
    if (/^\*\*[^*]+\*\*$/.test(p)) return <strong key={k}>{p.slice(2, -2)}</strong>
    if (/^`[^`]+`$/.test(p)) return <code key={k}>{p.slice(1, -1)}</code>
    if (/^_[^_]+_$/.test(p)) return <em key={k}>{p.slice(1, -1)}</em>
    return p
  })
}
export function Markdown({text}) {
  const blocks = []
  let list = null
  text.split('\n').forEach((line, i) => {
    const bullet = line.match(/^\s*[-*•]\s+(.*)/)
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)/)
    if (bullet || numbered) {
      const type = bullet ? 'ul' : 'ol'
      if (!list || list.type !== type) { list = {type, items: []}; blocks.push(list) }
      list.items.push((bullet || numbered)[1])
    } else {
      list = null
      if (line.trim()) blocks.push({type: 'p', text: line})
    }
  })
  return blocks.map((b, i) => {
    if (b.type === 'p') return <p key={i}>{inline(b.text, i)}</p>
    const Tag = b.type
    return <Tag key={i}>{b.items.map((it, j) => <li key={j}>{inline(it, i + '-' + j)}</li>)}</Tag>
  })
}

