// Small, safe markdown for agent answers: HTML is escaped first, then a known subset is rendered
// (paragraphs, **bold**, *italic*, `code`, lists, tables, headings, quotes, rules, safe links).

const ESC = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
const esc = s => s.replace(/[&<>"']/g, c => ESC[c]);
const NUMCELL = /^[−\-+~≈]?\s?[\d\s\u00a0.,]+\s?(%|pp|п\.п\.|f\.p\.|mln|млн|mlrd|млрд|so'm|so&#39;m|сум|UZS|k)?(\s?(so'm|so&#39;m|сум))?$/i;

function inline(s) {
  const codes = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => `\u0000${codes.push(c) - 1}\u0000`);
  s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, txt, url) => {
    const u = url.replace(/&amp;/g, '&');
    if (!/^(https?:\/\/|#\/|\/(?!\/))/i.test(u)) return txt;
    const ext = /^https?:/i.test(u) ? ' target="_blank" rel="noopener noreferrer"' : '';
    return `<a href="${url}"${ext}>${txt}</a>`;
  });
  s = s.replace(/\*\*(?!\s)(.+?)\*\*/g, '<strong>$1</strong>').replace(/__(?!\s)(.+?)__/g, '<strong>$1</strong>');
  s = s.replace(/(^|[^*\w])\*(?![\s*])([^*]+?)\*(?!\w)/g, '$1<em>$2</em>');
  s = s.replace(/(^|[^\w&])_(?![\s_])([^_]+?)_(?!\w)/g, '$1<em>$2</em>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[+i]}</code>`);
}

const cells = row => row.trim().replace(/^\|/, '').replace(/\|$/, '').split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, '|'));

function table(head, sep, body) {
  const al = cells(sep).map(c => /^:-+:$/.test(c) ? 'center' : /-+:$/.test(c) ? 'right' : '');
  const th = cells(head).map((c, i) => `<th${al[i] ? ` style="text-align:${al[i]}"` : ''}>${inline(c)}</th>`).join('');
  const tr = body.map(r => '<tr>' + cells(r).map((c, i) => {
    const num = al[i] === 'right' || (!al[i] && NUMCELL.test(c) && /\d/.test(c));
    return `<td${num ? ' class="num"' : al[i] === 'center' ? ' style="text-align:center"' : ''}>${inline(c)}</td>`;
  }).join('') + '</tr>').join('');
  return `<div class="md-table"><table><thead><tr>${th}</tr></thead><tbody>${tr}</tbody></table></div>`;
}

export function md(src) {
  const lines = esc(String(src ?? '')).replace(/\r/g, '').split('\n');
  const out = [];
  const isBlock = l => /^```/.test(l) || /^#{1,4}\s/.test(l) || /^\s*[-*•]\s+/.test(l) || /^\s*\d+[.)]\s+/.test(l) ||
    /^&gt;\s?/.test(l) || /^\s*\|.*\|\s*$/.test(l) || /^\s*(-{3,}|\*{3,})\s*$/.test(l);
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      out.push(`<pre><code>${buf.join('\n')}</code></pre>`);
    } else if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      const head = l, sep = lines[i + 1], body = [];
      i += 2;
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) body.push(lines[i++]);
      out.push(table(head, sep, body));
    } else if (/^#{1,4}\s/.test(l)) {
      const n = l.match(/^#+/)[0].length;
      out.push(`<h${Math.min(n + 2, 6)}>${inline(l.replace(/^#+\s*/, ''))}</h${Math.min(n + 2, 6)}>`);
      i++;
    } else if (/^\s*[-*•]\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) items.push(`<li>${inline(lines[i++].replace(/^\s*[-*•]\s+/, ''))}</li>`);
      out.push(`<ul>${items.join('')}</ul>`);
    } else if (/^\s*\d+[.)]\s+/.test(l)) {
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) items.push(`<li>${inline(lines[i++].replace(/^\s*\d+[.)]\s+/, ''))}</li>`);
      out.push(`<ol>${items.join('')}</ol>`);
    } else if (/^&gt;\s?/.test(l)) {
      const buf = [];
      while (i < lines.length && /^&gt;\s?/.test(lines[i])) buf.push(inline(lines[i++].replace(/^&gt;\s?/, '')));
      out.push(`<blockquote>${buf.join('<br>')}</blockquote>`);
    } else if (/^\s*(-{3,}|\*{3,})\s*$/.test(l)) {
      out.push('<hr>');
      i++;
    } else if (!l.trim()) {
      i++;
    } else {
      const buf = [];
      while (i < lines.length && lines[i].trim() && !isBlock(lines[i])) buf.push(inline(lines[i++]));
      if (!buf.length) buf.push(inline(lines[i++]));
      out.push(`<p>${buf.join('<br>')}</p>`);
    }
  }
  return out.join('');
}
