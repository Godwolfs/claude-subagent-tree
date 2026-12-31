// Token 用量：左侧入口是全部项目的统计页，会话里的页签只看这一场
const U = { data: null, days: 30, project: '', metric: 'all', split: 'model', pageSplit: 'model', source: 'claude' }; // source：看 Claude、GPT 还是 Gemini 的
// 每行：日期、模型、思考强度、是否子代理，然后是回复数、没用到缓存的输入、写入缓存、从缓存读取、输出、其中的思考
// GPT 和 Gemini 的一行是调用，后面还有：完成的次数、没有记录用量的次数、完成的共用了多少秒
const DAY = 0, MODEL = 1, EFFORT = 2, SUB = 3, COUNT = 4;
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];
const sumUp = rows => { const s = { n: 0, fresh: 0, write: 0, read: 0, out: 0, think: 0, ok: 0, blank: 0, secs: 0 }; for (const r of rows) { s.n += r[4]; s.fresh += r[5]; s.write += r[6]; s.read += r[7]; s.out += r[8]; s.think += r[9]; s.ok += r[10] || 0; s.blank += r[11] || 0; s.secs += r[12] || 0; } s.input = s.fresh + s.write + s.read; s.all = s.input + s.out; return s; };
const hitRate = s => s.input ? s.read / s.input : null; // 缓存利用率：从缓存读取的占全部输入的比例
const numFmt = new Map(), compact = n => { const k = LANG ? 'en-US' : 'zh-CN'; if (!numFmt.has(k)) numFmt.set(k, new Intl.NumberFormat(k, { notation: 'compact', maximumSignificantDigits: 4 })); return n < 10000 ? Math.round(n).toLocaleString('en-US') : numFmt.get(k).format(n); };
const whole = n => Math.round(n).toLocaleString('en-US'), percent = x => x === null || Number.isNaN(x) ? '–' : x > .999 && x < 1 ? '>99.9%' : x > 0 && x < .0005 ? '<0.1%' : (x * 100).toFixed(1).replace(/\.0$/, x === 1 || !x ? '' : '.0') + '%';
const groupRows = (rows, key) => { const m = new Map(); for (const r of rows) { const k = key(r); if (!m.has(k)) m.set(k, []); m.get(k).push(r); } return m; };
const shortModel = m => m ? m.replace(/^claude-/, '') : t('uNoModel'), outside = () => U.source !== 'claude';
const perOne = s => s.n > s.blank ? s.out / (s.n - s.blank) : 0, meanTime = s => s.ok ? duration({ created: 1, finished: 1 + s.secs / s.ok }) : '–', noted = (s, v) => s.blank === s.n ? '–' : v; // 完全没有记录用量时不写成 0
const sources = again => segment([['claude', 'Claude'], ['codex', 'GPT'], ['agy', 'Gemini']], U.source, again);
const withSub = (rows, sub) => rows.map(r => [r[0], r[1], r[2], sub, ...r.slice(3)]);
const isoDay = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, dayFrom = (iso, by) => { const d = new Date(iso + 'T12:00'); d.setDate(d.getDate() + by); return isoDay(d); };

// ---------------- 颜色 ----------------
// 模型按全部用量排好的次序取色，换筛选条件时颜色不变；第六个起归入“其他”
const SLOTS = 5, modelClass = m => { const i = U.models.indexOf(m); return i >= 0 && i < SLOTS ? 'u-s' + (i + 1) : 'u-other'; };
const SPLITS = {
  model: { of: r => modelClass(r[MODEL]) === 'u-other' ? null : r[MODEL], order: () => [...U.models.slice(0, SLOTS), null], cls: k => k === null ? 'u-other' : modelClass(k), name: k => k === null ? t('uOther') : shortModel(k) },
  effort: { of: r => EFFORTS.includes(r[EFFORT]) ? r[EFFORT] : r[EFFORT] ? '?' : '', order: () => [...EFFORTS, '?', ''], cls: k => EFFORTS.includes(k) ? 'u-e' + (EFFORTS.indexOf(k) + 1) : 'u-other', name: k => k === '?' ? t('uOther') : k || t('uNoEffort') },
  role: { of: r => r[SUB], order: () => [0, 1], cls: k => k ? 'u-s2' : 'u-s1', name: k => t(k ? 'subs' : 'main') },
};
// 四种 token，按占比从大到小固定次序
const PARTS = [['read', 'u-s1', 'uRead'], ['write', 'u-s2', 'uWrite'], ['fresh', 'u-s3', 'uFresh'], ['out', 'u-s4', 'uOut']];

// ---------------- 图 ----------------
const svgEl = (name, attrs, text) => { const n = document.createElementNS('http://www.w3.org/2000/svg', name); for (const k in attrs) n.setAttribute(k, attrs[k]); if (text !== undefined) n.textContent = text; return n; };
// 按实际宽度画，宽度变了就重画，文字才不会被拉伸
function plot(draw, label) {
  const box = el('div', 'uplot'); let last = 0;
  new ResizeObserver(() => { const w = Math.floor(box.clientWidth); if (w > 60 && w !== last) { last = w; const s = draw(w); s.setAttribute('role', 'img'); s.setAttribute('aria-label', label); box.replaceChildren(s); } }).observe(box); return box;
}
const scaleTop = max => { if (!max) return 1; const p = 10 ** Math.floor(Math.log10(max)); return [1, 2, 2.5, 4, 5, 8, 10].find(k => k * p >= max) * p; };
const legend = items => { const n = el('div', 'ulegend'); for (const [cls, name] of items) { const x = el('span'); x.append(el('i', cls), name); n.append(x); } return n; };
// 鼠标移到图上时的说明；rows 是 [颜色, 名称, 数值]
function showTip(x, y, head, rows) {
  const n = $('utip'); n.replaceChildren(el('div', 'uthead', head), ...rows.map(([cls, name, value]) => { const r = el('div', 'utrow'); r.append(el('i', cls || 'none'), el('b', '', value), el('span', '', name)); return r; })); n.hidden = false;
  const z = P.font / 100, w = n.offsetWidth, h = n.offsetHeight; n.style.left = Math.max(6, Math.min(innerWidth / z - w - 8, x / z + 14 + w > innerWidth / z ? x / z - w - 14 : x / z + 14)) + 'px'; n.style.top = Math.max(6, Math.min(innerHeight / z - h - 8, y / z - h / 2)) + 'px';
}
const hideTip = () => { $('utip').hidden = true; };
function tipOn(node, head, rows) {
  node.addEventListener('pointermove', e => showTip(e.clientX, e.clientY, head, rows)); node.addEventListener('pointerleave', hideTip);
  node.addEventListener('focus', () => { const r = node.getBoundingClientRect(); showTip(r.right, r.top + r.height / 2, head, rows); }); node.addEventListener('blur', hideTip);
}
// 横轴是日期的图共用的外框：网格、刻度、日期和逐日的悬停区。tip(i) 给出这一天的说明
function timeFrame(w, slots, top, ticks, format, tip, floor = 0) {
  const H = 208, L = 58, R = 14, T = 12, B = 24, s = svgEl('svg', { style: `width:${w}px;height:${H}px`, tabindex: 0 }), pw = w - L - R, ph = H - T - B, band = pw / slots.length, x = i => L + band * (i + .5), y = v => T + ph * (1 - (v - floor) / (top - floor));
  for (const v of ticks) s.append(svgEl('line', { x1: L, x2: w - R, y1: y(v), y2: y(v), class: v === floor ? 'uaxis' : 'ugrid' }), svgEl('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, format(v)));
  const step = Math.max(1, Math.ceil(slots.length / Math.max(2, Math.floor(pw / 62)))); slots.forEach((d, i) => { if ((slots.length - 1 - i) % step === 0) s.append(svgEl('text', { x: x(i), y: H - 6, 'text-anchor': 'middle' }, d.label)); });
  const marks = svgEl('g'), line = svgEl('line', { y1: T, y2: T + ph, class: 'ucross', visibility: 'hidden' }), hit = svgEl('rect', { x: L, y: 0, width: pw, height: H, fill: 'transparent' }); s.append(line, marks, hit);
  let at = -1; const show = (i, px, py) => { at = i; line.setAttribute('x1', x(i)); line.setAttribute('x2', x(i)); line.setAttribute('visibility', 'visible'); showTip(px, py, slots[i].name, tip(i)); }, hide = () => { line.setAttribute('visibility', 'hidden'); hideTip(); };
  hit.addEventListener('pointermove', e => { const r = s.getBoundingClientRect(); show(Math.max(0, Math.min(slots.length - 1, Math.floor(((e.clientX - r.left) / r.width * w - L) / band))), e.clientX, e.clientY); }); hit.addEventListener('pointerleave', hide); s.addEventListener('blur', hide);
  s.addEventListener('keydown', e => { if (!/^Arrow(Left|Right)$/.test(e.key) || e.altKey) return; e.preventDefault(); const i = Math.max(0, Math.min(slots.length - 1, at < 0 ? slots.length - 1 : at + (e.key === 'ArrowRight' ? 1 : -1))), r = s.getBoundingClientRect(); show(i, r.left + x(i) / w * r.width, r.top + r.height / 2); });
  return { s, marks, x, y, band, ph, T };
}
// 日期分格：天数很多时按周合并
function daySlots(rows, from, to) {
  const days = []; for (let d = from; d <= to && days.length < 4000; d = dayFrom(d, 1)) days.push(d);
  const weekly = days.length > 62, out = [], by = groupRows(rows, r => r[DAY]);
  for (const d of days) { if (!weekly || !out.length || new Date(d + 'T12:00').getDay() === 1) out.push({ label: d.slice(5), name: d, rows: [] }); const s = out.at(-1); s.rows.push(...(by.get(d) || [])); if (weekly) s.name = s.name.split(' ')[0] + ' ~ ' + d; }
  return out;
}
const amount = s => U.metric === 'n' ? s.n : U.metric === 'in' ? s.input : U.metric === 'out' ? s.out : s.all, metrics = () => [['all', t('uBoth')], ['in', t('uIn')], ['out', t('uOut')], ['n', t(outside() ? 'uCalls' : 'uReplies')]], metricName = () => metrics().find(x => x[0] === U.metric)[1];
function dailyChart(slots, split) {
  const how = SPLITS[split], used = new Set(slots.flatMap(d => d.rows.map(how.of))), keys = how.order().filter(k => used.has(k));
  const cells = slots.map(d => { const g = groupRows(d.rows, how.of); return keys.map(k => amount(sumUp(g.get(k) || []))); }), totals = cells.map(c => c.reduce((a, b) => a + b, 0)), most = Math.max(...totals), top = U.metric === 'n' ? Math.max(4, Math.ceil(scaleTop(most) / 4) * 4) : scaleTop(most); // 次数的刻度取整数
  const box = el('div'); if (keys.length > 1) box.append(legend(keys.map(k => [how.cls(k), how.name(k)])));
  box.append(plot(w => {
    const f = timeFrame(w, slots, top, [0, .25, .5, .75, 1].map(k => k * top), compact, i => [['', metricName(), compact(totals[i])], ...keys.map((k, j) => [how.cls(k), how.name(k), compact(cells[i][j])]).filter((_, j) => cells[i][j]).reverse()]);
    const bw = Math.max(2, Math.min(24, f.band * .72));
    cells.forEach((c, i) => {
      let v = 0; const last = c.findLastIndex(Boolean);
      c.forEach((n, j) => { if (!n) return; const y0 = f.y(v), y1 = f.y(v += n), gap = j === last ? 0 : Math.min(2, (y0 - y1) / 2), x = f.x(i) - bw / 2, h = Math.max(j === last ? 1 : 0, y0 - y1 - gap), y = y0 - h, r = j === last ? Math.min(4, bw / 2, h) : 0;
        f.marks.append(svgEl('path', { class: how.cls(keys[j]), d: `M${x} ${y0}V${y + r}q0 ${-r} ${r} ${-r}H${x + bw - r}q${r} 0 ${r} ${r}V${y0}z` })); });
    }); return f.s;
  }, t('uDaily'))); return box;
}
function cacheChart(slots) {
  const rate = slots.map(d => hitRate(sumUp(d.rows))), known = rate.filter(x => x !== null), low = Math.max(0, Math.floor(Math.min(...known) * 10) / 10 - (Math.min(...known) < .1 ? 0 : .1)), floor = low > .85 ? .8 : low;
  return plot(w => {
    const f = timeFrame(w, slots, 1, [0, .25, .5, .75, 1].map(k => floor + (1 - floor) * k), v => (v * 100).toFixed((1 - floor) * 100 % 20 ? 1 : 0) + '%', i => { const s = sumUp(slots[i].rows); return [['u-s1', t('uHit'), percent(rate[i])], ['', t('uRead'), compact(s.read)], ['', t('uInput'), compact(s.input)]]; }, floor);
    let d = '', on = false; rate.forEach((v, i) => { if (v === null) { on = false; return; } d += `${on ? 'L' : 'M'}${f.x(i)} ${f.y(v)}`; on = true; });
    f.marks.append(svgEl('path', { d, class: 'uline' }), ...rate.flatMap((v, i) => v === null || slots.length > 40 && i < slots.length - 1 && ((rate[i - 1] ?? null) !== null || rate[i + 1] !== null) ? [] : [svgEl('circle', { cx: f.x(i), cy: f.y(v), r: 4, class: 'udot' })])); return f.s;
  }, t('uHit'));
}
// 一整条按比例分成几段
function partBar(s) {
  const box = el('div'), bar = el('div', 'upart'), all = s.all || 1, parts = PARTS.filter(([k]) => s[k]);
  for (const [k, cls, name] of parts) { const p = s[k] / all, n = el('div', cls, p > .09 ? percent(p) : ''); n.style.flexGrow = p; n.tabIndex = 0; n.setAttribute('aria-label', `${t(name)} ${whole(s[k])} ${percent(p)}`); tipOn(n, t(name), [['', t('uShare'), percent(p)], ['', 'token', whole(s[k])]]); bar.append(n); }
  const list = el('div', 'uparts'); for (const [k, cls, name] of PARTS) { const x = el('div'), h = el('span'); h.append(el('i', cls), t(name)); x.append(h, el('b', '', compact(s[k])), el('small', '', percent(s[k] / all))); x.title = t(name + 'Tip'); list.append(x); }
  box.append(bar, list); return box;
}
// 横向的条，一行一个；rows 是 [名称, 颜色, 数值, 显示的数值, 说明, 占比]
function barList(rows, top) {
  const box = el('div', 'ubars'); for (const [name, cls, v, shown, tip, share] of rows) {
    const r = el('div', 'ubar'), track = el('div', 'utrack'), fill = el('i', cls); fill.style.width = Math.max(v ? .4 : 0, v / (top || 1) * 100) + '%'; track.append(fill, el('b', '', shown)); r.append(el('span', '', name), track, el('small', '', share || '')); r.tabIndex = 0; tipOn(r, name, tip); box.append(r);
  } return box;
}

// ---------------- 表 ----------------
// items：{ name, note, cls, rows, open }。最多先列 12 行
function useTable(items, first, key, single) { // single：一行就是一次调用，不列次数
  const far = outside(), all = items.reduce((n, x) => n + amount(x.sum), 0) || 1, top = Math.max(...items.map(x => amount(x.sum)), 1), wrap = el('div', 'tablewrap'), table = el('table', 'utable'), cols = [first, t('uTotal'), t('uIn'), t('uOut'), ...(single ? [] : [t(far ? 'uCalls' : 'uReplies')]), t('uShare'), ...(single ? [t('uSpan')] : far ? [t('uDone'), t('uTime')] : [t('uPerReply')]), t('uHit')];
  const headRow = el('tr'); for (const [i, c] of cols.entries()) { const h = el('th', i ? 'num' : '', c); if (c === t('uHit')) h.title = t('uHitTip'); if (c === t('uShare')) h.title = metricName(); headRow.append(h); } const head = el('thead'); head.append(headRow);
  const body = el('tbody'), make = x => {
    const r = el('tr'), name = el('td', 'uname'), title = x.open ? btn(x.name, x.open, 'linkish', x.tip || x.name) : el('span', '', x.name); if (x.cls) title.prepend(el('i', x.cls)); name.append(title); if (x.note) name.append(el('small', '', x.note));
    const bar = el('div', 'umini'), fill = el('i'); fill.style.width = amount(x.sum) / top * 100 + '%'; bar.append(fill); name.append(bar);
    const m = x.sum, cells = [noted(m, compact(m.all)), noted(m, compact(m.input)), noted(m, compact(m.out)), ...(single ? [] : [whole(m.n)]), percent(amount(m) / all), ...(single ? [meanTime(m)] : far ? [whole(m.ok), meanTime(m)] : [compact(perOne(m))]), percent(hitRate(m))]; r.append(name, ...cells.map((c, i) => { const d = el('td', 'num', c); if (i < 3) d.title = whole([m.all, m.input, m.out][i]); return d; })); return r;
  };
  const cut = items.length > 12 && !S.open.has(key), shown = cut ? items.slice(0, 12) : items; body.append(...shown.map(make)); table.append(head, body); wrap.append(table); const box = el('div'); box.append(wrap);
  if (cut) { const m = btn(t('uMore', { n: items.length - 12 }), () => { S.open.add(key); body.append(...items.slice(12).map(make)); m.remove(); }, 'fmore'); box.append(m); } return box;
}
const ranked = items => items.map(x => ({ ...x, sum: sumUp(x.rows) })).filter(x => x.sum.n).sort((a, b) => amount(b.sum) - amount(a.sum));
function card(title, note, ...nodes) { const c = el('section', 'ucard'), h = el('div', 'uhead'); h.append(el('h3', '', title)); if (note) h.append(note instanceof Node ? note : el('small', '', note)); c.append(h, ...nodes); return c; }
const tile = (label, v, note, tip) => { const n = el('div', 'utile'); n.append(el('span', '', label), el('b', '', v)); if (note) n.append(el('small', '', note)); if (tip) n.title = tip; return n; };

// 统计页和会话页签共用的部分。from、to 是图上的起止日期，redraw 在换选项后重画
function statCards(rows, from, to, split, setSplit) {
  const s = sumUp(rows), out = [], models = ranked([...groupRows(rows, r => r[MODEL])].map(([k, v]) => ({ key: k, name: shortModel(k), cls: modelClass(k), rows: v }))), slots = daySlots(rows, from, to); if (outside() && split === 'role') split = 'model';
  // 模型用量：各用了多少、占多少
  const all = amount(s) || 1; out.push(card(t('uByModel'), t('uMeasure', { m: metricName() }), barList(models.map(m => [m.name, m.cls, amount(m.sum), `${compact(amount(m.sum))}`, [['', t('uShare'), percent(amount(m.sum) / all)], ['', t('uTotal'), whole(m.sum.all)], ['', t('uIn'), whole(m.sum.input)], ['', t('uOut'), whole(m.sum.out)], ['', t(outside() ? 'uCalls' : 'uReplies'), whole(m.sum.n)], ['', t('uHit'), percent(hitRate(m.sum))]], percent(amount(m.sum) / all)]), amount(models[0]?.sum || s))));
  if (slots.length > 1) {
    const pick = segment(Object.keys(SPLITS).filter(k => k !== 'role' || !outside()).map(k => [k, t('uSplit_' + k)]), split, setSplit), days = [...slots].reverse().filter(d => d.rows.length).map(d => ({ name: d.name, rows: d.rows, sum: sumUp(d.rows) })), more = el('details', 'udata'); more.append(el('summary', '', t('uData'))); more.open = !!U.table; more.ontoggle = () => { if (more.isConnected) U.table = more.open; if (more.open && more.children.length < 2) more.append(useTable(days, t('uDay'), 'u:days')); };
    out.push(card(t('uDaily'), pick, dailyChart(slots, split), more));
  }
  if (s.input) { const cache = card(t('uHit'), t('uHitTip')); if (slots.filter(d => sumUp(d.rows).input).length > 1) cache.append(cacheChart(slots));
  cache.append(el('h4', '', t('uHitModel')), barList(models.filter(m => m.sum.input).map(m => [m.name, m.cls, hitRate(m.sum) || 0, percent(hitRate(m.sum)), [['', t('uRead'), whole(m.sum.read)], ['', t('uWrite'), whole(m.sum.write)], ['', t('uFresh'), whole(m.sum.fresh)]]]), 1)); out.push(cache, card(t('uParts'), '', partBar(s))); }
  const pairs = ranked([...groupRows(rows, r => r[MODEL] + '|' + r[EFFORT])].map(([k, v]) => { const [m, e] = k.split('|'); return { name: `${shortModel(m)} · ${e || t('uNoEffort')}`, cls: modelClass(m), rows: v }; }));
  out.push(card(t('uPairs'), '', useTable(pairs, t('uPair'), 'u:pairs'))); return out;
}
function tiles(rows, extra) {
  const s = sumUp(rows), n = el('div', 'utiles'), far = outside(), done = far ? t('uDoneNote', { n: whole(s.ok), t: meanTime(s) }) + ' · ' : ''; n.append(tile(t('uTotal'), noted(s, compact(s.all)), s.blank ? t('uBlank', { n: whole(s.blank) }) : whole(s.all), t('uTotalTip')), tile(t('uIn'), noted(s, compact(s.input)), t('uInNote', { p: percent(s.all ? s.input / s.all : null) }), t('uInTip')), tile(t('uOut'), noted(s, compact(s.out)), t('uThink', { p: percent(s.out ? s.think / s.out : null) })), tile(t('uHit'), percent(hitRate(s)), t('uHitNote', { n: compact(s.fresh + s.write) }), t('uHitTip')), tile(t(far ? 'uCalls' : 'uReplies'), whole(s.n), done + extra)); return n;
}
// 几句由数据算出来的结论
function findings(rows, sessions, before, loose) {
  const s = sumUp(rows), out = []; if (!s.n) return null; if (outside()) return callFindings(rows, s, loose); const share = x => percent(x / s.all);
  const models = ranked([...groupRows(rows, r => r[MODEL])].map(([k, v]) => ({ name: shortModel(k), rows: v }))); const lead = models.slice().sort((a, b) => b.sum.all - a.sum.all)[0]; out.push(t('fModel', { m: lead.name, p: share(lead.sum.all), n: models.length }));
  if (before && before.all) { const d = s.all / before.all - 1; out.push(t(d >= 0 ? 'fMore' : 'fLess', { p: percent(Math.abs(d)), n: compact(before.all) })); }
  out.push(t('fSplit', { i: compact(s.input), p: share(s.input), o: compact(s.out), q: share(s.out) }));
  const sub = sumUp(rows.filter(r => r[SUB])); if (sub.n && sub.n < s.n) out.push(t('fSub', { p: share(sub.all), o: percent(s.out ? sub.out / s.out : 0) }));
  const days = [...groupRows(rows, r => r[DAY])].map(([d, v]) => [d, sumUp(v).all]).sort((a, b) => b[1] - a[1]); if (days.length > 2) out.push(t('fDay', { d: days[0][0], p: share(days[0][1]), n: compact(days[0][1]), a: compact(s.all / days.length) }));
  out.push(t('fCache', { p: percent(hitRate(s)), w: percent(s.input ? s.write / s.input : 0), f: percent(s.input ? s.fresh / s.input : 0) }));
  const worst = (sessions || []).filter(x => x.sum.n >= 20).sort((a, b) => hitRate(a.sum) - hitRate(b.sum))[0]; if (worst && sessions.length > 2) out.push(t('fWorst', { s: worst.name.slice(0, 40), p: percent(hitRate(worst.sum)) }));
  const by = groupRows(rows, r => r[EFFORT]), each = EFFORTS.filter(e => by.has(e)).map(e => { const x = sumUp(by.get(e)); return `${e} ${compact(x.out / x.n)}`; }); if (each.length > 1) out.push(t('fEffort', { list: each.join(LANG ? ', ' : '，') }));
  const list = el('ul', 'ufind'); list.append(...out.map(x => el('li', '', x))); return card(t('uFindings'), '', list);
}

function callFindings(rows, s, loose) { // loose：找不到对应会话的次数
  const by = k => ranked([...groupRows(rows, r => r[k])].map(([name, v]) => ({ name, rows: v }))).sort((a, b) => b.sum.n - a.sum.n), models = by(MODEL), efforts = by(EFFORT).filter(x => x.name), out = [t('jCount', { n: whole(s.n), k: whole(s.ok), p: percent(s.ok / s.n), t: meanTime(s) })];
  out.push(t('jModel', { m: shortModel(models[0].name), p: percent(models[0].sum.n / s.n), n: models.filter(x => x.name).length })); if (efforts.length) out.push(t('jEffort', { list: efforts.map(x => t('jTimes', { e: x.name, n: whole(x.sum.n) })).join(LANG ? ', ' : '，') }));
  if (s.input) out.push(t('fSplit', { i: compact(s.input), p: percent(s.input / s.all), o: compact(s.out), q: percent(s.out / s.all) }), t('fCache', { p: percent(hitRate(s)), w: percent(s.write / s.input), f: percent(s.fresh / s.input) })); if (s.blank) out.push(t('jBlank', { n: whole(s.blank) })); if (loose) out.push(t('jLoose', { n: whole(loose) }));
  const list = el('ul', 'ufind'); list.append(...out.map(x => el('li', '', x))); return card(t('uFindings'), '', list);
}

// ---------------- 全部项目的统计页 ----------------
async function showUsage() {
  if (S.page !== 'usage') { showNew(); markPage('usage'); $('composer').hidden = true; put(el('div', 'hint', t('loading'))); }
  const token = S.token, r = await call('usage', null); if (token !== S.token || S.page !== 'usage') return;
  U.data = r; drawUsage();
}
function drawUsage() {
  const r = U.data, all = outside() ? r.calls.map(c => ({ ...c, main: c[U.source], agents: [], subs: 0, listed: true })).filter(c => c.main.length) : r.sessions, keep = $('scroll').scrollTop, today = isoDay(new Date()), cut = U.days ? dayFrom(today, 1 - U.days) : '', old = U.days ? dayFrom(today, 1 - 2 * U.days) : '', again = (k, v) => { U[k] = v; drawUsage(); }; U.models = outside() ? r.outside[U.source] : r.models;
  const names = new Map(), folder = s => (s.cwd || '?').toLowerCase(); for (const s of all) if (!names.has(folder(s))) names.set(folder(s), s.project); if (U.project && !names.has(U.project)) U.project = '';
  const rowsOf = s => [...withSub(s.main, 0), ...withSub(s.agents, 1)], mine = all.filter(s => !U.project || folder(s) === U.project).map(s => ({ s, every: rowsOf(s) })).map(x => ({ ...x, rows: x.every.filter(w => w[DAY] >= cut) })).filter(x => x.rows.length || U.days), rows = mine.flatMap(x => x.rows);
  const same = new Map(); for (const v of names.values()) same.set(v, (same.get(v) || 0) + 1);
  const bar = el('div', 'bar'); bar.append(sources(v => again('source', v)), segment([[1, t('uToday')], [7, t('uDays', { n: 7 })], [30, t('uDays', { n: 30 })], [0, t('uEver')]], U.days, v => again('days', v)),
    dropdown([['', t('uProjects')], ...[...names].map(([k, v]) => [k, same.get(v) > 1 ? `${v} (${all.find(s => folder(s) === k).cwd})` : v])], U.project, v => again('project', v), t('uProject')),
    segment(metrics(), U.metric, v => again('metric', v)), el('i', 'gap'), btn(t('refresh'), showUsage, 'linkish')); views(bar);
  $('body').className = 'stats'; const out = []; if (!r.ready) out.push(el('div', 'none', t('uScanning')));
  if (!rows.length) { put(...out, el('div', 'hint', t('uNone'))); return; }
  const dates = rows.map(x => x[DAY]), from = U.days > 1 ? [cut, dates.reduce((a, b) => a < b ? a : b)].sort()[1] : dates.reduce((a, b) => a < b ? a : b), to = U.days ? today : dates.reduce((a, b) => a > b ? a : b);
  const talks = ranked(mine.map(({ s, rows }) => ({ name: s.title || s.id.slice(0, 8), note: `${s.project}${s.subs ? ' · ' + t('uSubsN', { n: s.subs }) : ''}`, tip: s.listed ? t('uOpen') : t('uFile'), rows, open: () => s.listed ? openUsage(s.id) : reveal(s.path) })));
  const prior = U.days ? sumUp(mine.flatMap(x => x.every.filter(w => w[DAY] >= old && w[DAY] < cut))) : null;
  out.push(tiles(rows, t('uTalksN', { n: talks.length })), findings(rows, talks, prior, outside() ? sumUp(mine.filter(x => !x.s.linked).flatMap(x => x.rows)).n : 0), ...statCards(rows, from, to, U.pageSplit, v => again('pageSplit', v)));
  if (!U.project) { const p = ranked([...groupRows(mine, x => folder(x.s))].map(([k, v]) => ({ name: names.get(k), note: v[0].s.cwd || '', tip: t('uOnly'), rows: v.flatMap(x => x.rows), open: () => { U.project = k; $('scroll').scrollTop = 0; drawUsage(); } }))); out.push(card(t('uByProject'), '', useTable(p, t('uProject'), 'u:projects'))); }
  out.push(card(t('uByTalk'), '', useTable(talks, t('uTalk'), 'u:talks')), el('p', 'unote', t(outside() ? 'jNote' : 'uNote'))); put(...out); $('scroll').scrollTop = keep;
}
async function openUsage(id) { await select(id); if (S.disc !== id) return; S.tab = 'usage'; S.agent = null; S.trace = null; S.back = []; drawHead(); await drawBody(); }

// ---------------- 会话里的页签 ----------------
function drawTalkUsage() {
  const r = S.usage, sides = ['claude', 'codex', 'agy'].filter(k => k === 'claude' ? r.agents.some(a => a.rows.length) : r.calls.some(c => c.agent === k)); if (!sides.includes(U.source)) U.source = sides[0] || 'claude'; // 这一场没有的一方不列出
  const far = outside(), agents = far ? r.calls.filter(c => c.agent === U.source).map(c => ({ ...c, id: c.key, copied: 0, rows: withSub(c.rows, 0) })) : r.agents.map(a => ({ ...a, rows: withSub(a.rows, a.id === 'main' ? 0 : 1) })), rows = agents.flatMap(a => a.rows), again = (k, v) => { U[k] = v; drawBody(); }; U.models = far ? r.outside[U.source] : r.models;
  const bar = el('div', 'bar'); if (sides.length > 1) bar.append(segment([['claude', 'Claude'], ['codex', 'GPT'], ['agy', 'Gemini']].filter(x => sides.includes(x[0])), U.source, v => again('source', v))); bar.append(segment(metrics(), U.metric, v => again('metric', v)), el('i', 'gap'), btn(t('refresh'), () => { S.usage = null; drawBody(); }, 'linkish')); views(bar);
  if (!rows.length) return put(el('div', 'hint', t('uNone')));
  const dates = rows.map(x => x[DAY]).sort(), main = agents.filter(a => a.id === 'main'), subs = far ? [] : agents.filter(a => a.id !== 'main'), copied = agents.reduce((n, a) => n + a.copied, 0);
  const describe = a => [a.level ? t('level', { n: a.level + 1 }) : '', ...ranked([...groupRows(a.rows, x => x[MODEL] + '|' + x[EFFORT])].map(([k, v]) => ({ k, rows: v }))).slice(0, 3).map(x => { const [m, e] = x.k.split('|'); return shortModel(m) + (e ? ' · ' + e : ''); })].filter(Boolean).join(LANG ? ', ' : '，');
  if (far) {
    const calls = agents.map(a => ({ name: `#${a.number} ${a.preview}`, note: [shortModel(a.rows[0][MODEL]), a.rows[0][EFFORT], clock(a.created), a.status === 'completed' ? '' : t('st_' + a.status)].filter(Boolean).join(' · '), rows: a.rows, sum: sumUp(a.rows), open: async () => { S.tab = 'chat'; drawHead(); await drawBody(); jump('a:' + a.key); } }));
    return put(tiles(rows, t('uModelsN', { n: new Set(rows.map(x => x[MODEL]).filter(Boolean)).size })), findings(rows), ...statCards(rows, dates[0], dates.at(-1), U.split, v => again('split', v)), card(t('uByCall'), t('uByCallTip'), useTable(calls, t('uCall'), S.disc + ':' + U.source, true)), el('p', 'unote', t('jNote')));
  }
  const list = ranked(agents.map(a => ({ name: a.id === 'main' ? t('main') : a.title || a.id, note: describe(a), rows: a.rows, open: () => { S.tab = 'agents'; drawHead(); openAgent(a.id); } })));
  const out = [tiles(rows, t('uSubsN', { n: subs.filter(a => a.rows.length).length })), findings(rows, null, null)];
  if (subs.length) { const m = sumUp(main.flatMap(a => a.rows)), b = sumUp(subs.flatMap(a => a.rows)), both = amount(m) + amount(b) || 1; out.push(card(t('uRoles'), '', barList([[t('main'), 'u-s1', amount(m), compact(amount(m)), [['', t('uShare'), percent(amount(m) / both)], ['', t('uHit'), percent(hitRate(m))]], percent(amount(m) / both)], [t('subs'), 'u-s2', amount(b), compact(amount(b)), [['', t('uShare'), percent(amount(b) / both)], ['', t('uHit'), percent(hitRate(b))]], percent(amount(b) / both)]], Math.max(amount(m), amount(b))))); }
  out.push(...statCards(rows, dates[0], dates.at(-1), U.split, v => again('split', v)), card(t('uByAgent'), t('uByAgentTip'), useTable(list, t('uAgent'), S.disc + ':u'))); if (copied) out.push(el('p', 'unote', t('uCopied', { n: copied }))); out.push(el('p', 'unote', t('uNote'))); put(...out);
}
