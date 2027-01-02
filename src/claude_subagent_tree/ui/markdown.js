'use strict';
// 小型 Markdown 渲染：直接创建 DOM 节点，不拼接 HTML，模型输出里的标签只会当文字显示。
const Markdown = (() => {
  const INLINE = /(`+)([\s\S]*?[^`])\1(?!`)|!?\[([^\]\n]*)\]\(<?((?:[^()\s<>]|\([^()\n]*\)| (?!"))+)>?(?:\s+"[^"\n]*")?\)|\*\*([^\n]+?)\*\*|__([^\n_]+?)__(?!\w|\.\w)|(?<![\w*])\*([^\s*][^*\n]*?)\*(?![\w*])|~~([^\n]+?)~~|(https?:\/\/(?:[^\s<>"'`，。；、（）()[\]]|\([^\s<>()]*\))+)|((?<![A-Za-z])[A-Za-z]:[\\/][^\s"'`<>|*?，。；：、（）()[\]]+)/g;

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function pathNode(tag, text, target) {
    const n = el(tag, '', text);
    n.dataset.cand = target ?? text; // 之后由 app.js 核实路径是否存在，存在才变成可点击
    return n;
  }
  function inline(parent, text) {
    let last = 0;
    for (const m of text.matchAll(INLINE)) {
      if (m.index > last) parent.append(text.slice(last, m.index));
      last = m.index + m[0].length;
      if (m[1]) parent.append(pathNode('code', m[2].trim()));
      else if (m[4] !== undefined) {
        if (/^https?:\/\//i.test(m[4])) parent.append(link(m[3] || m[4], m[4]));
        else { const a = pathNode('span', '', m[4]); if (m[0][0] === '!') a.dataset.pic = 1; inline(a, m[3] || m[4]); a.querySelectorAll('[data-cand]').forEach(x => delete x.dataset.cand); parent.append(a); }
      }
      else if (m[5] || m[6]) { const b = el('strong'); inline(b, m[5] || m[6]); parent.append(b); }
      else if (m[7]) { const i = el('em'); inline(i, m[7]); parent.append(i); }
      else if (m[8]) { const s = el('s'); inline(s, m[8]); parent.append(s); }
      else if (m[9]) { const url = m[9].replace(/[.,;:!?]+$/, ''); parent.append(link(url, url)); last -= m[9].length - url.length; } // 句末标点不算网址
      else if (m[10]) parent.append(pathNode('span', m[10]));
    }
    if (last < text.length) parent.append(text.slice(last));
  }
  function link(text, url) {
    const a = el('a', 'ext', text);
    a.dataset.url = url; a.title = url; a.tabIndex = 0; a.setAttribute('role', 'link');
    return a;
  }
  const cells = row => row.trim().replace(/^\||\|$/g, '').split(/(?<!\\)\|/).map(c => c.trim().replace(/\\\|/g, '|'));
  const isRule = s => /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(s) && s.includes('-');

  function render(src) {
    const root = el('div', 'md');
    blocks(root, String(src || '').replace(/\r\n?/g, '\n').split('\n'), 0);
    return root;
  }
  function blocks(root, lines, depth) {
    let i = 0, para = [];
    const flush = () => {
      if (!para.length) return;
      const p = el('p');
      para.forEach((l, k) => { if (k) p.append(el('br')); inline(p, l.trim()); });
      root.append(p); para = [];
    };
    while (i < lines.length) {
      const line = lines[i];
      let m;
      if ((m = line.match(/^\s*(`{3,}|~{3,})\s*([^`]*)$/))) {
        flush();
        const close = new RegExp('^\\s*' + m[1][0] + '{' + m[1].length + ',}\\s*$'), body = [];
        for (i++; i < lines.length && !close.test(lines[i]); i++) body.push(lines[i]);
        i++;
        root.append(codeBlock(body.join('\n'), m[2].trim()));
        continue;
      }
      if (!line.trim()) { flush(); i++; continue; }
      if ((m = line.match(/^\s{0,3}(#{1,6})\s+(.*?)\s*#*$/))) { flush(); const h = el('h' + Math.min(6, m[1].length + 1)); inline(h, m[2]); root.append(h); i++; continue; }
      if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); root.append(el('hr')); i++; continue; }
      if (line.includes('|') && i + 1 < lines.length && isRule(lines[i + 1]) && lines[i + 1].includes('|')) {
        flush();
        const wrap = el('div', 'tablewrap'), table = el('table'), tr = el('tr');
        cells(line).forEach(c => { const th = el('th'); inline(th, c); tr.append(th); });
        table.append(tr);
        for (i += 2; i < lines.length && lines[i].includes('|') && lines[i].trim(); i++) {
          const r = el('tr'); cells(lines[i]).forEach(c => { const td = el('td'); inline(td, c); r.append(td); }); table.append(r);
        }
        wrap.append(table); root.append(wrap);
        continue;
      }
      if (/^\s{0,3}>/.test(line)) {
        flush();
        const body = [];
        for (; i < lines.length && /^\s{0,3}>/.test(lines[i]); i++) body.push(lines[i].replace(/^\s{0,3}> ?/, ''));
        const q = el('blockquote'); depth < 8 ? blocks(q, body, depth + 1) : inline(q, body.join(' ')); root.append(q);
        continue;
      }
      if ((m = line.match(/^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/))) {
        flush();
        const base = m[1].length, ordered = /\d/.test(m[2]), list = el(ordered ? 'ol' : 'ul');
        if (ordered) list.start = parseInt(m[2], 10);
        while (i < lines.length) {
          const it = lines[i].match(/^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/);
          if (!it || it[1].length > base + 1 || it[1].length < base || /\d/.test(it[2]) !== ordered) break;
          const pad = it[1].length + it[2].length + 1, body = [it[3]];
          for (i++; i < lines.length; i++) {
            const indent = lines[i].match(/^\s*/)[0].length;
            if (!lines[i].trim()) {
              const next = lines[i + 1];
              if (next && next.trim() && next.match(/^\s*/)[0].length > base + 1) { body.push(''); continue; }
              break;
            }
            if (indent > base + 1) body.push(lines[i].slice(Math.min(indent, pad)));
            else break;
          }
          const li = el('li'), task = body[0].match(/^\[([ xX])\]\s+(.*)$/);
          if (task) { body[0] = task[2]; li.className = task[1] === ' ' ? 'todo' : 'todo done'; }
          depth < 8 ? blocks(li, body, depth + 1) : inline(li, body.join(' '));
          list.append(li);
          while (i < lines.length && !lines[i].trim() && lines[i + 1] && /^(\s*)([-*+]|\d{1,9}[.)])\s+/.test(lines[i + 1])) i++;
        }
        root.append(list);
        continue;
      }
      para.push(line); i++;
    }
    flush();
  }
  function codeBlock(text, lang) {
    const pre = el('pre'); if (lang) pre.dataset.lang = lang.split(/\s/)[0];
    pre.append(el('code', '', text));
    return pre;
  }
  return { render, el };
})();
