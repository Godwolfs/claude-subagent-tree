'use strict';
const $ = id => document.getElementById(id);
const el = Markdown.el;
const NAME = { claude: 'Claude', codex: 'GPT', agy: 'Gemini' };
const OTHER = { codex: 'agy', agy: 'codex' };
const I = {
  list: 'M5.500 4h8M5.500 8h8M5.500 12h8M2 4h1M2 8h1M2 12h1', folder: 'M1.5 3.5h4l1.5 2h7.5v7.5h-13z', close: 'M3.5 3.5l9 9M12.5 3.5l-9 9', file: 'M4 1.500h5l3.500 3.500v9.500H4zM9 1.500V5h3.500',
  gear: 'M8 5.500a2.500 2.500 0 1 0 0 5 2.500 2.500 0 0 0 0-5zM8 1.500v2M8 12.500v2M1.500 8h2M12.500 8h2M3.400 3.400l1.400 1.400M11.200 11.200l1.400 1.400M12.600 3.400l-1.400 1.400M4.800 11.200l-1.400 1.400',
  chart: 'M2.500 2v11.500H14M5.500 11V8M8.500 11V4.500M11.500 11V6.500', book: 'M8 4C6.500 3 4.500 2.700 2 3v9.500c2.500-.3 4.500 0 6 1 1.500-1 3.500-1.300 6-1V3c-2.500-.3-4.500 0-6 1zM8 4v9.500', pen: 'M8 2.500H2.500v11h11V8M6 10l.5-2.500 6-6 2 2-6 6z', up: 'M8 13V3.500M3.500 8L8 3.500 12.500 8', chev: 'M6 3.500L10.500 8 6 12.500', down: 'M8 3v9.500M4 8.500l4 4 4-4',
  bars: 'M2.500 3h11v10h-11zM6.500 3v10', barsR: 'M2.500 3h11v10h-11zM9.500 3v10', tune: 'M2.500 4.500h11M4.500 8h7M6.500 11.500h3', check: 'M3.500 8.500l3 3 6-7', eye: 'M1.500 8S4 3.500 8 3.500 14.500 8 14.500 8 12 12.500 8 12.500 1.500 8 1.500 8zM8 6.200a1.800 1.800 0 1 0 0 3.600 1.800 1.800 0 0 0 0-3.600z',
  out: 'M6.500 3.500h-4v10h10v-4M9.500 2.500h4v4M13.500 2.500L7.500 8.500', save: 'M8 2v8M4.500 6.800L8 10.300l3.500-3.500M2.500 11v2.500h11V11', copy: 'M5.500 5.500h8v8h-8zM10.500 5.500v-3h-8v8h3',
};
// 侧栏筛选；三方指同一场 Claude 会话里 GPT 和 Gemini 都参与过
const plain = d => d.kind === 'session' && !d.subs && !d.codex && !d.agy; // 没有派过子代理、也没有找过 GPT 或 Gemini
const FILTERS = { all: d => !plain(d), codex: d => d.codex, agy: d => d.agy, three: d => d.kind === 'session' && d.codex && d.agy, subs: d => d.subs, running: d => d.running || d.live.length, plain };
const S = { over: null, filter: 'all', only: '', disc: null, tab: 'chat', agent: null, team: null, trace: null, traces: new Map(), back: [], show: 'all', find: '', state: '', seen: '', unfold: true, fileFind: '', brief: false, data: null, files: null, onlyExisting: false, open: new Set(), token: 0, rev: null, loading: false, nodes: new Map(), tabs: [], tabAt: -1 };
const C = { target: 'codex', models: { codex: '', agy: '' }, conv: 'auto', access: 'read', cwd: null, info: {}, sending: false };
let P = {}, api = null, ABOUT = {};

// ---------------- 工具 ----------------
function icon(d) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  s.setAttribute('viewBox', '0 0 16 16'); p.setAttribute('d', d); p.setAttribute('fill', 'none'); p.setAttribute('stroke', 'currentColor'); p.setAttribute('stroke-width', '1.4');
  s.append(p); return s;
}
function btn(text, fn, cls, tip) {
  const b = el('button', cls, text); b.type = 'button'; if (tip) b.title = tip;
  b.onclick = e => { e.stopPropagation(); fn(e); }; return b;
}
function iconBtn(d, tip, fn, cls = 'icon') { const b = btn('', fn, cls, tip); b.setAttribute('aria-label', tip); b.append(icon(d)); return b; }
const spin = () => { const i = el('i', 'spin'); i.setAttribute('role', 'img'); i.setAttribute('aria-label', t('running')); return i; };
const comma = () => LANG ? ', ' : '、';
const adrift = () => { const a = document.activeElement; return !a || a === document.body || !a.checkVisibility(); }; // 焦点所在的按钮已经不在了
// 重画之前记下焦点在 box 里的位置，返回的函数在重画之后调用，把焦点放回对应的按钮
function focusMark(box) {
  const a = document.activeElement, steps = []; if (!a || a === box || !box.contains(a)) return () => {};
  let n = a; for (; n !== box && !n.dataset.id; n = n.parentElement) steps.unshift([...n.parentElement.children].indexOf(n));
  const id = n !== box && n.dataset.id;
  return () => {
    if (!adrift()) return; // 焦点没有丢，或已经移到别处
    let x = id ? box.querySelector(`[data-id="${CSS.escape(id)}"]`) : box; for (const i of steps) x = x?.children[i]; x?.focus({ preventScroll: true });
  };
}
function redo(box, ...nodes) { const back = focusMark(box); box.replaceChildren(...nodes); back(); }
// 把 box 的内容换成 nodes，已经在里面的不动，它们里面的滚动位置和选中的文字不会丢
function fit(box, nodes) {
  const keep = new Set(nodes); for (const n of [...box.childNodes]) if (!keep.has(n)) n.remove();
  let next = box.firstChild; for (const n of nodes) if (n === next) next = next.nextSibling; else box.insertBefore(n, next);
}
// 内容（sig）没有变化时沿用上次的节点
function keepNode(key, sig, make) { const old = S.nodes.get(key); if (old?.sig === sig) return old.node; const node = make(); S.nodes.set(key, { sig, node }); return node; }
let toastTimer;
// acts 是附带的按钮；有按钮或文字较长时多留一会儿，指着按钮时不消失
function toast(msg, ...acts) {
  const n = $('toast'), hide = () => { clearTimeout(toastTimer); toastTimer = setTimeout(() => { if (acts.length && n.matches(':hover,:focus-within')) hide(); else n.classList.remove('on', 'act'); }, acts.length ? 9000 : Math.max(3200, msg.length * 120)); };
  n.replaceChildren(msg, ...acts); n.classList.toggle('act', acts.length > 0); n.classList.add('on'); hide();
}
// 标题栏的导出菜单。当前所在页面对应的那一组排在最前
let exSteps = false, menuWas = false; // menuWas：按下按钮时菜单是否开着，开着时这一下只是关掉它
function exportMenu() {
  if (menuWas) { menuWas = false; return; } if (!S.data) return toast(t('loading'));
  const { info, entries } = S.data, jobs = entries.filter(e => e.type === 'reply').map(e => e.job.agent), sides = ['codex', 'agy'].filter(a => jobs.includes(a)), session = info.kind === 'session';
  const talk = more => () => exportTo({ kind: 'talk', steps: exSteps, ...more }), row = (name, why, fn) => { const x = btn('', () => { m.hidePopover(); fn(); }, 'mrow'); x.append(el('span', '', name), el('small', '', why)); return x; };
  const m = el('div', 'menu pop'), b = $('export'), r = b.getBoundingClientRect(), z = P.font / 100, groups = {}, agent = S.tab === 'agents' && S.agent !== 'main' && S.team?.find(a => a.id === S.agent);
  if (agent) groups.agent = [agent.title, [row(t('allSteps'), t('exFullTip'), () => exportTo({ kind: 'agent', agent: agent.id, steps: true })), row(t('onlyTalk'), t('exSaidTip'), () => exportTo({ kind: 'agent', agent: agent.id }))]];
  if (jobs.length) {
    const check = el('label', 'mrow mcheck'), box = el('input'); box.type = 'checkbox'; box.checked = exSteps; box.onchange = () => { exSteps = box.checked; }; check.append(box, t('exSteps'));
    const whole = session ? row(t(sides.length > 1 ? 'exTrio' : 'exNear'), t('exNearTip'), talk({ brief: true })) : row(t(sides.length > 1 ? 'exTrio' : 'exWhole'), t('exWholeTip'), talk());
    groups.talk = [t('exTalks'), [whole, ...(session || sides.length > 1 ? sides.map(a => row(t('exWith', { who: NAME[a] }), t('exWithTip', { who: NAME[a] }), talk({ only: a }))) : []), check]];
  }
  if (session) {
    groups.main = [t('exSession'), [row(t('exAll'), t('exAllTip'), () => exportTo({ kind: 'talk' })), row(t('exMain'), t('exMainTip'), () => exportTo({ kind: 'agent', agent: 'main', steps: true })),
      ...(entries.some(e => SUBS.includes(e.type)) ? [row(t('exSubs'), t('exSubsTip'), () => exportTo({ kind: 'talk', only: 'subs' }))] : [])]];
    if (info.subs) groups.tree = [t('agents'), [row(t('exPage'), t('exPageTip'), async () => { const drawn = await drawnTree(); if (drawn) exportTo({ kind: 'page', drawn }); }), row(t('exList'), t('exListTip'), () => exportTo({ kind: 'list' }))]];
  }
  const first = S.tab === 'agents' ? (S.agent === 'main' ? 'main' : 'tree') : 'talk', order = ['agent', first, 'talk', 'main', 'tree'];
  for (const k of new Set(order)) if (groups[k]) m.append(el('div', 'mhead', groups[k][0]), ...groups[k][1]);
  m.popover = 'auto'; m.setAttribute('aria-label', t('export')); m.ontoggle = e => { if (e.newState === 'closed') { m.remove(); if (adrift()) b.focus({ preventScroll: true }); } }; document.body.append(m); m.showPopover();
  m.style.top = r.bottom / z + 'px'; m.style.left = Math.max(8, Math.min(r.right - m.getBoundingClientRect().width, innerWidth - m.getBoundingClientRect().width - 8)) / z + 'px'; m.style.maxHeight = (innerHeight - r.bottom) / z - 14 + 'px'; m.querySelector('.mrow').focus({ focusVisible: false });
}
let exporting = false;
async function exportTo(request) {
  if (exporting) return; exporting = true; toast(t('exporting'));
  try {
    const r = await call('export', { disc: S.disc, lang: LANG ? 'en' : 'zh', ...request });
    if (r.path) toast(t('exported', { name: base(r.path) }), btn(t('openFile'), () => openApp(r.path)), btn(t('reveal'), () => reveal(r.path)));
    else if (r.code) toast(t('noRecord')); else $('toast').classList.remove('on');
  } catch { /* call 已经提示过原因 */ } finally { exporting = false; }
}
// 较大的结果是压缩过的 JSON
async function unpack(text) {
  const raw = atob(text), bytes = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return JSON.parse(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('deflate'))).text());
}
async function call(name, ...args) {
  let r = await api[name](...args); if (r?.packed) r = await unpack(r.packed);
  if (r && r.failed) { toast(t('error') + r.failed); throw new Error(r.failed); }
  return r;
}
const pad = n => String(n).padStart(2, '0');
function clock(sec) {
  if (!sec) return '';
  const d = new Date(sec * 1000), now = new Date(), hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return hm;
  return `${d.getFullYear() === now.getFullYear() ? '' : d.getFullYear() + '-'}${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${hm}`;
}
function ago(sec) {
  const m = (Date.now() / 1000 - sec) / 60;
  if (m < 1) return t('justNow'); if (m < 60) return t('minAgo', { n: Math.floor(m) });
  if (m < 1440) return t('hourAgo', { n: Math.floor(m / 60) }); return t('dayAgo', { n: Math.floor(m / 1440) });
}
function duration(j) {
  if (!j.finished || !j.created) return '';
  const s = Math.max(0, Math.round(j.finished - j.created));
  return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m${pad(s % 60)}s` : `${Math.floor(s / 3600)}h${pad(Math.floor(s % 3600 / 60))}m`;
}
const base = p => p.split(/[\\/]/).filter(Boolean).pop() || p;
const dirOf = p => p.replace(/[\\/][^\\/]*$/, '');
function segment(values, current, pick, tips) {
  const s = el('div', 'seg');
  for (const [v, text] of values) { const b = btn(text, () => pick(v), v === current ? 'on' : '', tips?.[v]); b.setAttribute('aria-pressed', v === current); s.append(b); }
  return s;
}

// ---------------- 文件 ----------------
const openFile = p => P.click === 'app' ? openApp(p) : preview(p);
async function openApp(p) { const r = await call('open_path', p); if (!r.ok) toast(t('e_' + r.code)); }
async function reveal(p) { const r = await call('reveal', p); if (!r.ok || r.code) toast(t('e_' + r.code)); }
async function copyText(s) { try { await navigator.clipboard.writeText(s); toast(t('copied')); } catch { toast(t('e_failed')); } }
function actions(p, exists = true, inPanel) {
  const a = el('div', 'acts');
  if (exists && !inPanel && P.click === 'app') a.append(iconBtn(I.eye, t('preview'), () => preview(p))); // 点名称就能预览时不必再放一个
  if (exists) a.append(iconBtn(I.out, t('openFile'), () => openApp(p)));
  a.append(iconBtn(I.folder, t('reveal'), () => reveal(p)), iconBtn(I.copy, t('copy'), () => copyText(p)));
  return a;
}
function pathLine(p, exists, inPanel) { const r = el('div', 'pline'), s = el('span', 'p', p); s.title = p; r.append(s, actions(p, exists, inPanel)); return r; }
let previewNo = 0;
async function preview(p) {
  const no = ++previewNo, data = await call('preview', p); if (no !== previewNo) return; // 读取期间又点了别的文件，或关掉了面板
  let i = S.tabs.findIndex(x => x.path.toLowerCase() === p.toLowerCase());
  if (i < 0) { S.tabs.push({ path: p }); if (S.tabs.length > 8) S.tabs.shift(); i = S.tabs.length - 1; }
  S.tabs[i].data = data; S.tabAt = i; S.shut = false; drawPanel();
}
function closeTab(i) { S.tabs.splice(i, 1); if (S.tabAt >= i) S.tabAt = Math.max(0, S.tabAt - 1); drawPanel(); }
function drawPanel() {
  $('panel').hidden = !S.tabs.length || !!S.shut; $('panelShow').hidden = !S.tabs.length || !S.shut;
  if (!S.tabs.length) return $('pane').replaceChildren();
  const { path: p, data: r } = S.tabs[S.tabAt], bar = el('div', 'ptabs'), body = el('div', 'pbody');
  S.tabs.forEach((x, i) => { const n = el('span', 'ptab' + (i === S.tabAt ? ' on' : '')); n.append(btn(base(x.path), () => { S.tabAt = i; drawPanel(); }, '', x.path), iconBtn(I.close, t('close'), () => closeTab(i))); bar.append(n); });
  bar.append(iconBtn(I.barsR, t('panelHide'), hidePanel, 'icon all'));
  if (r.kind === 'image') { const i = el('img'); i.src = r.data; i.alt = r.name; body.append(i); }
  else if (r.kind === 'markdown') { const m = Markdown.render(r.text); body.append(m); linkPaths(m, dirOf(p), true); }
  else if (r.kind === 'text' || r.kind === 'error') body.append(el('pre', 'plain', r.text));
  else if (r.kind === 'dir') r.entries.forEach(e => body.append(fileRow({ ...e, exists: true }, true)));
  else body.append(el('div', 'hint', t(r.kind === 'missing' ? 'e_missing' : 'noPreview')));
  if (r.truncated) body.append(el('p', 'err', t('truncated')));
  bar.onwheel = e => { if (!e.deltaX) bar.scrollLeft += e.deltaY; };
  redo($('pane'), bar, pathLine(p, r.exists, true), body); bar.querySelector('.on').scrollIntoView({ inline: 'center', block: 'nearest' });
}
// 打开过的文件和看到的位置留着，可以从右上角的按钮再打开
function hidePanel() {
  if (!S.tabs.length || S.shut) return; const inside = $('panel').contains(document.activeElement);
  previewNo++; S.paneY = $('pane').querySelector('.pbody')?.scrollTop; S.shut = true; drawPanel(); if (inside) $('panelShow').focus();
}
async function showPanel() {
  S.shut = false; drawPanel(); $('pane').querySelector('.pbody').scrollTop = S.paneY || 0; $('pane').querySelector('.all').focus();
  const no = ++previewNo, tab = S.tabs[S.tabAt], data = await call('preview', tab.path); if (no !== previewNo || JSON.stringify(data) === JSON.stringify(tab.data)) return;
  const y = $('pane').querySelector('.pbody').scrollTop; tab.data = data; drawPanel(); $('pane').querySelector('.pbody').scrollTop = y; // 收起期间文件有改动
}
// 核实文字里的路径，存在的变成可点击；后面的文件夹图标用来在资源管理器中定位
// only：只显示用图片写法（![]()）引用的图片，不显示只是提到的
async function linkPaths(root, cwd, only) {
  const nodes = [...root.querySelectorAll('[data-cand]')];
  if (!nodes.length) return;
  const names = [...new Set(nodes.map(n => n.dataset.cand))], found = {}, before = new Map(nodes.map(n => [n, n.dataset.cand])); for (const n of nodes) delete n.dataset.cand;
  for (let i = 0; i < names.length; i += 2000) Object.assign(found, await call('resolve', cwd || null, names.slice(i, i + 2000))); // 后端一次最多查 2000 个
  for (const n of nodes) {
    const name = before.get(n), p = found[name];
    if (!p) { n.dataset.miss = name; continue; }
    n.classList.add('path'); n.title = p; n.tabIndex = 0; n.setAttribute('role', 'link');
    n.onclick = () => openFile(p); n.onkeydown = e => { if (e.key === 'Enter') openFile(p); };
    n.after(iconBtn(I.folder, t('reveal'), () => reveal(p), 'pathgo'));
  }
  showPics(nodes.filter(n => n.classList.contains('path') && (n.dataset.pic || !only)).map(n => [n, n.title]));
}
// ---------------- 对话里的图片 ----------------
const PICS = /\.(png|jpe?g|gif|webp|bmp|ico|svg)$/i, words = e => e.shots && e.text === '[Image]' ? t('picture') : e.text;
// 地址带上修改时间，文件重新生成后才会显示新的
const picUrl = (p, at) => 'file:///' + p.split(/[\\/]/).map((x, i) => i ? encodeURIComponent(x) : x).join('/') + '?' + at;
function picNode(src, zoom, tip) {
  const b = btn('', zoom, 'pic', tip), i = el('img'); i.alt = src ? tip : t('picture'); i.decoding = 'async'; i.loading = 'lazy'; b.append(i);
  i.onload = () => { if (!/\.svg\?/i.test(i.src)) b.classList.add('ok'); }; // 载入前先按最大高度占位，避免正在看的内容跳动；SVG 可能没有写明大小，一直用这个高度
  i.onerror = () => b.remove(); if (src) i.src = src; return b;
}
// 文字提到的图片直接显示在那一段下面；同一段话里反复提到的只显示一次，超过 8 张的先收起
async function showPics(list) {
  list = list.filter(([n, p]) => PICS.test(p) && n.closest('.md:not(.val)')); if (!list.length) return;
  const at = await call('pictures', [...new Set(list.map(x => x[1]))]);
  for (const [n, p] of list) {
    const md = n.closest('.md'), seen = md.pics ||= new Set(), key = p.toLowerCase(); if (!at[p] || seen.has(key)) continue;
    seen.add(key);
    let block = n.closest('.tablewrap') || n; while (!block.matches('.tablewrap') && !block.parentNode.matches('.md,li,blockquote')) block = block.parentNode;
    let row = block.nextElementSibling; if (!row?.classList.contains('pics')) { row = el('div', 'pics'); block.after(row); }
    const pic = picNode(picUrl(p, at[p]), () => zoomPic(picUrl(p, at[p]), p), base(p)); pic.hidden = seen.size > 8 && !md.allPics; row.append(pic);
  }
  for (const md of new Set(list.map(x => x[0].closest('.md')))) {
    const rest = [...md.querySelectorAll('.pic[hidden]')]; md.querySelector('.picmore')?.remove(); if (!rest.length) continue;
    const more = btn(t('picsMore', { n: rest.length }), () => { md.allPics = true; rest.forEach(x => { x.hidden = false; }); more.remove(); }, 'toggle picmore'); md.append(more);
  }
}
// 你贴在消息里的图片存在会话记录里，滚动到附近时才读取
const nearPics = new IntersectionObserver(list => { for (const x of list) if (x.isIntersecting) { nearPics.unobserve(x.target); x.target.fetch(); } }, { rootMargin: '800px' });
function shotRow(shots) {
  const row = el('div', 'pics shots');
  for (const s of shots) { const b = picNode('', () => { if (b.firstChild.src) zoomPic(b.firstChild.src); }, t('zoomTip')); b.fetch = async () => { const src = await call('pasted', ...s); if (src) b.firstChild.src = src; else b.remove(); }; nearPics.observe(b); row.append(b); }
  return row;
}
// 放大查看：先缩放到窗口大小，再点一下按原始大小显示；点图片以外的地方关闭
function zoomPic(src, p) {
  const d = $('zoom'), i = el('img'), bar = el('div', 'zbar'); i.src = src; i.alt = p ? base(p) : t('picture'); i.onclick = () => d.classList.toggle('full');
  bar.append(el('span', 'p', p || '')); if (p) bar.append(actions(p, true, true)); const shut = iconBtn(I.close, t('close'), () => d.close()); shut.autofocus = true; bar.append(shut);
  const box = el('div', 'zbox'); box.append(i); box.onclick = e => { if (e.target === box) d.close(); }; d.onclose = () => d.replaceChildren();
  d.classList.remove('full'); d.replaceChildren(bar, box); d.showModal();
}
// 提到时还不存在的文件可能后来才写出，鼠标移上去时再查一次
document.addEventListener('pointerover', e => {
  const n = e.target.closest?.('[data-miss]'), home = n?.closest('[data-cwd]'); if (!home || Date.now() - (n.asked || 0) < 5000) return;
  n.asked = Date.now(); n.dataset.cand = n.dataset.miss; delete n.dataset.miss; linkPaths({ querySelectorAll: () => [n] }, home.dataset.cwd);
});
const goUrl = e => { const a = e.target.closest?.('[data-url]'); if (a) { e.preventDefault(); api.open_url(a.dataset.url); } };
document.addEventListener('click', goUrl); document.addEventListener('keydown', e => { if (e.key === 'Enter') goUrl(e); });
// 拖进窗口的文件不能把界面替换掉
for (const k of ['dragover', 'drop']) document.addEventListener(k, e => { if (e.dataTransfer?.types.includes('Files')) { e.preventDefault(); e.dataTransfer.dropEffect = 'none'; } });
function fileRow(f, simple) {
  const r = el('div', 'frow' + (f.exists ? '' : ' gone')), info = el('div', 'info');
  const ic = el('span', 'fic'); ic.append(icon(f.is_dir ? I.folder : I.file)); r.append(ic);
  info.append(btn(f.name, () => f.exists ? openFile(f.path) : reveal(f.path), 'nm', f.path)); if (!simple) { const d = el('div', 'p', dirOf(f.path)); d.title = f.path; info.append(d); }
  r.append(info);
  if (f.kind) r.append(el('span', 'tag', f.exists || f.kind === 'delete' ? t('k_' + f.kind) : `${t('k_' + f.kind)} · ${t('gone')}`));
  if (f.at) r.append(el('span', 'tag', clock(f.at)));
  if (!simple) r.append(actions(f.path, f.exists)); return r;
}
const showBtn = path => { const b = btn('', () => reveal(path), 'showin', path); b.append(icon(I.folder), t('explorer')); return b; };
// 回复下方的文件卡
function fileCard(list, title, key) {
  const thumbs = [], card = el('div', 'fcard'), max = 6, head = el('div', 'fhead', title); card.append(head);
  const rows = list.map(f => {
    const r = btn('', () => f.exists ? openFile(f.path) : reveal(f.path), 'fline' + (f.exists ? '' : ' gone'), f.path);
    const d = el('span', 'p', f.where ?? dirOf(f.path)), ic = icon(I.file); if (f.exists && PICS.test(f.path)) thumbs.push([ic, f.path]); r.append(ic, el('span', 'nm', f.name), d, el('span', 'tag', f.exists || f.kind === 'delete' ? t('k_' + f.kind) : t('gone')));
    const w = el('div', 'fwrap'); w.append(r); if (f.exists) w.append(iconBtn(I.out, t('openFile'), () => openApp(f.path))); w.append(f.where === undefined ? iconBtn(I.folder, t('reveal'), () => reveal(f.path)) : showBtn(f.path)); return w;
  });
  const cut = rows.length > max && !S.open.has(key); card.append(...(cut ? rows.slice(0, max) : rows));
  if (thumbs.length) call('pictures', thumbs.map(x => x[1])).then(at => { for (const [ic, p] of thumbs) if (at[p]) { const i = el('img', 'thumb'); i.alt = ''; i.loading = 'lazy'; i.onerror = () => i.replaceWith(ic); i.src = picUrl(p, at[p]); i.onclick = e => { e.stopPropagation(); zoomPic(i.src, p); }; ic.replaceWith(i); } });
  if (cut) { const m = btn(`+${rows.length - max}`, () => { S.open.add(key); m.replaceWith(...rows.slice(max)); }, 'fmore'); card.append(m); }
  return card;
}

// ---------------- 侧栏 ----------------
const searching = () => !!$('search').value.trim();
function drawFilters() {
  const box = $('filters'), all = S.over?.discussions || [];
  if (!box.firstChild) box.append(dropdown(Object.keys(FILTERS).map(k => [k, '']), S.filter, v => { S.filter = v; searching() ? onSearch() : drawList(); }, '')); // 选项的说明见 plainTip
  const s = box.firstChild; s.title = t('filterBy'); s.setAttribute('aria-label', s.title); s.value = S.filter;
  for (const o of s.options) { const n = all.filter(FILTERS[o.value]).length, text = t('f_' + o.value) + (S.over ? `  ${n}` : ''); if (o.textContent !== text) o.textContent = text; if (o.value === 'plain') o.title = t('plainTip'); } // 只改文字，正打开着的下拉框不会收起
}
// 排序时比较的内容；名称按升序，其余默认大的、新的在前
const SORTS = { last: d => d.last, created: d => d.created, title: d => d.title, subs: d => d.subs, size: d => d.size };
const byTitle = new Intl.Collator(['zh-CN', 'en'], { numeric: true });
function drawArrange() {
  const row = (text, on, fn) => { const b = btn('', fn, 'mrow'), mark = el('span', 'mark'); if (on) mark.append(icon(I.check)); b.append(mark, text); if (on !== null) b.setAttribute('aria-pressed', !!on); return b; };
  const pick = (k, prefix, vals, name) => [el('div', 'mhead', t(name)), ...vals.map(v => row(t(prefix + v), P[k] === v, () => setPref(k, v)))];
  const shut = () => { if (searching()) return; const keys = [...$('list').querySelectorAll('button.group')].map(b => b.dataset.key), all = keys.every(k => FOLDS.has(k)); for (const k of keys) all ? FOLDS.delete(k) : FOLDS.add(k); saveFolds(); drawList(); };
  redo($('arrange'), ...pick('group', 'g_', ['folder', 'date', 'none'], 'groupBy'), el('hr'), ...pick('sort', 's_', Object.keys(SORTS), 'sortBy'), el('hr'), row(t('flip'), P.up, () => setPref('up', !P.up)),
    ...(P.group === 'none' ? [] : [row(t('foldAllGroups'), null, shut)]));
}
// 收起的分类，关闭程序后也保留
let FOLDS = new Set(); try { FOLDS = new Set(JSON.parse(localStorage.getItem('folds'))); } catch { /* 没有保存过 */ }
const saveFolds = () => { try { localStorage.setItem('folds', JSON.stringify([...FOLDS])); } catch { /* 存不下只影响下次启动 */ } };
function sorted(list) {
  const get = SORTS[P.sort], sign = P.up ? -1 : 1;
  return list.toSorted((a, b) => sign * (P.sort === 'title' ? byTitle.compare(a.title, b.title) : get(b) - get(a)) || b.last - a.last);
}
// 把排好序的讨论分成若干类，每类为 { key, name, tip, items }，按类里排在最前的讨论决定先后
function grouped(list) {
  const out = new Map(), put = (key, name, tip, d) => { if (!out.has(key)) out.set(key, { key, name, tip, items: [] }); out.get(key).items.push(d); };
  if (P.group === 'none') return [{ key: null, items: list }];
  if (P.group === 'date') {
    const day = new Date(); day.setHours(0, 0, 0, 0); const today = day / 1000, time = P.sort === 'created' ? SORTS.created : SORTS.last, names = ['today', 'yesterday', 'week', 'month', 'older'];
    const index = d => [today, today - 86400, today - 6 * 86400, today - 29 * 86400].findIndex(x => time(d) >= x);
    for (const d of list) { const n = names.at(index(d)); put('date:' + n, t(n), '', d); }
    const groups = names.map(n => out.get('date:' + n)).filter(Boolean); return P.up && ['last', 'created'].includes(P.sort) ? groups.reverse() : groups;
  }
  for (const d of list) {
    if (d.kind === 'chat') put('chats', t('chats'), '', d); else if (d.kind === 'folder') put('direct', t('direct'), t('directTip'), d);
    else put('dir:' + (d.cwd || '').toLowerCase(), d.project, d.cwd || '', d);
  }
  const groups = [...out.values()], same = new Map(); for (const g of groups) same.set(g.name, (same.get(g.name) || 0) + 1);
  for (const g of groups) if (same.get(g.name) > 1 && g.tip) g.name = g.tip.split(/[\\/]/).filter(Boolean).slice(-2).join('/'); // 同名文件夹带上一级目录
  if (P.sort === 'title') groups.sort((a, b) => (P.up ? -1 : 1) * byTitle.compare(a.name, b.name));
  const rank = g => g.key === 'chats' ? 0 : g.key === 'direct' ? 2 : 1; return groups.sort((a, b) => rank(a) - rank(b));
}
const sizeText = n => n >= 2 ** 30 ? `${(n / 2 ** 30).toFixed(1)} GB` : n >= 2 ** 20 ? `${Math.round(n / 2 ** 20)} MB` : n ? `${Math.ceil(n / 1024)} KB` : '';
// 每一行右边显示当前排序所依据的内容
const sideNote = d => P.sort === 'created' ? clock(d.created).split(' ')[0] : P.sort === 'subs' ? t('agentsN', { n: d.subs }) : P.sort === 'size' ? sizeText(d.size) : ago(d.last);
let listSig = '', listAt = 0;
function drawList(fresh) {
  listAt = Date.now();
  const list = $('list'), top = list.scrollTop, out = [];
  // 首次扫描完成前还不知道任务属于哪场会话，先不列出“未关联”的，免得列出后又被移走
  const all = sorted((S.over?.discussions || []).filter(d => FILTERS[S.filter](d) && (S.over.ready || d.kind !== 'folder'))), groups = grouped(all);
  // 自动刷新时，显示的内容没有变化就不重建，免得正要点的那一行被换掉
  const sig = JSON.stringify([S.disc, S.over?.ready, P.group, groups.map(g => [g.key, g.name, ...g.items.map(d => [d.id, d.title, d.codex, d.agy, !!(d.running || d.live.length), sideNote(d)])])]);
  drawFilters(); if (fresh && sig === listSig) return; listSig = sig;
  const held = list.contains(document.activeElement) && document.activeElement.dataset.key;
  for (const g of groups) {
    const open = g.key === null || !FOLDS.has(g.key);
    if (g.key !== null) {
      const h = btn('', () => { open ? FOLDS.add(g.key) : FOLDS.delete(g.key); saveFolds(); drawList(); }, 'group' + (open ? ' open' : ''), g.tip), c = el('span', 'chev'); c.append(icon(I.chev)); h.dataset.key = g.key; h.setAttribute('aria-expanded', open);
      h.append(c, ...(P.group === 'folder' ? [icon(g.key === 'chats' ? I.pen : I.folder)] : []), el('span', 'gname', g.name));
      if (!open && g.items.some(d => d.running || d.live.length)) h.append(spin()); h.append(el('span', 'count', String(g.items.length))); out.push(h);
    }
    if (open) for (const d of g.items) {
      const b = btn('', () => select(d.id), 'disc' + (d.id === S.disc ? ' on' : ''), `${d.title}\nGPT ${d.codex} · Gemini ${d.agy} · ${t('agentsN', { n: d.subs })}${d.cwd ? '\n' + d.cwd : ''}`); b.dataset.key = d.id; if (d.id === S.disc) b.setAttribute('aria-current', 'true');
      const r = el('span', 'right'); if (d.running || d.live.length) b.append(spin()); for (const k of ['codex', 'agy']) if (d[k]) r.append(el('i', 'dot c-' + k));
      r.append(el('span', 'when', sideNote(d))); b.append(el('span', 'name', d.title), r); out.push(b);
    }
  }
  if (!all.length) out.push(el('div', 'group', S.over?.ready ? t('noMatch') : t('loading')));
  list.classList.toggle('flat', P.group === 'none'); list.replaceChildren(...out); list.scrollTop = top;
  if (held) out.find(x => x.dataset.key === held)?.focus({ preventScroll: true });
}
let searchTimer, searchNo = 0;
function onSearch() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(async () => {
    const q = $('search').value.trim(), no = ++searchNo;
    if (!q) return drawList(); listSig = '';
    // 先按上方的筛选确定范围再查找；选“全部”时也包括平时不列出的其他会话
    const { hits, more } = await call('search', q, S.over && S.filter !== 'all' ? S.over.discussions.filter(FILTERS[S.filter]).map(d => d.id) : null);
    if (no !== searchNo) return;
    const out = []; let disc = null;
    for (const h of hits) { // 每场讨论先列名称，下面是其中的各处
      if (h.disc !== disc) { disc = h.disc; const b = btn('', () => select(h.disc), 'disc hitname', h.title); b.append(el('span', 'name', h.title)); out.push(b); }
      if (!h.who) continue;
      const b = btn('', () => select(h.disc, h.entry, false, q, h.agent), 'disc hitrow'), top = el('span', 'hittop'), name = h.name ? `${t('subs')} · ${h.name}` : h.who === 'user' ? t('user') : NAME[h.who];
      top.append(el('i', 'dot c-' + h.who), el('span', 'name', name), el('span', 'when', clock(h.at))); b.append(top, el('span', 'hit', h.snippet)); out.push(b);
    }
    if (!hits.length) out.push(el('div', 'group', t('noMatch'))); else if (more) out.push(el('div', 'group wrap', t('hitsMore')));
    $('list').classList.remove('flat'); $('list').replaceChildren(...out);
  }, 220);
}

// ---------------- 讨论 ----------------
function showNew() {
  leave(); markPage(''); ++S.token; S.loading = false; S.disc = null; S.agent = null; $('crumbs').hidden = $('live').hidden = true; S.data = null; S.files = S.ruleset = S.usage = null; S.rev = null; C.conv = 'new'; C.cwd = null; $('head').hidden = true; $('composer').hidden = false;
  const h = el('div', 'hint hello'), img = el('img'), none = S.over?.ready && !S.over.discussions.some(FILTERS.all); img.src = 'logo.png'; img.alt = ''; h.append(img, el('h2', '', t('hello')), el('p', '', t(none ? 'none' : 'helloSub')));
  if (none) h.append(el('p', 'where', t('looking', { dir: ABOUT.claude })));
  $('body').className = ''; views(); put(h); if (!$('search').value.trim()) drawList(); drawComposer(); onScroll();
}
function markPage(page) { S.page = page; for (const k of ['rules', 'usage']) $(k).classList.toggle('on', page === k); $('utip').hidden = true; } // 不属于某场讨论的整页
// 规则与记忆：各级 CLAUDE.md 等规则文件和记忆文件，点名称预览，点右边的按钮在资源管理器中定位。
// 左侧的入口列出所有项目；会话里的页签只列这个项目的和全局的
async function showRules() {
  if (S.page !== 'rules') { showNew(); markPage('rules'); $('composer').hidden = true; put(el('div', 'hint', t('loading'))); }
  const token = S.token, r = await call('rules'); if (token !== S.token || S.page !== 'rules') return;
  const top = $('scroll').scrollTop; drawRules(r, showRules); $('scroll').scrollTop = top;
}
function drawRules(r, again) {
  const bar = el('div', 'bar'); bar.append(el('span', '', t('rulesTip')), el('i', 'gap'), btn(t('refresh'), again, 'linkish')); views(bar);
  const where = (f, root) => { const dir = dirOf(f.path); return root && (dir + '\\').toLowerCase().startsWith(root.toLowerCase() + '\\') ? dir.slice(root.length + 1) : dir; }; // 项目里的只写相对位置，长路径才不会被截掉
  const out = r.groups.filter(g => g.rules.length || g.memory.length).map(g => {
    const box = el('section', 'rules'), head = el('h2', '', g.title || t('allProjects')); if (g.path) head.append(btn(g.path, () => reveal(g.path), 'linkish', t('reveal'))); box.append(head);
    for (const k of ['rules', 'memory']) if (g[k].length) box.append(fileCard(g[k].map(f => ({ ...f, where: where(f, g.path) })), `${t(k === 'rules' ? 'ruleFiles' : 'memoryFiles')} · ${g[k].length}`, `rules:${g.path || g.title || ''}:${k}`));
    return box;
  });
  if (r.partial) out.push(el('div', 'none', t('rulesPartial'))); put(...(out.length ? out : [el('div', 'hint', t('noRules'))]));
}
let picking = 0; // 正在打开讨论时不自动刷新，否则会丢掉要跳到的位置
async function select(id, entry, refresh, query, agent) {
  if (refresh) return pick(id, entry, refresh, query, agent);
  picking++; try { await pick(id, entry, refresh, query, agent); } finally { picking--; }
}
// refresh 表示内容有更新时重读，为 'end' 时停在末尾
async function pick(id, entry, refresh, query, agent) {
  const changed = id !== S.disc, was = PLACES.get(id);
  if (!changed && S.loading && !refresh && !entry && !agent) return; // 双击时第二下不再处理
  const token = ++S.token; if (!refresh) CSS.highlights.delete('hit');
  if (changed) leave(); markPage('');
  S.disc = id;
  if (changed) Object.assign(S, { agent: null, back: [], open: new Set(), brief: P.brief, only: '', find: '', state: '', seen: '', unfold: true, fileFind: '', trace: null, traces: new Map() }, was);
  else if (!refresh) { S.agent = null; S.trace = null; S.back = []; }
  if (entry) { S.tab = 'chat'; S.only = ''; S.brief = false; S.agent = null; S.back = []; } if (agent) { S.tab = 'agents'; S.agent = S.seen = agent; S.trace = null; S.back = []; }
  if (changed) { S.data = null; S.files = S.ruleset = S.usage = null; S.team = null; S.nodes.clear(); C.conv = 'auto'; C.cwd = null; views(); put(el('div', 'hint', t('loading'))); if (!$('search').value.trim()) drawList(); }
  const about = S.over?.discussions.find(d => d.id === id), rev = about?.rev; let data;
  if (changed) { // 读取期间上一场讨论的按钮不能再用
    S.loading = true; $('crumbs').hidden = $('live').hidden = true; $('tabs').replaceChildren(); $('meta').replaceChildren(); $('title').textContent = $('title').title = about?.title || ''; $('head').hidden = !about;
  }
  try { data = await call('timeline', id); } catch (e) { if (token === S.token && !S.data) put(el('div', 'hint', e.message ? t('error') + e.message : t('noRecord'))); throw e; } finally { if (token === S.token) S.loading = false; }
  if (token !== S.token) return;
  if (data.missing) return showNew();
  if (refresh && !changed) { // 新内容取到之后再替换，不闪“正在读取”
    const tab = S.tab, team = tab === 'agents' ? (await call('subagents', id)).agents : null, list = tab === 'files' ? await call('discussion_files', id) : null, used = tab === 'usage' ? await call('usage', id) : null;
    if (token !== S.token) return;
    S.team = team || (S.tab === 'agents' ? S.team : null); S.files = list; S.usage = used;
  }
  S.data = data; S.rev = rev;
  if (!tabsOf(data).includes(S.tab)) S.tab = 'chat'; if (changed && !was && !entry && !agent && !data.batches.length && data.info.subs) S.tab = 'agents';
  drawHead(); if (!refresh || document.activeElement?.tagName !== 'SELECT') drawComposer();
  if (refresh && !changed && S.tab === 'agents' && S.agent) return refreshTrace();
  const find = entry || agent && query, last = refresh === 'end' || (refresh ? S.tab === 'chat' && atEnd() : S.tab === 'chat' && !POS[viewKey()] && data.info.kind === 'chat');
  await drawBody(find ? { all: true } : last ? { end: true } : null);
  if (token !== S.token || !find) return;
  if (!(entry ? jump(entry, query) : showHit($('body'), query))) settle(POS[viewKey()] || {}); // 没有可跳的位置时停在上次看到的地方
}
// 跳到一条内容，找不到时返回 false
function jump(id, query) {
  putRest(); const n = $('body').querySelector(`[data-id="${CSS.escape(id)}"],[data-also="${CSS.escape(id)}"]`);
  if (!n) return false;
  settle(null); n.scrollIntoView({ block: 'start' }); if (query && showHit(n, query)) return true;
  flash(n); return true;
}
function flash(n) { n.classList.add('flash'); setTimeout(() => n.classList.remove('flash'), 1900); }
// 没有与 GPT、Gemini 的往来时没有轮次；架构图只有 Claude 会话才有
const tabsOf = d => ['chat', ...(d.batches.length ? ['rounds'] : []), ...(d.info.kind === 'session' ? ['agents'] : []), 'files', ...(d.info.kind === 'session' || d.info.kind === 'folder' && d.batches.length ? ['usage'] : []), ...(d.info.kind === 'session' ? ['rules'] : [])];
function drawHead() {
  const { info } = S.data, meta = []; $('head').hidden = false; $('title').textContent = info.title; $('title').title = info.title;
  if (info.cwd) meta.push(btn(info.cwd, () => reveal(info.cwd), 'linkish', t('reveal')));
  if (info.path) meta.push(btn(t('record'), () => reveal(info.path), 'linkish', info.path));
  $('meta').replaceChildren(...meta);
  redo($('tabs'), ...segment(tabsOf(S.data).map(k => [k, t(k)]), S.tab, k => { S.tab = k; S.agent = null; S.trace = null; S.back = []; drawHead(); drawBody(); }).children);
}

// ---------------- 阅读位置 ----------------
// 位置记成“最上面那一条的编号和它的偏移”，内容增加或高度变化后仍能对上；关闭 APP 后也保留
const PLACES = new Map(); // 每场讨论停在哪个页面，以及那时的筛选和展开状态
const viewKey = () => [S.disc, S.tab, S.tab === 'agents' && S.agent ? S.agent + '|' + S.show : S.tab === 'chat' ? S.only || S.brief : ''].join('|');
let POS = {}, VIEW = null, DRAWN = '', settling = 0;
try {
  const pos = JSON.parse(localStorage.getItem('pos')); if (pos && typeof pos === 'object' && !Array.isArray(pos)) POS = pos;
  for (const [k, v] of JSON.parse(localStorage.getItem('places')) || []) if (Array.isArray(v?.back) && Array.isArray(v.open)) PLACES.set(k, { ...v, open: new Set(v.open) });
} catch { /* 没有保存过，或内容已损坏 */ }
function remember(now) {
  if (!VIEW || settling && !now) return;
  const s = $('scroll'), frame = s.getBoundingClientRect(), zoom = frame.height / s.offsetHeight || 1; delete POS[VIEW];
  POS[VIEW] = { top: 0 }; if (s.scrollTop > 4) { // 停在开头也要记下，和没有看过的区分开
    const n = [...$('body').querySelectorAll('[data-id]')].find(x => x.getBoundingClientRect().bottom > frame.top + 2);
    POS[VIEW] = { id: n?.dataset.id, y: n ? (n.getBoundingClientRect().top - frame.top) / zoom : 0, top: s.scrollTop, left: s.scrollLeft };
  }
  for (const k of Object.keys(POS).slice(0, -400)) delete POS[k];
  keepPlace();
}
function keepPlace() {
  if (S.disc && S.data) { PLACES.delete(S.disc); PLACES.set(S.disc, { tab: S.tab, agent: S.agent, show: S.show, only: S.only, brief: S.brief, back: S.back, open: S.open, find: S.find, state: S.state, seen: S.seen, unfold: S.unfold }); }
  if (PLACES.size > 200) PLACES.delete(PLACES.keys().next().value);
  try {
    localStorage.setItem('pos', JSON.stringify(POS));
    localStorage.setItem('places', JSON.stringify([...PLACES].map(([k, v]) => [k, { ...v, open: [...v.open].slice(-200) }])));
  } catch { /* 存不下只影响下次启动 */ }
}
function leave() { closeFind(); remember(); settle(null); VIEW = null; keepPlace(); }
// 滚到记下的位置，pos.end 表示滚到末尾。条目显示出来后高度才确定，所以在短时间内反复校正；用户一操作就停止
function settle(pos) {
  clearTimeout(settling); settling = 0; if (!pos) return;
  const s = $('scroll'), n = !pos.end && pos.node || !pos.end && pos.id && $('body').querySelector(`[data-id="${CSS.escape(pos.id)}"]`);
  if (!n && !pos.end) { s.scrollTop = pos.top || 0; return; }
  let left = 12;
  const fix = () => {
    if (pos.end) {
      s.scrollTop = s.scrollHeight; settling = --left > 0 || pending ? setTimeout(fix, 40) : 0;
      if (!settling) remember(); return;
    }
    const frame = s.getBoundingClientRect(), r = n.getBoundingClientRect(), zoom = frame.height / s.offsetHeight || 1;
    const high = r.height / zoom, y = pos.y + high > 2 ? pos.y : 40 - high; // 那一条变矮、已经整个在上方时，露出它的末尾
    const to = Math.round(s.scrollTop + (r.top - frame.top) / zoom - y); if (Math.abs(to - s.scrollTop) >= 1) s.scrollTop = to; // 先取整：浏览器会舍去小数，每切换一次就偏一点
    settling = --left > 0 && n.isConnected ? setTimeout(fix, 40) : 0;
  };
  fix();
}
const toEnd = () => settle({ end: true });
// 正停在当前页面的末尾；还有内容没放进页面时不算
const atEnd = () => { const s = $('scroll'); return VIEW === viewKey() && !pending && s.scrollHeight - s.scrollTop - s.clientHeight < 90; };
// 切换筛选后回到那个筛选上次看到的地方。第一次切过去时停在正在看的那一条；那一条被筛掉时停在它后面最近的一条
function refilter() {
  if (POS[viewKey()]) return drawBody();
  putRest();
  const ids = [...$('body').querySelectorAll('[data-id]')], top = $('scroll').getBoundingClientRect().top, i = ids.findIndex(x => x.getBoundingClientRect().bottom > top + 2);
  drawBody($('scroll').scrollTop > 4 && i >= 0 ? { ids: [...ids.slice(i), ...ids.slice(0, i).reverse()].map(x => x.dataset.id), y: 12 } : { ids: [] });
}
// goal 说明画完后停在哪里：不给时回到上次的位置；end 表示停在末尾；all 表示由调用方自己定位，需要一次放入全部条目
async function drawBody(goal) {
  remember(); settle(null); VIEW = null;
  const key = viewKey(), box = $('body'), scroll = $('scroll'), token = S.token, tab = S.tab, pos = POS[key], here = [S.disc, tab, S.agent].join('|'), back = DRAWN.startsWith(here) ? focusMark(box) : () => {};
  goal ||= pos ? { ids: [pos.id], y: pos.y, top: pos.top } : { ids: [] };
  box.className = tab === 'usage' ? 'stats' : tab === 'rounds' ? 'wide' : tab === 'agents' && !S.agent ? 'tree' : ''; drawCrumbs(); $('composer').hidden = ['agents', 'files', 'rules', 'usage'].includes(tab); grow();
  if (tab !== 'chat' && !(tab === 'agents' && S.agent)) views();
  if (tab === 'agents') { if (await drawAgents(box, goal) === false || key !== viewKey()) return; }
  else if (tab === 'files') {
    if (!S.files) { put(el('div', 'hint', t('loading'))); const f = await call('discussion_files', S.disc); if (token !== S.token || S.tab !== tab) return; S.files = f; }
    drawFiles(box);
  } else if (tab === 'usage') {
    if (!S.usage) { put(el('div', 'hint', t('loading'))); const r = await call('usage', S.disc); if (token !== S.token || S.tab !== tab) return; S.usage = r; }
    drawTalkUsage();
  } else if (tab === 'rules') { // 先列这个项目的，再列全局的
    if (!S.ruleset) { put(el('div', 'hint', t('loading'))); const r = await call('rules', S.disc); if (token !== S.token || S.tab !== tab) return; r.groups.push(r.groups.shift()); S.ruleset = r; }
    drawRules(S.ruleset, () => { S.ruleset = null; drawBody(); });
  } else (tab === 'chat' ? drawChat : drawRounds)(box, goal);
  if (goal.end) toEnd(); else if (!goal.all) { scroll.scrollTop = 0; settle({ id: goal.found, y: goal.y || 0, top: goal.top }); if (tab === 'agents') scroll.scrollLeft = pos?.left || 0; }
  VIEW = key; back(); onScroll(); drawLive(); refind(here + key !== DRAWN); DRAWN = here + key; $('toc').hidden = asked().length < 2; drawGuide();
}
function roundHead(b, i) {
  const r = el('div', 'round'), jobs = S.data.entries.filter(e => e.type === 'request' && e.batch === i).map(e => e.job);
  const names = ['codex', 'agy'].filter(a => jobs.some(j => j.agent === a)).map(a => { const n = jobs.filter(j => j.agent === a).length; return NAME[a] + (n > 1 ? ` ×${n}` : ''); });
  // 任务清单的步骤名本身写了第几轮时，不再重复编号
  const named = /^(第.{1,4}轮|round\s*\d)/i.test(b.title);
  r.append(named ? b.title : t('round', { n: i + 1 }) + (b.title ? ' · ' + b.title : ''), el('small', '', `${names.join(comma())}  ${clock(b.start)}`));
  return r;
}
// 对话页和子代理页的筛选固定在滚动区上方，随时能切换
function views(bar) { const v = $('views'); v.hidden = !bar?.childElementCount; redo(v, ...(v.hidden ? [] : [bar])); showOn(); }
// 选项放不下时可以左右滚动，这里保证选中的那个看得见
function showOn() {
  const s = $('views').querySelector('.seg'), on = s?.querySelector('.on'); if (!on) return; const x = on.offsetLeft - s.offsetLeft;
  s.scrollLeft = Math.min(Math.max(s.scrollLeft, x + on.offsetWidth + 12 - s.clientWidth), x - 12);
}
const SUBS = ['subagent', 'followup', 'report', 'note'];
function drawChat(box, goal) {
  const out = [], bar = el('div', 'bar'), session = S.data.info.kind === 'session', hidden = S.data.entries.filter(e => e.type !== 'claude_file' && !e.near).length;
  // 只看与某一方的往来：只留发给它的内容和它的回复
  const sides = ['codex', 'agy'].filter(a => S.data.entries.some(e => e.job?.agent === a)); if (S.data.entries.some(e => SUBS.includes(e.type))) sides.push('subs');
  if (sides.length > 1 || sides[0] === 'subs') {
    bar.append(segment([['', t('allSides')], ...sides.map(a => [a, t('withOne', { who: NAME[a] || t(a) })])], S.only, v => { S.only = v; refilter(); }));
  }
  if (hidden && !S.only) {
    bar.append(segment([[false, t('full')], [true, t('brief')]], S.brief, v => { S.brief = v; refilter(); }, { true: t('briefTip') }));
    if (S.brief) bar.append(t('hiddenN', { n: hidden }));
  }
  if (session) bar.append(btn(t('mainSteps') + ' →', () => openAgent('main'), 'linkish', t('mainStepsTip')));
  views(bar);
  let batch = -1, group = null;
  for (const e of S.data.entries) {
    if (S.only ? (S.only === 'subs' ? !SUBS.includes(e.type) : e.job?.agent !== S.only) : S.brief && !e.near) continue;
    if (e.type === 'claude_file') { // 连续的写文件操作合并成一张文件卡
      if (!group) { group = { id: 'g:' + e.id, type: 'claude_files', at: e.at, list: [] }; out.push(group); }
      const f = { path: e.path, name: base(e.path), kind: e.kind, exists: true }, i = group.list.findIndex(x => x.path === f.path); i < 0 ? group.list.push(f) : 0; continue;
    }
    group = null;
    // 轮次标题放在该轮第一条提问之前
    if (e.type === 'request' && e.batch > batch) { batch = e.batch; if (S.data.info.kind !== 'chat') out.push(roundHead(S.data.batches[batch], batch)); }
    // 同一条消息同时发给两方时只显示一次
    const last = out[out.length - 1];
    if (e.type === 'request' && e.job.mine && last?.type === 'request' && last.job.mine && last.text === e.text && !last.also) { out[out.length - 1] = { ...last, also: e }; continue; }
    out.push(e);
  }
  mount(box, out.map(e => e instanceof Node ? e : cached(e)), goal);
}
// 内容没变的条目沿用原来的节点，刷新时不闪动，也保留展开状态
function cached(e, inCol) {
  const key = (inCol ? 'c' : 'm') + e.id, running = e.job?.status === 'running', sig = JSON.stringify(running ? { ...e, at: 0 } : e), old = S.nodes.get(key);
  const steps = e.type === 'reply' && old?.node.querySelector(':scope>.process');
  if (old?.sig === sig) { if (steps) steps.sync(); return old.node; }
  if (!steps) return keepNode(key, sig, () => entryNode(e, inCol));
  // 处理过程留在原处，只换它前后的内容：已点开的命令、滚动位置和选中的文字都不会丢
  const n = old.node, back = focusMark(n), hold = el('i'), parts = [...entryNode(e, inCol, hold).childNodes], at = parts.indexOf(hold);
  for (const x of [...n.childNodes]) if (x !== steps) x.remove();
  steps.before(...parts.slice(0, at)); steps.after(...parts.slice(at + 1)); steps.update(e); back(); old.sig = sig; return n;
}
// 分批插入，条目很多时界面不会卡住
let mountNo = 0, pending = 0; // pending 是还没放进页面的条目数
function put(...nodes) { mountNo++; pending = 0; SHOWN = []; $('body').replaceChildren(...nodes); drawGuide(); }
let SHOWN = [], putRest = () => {}; // 这一页的全部条目；putRest 把还没放进页面的立即放进去
function mount(box, nodes, goal) {
  const no = ++mountNo, at = new Map(); SHOWN = nodes;
  if (goal.ids?.length) nodes.forEach((n, i) => { for (const x of [n, ...n.querySelectorAll('[data-id]')]) if (x.dataset.id && !at.has(x.dataset.id)) at.set(x.dataset.id, i); });
  goal.found = goal.ids?.find(id => at.has(id)); // 要停留的那一条必须先放进页面
  const first = goal.all || goal.end || nodes.length < 400 ? nodes.length : Math.max((at.get(goal.found) ?? 0) + 80, nodes.findLastIndex(n => n.parentNode === box) + 1), now = nodes.slice(0, first), rest = nodes.slice(first);
  fit(box, now); linkAll(now); pending = rest.length;
  const add = count => { if (no !== mountNo || !rest.length) return; const part = rest.splice(0, count); pending = rest.length; box.append(...part); linkAll(part); };
  const step = () => { add(80); if (no === mountNo && rest.length) setTimeout(step, 0); };
  putRest = () => add(rest.length); setTimeout(step, 0);
}
function linkAll(nodes) {
  markLive(nodes);
  const by = new Map();
  for (const n of nodes) for (const x of [n, ...n.querySelectorAll('[data-cwd]')]) if (x.dataset.cwd !== undefined && x.querySelector('[data-cand]')) { if (!by.has(x.dataset.cwd)) by.set(x.dataset.cwd, []); by.get(x.dataset.cwd).push(x); }
  for (const [cwd, list] of by) linkPaths({ querySelectorAll: s => list.flatMap(n => [...n.querySelectorAll(s)]) }, cwd);
}
function fold(node, key, height) {
  const wrap = el('div'), box = el('div', 'fold'); box.style.setProperty('--h', height + 'px'); box.append(node); wrap.append(box);
  const b = btn('', () => { S.open.has(key) ? S.open.delete(key) : S.open.add(key); sync(); }, 'toggle');
  const sync = () => { const o = S.open.has(key); box.classList.toggle('shut', !o); b.textContent = t(o ? 'less' : 'more'); };
  sync(); wrap.append(b);
  // 内容本来就不长时不需要折叠
  const ro = new ResizeObserver(() => {
    if (!node.offsetHeight) return;
    // 图片不算在折叠高度里：收起时，露出来的部分里的图片完整显示
    let pics = 0; for (const x of node.querySelectorAll('.pics')) if (x.offsetTop - pics < height) pics += x.offsetHeight + 12;
    box.style.setProperty('--h', height + pics + 'px');
    if (node.offsetHeight - pics <= height + 40) { box.classList.remove('shut'); b.hidden = true; } else { b.hidden = false; sync(); }
  });
  ro.observe(node); return wrap;
}
function who(cls, name, ...extra) { const w = el('div', 'who c-' + cls); w.append(el('i', 'dot'), el('b', '', name), ...extra.filter(Boolean)); return w; }
const tag = (text, cls, tip) => { const s = el('span', cls, text); if (tip) s.title = tip; return s; };
const jobName = j => S.data.info.kind === 'chat' ? NAME[j.agent] : `${NAME[j.agent]} #${j.number}`;
// GPT 或 Gemini 这次调用用的模型和思考强度
function jobPower(j) { if (!j.model && !j.effort) return null; const n = el('span', 'power'); for (const [k, v] of [['modelName', j.model], ['effortName', j.effort]]) if (v) { const c = el('span', '', t(k) + ' '); c.append(el('b', '', v)); n.append(c); } return n; }
const modelName = m => m && !/^</.test(m) ? tag(m) : null;
// 子代理用的模型和思考强度；记录里没有写明强度时只显示模型
const power = a => [a?.model && t('modelIs', { m: a.model.replace(/^claude-/, '') }), a?.effort && t('effortIs', { e: a.effort })].filter(Boolean).join(' · ');

function entryNode(e, inCol, steps) {
  const n = el('article', 'item ' + e.type); n.dataset.id = e.id; n.dataset.cwd = e.job?.cwd || e.cwd || S.data.info.cwd || '';
  const time = el('time', '', clock(e.at)), bubble = (head, ...body) => { const b = el('div', 'bubble'); b.append(...body); n.classList.add('user'); n.append(head, b); };
  if (e.type === 'user') bubble(who('user', t('user'), time), fold(Markdown.render(words(e)), e.id, 260), ...(e.shots ? [shotRow(e.shots)] : []));
  else if (e.type === 'claude_files') n.append(fileCard(e.list, 'Claude · ' + t('madeN', { n: e.list.length }), e.id));
  else if (e.type === 'claude' || e.type === 'subclaude' || e.type === 'task') {
    n.append(who('claude', e.type === 'claude' ? 'Claude' : `${t('subGeneric')} ${e.title || ''}`, modelName(e.model), time), fold(Markdown.render(words(e)), e.id, inCol ? 320 : 460), ...(e.shots ? [shotRow(e.shots)] : []));
  } else if (e.type === 'subagent') {
    const card = el('div', 'card');
    card.append(fold(Markdown.render(e.text), e.id, 90));
    const reply = el('div', 'steps'), key = e.id + ':r';
    const show = async () => { const r = await call('subagent', S.disc, e.id.slice(2)), m = Markdown.render(r.text || t('noReply')); reply.replaceChildren(more(t('output'), true, () => { S.open.delete(key); lazy(); }), m); linkPaths(m, e.cwd || S.data?.info.cwd); };
    const lazy = () => reply.replaceChildren(more(t('output'), false, () => { S.open.add(key); show(); }));
    if (!e.handed) { S.open.has(key) ? show() : lazy(); card.append(reply); } if (e.agent) card.append(btn(t('openAgent') + ' →', () => openAgent(e.agent), 'more'));
    n.dataset.agent = e.agent || ''; n.append(who('claude', `Claude → ${t('subGeneric')} · ${e.title}`, power(e) && tag(power(e)), time, spin()), card); if (e.made?.length) n.append(subFiles(e));
  } else if (SUBS.includes(e.type)) n.append(...passedNodes(e, 'Claude', e.title, e.id, time, inCol));
  else if (e.type === 'request') {
    const j = e.job, follow = j.round > 1 && S.data.info.kind !== 'chat' && tag(t('turn', { n: j.round - 1 })), text = fold(Markdown.render(e.text), e.id, inCol ? 96 : 170);
    if (j.mine) {
      const names = [j, e.also?.job].filter(Boolean).sort((x, y) => y.agent.localeCompare(x.agent)).map(jobName);
      if (e.also) n.dataset.also = e.also.id;
      bubble(who('user', `${t('user')} → ${names.join(comma())}`, follow, time), text);
    }
    else { const card = el('div', 'card'); card.append(text); n.append(who('claude', 'Claude → ' + jobName(j), follow, j.inferred && tag(t('inferred'), '', t('inferredTip')), time), card); }
  } else if (e.type === 'reply') n.append(...replyNodes(e, inCol, time, steps));
  return n;
}
// 与子代理的往来：上级中途补发的说明，子代理中途发来的消息，或它交回的内容和产生的文件
function passedNodes(e, above, title, key, time, inCol) {
  const card = el('div', 'card'), report = e.type === 'report', out = [who('claude', e.type === 'followup' ? `${above} → ${title}` : `${title} → ${above}`, tag(t(report ? 'handed' : e.type)), time), card];
  card.append(fold(Markdown.render(e.text), key, report && !inCol ? 420 : 150), btn(t('openAgent') + ' →', () => openAgent(e.agent), 'more'));
  if (e.made?.length) out.push(subFiles(e)); return out;
}
function subFiles(e) { const c = fileCard(e.made, t('madeN', { n: e.made.length }), e.id + ':m'); if (e.made.some(f => f.kind === 'changed')) c.firstChild.title = t('changedTip'); return c; }
function more(text, open, fn) { const b = btn('', fn, 'more' + (open ? ' open' : '')); b.append(text, icon(I.chev)); b.setAttribute('aria-expanded', open); return b; }
// 回复末尾是一段 JSON 时，把它和前面的文字分开。already 表示已经单独取得了结构化结果，这时 JSON 可以和文字在同一行
function splitJson(text, already) {
  const s = (text || '').trim(), fence = s.match(/^([\s\S]*?)```(?:json)?\s*\n([\s\S]*?)\n```$/);
  if (fence) { try { const v = JSON.parse(fence[2]); if (v && typeof v === 'object') return [fence[1].trim(), v]; } catch { /* 不是 JSON */ } }
  if (!/[}\]]$/.test(s)) return [s, null];
  for (let i = s.search(/[{[]/), n = 0; i >= 0 && n < 20; n++) {
    // 要从行首开始，数组里要有对象，否则可能是正文末尾的引用编号，例如 [1]
    if (already || /(^|\n)[ \t]*$/.test(s.slice(0, i))) try { const v = JSON.parse(s.slice(i)); if (!Array.isArray(v) || v.some(x => x && typeof x === 'object')) return [s.slice(0, i).trim(), v]; } catch { /* 从下一个括号再试 */ }
    const next = s.slice(i + 1).search(/[{[]/); i = next < 0 ? -1 : i + 1 + next;
  }
  return [s, null];
}
// 把 JSON 按“字段名：内容”分条显示
function structNode(v, depth = 0) {
  if (v === null || typeof v !== 'object') { const m = Markdown.render(String(v ?? '—')); m.classList.add('val'); return m; }
  const list = Array.isArray(v), box = el('div', list ? 'jlist' : 'jobj');
  if (list && !v.length || !list && !Object.keys(v).length) { box.append(el('span', 'none', '—')); return box; }
  if (depth > 6) { box.append(el('pre', '', JSON.stringify(v, null, 2))); return box; }
  for (const [k, x] of Object.entries(v)) {
    const row = el('div', 'jrow'), nested = x && typeof x === 'object';
    if (!list) row.append(el('span', 'jkey', k + (Array.isArray(x) ? ` (${x.length})` : '')));
    row.append(structNode(x, depth + 1)); if (nested) row.classList.add('nested'); box.append(row);
  }
  return box;
}
function replyNodes(e, inCol, time, steps = stepsNode(e)) {
  const j = e.job, running = j.status === 'running', out = [], other = OTHER[j.agent];
  out.push(who(j.agent, jobName(j), jobPower(j), j.status === 'completed' ? null : tag(t('st_' + j.status), 'st-' + j.status), running ? null : time), steps);
  if (j.error && j.status !== 'completed') out.push(el('div', 'err', j.error));
  const [text, tail] = splitJson(e.text, e.structured != null), data = e.structured ?? tail;
  if (text) out.push(running ? Markdown.render(text) : fold(Markdown.render(text), e.id, inCol ? 620 : 640));
  else if (data == null && !j.error) out.push(el('div', 'none', t(running ? 'waiting' : 'noReply')));
  if (data != null) { const w = el('div', 'struct'); w.append(el('div', 'toggle', t('structured')), structNode(data)); out.push(fold(w, e.id + ':j', inCol ? 520 : 420)); }
  if (e.made.length) out.push(fileCard(e.made, t('madeN', { n: e.made.length }), e.id + ':m'));
  if (e.refs.length) {
    const box = el('div'), key = e.id + ':f', draw = () => { const o = S.open.has(key); box.replaceChildren(more(t('refsN', { n: e.refs.length }), o, () => { o ? S.open.delete(key) : S.open.add(key); draw(); }), ...(o ? [fileCard(e.refs, '', key)] : [])); };
    draw(); out.push(box);
  }
  const row = el('div', 'acts tools');
  if (running && j.mine) row.append(btn(t('stop'), async () => { const r = await call('cancel', j.key); if (r.code) toast(t('e_' + r.code)); poll(true); }));
  if (!running) {
    if (e.text) row.append(btn(t('copyMsg'), () => copyText(e.text)), btn(t('askOther', { who: NAME[other] }), () => forward(j, e.text)));
    row.append(btn(t('guess'), ev => guess(ev.target.closest('.item'), j), '', t('guessTip')));
  }
  if (j.source !== 'transcript') row.append(btn(t('record'), async () => { const d = await call('job', j.key); if (d.dir) reveal(d.dir); }));
  if (j.cwd) row.append(btn(t('workdir'), () => reveal(j.cwd), '', j.cwd));
  out.push(row); return out;
}
// 已读过的命令内容，自动刷新重画时直接用，不必再读一次
const STEPS = new Map();
// 过程行的开头显示做了什么，名称不认识时照原样显示
const VERBS = { read: /^(read|read_file|view_file|notebookread)$/i, edit: /^(edit|multiedit|replace|replace_file_content|notebookedit|apply_patch)$/i, write: /^(write|write_file|write_to_file)$/i, run: /^(bash|powershell|run_command|shell|exec)$/i, find: /^(grep|glob|grep_search|find_by_name|list_dir|toolsearch)$/i, web: /^(websearch|webfetch|web_search|search_web|read_url_content)$/i };
// 命令去掉外层的 shell，路径只留文件名：它们的开头都一样，放在前面会把有用的部分挤出一行。完整内容在提示和展开后的内容里
function stepLabel(it) {
  if (it.type === 'reasoning') return [t('reasoning'), it.text.slice(0, 160)];
  if (it.type === 'hook') return ['Hook', it.name + (it.ms ? ` · ${(it.ms / 1000).toFixed(1)}s` : '')];
  if (it.type === 'file') return [t('k_' + (it.kind || 'update')), base(it.path)];
  if (it.type === 'command') { const m = it.title.match(/^(?:"(?:[^"\n]*[\\/])?(?:pwsh|powershell|bash|cmd|sh)(?:\.exe)?"|(?:[A-Za-z]:[^"\n]*?[\\/]|\S*[\\/])?(?:pwsh|powershell|bash|cmd|sh)(?:\.exe)?)\s+(?:-NoProfile\s+)?(?:-Command|-lc|-c|\/c)\s+(["']?)([\s\S]*)\1$/i); return [t('v_run'), (m ? m[2] : it.title).trim(), true]; }
  const [, name, rest = ''] = it.title.match(/^(\S+)(?:\s+([\s\S]*))?$/) || [, it.title], verb = Object.keys(VERBS).find(k => VERBS[k].test(name));
  const path = !/\n/.test(rest) && /^(?:[A-Za-z]:[\\/]|\/|~|\.{1,2}[\\/])/.test(rest) && ['read', 'edit', 'write'].includes(verb);
  return [verb ? t('v_' + verb) : name, path ? base(rest) : rest, verb === 'run'];
}
// 过程里的一步：发言直接显示，思考、命令和文件改动点开后显示。给出 load 时，输入输出在点开时才读取
function stepNode(it, load, key) {
  if (it.type === 'message') { const m = Markdown.render(it.text); m.classList.add('step'); return m; }
  const x = el('details', 'step' + (it.ok === false ? ' bad' : ''));
  const [verb, what, code] = stepLabel(it), head = el('summary'); head.append(el('b', '', verb), el('span', code ? 'code' : '', what), icon(I.chev)); head.title = (it.path || it.title || '').slice(0, 1000); x.append(head);
  if (it.ok === false) head.insertBefore(tag(t('failed'), 'failed', t('failedTip')), head.lastChild); if (it.busy) { head.prepend(spin()); head.querySelector('b').textContent = t('nowRunning'); }
  const fill = v => {
    if (v.input) x.append(el('div', 'toggle', t('input')), el('pre', '', v.input)); if (v.output) x.append(el('div', 'toggle', t('output')), el('pre', '', v.output));
    if (v.cut && load) x.append(btn(t('fullOut'), () => get(true), 'toggle'));
  };
  const clear = () => { while (x.children.length > 1) x.lastChild.remove(); }, kept = `${S.disc}|${key}|${it.ok}`; let retry = false;
  const show = v => { clear(); fill(v); if (it.file) x.append(pathLine(it.file.path)); };
  const get = async full => {
    const v = await load(it.id, full);
    if (v.missing) { if (full) return toast(t('noRecord')); clear(); x.append(el('div', 'toggle', t('noRecord'))); retry = true; return; }
    v.cut &&= !full; STEPS.delete(kept); STEPS.set(kept, v); if (STEPS.size > 100) STEPS.delete(STEPS.keys().next().value); show(v);
  };
  x.addEventListener('toggle', () => {
    if (key) x.open ? S.open.add(key) : S.open.delete(key);
    if (!x.open) return; if (retry) { retry = false; clear(); }
    if (x.children.length > 1) return;
    if (it.type === 'file') x.append(pathLine(it.path)); else if (it.type === 'reasoning') x.append(Markdown.render(it.text));
    else if (load && STEPS.has(kept)) show(STEPS.get(kept));
    else if (load) { x.append(el('div', 'toggle', t('loading'))); get(false).catch(() => x.lastChild.remove()); }
    else { if (it.type === 'command') x.append(el('pre', '', it.title)); fill(it); if (it.file) x.append(pathLine(it.file.path)); }
  });
  if (key && S.open.has(key)) { x.open = true; if (load && STEPS.has(kept)) show(STEPS.get(kept)); }
  return x;
}
// 相邻的命令和思考收成一行，点开后逐条列出；只有一条时直接显示它自己。
// 内容增加时沿用原来的节点，只添上新的，已点开的命令、滚动位置和选中的文字都不会丢
function stepGroup(list, load, agent) {
  const key = `g:${agent}:${list[0].id}`, sig = JSON.stringify(list); let old = S.nodes.get(key);
  if (!old) S.nodes.set(key, old = { node: newGroup(load, agent, list[0].id) });
  if (old.sig !== sig) { old.sig = sig; old.node.update(list); } return old.node;
}
function newGroup(load, agent, first) {
  const box = el('div', 'plist trace'), key = `${agent}:p:${first}`; let list = [], made = new Map();
  const nodes = () => {
    const now = new Map(list.map(it => { const k = JSON.stringify(it), n = made.get(k) || stepNode(it, load, `${agent}:s:${it.id}`); n.dataset.id = it.id; return [k, n]; })); made = now; return [...now.values()];
  };
  const draw = () => {
    const back = focusMark(box); if (list.length === 1) { fit(box, nodes()); return back(); }
    const think = list.filter(x => x.type === 'reasoning').length, hooks = list.filter(x => x.type === 'hook').length, calls = list.length - think - hooks, busy = list.filter(x => x.busy).length, bad = list.filter(x => x.ok === false).length, open = S.open.has(key);
    const label = [busy && t('busyN', { n: busy }), calls && t('stepsOf', { n: calls }), think && t('thinksOf', { n: think }), hooks && t('hooksOf', { n: hooks })].filter(Boolean).join(LANG ? ', ' : '，');
    const b = more(label, open, () => { open ? S.open.delete(key) : S.open.add(key); draw(); });
    if (bad) b.insertBefore(tag(t('failedN', { n: bad }), 'failed', t('failedTip')), b.lastChild); if (busy) b.prepend(spin());
    fit(box, [b, ...(open ? nodes() : [])]); back();
  };
  box.dataset.id = 'p:' + first;
  box.update = now => { if (list.length === 1 && now.length > 1 && S.open.has(`${agent}:s:${first}`)) S.open.add(key); list = now; draw(); }; // 正在看的那一条不能因为归成一组而收起
  // 供页内查找：哪几条含有要找的词；定位时先展开这一组
  box.search = q => list.filter(it => [it.title, it.text, it.path].some(x => x?.toLowerCase().includes(q)));
  box.reveal = it => { if (list.length > 1 && !S.open.has(key)) { S.open.add(key); draw(); } return box.querySelector(`:scope>[data-id="${CSS.escape(it.id)}"]`); };
  return box;
}
function stepsNode(e) {
  const key = e.id + ':s', box = el('div', 'process'), out = el('div', 'plist'); let made = new Map(), no = 0;
  const show = async () => {
    const mine = ++no, j = e.job, d = await call('job', j.key), now = new Map(); if (mine !== no) return;
    const nodes = (d.items || []).map((it, i) => { const k = i + JSON.stringify(it), n = made.get(k) || stepNode(it, null, `${e.id}:s:${i}`); now.set(k, n); return n; }); made = now;
    const u = d.usage; if (u && u.input_tokens != null) nodes.push(el('div', 'toggle', t('tokens', { i: u.input_tokens.toLocaleString(), o: (u.output_tokens || 0).toLocaleString() })));
    fit(out, nodes); linkPaths(out, j.cwd);
  };
  const draw = () => {
    const j = e.job, running = j.status === 'running', open = S.open.has(key), back = focusMark(box);
    const b = more((running ? t('working') : t('worked', { n: duration(j) || '0s' })) + (e.tools ? (LANG ? ' · ' : '，') + t('cmds', { n: e.tools }) : ''), open, () => { open ? S.open.delete(key) : S.open.add(key); draw(); });
    if (running) b.prepend(spin()); fit(box, open ? [b, out] : [b]); back(); if (open) show(); else no++;
  };
  box.update = now => { e = now; draw(); }; box.sync = () => { if ((out.parentNode === box) !== S.open.has(key)) draw(); }; // 在另一个页签里展开或收起过
  draw(); return box;
}
async function guess(item, j) {
  item.querySelector('.guess')?.remove();
  const out = el('div', 'guess', t('loading')); item.append(out);
  const r = await call('guess_files', j.key);
  out.replaceChildren(r.files.length ? fileCard(r.files, t('guessTip'), 'guess:' + j.key) : el('div', 'toggle', t(r.searched ? 'guessNone' : 'guessSkip')));
  if (r.partial) out.append(el('div', 'err', t('partial')));
}

// ---------------- 架构图与子代理对话 ----------------
// at 是要跳到的条目，为 'end' 时停在末尾
async function openAgent(id, at) {
  if (!S.data) return;
  if (at === 'end' && S.tab === 'agents' && S.agent === id) return toEnd();
  S.back.push({ tab: S.tab, agent: S.agent, show: S.show }); remember(); VIEW = null; S.seen = id;
  S.tab = 'agents'; S.agent = id; S.trace = null; drawHead(); await drawBody(at === 'end' ? { end: true } : at ? { all: true } : null); if (at && at !== 'end' && !jump(at)) settle(POS[viewKey()] || {});
  if (adrift()) $('crumbs').querySelector('.back')?.focus();
}
// 回到打开这段对话之前的页面；没有来处时（例如从搜索结果进入）回到架构图
async function goBack() {
  if (!S.data) return; const from = S.agent;
  remember(); VIEW = null;
  Object.assign(S, S.back.pop() || { tab: 'agents', agent: null }); S.trace = null; drawHead(); await drawBody();
  if (adrift()) (S.tab === 'agents' && !S.agent && TREE?.nodes.get(from) || $('scroll')).focus({ preventScroll: true });
}
// 这场讨论里正在运行的子代理，固定列在滚动区域上方
const liveNow = () => S.over?.discussions.find(d => d.id === S.disc)?.live || [];
let liveSig = '';
function drawLive() {
  const bar = $('live'), list = S.data ? liveNow() : [], sig = JSON.stringify([LANG, S.disc, S.tab === 'agents' && S.agent, list.map(a => [a.id, a.title])]);
  bar.hidden = !list.length; bar.onwheel ??= e => { if (!e.deltaX) bar.scrollLeft += e.deltaY; }; // 放不下时用滚轮左右移动
  if (sig !== liveSig) { // 只有次数变化时不重建按钮，免得正要点的被换掉
    liveSig = sig;
    bar.replaceChildren(spin(), el('span', '', t('liveN', { n: list.length })), ...list.map(a => {
      const b = btn('', () => openAgent(a.id, 'end'), S.tab === 'agents' && S.agent === a.id ? 'on' : '', `${a.title}\n${t('liveTip')}`); b.append(el('span', '', a.title || a.id), el('small')); return b;
    }));
  }
  bar.querySelectorAll('small').forEach((x, i) => { x.textContent = list[i].tools ? t('callsN', { n: list[i].tools }) : ''; });
  markLive($('body').children);
}
function markLive(nodes) { const on = new Set(liveNow().map(a => a.id)); for (const n of nodes) if (n.dataset?.agent !== undefined) n.classList.toggle('live', on.has(n.dataset.agent)); }
const nameOf = id => id === 'main' ? t('main') : S.team?.find(x => x.id === id)?.title || id;
// 固定在滚动区域上方的一栏：返回按钮和各级上级，滚到哪里都能点
function drawCrumbs() {
  const bar = $('crumbs'), show = S.tab === 'agents' && !!S.agent; bar.hidden = !show; if (!show) return;
  const from = S.back.at(-1), where = from ? from.agent ? (LANG ? nameOf(from.agent) : `“${nameOf(from.agent)}”`) : t(from.tab) : t('agents');
  const back = btn('← ' + t('backTo', { where }), goBack, 'back', 'Alt+←'), chain = S.agent === 'main' ? [] : [{ id: 'main', title: t('main') }, ...(S.trace?.chain || [])];
  redo(bar, back, ...chain.flatMap(c => [btn(c.title || c.id, () => openAgent(c.id), 'crumb', c.title), el('i', '', '›')]), el('b', '', nameOf(S.agent)));
  const a = S.agent !== 'main' && (S.trace?.info || S.team?.find(x => x.id === S.agent)); if (a?.model || a?.effort) {
    const box = el('span', 'power'); for (const [k, v] of [['modelName', a.model?.replace(/^claude-/, '')], ['effortName', a.effort]]) if (v) { const c = el('span', '', t(k) + ' '); c.append(el('b', '', v)); box.append(c); } bar.append(box);
  }
}
async function drawAgents(box, goal) {
  const disc = S.disc, agent = S.agent, live = () => S.disc === disc && S.agent === agent && S.tab === 'agents';
  if (!S.team) { put(el('div', 'hint', t('loading'))); const r = await call('subagents', disc); if (!live()) return false; S.team = r.agents; }
  if (!agent) return drawTree(box);
  if (!S.trace) {
    const old = S.traces.get(agent);
    if (old) { S.trace = old; setTimeout(() => refreshTrace().catch(console.error), 0); } // 先显示上次读到的，再看有没有新内容
    else { put(el('div', 'hint', t('loading'))); const r = await call('agent', disc, agent, null); if (!live()) return false; keepTrace(agent, r); }
  }
  drawCrumbs(); drawTrace(box, goal);
}
// 最近看过的几段对话留在内存里，返回时不用重新读取
function keepTrace(agent, r) { S.trace = r; if (r.missing) return; S.traces.delete(agent); S.traces.set(agent, r); if (S.traces.size > 6) { const old = S.traces.keys().next().value; S.traces.delete(old); for (const k of S.nodes.keys()) if (k.startsWith(`g:${old}:`)) S.nodes.delete(k); } }
// 架构图里同一上级派出的子代理按什么先后排列
const ORDERS = { start: a => a.created || 0, calls: a => -(a.tools || 0), time: a => (a.created || 0) - (a.finished || Date.now() / 1000), name: null };
let TREE = null, ORDER = 'start'; try { ORDER = localStorage.getItem('order') || ORDER; } catch { /* 没有保存过 */ }
// 导出的架构图：始终是全部子代理、全部展开，与界面上的筛选和收起无关
async function drawnTree() {
  const id = S.disc, { agents } = await call('subagents', id); if (id !== S.disc) return null; // 等待时切换了会话
  const kept = { find: S.find, state: S.state, open: S.open, unfold: S.unfold, seen: S.seen, team: S.team }; let flow;
  try { Object.assign(S, { find: '', state: '', open: new Set(), unfold: true, seen: '', team: agents }); flow = newTree(null).tree; } finally { Object.assign(S, kept); }
  for (const x of flow.querySelectorAll('.gapn,.lvs button,.spin')) x.remove(); for (const x of flow.querySelectorAll('.node')) x.removeAttribute('title'); for (const x of flow.querySelectorAll('.nfold')) { x.removeAttribute('title'); x.setAttribute('aria-label', `${t('exKids')} ${x.textContent}`); }
  const levels = []; for (const a of agents) if (!a.orphan) levels[a.level] = (levels[a.level] || 0) + 1; const up = new Set(agents.map(a => a.parent).filter(Boolean));
  const sum = [t('agentsN', { n: agents.length }), ...levels.map((n, i) => `${t('level', { n: i + 1 })} ${n}`).filter(Boolean), `${t('st_boss')} ${up.size}`].join(' · ');
  const solo = agents.filter(a => (!a.parent || a.orphan) && !up.has(a.id)).length;
  return { html: flow.outerHTML, dark: document.documentElement.dataset.theme === 'dark', text: { sum, find: t('exFind'), found: t('exFound'), mode: t('exMode'), by: t('exBy'), task: t('exTask'), reply: t('handed'), close: t('close'), kinds: [t('all'), `${t('st_boss')} ${up.size}`, `${t('st_solo')} ${solo}`], levels: levels.map((n, i) => t('exLevel', { n: i + 1 })) } };
}
function drawTree(box) { if (!TREE || TREE.bar.parentNode !== box) TREE = newTree(box); TREE.draw(); }
// 每一层占一列，每个子代理占一行，下级从上级的右边开始往下排，用连线和箭头连到派出者。只有次数和状态变化时不重建，免得正要点的被换掉
function newTree(box) {
  // box 为空时只画图，不放进页面，用于导出
  const bar = el('div', 'bar'), tools = el('div', 'bar flat'), tree = el('div', 'flow'), nodes = new Map(), input = el('input', 'treefind'); let timer, sig = '', toolSig = '';
  input.type = 'search'; input.placeholder = t('agentFind'); input.setAttribute('aria-label', input.placeholder); input.value = S.find; input.spellcheck = false;
  const apply = () => { clearTimeout(timer); timer = setTimeout(() => { if (input.isConnected) { S.find = input.value; draw(); } }, 200); };
  input.oninput = e => { if (!e.isComposing) apply(); }; input.addEventListener('compositionstart', () => { S.typing = true; }); input.addEventListener('compositionend', () => { S.typing = false; apply(); });
  const card = a => { const n = btn('', () => openAgent(a.id), 'node'); n.dataset.id = a.id; n.append(el('span', 'nsub when'), el('span', 'ntitle'), el('span', 'nsub')); nodes.set(a.id, n); return n; };
  const fill = (n, a, no) => {
    const [when, title, sub] = n.children, first = a.level ? `#${no} · ${clock(a.created)}` : t('main'), model = (a.model || '').replace(/^claude-/, ''), who = ['codex', 'agy'].filter(k => a[k]), bad = a.status === 'lost' ? 'st_lost' : '';
    const text = [model, a.effort, a.level ? duration(a) : t('agentsN', { n: S.team.length }), a.tools ? t('callsShort', { n: a.tools }) : ''].filter(Boolean).join(' · '), now = JSON.stringify([first, a.title, text, a.status, who, bad]);
    n.classList.toggle('seen', a.id === S.seen); if (n.sig === now) return; n.sig = now;
    when.textContent = first; title.textContent = a.title || a.id; n.title = [a.title, a.level && t('nth', { n: no, at: clock(a.created) }), a.tools && t('callsN', { n: a.tools }), who.map(k => `${NAME[k]} ×${a[k]}`).join(' · '), a.task && '\n' + a.task].filter(Boolean).join('\n');
    sub.replaceChildren(...(a.status === 'running' ? [spin()] : []), text, ...who.map(k => el('i', 'dot c-' + k)), ...(bad ? [tag(t(bad), 'st-lost')] : []));
  };
  // 某一层在这一屏里没有时，在那一列写明，并能跳到上一处或下一处；否则一连几十行右边都空着，会以为没有画出来
  let map = null, frame = 0; const hint = () => { frame ||= requestAnimationFrame(() => { frame = 0; if (tree.isConnected && map) place(); }); };
  const place = () => {
    const s = $('scroll'), heads = tree.firstChild, box = tree.children[1].getBoundingClientRect(), high = box.height / map.rows, top = heads.getBoundingClientRect().bottom, first = (top - box.top) / high + .3, end = (s.getBoundingClientRect().bottom - box.top) / high - .3;
    [...heads.children].forEach((h, i) => {
      const g = h.querySelector('.gapn'); if (!g) return; const list = map.spans[i] || [], up = list.filter(x => x[1] <= first), down = list.filter(x => x[0] >= end);
      g.hidden = up.length + down.length < list.length || !list.length && !map.total[i]; const now = JSON.stringify([up.length, down.length]); if (g.hidden || g.sig === now) return; g.sig = now;
      const go = (n, word, pick, lead) => btn(t(word, { n }), () => { const x = pick(); s.scrollTop += ((x[0] - lead) * high + box0() - heads.getBoundingClientRect().bottom) / (P.font / 100); nodes.get(x[2]).focus({ preventScroll: true }); }, 'linkish'), box0 = () => tree.children[1].getBoundingClientRect().top;
      redo(g, el('span', '', t(list.length ? 'noneHere' : map.keep ? 'noneKept' : 'allFolded', { n: i + 1 })), ...(list.length || map.keep ? [] : [map.layerBtn(i)]), ...(up.length ? [go(up.length, 'goUp', () => up.reduce((a, b) => b[0] > a[0] ? b : a), 4)] : []), ...(down.length ? [go(down.length, 'goDown', () => down.reduce((a, b) => b[0] < a[0] ? b : a), 0)] : []));
    });
  };
  // 按层展开或收起后，正在看的那一个第 2 层子代理仍停在原来的高度；它的开头已经滚过去时，停在标题下面
  const still = change => {
    const s = $('scroll'), under = () => tree.firstChild.getBoundingClientRect().bottom, line = under(), n = [...tree.querySelectorAll('.twig.l1')].find(x => x.getBoundingClientRect().bottom > line + 4), y = n?.getBoundingClientRect().top; change();
    const now = n && tree.querySelector(`[data-id="${CSS.escape(n.dataset.id)}"]`); if (now) s.scrollTop += (now.getBoundingClientRect().top - (y < line ? under() : y)) / (P.font / 100);
  };
  const draw = () => {
    const team = S.team, byId = new Map(team.map(a => [a.id, a])), kids = new Map(), find = S.find.trim().toLowerCase(), key = ORDERS[ORDER];
    for (const a of team) { const p = a.parent || 'main'; if (!kids.has(p)) kids.set(p, []); kids.get(p).push(a); }
    if (ORDER !== 'start') for (const list of kids.values()) list.sort((a, b) => key ? key(a) - key(b) : byTitle.compare(a.title || '', b.title || ''));
    const boss = a => kids.has(a.id) || !!a.parent && !a.orphan; // 派过下级，或者是别的子代理派出的；其余是主会话直接派出、没有再派下级的
    let keep = null; // 筛选时留下匹配的节点和它的各级上级
    if (find || S.state) { keep = new Set(); for (const a of team) if ((a.title || '').toLowerCase().includes(find) && (!S.state || (S.state === 'boss' ? boss(a) : S.state === 'solo' ? !boss(a) : a.status === S.state))) for (let x = a; x && !keep.has(x.id); x = byId.get(x.parent)) keep.add(x.id); }
    // 先看它自己有没有单独展开或收起过（g），再看它那一层（L），都没有时按 S.unfold 来
    const set = k => S.open.has(k[0] + '+' + k.slice(1)) ? true : S.open.has(k[0] + '-' + k.slice(1)) ? false : null, isOpen = a => !a.level || !!keep || (set('g' + a.id) ?? set('L' + a.level) ?? S.unfold);
    const setOpen = (id, open) => { S.open.delete('g+' + id); S.open.delete('g-' + id); S.open.add((open ? 'g+' : 'g-') + id); };
    const all = open => still(() => { for (const k of [...S.open]) if (/^[gL][+-]/.test(k)) S.open.delete(k); S.unfold = open; draw(); });
    // 展开第 i+1 层：它上面各层都要展开；收起时只收起它的上一层
    const layerOpen = i => team.every(a => a.level >= i || !below(a.id).length || isOpen(a));
    const layer = i => still(() => {
      const open = !layerOpen(i), at = tree.contains(document.activeElement);
      for (let v = open ? 1 : i - 1; v < i; v++) { for (const a of team) if (a.level === v) { S.open.delete('g+' + a.id); S.open.delete('g-' + a.id); } S.open.delete('L+' + v); S.open.delete('L-' + v); S.open.add((open ? 'L+' : 'L-') + v); }
      draw(); if (at) { place(); if (adrift()) tree.firstChild.children[i]?.querySelector('button')?.focus({ preventScroll: true }); }
    });
    const layerBtn = (i, short) => { const open = layerOpen(i), full = t(open ? 'foldLayer' : 'openLayer', { n: i + 1 }), b = btn(short ? t(open ? 'fold1' : 'open1') : full, () => layer(i), 'linkish', full); b.setAttribute('aria-label', full); return b; };
    const below = id => (kids.get(id) || []).filter(x => (!keep || keep.has(x.id)) && !x.orphan), main = { id: 'main', level: 0, title: S.data.info.title };
    const order = new Map([...team].sort((a, b) => (a.created || 0) - (b.created || 0)).map((a, i) => [a.id, i + 1])); // 整场会话里第几个派出
    const total = [1], shown = [1]; const walk = (id, level) => { for (const x of kids.get(id) || []) if (!x.orphan) { total[level] = (total[level] || 0) + 1; if (!keep || keep.has(x.id)) shown[level] = (shown[level] || 0) + 1; walk(x.id, level + 1); } }; walk('main', 1); // 各层的数量
    const tint = level => 'l' + Math.min(level, 3); let row = 0; const spans = []; // spans：各层每个子代理占第几行到第几行
    const branch = (a, i = 0, n = 1) => {
      const list = below(a.id), open = isOpen(a), box = el('div', `twig ${tint(a.level)}${i ? '' : ' first'}${i < n - 1 ? '' : ' last'}`), cell = el('div', 'cell'); box.dataset.id = 'fam:' + a.id; box.append(cell);
      const from = row; row++;
      if (i) cell.append(el('i', 'up')); cell.append(card(a)); if (list.length && open) row--; else (spans[a.level] ||= []).push([from, row, a.id]); if (!list.length) return box;
      if (a.id !== 'main' && !keep) { const f = more(String(list.length), open, () => { // 收起或展开后，它仍停在原来的高度
        const y = nodes.get(a.id).getBoundingClientRect().top; setOpen(a.id, !open); draw(); $('scroll').scrollTop += (nodes.get(a.id).getBoundingClientRect().top - y) / (P.font / 100);
      }); f.classList.add('nfold'); f.title = t(open ? 'foldN' : 'unfoldN', { n: list.length }); f.setAttribute('aria-label', f.title); cell.append(f); }
      if (open) { cell.classList.add('has'); const next = el('div', 'kids'); next.append(...list.map((x, k) => branch(x, k, list.length))); box.append(next); (spans[a.level] ||= []).push([from, row, a.id]); }
      return box;
    };
    const lost = team.filter(x => x.orphan && (!keep || keep.has(x.id))); // 派出者没有记录的单独列在最后，不连线
    const paint = () => {
      const heads = el('div', 'lvs'), last = Math.max(total.length, 1 + Math.max(0, ...team.filter(x => nodes.has(x.id)).map(x => x.level)));
      for (let i = 0; i < last; i++) { const h = el('div', tint(i)), all = total[i] || 0; h.append(el('b', '', t('level', { n: i + 1 }))); if (i) h.append(t('totalN', { n: all }) + (keep ? t('shownN', { n: shown[i] || 0 }) : '')); if (i > 1) { if (all && !keep && spans[i]) h.append(layerBtn(i, true)); const g = el('div', 'gapn'); g.hidden = true; h.append(g); } heads.append(h); }
      tree.style.setProperty('--n', last); return heads;
    };
    const shape = a => { const list = below(a.id), open = isOpen(a); return [a.id, open, open ? list.map(shape) : list.length]; }, now = JSON.stringify([!!keep, total, shown, LANG, shape(main), lost.map(shape)]);
    if (now !== sig) {
      sig = now; const s = $('scroll'), y = s.scrollTop, x = s.scrollLeft; nodes.clear(); mark();
      const out = [branch(main)]; map = { spans, rows: row, total, keep, layerBtn }; if (lost.length) { const box = el('div', 'strays'), note = el('div', 'from'); note.append(el('b', '', t('orphan')), t('totalN', { n: lost.length })); box.append(note, ...lost.map(a => branch(a))); out.push(box); }
      redo(tree, paint(), ...out); s.scrollTop = y; s.scrollLeft = x; hint();
    }
    fill(nodes.get('main'), main); for (const a of team) if (nodes.has(a.id)) fill(nodes.get(a.id), a, order.get(a.id));
    const count = v => team.filter(a => a.status === v).length, bosses = team.filter(a => kids.has(a.id)).length, solo = bosses ? team.filter(a => !boss(a)).length : 0, states = [['running', count('running')], ['lost', count('lost')], ['boss', bosses], ['solo', solo]].filter(([v, n]) => n || S.state === v), deep = [...kids.keys()].some(k => k !== 'main') && !keep;
    const layers = deep ? total.map((n, i) => i).slice(2) : [], ts = JSON.stringify([S.state, states, ORDER, deep, keep?.size === 0, layers.map(layerOpen)]); if (ts === toolSig) return; toolSig = ts;
    redo(tools, ...(states.length ? [segment([['', t('all')], ...states.map(([v, n]) => [v, `${t('st_' + v)} ${n}`])], S.state, v => { S.state = v; draw(); }, { boss: t('bossTip'), solo: t('soloTip') })] : []),
      dropdown(Object.keys(ORDERS).map(k => [k, t('o_' + k)]), ORDER, v => { ORDER = v; try { localStorage.setItem('order', v); } catch { /* 存不下只影响下次启动 */ } draw(); }, t('sortBy')),
      ...(deep ? [btn(t('unfoldAll'), () => all(true), 'linkish'), btn(t('foldAll'), () => all(false), 'linkish'), ...layers.map(i => layerBtn(i))] : []),
      el('span', '', t(keep?.size === 0 ? 'noMatch' : ORDER === 'start' ? 'agentsTip' : 'agentsTipBy')));
  };
  // 指到某一个时，标出从主会话到它的整条连线
  let hot = []; const mark = e => {
    for (const [n, c] of hot) n.classList.remove(c); hot = []; const add = (n, c) => { n.classList.add(c); hot.push([n, c]); };
    for (let w = e?.target.closest('.node')?.closest('.twig'), up; w; w = up) { add(w, 'hot'); up = w.parentElement.closest('.twig'); if (up) { add(up, 'via'); for (let x = w.previousElementSibling; x; x = x.previousElementSibling) add(x, 'pass'); } }
  };
  tree.onmouseover = mark; tree.onmouseleave = () => mark(); tree.addEventListener('focusin', mark);
  bar.append(input, tools); if (box) put(bar, tree); draw();
  return { bar, tree, nodes, draw, input, hint };
}
// 任务划分：留下收到的任务、每批派发前的一段说明和派发本身。
// 派出时同批还没有一个结束，就算同一批，即这些子代理同时运行。
// 只交回过一次的，结果放在派发条目里；交回过多次的按时间单独列出
function splitItems(items, reports) {
  const team = new Map(S.team.map(x => [x.id, x])), out = []; let note = null, batch = null, end = 0, n = 0, last = null;
  for (const it of items) {
    if (it.type === 'task') out.push(it);
    else if (it.type === 'message') last = note = it; else if (it.type === 'handback') { out.push(it); last = null; } else if (it.type === 'followup' || it.type === 'note') out.push(it);
    else if (it.type === 'report') { if (reports.get(it.agent).length > 1) out.push(it); }
    else if (it.type === 'tool' && it.agent) {
      const c = team.get(it.agent), start = c?.created || it.at;
      if (!batch || start >= end) { batch = { type: 'batch', n: ++n, count: 0 }; end = Infinity; out.push(batch); }
      if (note) { out.push(note); note = null; }
      batch.count++; if (c && c.status !== 'running') end = Math.min(end, c.finished || start); out.push(it);
    }
  }
  if (last && last === note) out.push(last); // 收尾的总结
  return out;
}
function drawTrace(box, goal) {
  const r = S.trace, out = [], agent = S.agent, main = agent === 'main';
  if (r.missing) { views(); return put(el('div', 'hint', t('noRecord'))); }
  const a = r.info, titles = new Map(S.team.map(x => [x.id, x.title]));
  const tools = el('div', 'bar');
  tools.append(segment([['all', t('allSteps')], ['talk', t('onlyTalk')], ['split', t('split')]], S.show, v => { S.show = v; refilter(); }, { split: t('splitTip') }));
  const about = main ? [] : [a.orphan ? t('orphan') : t('level', { n: a.level + 1 }), a.kind, duration(a), clock(a.created), t('st_' + a.status)];
  if (r.blank && S.show === 'all') about.push(t('blank', { n: r.blank }));
  tools.append(el('i', 'gap')); if (!main && a.use_id && !a.orphan) tools.append(btn(t('toOrigin'), () => openAgent(a.parent || 'main', a.use_id), 'linkish'));
  tools.append(btn(t('record'), () => reveal(r.path), 'linkish', r.path), btn(t('refresh'), () => refreshTrace(true), 'linkish')); views(tools);
  if (about.length) { out.push(el('div', 'bar', about.filter(Boolean).join(' · '))); }
  if (r.made.length && S.show !== 'split') out.push(fileCard(r.made, t('madeN', { n: r.made.length }), agent + ':made'));
  const above = r.chain?.length ? r.chain.at(-1).title : t('main'), load = (id, full) => call('agent_step', S.disc, agent, id, full);
  r.items.forEach((it, i) => { it.id ||= 'i' + i; });
  let steps = [], items = r.items; const flush = () => { if (steps.length) out.push(stepGroup(steps, load, agent)); steps = []; };
  const reports = new Map(); for (const it of r.items) if (it.type === 'report') reports.set(it.agent, [...(reports.get(it.agent) || []), it]);
  if (S.show === 'split') { items = splitItems(items, reports); if (!items.some(x => x.type === 'batch')) out.push(el('div', 'none', t('noSplit'))); }
  items.forEach(it => {
    const key = `${agent}:${it.id}`;
    if (it.type === 'batch') { const h = el('div', 'round', t('batch', { n: it.n })); if (it.count > 1) h.append(el('small', '', t('together', { n: it.count }))); flush(); out.push(h); return; }
    if (it.type === 'tool' && !it.agent || it.type === 'reasoning' || it.type === 'hook') { // 连续的思考、命令和 hook 收在一起
      if (S.show === 'all') steps.push(it); return;
    }
    flush();
    const child = it.type === 'tool' && S.team.find(x => x.id === it.agent), only = child && S.show === 'split' && reports.get(it.agent)?.length === 1 && reports.get(it.agent)[0];
    out.push(keepNode(`g:${agent}:=${it.id}`, JSON.stringify([it, only, above, a.title, titles.get(it.agent), child?.level, power(child)]), () => {
    const n = el('article', 'item'), time = el('time', '', clock(it.at)); n.dataset.cwd = it.cwd || r.cwd || ''; n.dataset.id = it.id;
    if (it.type === 'task') { const b = el('div', 'bubble'); b.append(main ? fold(Markdown.render(words(it)), key, 320) : Markdown.render(words(it)), ...(it.shots ? [shotRow(it.shots)] : [])); n.classList.add('user'); n.append(who('user', main ? t('user') : `${above} → ${a.title}`, time), b, copyRow(it.text)); }
    else if (it.type === 'note' && (!it.agent || it.agent === a.parent)) { const b = el('div', 'bubble'); b.append(Markdown.render(it.text)); n.classList.add('user'); n.append(who('user', `${above} → ${a.title}`, tag(t('followup')), time), b, copyRow(it.text)); }
    else if (['followup', 'report', 'note'].includes(it.type)) n.append(...passedNodes(it, main ? 'Claude' : a.title, titles.get(it.agent) || it.agent, key, time));
    else if (it.type === 'handback') { const c = el('div', 'card'); c.append(Markdown.render(it.text)); n.append(who('claude', `${a.title} → ${above}`, tag(t('handed')), time), c, copyRow(it.text)); }
    else if (it.type === 'message') n.append(who('claude', main ? 'Claude' : a.title || t('subGeneric'), time), fold(Markdown.render(it.text), key, 640));
    else { // 派出下一层子代理
      const card = el('div', 'card');
      const reply = only ? only.text : it.handed ? '' : it.reply, made = only ? only.made : it.made;
      card.append(fold(Markdown.render(it.prompt || it.title), key, 110)); if (reply) card.append(el('div', 'toggle', t('handed')), fold(Markdown.render(reply), key + ':r', 160));
      card.append(btn(t('openAgent') + ' →', () => openAgent(it.agent), 'more'));
      n.dataset.agent = it.agent; n.append(who('claude', `${t('gave')} ${titles.get(it.agent) || it.title}`, child && tag(t('level', { n: child.level + 1 })), power(child) && tag(power(child)), time, spin()), card); if (made?.length) n.append(subFiles({ id: it.id, made }));
    }
    return n; }));
  });
  if (a.status === 'running') steps = steps.map(x => x.type === 'tool' && x.ok === null ? { ...x, busy: true } : x); // 末尾还没有结果的调用正在执行
  flush(); mount(box, out, goal);
}
function copyRow(text) { const row = el('div', 'acts tools'); row.append(btn(t('copyMsg'), () => copyText(text))); return row; }
async function refreshTrace(manual) {
  if (!S.trace) return;
  const id = S.agent, disc = S.disc, r = await call('agent', disc, id, S.trace?.size ?? null);
  if (S.agent !== id || S.disc !== disc || S.tab !== 'agents' || !S.trace) return;
  if (r.same && r.info.status === S.trace.info.status) return;
  const end = manual && !r.same || atEnd(); keepTrace(id, r.same ? { ...S.trace, info: r.info } : r); await drawBody(end ? { end: true } : null);
}

// ---------------- 轮次对照 ----------------
function drawRounds(box, goal) {
  mount(box, S.data.batches.map((b, i) => {
    const mine = S.data.entries.filter(e => e.batch === i && e.near && e.type !== 'claude_file'), sig = JSON.stringify([b, mine.map(e => e.job?.status === 'running' ? { ...e, at: 0 } : e)]);
    let old = S.nodes.get('w' + i); if (old?.sig === sig) { for (const p of old.node.querySelectorAll('.process')) p.sync(); return old.node; }
    // 有变化时沿用原来的各列，只换变了的条目
    if (!old) { S.nodes.set('w' + i, old = { node: el('section') }); old.node.append(el('div', 'cols')); old.parts = {}; } old.sig = sig;
    const cols = old.node.lastChild, asks = mine.filter(e => e.type === 'request'), groups = new Map();
    for (const a of asks) { const k = a.text.trim(); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(a); }
    // 各方收到同一个问题时只显示一次
    const top = [keepNode('h' + i, JSON.stringify([b, asks.map(a => a.job.agent)]), () => roundHead(b, i)), ...[...groups.values()].map(g => keepNode('a' + g[0].id, JSON.stringify(g.map(x => ({ ...x, job: { ...x.job, status: '' } }))), () => {
      const n = entryNode(g[0], true); n.classList.add('ask');
      if (g.length > 1) n.querySelector('.who').replaceWith(who(g[0].job.mine ? 'user' : 'claude', (g[0].job.mine ? t('user') : 'Claude') + ' → ' + g.map(x => jobName(x.job)).join(comma()), el('time', '', clock(g[0].at))));
      return n;
    }))];
    const present = ['claude', 'codex', 'agy'].filter(a => a === 'claude' || asks.some(x => x.job.agent === a)); cols.style.setProperty('--n', present.length);
    for (const a of present) {
      if (!old.parts[a]) { old.parts[a] = el('div', 'col c-' + a); old.parts[a].append(el('h3', '', a === 'claude' ? 'Claude' : NAME[a])); }
      const items = mine.filter(e => a === 'claude' ? ['claude', 'subagent', 'subclaude'].includes(e.type) : e.type === 'reply' && e.job.agent === a);
      fit(old.parts[a], [old.parts[a].firstChild, ...(items.length ? items.map(e => cached(e, true)) : [el('div', 'none', t('noneIn'))])]);
    }
    fit(cols, present.map(a => old.parts[a])); fit(old.node, [...top, cols]); return old.node;
  }), goal);
}
function drawFiles(box) {
  let bar = box.querySelector(':scope>.filebar'), list = bar?.nextSibling;
  if (!bar) {
    bar = el('div', 'bar filebar'); list = el('div'); const input = el('input', 'treefind'); input.type = 'search'; input.spellcheck = false; input.value = S.fileFind;
    const apply = () => { S.fileFind = input.value; drawFiles(box); }; input.oninput = e => { if (!e.isComposing) apply(); }; input.addEventListener('compositionend', apply);
    bar.append(input, el('div', 'bar flat')); put(bar, list);
  }
  bar.firstChild.placeholder = t('fileFind'); bar.firstChild.setAttribute('aria-label', t('fileFind'));
  redo(bar.lastChild, segment([[false, t('all')], [true, t('onlyExisting')]], S.onlyExisting, v => { S.onlyExisting = v; drawFiles(box); }));
  const out = [], find = S.fileFind.trim().toLowerCase(), pass = f => (!S.onlyExisting || f.exists) && f.path.toLowerCase().includes(find);
  for (const a of ['codex', 'agy', 'claude']) {
    const mine = S.files.files.filter(f => f.who === a && pass(f)).sort((x, y) => (x.kind === 'mentioned') - (y.kind === 'mentioned')); if (!mine.length) continue;
    const h = el('div', 'round c-' + a); h.append(el('i', 'dot'), NAME[a], el('small', '', String(mine.length))); out.push(h, ...mine.map(f => fileRow(f)));
  }
  const team = S.files.agents.map(a => ({ ...a, files: a.files.filter(pass) })).filter(a => a.files.length);
  if (team.length) {
    const h = el('div', 'round c-claude'); h.append(el('i', 'dot'), t('subFile'), el('small', '', String(team.reduce((n, a) => n + a.files.length, 0)))); h.title = t('changedTip'); out.push(h);
    for (const a of team) { // 每个子代理一行，点开后列出它的文件；筛选时直接列出
      const w = el('div', 'process'), key = 'files:' + a.id, draw = () => {
        const o = !!find || S.open.has(key), row = el('div', 'bar flat');
        row.append(more(`${a.title} (${a.files.length})`, o, () => { o ? S.open.delete(key) : S.open.add(key); draw(); }), tag(clock(a.at)), btn(t('openAgent') + ' →', () => openAgent(a.id), 'linkish'));
        redo(w, row, ...(o ? a.files.map(f => fileRow(f)) : []));
      }; w.dataset.id = key; draw(); out.push(w);
    }
  }
  if (!out.length) out.push(el('div', 'hint', t(find ? 'noMatch' : 'noFiles')));
  redo(list, ...out);
}

// ---------------- 在这一页里查找，提问目录 ----------------
const F = { hits: [], at: -1 };
// 页面里所有含有 q 的地方。按钮、名称和时间不算；收起的命令按标题和思考内容查，定位时再展开
const APART = '.who,.acts,.more,.fmore,.toggle,.bar', INLINE = new Set(['CODE', 'STRONG', 'EM', 'S', 'SPAN', 'A']);
function hitsIn(nodes, q) {
  const out = [];
  for (const node of nodes) {
    if (node.search) { out.push(...node.search(q).map(step => ({ node, step }))); continue; }
    if (!node.textContent.toLowerCase().includes(q)) continue;
    // 同一段里的文字连起来找，所以能跨过行内代码和加粗
    let parts = [], text = '', home = null; const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    const end = () => {
      const low = text.toLowerCase(), at = (i, last) => { const p = parts.findLast(p => last ? p.from < i : p.from <= i); return [p.x, Math.min(i - p.from, p.x.length)]; };
      for (let i = low.indexOf(q); i >= 0; i = low.indexOf(q, i + q.length)) { // 用 StaticRange：普通的 Range 会随页面改动更新，上千个时重画会卡住
        const [startContainer, startOffset] = at(i), [endContainer, endOffset] = at(i + q.length, true); out.push({ node, range: new StaticRange({ startContainer, startOffset, endContainer, endOffset }) });
      }
      parts = []; text = '';
    };
    for (let x; (x = walk.nextNode());) {
      let block = x.parentElement; if (block.closest(APART)) continue;
      if (block.closest('.md')) while (INLINE.has(block.tagName)) block = block.parentElement;
      if (block !== home || x.previousSibling?.nodeName === 'BR') { end(); home = block; }
      parts.push({ x, from: text.length }); text += x.data;
    }
    end();
  }
  return out;
}
const paint = (name, hits) => { const ranges = hits.filter(h => h.range).map(h => h.range); ranges.length ? CSS.highlights.set(name, new Highlight(...ranges)) : CSS.highlights.delete(name); };
// 标出条目里的搜索词并滚到第一处。词不在显示的正文里（例如在过程中）时返回 false
function showHit(node, query) {
  const hits = hitsIn(node === $('body') ? SHOWN : [node], query.toLowerCase()); if (!hits.length) return false;
  paint('hit', hits); goHit(hits[0]); return true;
}
function goHit(h) {
  settle(null); if (!h.node.isConnected) putRest();
  if (h.step) { const n = h.node.reveal(h.step); if (h.step.type === 'reasoning' && n.tagName === 'DETAILS') n.open = true; n.scrollIntoView({ block: 'center' }); flash(n); return; }
  const at = h.range.startContainer.parentElement, s = $('scroll'); at.closest('.fold.shut')?.nextElementSibling.click(); // 所在段落被折叠时先展开
  at.scrollIntoView({ block: 'center' });
  const into = p => { // 段落很长或在代码框里时，再滚到这个词本身
    const word = new Range(); word.setStart(h.range.startContainer, h.range.startOffset); word.setEnd(h.range.endContainer, h.range.endOffset);
    const f = p.getBoundingClientRect(), r = word.getBoundingClientRect(), zoom = f.height / p.offsetHeight || 1;
    if (r.top < f.top + 20 || r.bottom > f.bottom - 20) p.scrollTop += (r.top - f.top) / zoom - p.clientHeight / 2;
    if (r.left < f.left || r.right > f.right) p.scrollLeft += (r.left - f.left) / zoom - p.clientWidth / 2;
  };
  for (let p = at; p && p !== s; p = p.parentElement) if (p.tagName === 'PRE') into(p);
  let left = 6; // 周围的条目显示出来后高度会变，短时间内再校正几次；用户一操作就停止
  const fix = () => { if (h.range.startContainer.isConnected) into(s); settling = --left > 0 ? setTimeout(fix, 40) : 0; }; fix(); remember(true); // 立即记下位置，这时来了新内容也停在这里
}
function openFind() {
  if (!S.data || ['rules', 'usage'].includes(S.tab)) return $('search').focus();
  const own = S.tab === 'agents' && !S.agent ? TREE?.input : S.tab === 'files' ? $('body').querySelector('.treefind') : null; if (own) { own.focus(); own.select(); return; } // 这两页有自己的筛选框
  const box = $('finder'), input = $('findText'), picked = getSelection().toString().trim(); box.hidden = false;
  if (picked && picked.length < 100 && !picked.includes('\n')) input.value = picked; input.focus(); input.select(); refind(true);
}
function closeFind() { if ($('finder').hidden) return; $('finder').hidden = true; Object.assign(F, { hits: [], at: -1 }); CSS.highlights.delete('hit'); CSS.highlights.delete('now'); }
// 重新查找；fresh 为 false 时（自动刷新）仍停在原来那一处
function refind(fresh) {
  if ($('finder').hidden) return; if (S.tab === 'files' || ['rules', 'usage'].includes(S.tab) || S.tab === 'agents' && !S.agent) return closeFind();
  const q = $('findText').value.trim().toLowerCase(); F.hits = q ? hitsIn(SHOWN, q) : []; F.at = fresh ? -1 : Math.min(F.at, F.hits.length - 1); paint('hit', F.hits); paint('now', F.hits.slice(F.at, F.at + 1).filter(() => F.at >= 0)); findCount();
}
function findCount() { $('findCount').textContent = !$('findText').value.trim() ? '' : !F.hits.length ? t('noMatch') : F.at < 0 ? t('hitsN', { n: F.hits.length }) : `${F.at + 1} / ${F.hits.length}`; }
function findStep(by) {
  if (!F.hits.length) return;
  if (F.at < 0) { // 从正在看的位置开始
    const top = $('scroll').getBoundingClientRect().top, seen = SHOWN.findIndex(n => n.isConnected && n.getBoundingClientRect().bottom > top + 2), from = new Set(SHOWN.slice(Math.max(0, seen))), i = F.hits.findIndex(h => from.has(h.node));
    F.at = by > 0 ? Math.max(0, i) : (i <= 0 ? F.hits.length : i) - 1;
  } else F.at = (F.at + by + F.hits.length) % F.hits.length;
  paint('now', [F.hits[F.at]]); findCount(); goHit(F.hits[F.at]);
}
// 这一页里你的各次提问；同一条发给两方的只算一次
function asked() {
  if (!S.data) return [];
  if (S.tab === 'chat') return S.data.entries.filter((e, i, all) => e.type === 'user' || e.type === 'request' && e.job.mine && !(all[i - 1]?.type === 'request' && all[i - 1].text === e.text));
  return S.tab === 'agents' && S.agent === 'main' ? (S.trace?.items || []).filter(x => x.type === 'task') : [];
}
// ---------------- 上一问、下一问和右侧的导航条 ----------------
const G = { asks: [], items: [], pin: null, slot: 0 }; // pin 是刚跳到的那一问：靠近末尾的滚不到顶部，不能只按位置判断
const KINDS = new WeakMap(), kindOf = n => { // 每一条在导航条上的颜色
  if (!KINDS.has(n)) KINDS.set(n, n.dataset.agent || n.classList.contains('subagent') ? 'subs' : n.classList.contains('user') ? 'user' : ['codex', 'agy', 'claude'].find(k => n.querySelector(':scope>.who.c-' + k)) || (n.matches('.fcard') || n.querySelector(':scope>.fcard') ? 'file' : 'step'));
  return KINDS.get(n);
};
// 最后一条已经到达 line 这个高度的，没有时为 -1。还没放进页面的都在后面
function reached(nodes, line) {
  let lo = 0, hi = nodes.length;
  while (lo < hi) { const mid = lo + hi >> 1; if (nodes[mid].isConnected && nodes[mid].getBoundingClientRect().top <= line) lo = mid + 1; else hi = mid; }
  return lo - 1;
}
function drawGuide() {
  const talk = S.data && (S.tab === 'chat' || S.tab === 'agents' && S.agent), by = new Map(SHOWN.map(n => [n.dataset.id, n]));
  G.asks = talk ? asked().filter(e => by.has(e.id)).map(e => ({ text: words(e), node: by.get(e.id) })) : []; $('asks').hidden = G.asks.length < 2;
  G.items = talk ? SHOWN.filter(n => !n.matches('.bar,.round,.none')) : []; $('map').hidden = G.items.length < 4; $('main').classList.toggle('mapped', !$('map').hidden);
  if (!G.items.includes(G.over)) hidePeek();
  drawMap(); drawNow();
}
function drawMap() {
  if ($('map').hidden) return;
  const svg = $('map').firstChild, H = $('map').clientHeight, slot = G.slot = Math.min(14, H / G.items.length), high = slot > 4 ? slot - 2 : slot > 2 ? slot - .6 : slot, d = {};
  const wide = { user: 12, step: 6 };
  const bar = (k, y, h) => { const w = wide[k] || 10; d[k] = (d[k] || '') + `M${(12 - w) / 2} ${y.toFixed(2)}h${w}v${h.toFixed(2)}h${-w}z`; };
  if (slot >= 2) G.items.forEach((n, i) => bar(kindOf(n), i * slot, high));
  else { // 一条不足两个像素时，每两个像素合成一格，显示这一段里比整体更集中的那一类，少见的内容才不会被盖住
    const kinds = G.items.map(kindOf), count = list => { const m = new Map(); for (const k of list) m.set(k, (m.get(k) || 0) + 1); return m; }, all = count(kinds), rows = Math.floor(H / 2);
    for (let y = 0; y < rows; y++) { const part = count(kinds.slice(Math.floor(y * kinds.length / rows), Math.max(Math.floor(y * kinds.length / rows) + 1, Math.floor((y + 1) * kinds.length / rows)))); bar([...part].sort((a, b) => b[1] / all.get(b[0]) - a[1] / all.get(a[0]))[0][0], y * 2, 2); }
  }
  svg.replaceChildren(...['step', 'file', 'claude', 'codex', 'agy', 'subs', 'user'].filter(k => d[k]).map(k => { const p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', d[k]); p.setAttribute('class', 'm-' + k); return p; }));
}
// 现在是第几问，以及屏幕上是哪几条
function askNow() {
  const at = G.asks.findIndex(a => a.node === G.pin); if (at >= 0) return at;
  return reached(G.asks.map(a => a.node), $('scroll').getBoundingClientRect().top + 40);
}
let guiding = 0;
function drawNow() {
  guiding = 0; const frame = $('scroll').getBoundingClientRect();
  if (!$('asks').hidden) {
    const i = askNow(), a = G.asks[i]; $('askNow').firstChild.textContent = `${i < 0 ? '–' : i + 1} / ${G.asks.length}`; $('askNow').lastChild.textContent = a ? a.text.trim().slice(0, 200).split('\n')[0] : '';
    $('askNow').title = a ? a.text.slice(0, 600) : ''; $('askUp').disabled = i <= 0; $('askDown').disabled = i >= G.asks.length - 1;
  }
  if (!$('map').hidden) {
    const from = Math.max(0, reached(G.items, frame.top + 2)), to = Math.max(from, reached(G.items, frame.bottom - 2)), mark = $('map').lastChild; mark.style.top = from * G.slot - 2 + 'px'; mark.style.height = Math.max(6, (to - from + 1) * G.slot + 2) + 'px';
  }
}
// 鼠标停在导航条上时的小框：第一行是提问，下面是这一问最后的回复；停在别的条目上时是谁说的和开头的内容
function wordsOf(n) {
  const box = [...n.querySelectorAll('.md')].find(m => !m.closest('.steps')) || n.querySelector('.bubble,.card') || n, parts = box.matches('.md') ? [...box.children].flatMap(c => c.matches('ul,ol') ? [...c.children] : c) : [box]; let s = '';
  for (const p of parts) { s += p.textContent + ' '; if (s.length > 400) break; }
  return s.replace(/\s+/g, ' ').trim().slice(0, 400);
}
function peekAt(i) {
  const n = G.items[i], kind = kindOf(n), box = $('peek'), hot = $('map').children[1]; let head, body = '';
  if (kind === 'user') {
    let end = i + 1; while (end < G.items.length && kindOf(G.items[end]) !== 'user') end++;
    const turn = G.items.slice(i + 1, end), said = turn.filter(x => !x.querySelector(':scope>.card')), reply = said.findLast(x => kindOf(x) === 'claude') || said.findLast(x => ['codex', 'agy'].includes(kindOf(x))); // 带卡片的是派给别人的内容，不是回复
    head = wordsOf(n); body = reply ? wordsOf(reply) : '';
  } else { head = [...n.querySelector('.who')?.children || []].map(x => x.textContent.trim()).filter(Boolean).join(' '); body = wordsOf(n); if (!head) [head, body] = [body, '']; }
  box.firstChild.textContent = head; box.lastChild.textContent = body; box.lastChild.hidden = !body; box.hidden = false; G.over = n;
  hot.hidden = false; hot.style.top = (i + .5) * G.slot - 1.5 + 'px';
  const z = P.font / 100, r = $('map').getBoundingClientRect(), y = r.top / z + (i + .5) * G.slot;
  box.style.left = Math.max(6, r.left / z - box.offsetWidth - 12) + 'px'; box.style.top = Math.max(6, Math.min(innerHeight / z - box.offsetHeight - 8, y - box.offsetHeight / 2)) + 'px';
}
function hidePeek() { G.over = null; $('peek').hidden = $('map').children[1].hidden = true; }
function goNode(n) {
  putRest(); settle({ node: n, y: 12 }); drawNow();
  if (VIEW) POS[VIEW] = { id: n.dataset.id, y: 12, top: $('scroll').scrollTop, left: 0 }; // 立即记下，紧接着自动刷新时才不会退回原来的位置
}
function askStep(by) {
  if ($('asks').hidden) return; const i = askNow() + by, a = G.asks[i]; if (!a) return;
  G.pin = a.node; goNode(a.node); flash(a.node);
}
function setGuide() {
  $('askUp').onclick = () => askStep(-1); $('askDown').onclick = () => askStep(1); $('askNow').onclick = () => askStep(0);
  // 用户自己滚动之后，重新按位置判断是第几问
  for (const k of ['wheel', 'pointerdown', 'keydown']) window.addEventListener(k, e => { if (!e.target.closest?.('#asks') && !e.altKey) G.pin = null; }, { passive: true, capture: true });
  const map = $('map'), rowAt = e => { const r = map.getBoundingClientRect(); return Math.min(G.items.length - 1, Math.max(0, (e.clientY - r.top) / r.height * map.clientHeight / G.slot)); }, itemAt = e => G.items[Math.floor(rowAt(e))];
  // 条目多时一条提问只有一两个像素高，鼠标在它上下 5 个像素以内都算停在它上面
  const near = e => {
    const at = rowAt(e), i = Math.floor(at), reach = 5 / G.slot; let best = i, gap = Infinity; if (reach < .7 || kindOf(G.items[i]) === 'user') return i;
    for (let k = Math.max(0, Math.floor(at - reach)); k <= Math.min(G.items.length - 1, at + reach); k++) if (kindOf(G.items[k]) === 'user' && Math.abs(k + .5 - at) < gap) { best = k; gap = Math.abs(k + .5 - at); }
    return best;
  };
  let held = null, from = 0; const go = n => { if (n && n !== held) { held = n; goNode(n); } };
  map.onpointerdown = e => { if (e.button) return; e.preventDefault(); held = null; from = e.clientY; map.setPointerCapture(e.pointerId); go(G.items[near(e)]); };
  map.onpointermove = e => {
    if (!G.items.length) return; const drag = map.hasPointerCapture(e.pointerId);
    if (drag && Math.abs(e.clientY - from) > 3) { from = -99; go(itemAt(e)); }
    const i = drag && from === -99 ? Math.floor(rowAt(e)) : near(e); if (G.items[i] !== G.over) peekAt(i);
  };
  map.onpointerleave = hidePeek;
  new ResizeObserver(() => { drawMap(); drawNow(); }).observe($('stage'));
}
function drawToc() { // 打开之前填好内容
  const box = $('outline'), list = asked(), at = $('scroll').getBoundingClientRect(), nodes = new Map(SHOWN.map((n, i) => [n.dataset.id, i])), seen = SHOWN.findIndex(n => n.isConnected && n.getBoundingClientRect().bottom > at.top + 60);
  const now = list.findLast(e => nodes.get(e.id) <= seen), zoom = at.height / $('scroll').offsetHeight || 1; box.style.top = at.top / zoom + 'px';
  box.replaceChildren(...list.map(e => {
    const b = btn('', async () => {
      box.hidePopover(); if (S.tab === 'chat' && !nodes.has(e.id)) { S.only = ''; S.brief = false; await drawBody({ all: true }); } // 被筛掉了
      jump(e.id);
    }, 'tocrow' + (e === now ? ' on' : ''), e.text.slice(0, 600));
    b.append(el('span', 'name', words(e).trim().slice(0, 160).split('\n')[0]), el('time', '', clock(e.at))); return b;
  }));
}

// ---------------- 输入框 ----------------
const targets = () => C.target === 'both' ? ['codex', 'agy'] : [C.target];
const targetName = () => targets().map(a => NAME[a]).join(LANG ? ' and ' : ' 和 ');
function dropdown(options, value, pick, tip) {
  const s = el('select'); s.title = tip; s.setAttribute('aria-label', tip.split('\n')[0]);
  for (const [v, text] of options) { const o = el('option', '', text); o.value = v; s.append(o); }
  s.value = value; if (s.selectedIndex < 0) s.selectedIndex = 0; s.onchange = () => pick(s.value); return s;
}
function drawComposer() {
  const form = $('composer'), old = form.querySelector('textarea'), area = old || el('textarea'), row = el('div', 'crow');
  if (!old) {
    area.rows = 1; area.oninput = grow;
    area.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); } };
    form.onsubmit = e => { e.preventDefault(); submit(); };
  }
  area.placeholder = t('sayTo', { who: targetName() }); area.setAttribute('aria-label', area.placeholder);
  const pick = segment([['codex', 'GPT'], ['agy', 'Gemini'], ['both', t('both')]], C.target, v => { C.target = v; if (!['auto', 'new'].includes(C.conv)) C.conv = 'auto'; drawComposer(); area.focus(); }); pick.classList.add('who-' + C.target);
  row.append(pick);
  if (C.target !== 'both') row.append(dropdown([['', t('model')], ...(C.info[C.target]?.models || []).map(m => [m.id, m.name])], C.models[C.target], v => { C.models[C.target] = v; }, t('modelTip')));
  let last = null; // 将要接着的那次对话；续谈时沿用它的工作目录
  if (S.data) {
    const seen = new Map(); // 本场讨论里各方已有的对话，最近的在前
    for (const e of S.data.entries) if (e.type === 'reply' && e.job.conversation && targets().includes(e.job.agent)) { seen.delete(e.job.conversation); seen.set(e.job.conversation, e.job); }
    const convs = C.target === 'both' ? [] : [...seen].reverse().slice(1, 15).map(([id, j]) => [id, t('convOf', { who: jobName(j) + (S.data.info.kind === 'chat' ? ' ' + clock(j.created) : '') })]);
    if (C.conv !== 'new') last = seen.get(C.conv) || [...seen.values()].at(-1);
    if (seen.size) row.append(dropdown([['auto', t('convAuto')], ...convs, ['new', t('convNew')]], C.conv, v => { C.conv = v; if (v !== 'new') C.cwd = null; drawComposer(); }, t('convTip')));
  }
  row.append(dropdown([['read', t('read')], ['write', t('write')]], C.access, v => { C.access = v; }, t('accessTip')));
  const cwd = C.cwd || last?.cwd || S.data?.info.cwd, dir = btn('', async () => { const p = await call('pick_folder', cwd || null); if (p) { C.cwd = p; C.conv = 'new'; drawComposer(); } // 换目录意味着新开一个对话
    }, 'cbtn', t('folder') + (cwd ? '\n' + cwd : ''));
  dir.append(icon(I.folder), el('span', '', cwd ? base(cwd) : t('defaultFolder'))); row.append(dir);
  const send = iconBtn(I.up, t('send'), submit, 'sendbtn'); send.disabled = C.sending; row.append(send);
  const back = focusMark(form); if (old) form.replaceChild(row, form.querySelector('.crow')); else form.replaceChildren(area, row); back();
}
function grow() { const a = $('composer').querySelector('textarea'); if (!a?.offsetParent) return; a.style.height = 'auto'; a.style.height = Math.min(a.scrollHeight, 260) + 'px'; a.style.overflowY = a.scrollHeight > 260 ? 'auto' : 'hidden'; }
async function submit() {
  const area = $('composer').querySelector('textarea'), prompt = area.value.trim();
  if (!prompt || C.sending) return;
  const from = S.disc, here = () => S.disc === from; C.sending = true; drawComposer();
  try {
    const r = await call('send', { targets: targets(), prompt, discussion: S.disc, cwd: C.cwd, access: C.access, models: C.models, conversation: C.conv });
    if (r.errors.length) toast(r.errors.map(e => t('e_' + e.code, { who: NAME[e.agent] })).join('\n'));
    // 发送期间切到了别的讨论，或又写了新内容时，不打断也不清掉
    if (r.errors.length < targets().length) { if (area.value.trim() === prompt) { area.value = ''; grow(); } if (here()) { C.conv = 'auto'; C.cwd = null; } }
    if (r.discussion) {
      S.over = await call('overview', null); if (!here()) { if (!searching()) drawList(); return; }
      if (!S.disc || S.disc === r.discussion) { S.tab = 'chat'; S.agent = null; S.back = []; if (S.only !== C.target) S.only = ''; } // 筛选不能把刚发的消息挡住
      await select(r.discussion, null, 'end');
      if (!$('search').value.trim()) drawList();
    }
  } finally { C.sending = false; drawComposer(); if (adrift()) area.focus(); }
}
function forward(j, text) {
  C.target = OTHER[j.agent]; C.conv = 'auto'; drawComposer();
  const a = $('composer').querySelector('textarea'); const kept = a.value.trim() ? a.value.trimEnd() + '\n\n' : ''; // 已经写了的内容留在前面
  a.value = kept + t('forward', { who: NAME[j.agent] }) + '\n\n' + text; grow(); a.focus(); a.setSelectionRange(kept.length, kept.length); if (!kept) a.scrollTop = 0;
}
async function loadModels() { for (const a of ['codex', 'agy']) call('models', a).then(r => { C.info[a] = r; drawComposer(); }).catch(() => {}); }

// ---------------- 设置 ----------------
const systemDark = matchMedia('(prefers-color-scheme: dark)');
const FONTS = [85, 92, 100, 110, 122, 136];
function applyPrefs() {
  LANG = P.lang === 'auto' ? (navigator.language.startsWith('zh') ? 0 : 1) : P.lang === 'en' ? 1 : 0;
  const dark = P.theme === 'dark' || (P.theme === 'auto' && systemDark.matches), root = document.documentElement;
  root.lang = LANG ? 'en' : 'zh-CN'; root.dataset.theme = dark ? 'dark' : 'light'; root.style.setProperty('--z', P.font / 100); api.set_titlebar(dark); applyPanes();
}
// 侧栏和右侧面板：宽度可以拖动，侧栏还可以收起
const PANES = { side: { min: 180, max: 800, sign: 1 }, panel: { min: 240, max: 4000, sign: -1 } };
function applyPanes() {
  document.body.classList.toggle('noside', !P.aside);
  for (const k in PANES) { const s = $(k).style; P[k] ? s.setProperty('--w', P[k] + 'px') : s.removeProperty('--w'); }
}
async function showSide(on, focus) { const inside = focus || $('side').contains(document.activeElement) || document.activeElement === $('sideShow'); P.aside = on; applyPanes(); if (inside) $(on ? 'sideHide' : 'sideShow').focus(); await setPref('aside', on); }
// 拖动分隔线。侧栏拖到很窄时收起；双击恢复默认宽度；键盘用左右方向键
function setGrip(k) {
  const box = $(k), grip = $(k + 'Grip'), { min, max, sign } = PANES[k], root = document.documentElement, clamp = w => Math.round(Math.max(min, Math.min(max, w)));
  const show = w => { box.style.setProperty('--w', clamp(w) + 'px'); tell(); }, tell = () => grip.setAttribute('aria-valuenow', box.offsetWidth);
  grip.setAttribute('aria-valuemin', min); grip.setAttribute('aria-valuemax', max); grip.onfocus = tell;
  let tapped = 0, later; const save = () => { if (!box.offsetWidth) return; const w = clamp(box.offsetWidth); show(w); setPref(k, w); }; // 窗口放不下时，记实际显示的宽度
  grip.onpointerdown = e => {
    if (e.button) return; e.preventDefault(); clearTimeout(later); grip.focus({ focusVisible: false });
    const from = e.clientX, wide = box.offsetWidth, zoom = box.getBoundingClientRect().width / wide || 1; let moved = false, frame = 0, x = from, quit = false;
    const esc = k => { if (k.key !== 'Escape') return; k.preventDefault(); k.stopPropagation(); quit = true; root.releasePointerCapture(e.pointerId); }; addEventListener('keydown', esc, true); // 拖动中按 Esc 只取消拖动
    root.setPointerCapture(e.pointerId); document.body.classList.add('sizing'); grip.classList.add('on');
    const paint = () => { frame = 0; const w = wide + sign * (x - from) / zoom; if (k === 'side') document.body.classList.toggle('noside', w < min * .6); show(w); };
    root.onpointermove = m => { x = m.clientX; moved ||= Math.abs(x - from) > 2; if (moved) frame ||= requestAnimationFrame(paint); };
    root.onlostpointercapture = () => {
      root.onpointermove = root.onlostpointercapture = null; removeEventListener('keydown', esc, true); if (frame) { cancelAnimationFrame(frame); paint(); }
      document.body.classList.remove('sizing'); grip.classList.remove('on'); if (quit) { tapped = 0; applyPanes(); return tell(); }
      if (!moved) { const again = Date.now() - tapped < 450; tapped = again ? 0 : Date.now(); if (again) setPref(k, 0); return; } // 指针被捕获后收不到 dblclick
      if (k === 'side' && document.body.classList.contains('noside')) { applyPanes(); showSide(false, true); } else save();
    };
  };
  grip.onkeydown = e => {
    if (e.key === 'Enter') { clearTimeout(later); return setPref(k, 0); } if (!/^Arrow(Left|Right)$/.test(e.key) || e.altKey || e.ctrlKey) return; e.preventDefault();
    show(box.offsetWidth + sign * (e.key === 'ArrowRight' ? 20 : -20)); clearTimeout(later); later = setTimeout(save, 400);
  };
}
async function setPref(k, v) { P = await call('save_prefs', { [k]: v }); applyPrefs(); if (k === 'lang') drawAll(); if (k === 'click' && S.data) { S.nodes.clear(); drawBody(); } if (['sort', 'up', 'group'].includes(k)) { drawArrange(); if (!$('search').value.trim()) { drawList(); $('list').scrollTop = 0; } } if (k === 'brief') { S.brief = v; for (const p of PLACES.values()) p.brief = v; if (S.data && S.tab === 'chat') refilter(); keepPlace(); } if ($('prefs').open) drawPrefs(); }
function drawPrefs() {
  const d = $('prefs'), row = (name, ctl) => { const r = el('div', 'prow'); r.append(el('span', '', name), ctl); return r; }, head = el('div', 'prhead');
  head.append(el('h2', '', t('settings')), iconBtn(I.close, t('close'), () => d.close()));
  const seg = (k, vals) => segment(vals, P[k], v => setPref(k, v));
  const fonts = seg('font', FONTS.map(f => [f, 'A'])); [...fonts.children].forEach((b, i) => { b.style.fontSize = FONTS[i] * .14 + 'px'; b.title = FONTS[i] + '%'; b.setAttribute('aria-label', FONTS[i] + '%'); });
  const foot = el('div', 'prfoot'); foot.append(el('p', '', t('keys')), el('p', '', t('about', { v: ABOUT.version })), btn(t('dataDir'), () => reveal(ABOUT.data), 'linkish'));
  d.setAttribute('aria-label', t('settings')); redo(d, head, row(t('theme'), seg('theme', [['auto', t('auto')], ['light', t('light')], ['dark', t('dark')]])), row(t('language'), seg('lang', [['auto', t('auto')], ['zh', '中文'], ['en', 'English']])),
    row(t('font'), fonts), row(t('click'), seg('click', [['panel', t('clickPanel')], ['app', t('clickApp')]])), row(t('briefPref'), seg('brief', [[true, t('on')], [false, t('off')]])), foot);
}
function openPrefs() { drawPrefs(); if (!$('prefs').open) $('prefs').showModal(); }
function stepFont(n) { const i = Math.max(0, Math.min(FONTS.length - 1, FONTS.indexOf(P.font) + n)); setPref('font', n ? FONTS[i] : 100); }

// ---------------- 刷新 ----------------
let pollTimer, nextPull = 0, scrolledAt = 0, pressed = 0;
// 鼠标正按着（点击、选字、拖滚动条）时先不刷新。松开滚动条时收不到通知，所以停手 3 秒后也算松开
const holding = () => pressed && Date.now() - Math.max(pressed, scrolledAt) < 3000;
async function poll(once) {
  clearTimeout(pollTimer);
  try {
    const r = await call('overview', S.over?.version || null, document.hidden ? null : S.disc);
    if (!r.same) {
      const first = !S.over, bare = !first && !S.over.ready && r.ready && !S.disc && !r.discussions.some(FILTERS.all); S.over = r; // bare：扫描完才知道没有相关记录
      if (!searching() && !holding()) drawList(true); else listAt = 0;
      if (first || bare && !S.page) showNew(); drawLive();
    }
    if (Date.now() - listAt > 60000 && S.over && !searching() && !holding()) drawList(true); // “几分钟前”要跟着时间走
    // 正在滚动或输入时先不刷新；很长的对话读得慢，按读取用时拉开间隔
    const d = S.over.discussions.find(x => x.id === S.disc), start = Date.now();
    if (start >= nextPull && start - scrolledAt > 500 && !S.typing && !picking && !holding()) {
      const calls = JSON.stringify(d?.live), tree = S.tab === 'agents' && !S.agent && calls !== S.calls; // 架构图上还显示调用次数
      if (S.data && d && (d.rev !== S.rev || tree) && !C.sending) { S.calls = calls; await select(S.disc, null, true); }
      else if (S.data && S.tab === 'agents' && S.agent && S.trace && !S.trace.missing) await refreshTrace();
      nextPull = Date.now() + (Date.now() - start) * 5;
    }
    $('status').textContent = S.over.ready ? '' : t('indexing', { n: Math.round((r.progress ?? 0) * 100) });
  } catch (e) { console.error(e); }
  pollTimer = setTimeout(poll, document.hidden ? 8000 : 900);
}
let saveTimer;
function onScroll() {
  const s = $('scroll'), talk = S.data && (S.tab === 'chat' || S.tab === 'agents' && S.agent);
  $('bottom').hidden = !talk || s.scrollHeight - s.scrollTop - s.clientHeight < 500; $('toTop').hidden = !talk || s.scrollTop < 1500;
  guiding ||= requestAnimationFrame(drawNow); if (S.tab === 'agents' && !S.agent) TREE?.hint(); clearTimeout(saveTimer); saveTimer = setTimeout(remember, 300);
}
function drawAll() {
  $('search').placeholder = t('search'); drawFilters();
  for (const [k, d, name] of [['sideHide', I.bars, 'sideHide'], ['sideShow', I.bars, 'sideShow'], ['panelShow', I.barsR, 'panelShow'], ['arrangeBtn', I.tune, 'arrange'], ['bottom', I.down, 'bottom'], ['toTop', I.up, 'toTop']]) { const b = $(k); b.replaceChildren(icon(d)); b.title = t(name); b.setAttribute('aria-label', t(name)); }
  for (const k of ['sideGrip', 'panelGrip']) { $(k).title = t('gripTip'); $(k).setAttribute('aria-label', t(k)); }
  $('new').replaceChildren(icon(I.pen), t('newChat')); $('rules').replaceChildren(icon(I.book), t('rules'), el('small', '', 'CLAUDE.md')); $('usage').replaceChildren(icon(I.chart), t('usage')); $('settings').replaceChildren(icon(I.gear), t('settings'));
  $('export').replaceChildren(icon(I.save), t('export')); $('export').title = t('exportTip'); $('export').onclick = exportMenu; $('export').onpointerdown = () => { menuWas = !!document.querySelector('.menu.pop'); };
  $('askUp').replaceChildren(icon(I.up), t('askUp')); $('askDown').replaceChildren(t('askDown'), icon(I.down)); $('askUp').title = 'Alt+↑'; $('askDown').title = 'Alt+↓';
  $('toc').replaceChildren(icon(I.list), t('toc')); $('toc').title = t('tocTip'); $('findUp').title = t('findUp'); $('findText').placeholder = t('findHere'); $('findText').setAttribute('aria-label', t('findHere')); $('findDown').title = t('findDown'); $('findClose').title = t('close');
  for (const [k, name] of [['side', 'chats2'], ['list', 'chats2'], ['live', 'running'], ['crumbs', 'agents'], ['search', 'search'], ['outline', 'toc'], ['arrange', 'arrange'], ['findUp', 'findUp'], ['findDown', 'findDown'], ['findClose', 'close']]) $(k).setAttribute('aria-label', t(name));
  S.nodes.clear(); TREE = null; drawArrange(); drawComposer(); if (S.over) searching() ? onSearch() : drawList(); if (S.data) { drawHead(); drawBody(); } else if (S.page) { const page = S.page; S.page = ''; page === 'rules' ? showRules() : showUsage(); } else if (S.over) showNew(); drawPanel();
}
async function start() {
  api = window.pywebview.api; [P, ABOUT] = await Promise.all([call('prefs'), call('about')]); S.brief = P.brief;
  $('new').onclick = () => { showNew(); $('composer').querySelector('textarea').focus(); }; $('rules').onclick = showRules; $('usage').onclick = showUsage; $('settings').onclick = openPrefs;
  $('prefs').onclick = e => { if (e.target === $('prefs')) $('prefs').close(); };
  $('search').oninput = onSearch; $('scroll').onscroll = () => { scrolledAt = Date.now(); onScroll(); }; $('bottom').onclick = toEnd; $('toTop').onclick = () => { settle(null); $('scroll').scrollTop = 0; };
  for (const k of ['wheel', 'pointerdown', 'keydown']) window.addEventListener(k, () => settle(null), { passive: true, capture: true });
  window.addEventListener('pointerdown', () => { pressed = Date.now(); }, { capture: true }); for (const k of ['pointerup', 'pointercancel', 'blur']) window.addEventListener(k, () => { pressed = 0; }, { capture: true });
  window.addEventListener('pointermove', e => { if (!e.buttons) pressed = 0; }, { capture: true, passive: true });
  setGuide(); setGrip('side'); setGrip('panel'); $('sideHide').onclick = () => showSide(false); $('sideShow').onclick = () => showSide(true); $('panelShow').onclick = showPanel;
  // 弹出的菜单贴着按钮，右边对齐
  $('arrange').onbeforetoggle = e => { if (e.newState !== 'open') return; const r = $('arrangeBtn').getBoundingClientRect(), z = P.font / 100; $('arrange').style.top = r.bottom / z + 'px'; $('arrange').style.maxHeight = (innerHeight - r.bottom) / z - 14 + 'px'; $('arrange').style.left = Math.max(8, r.right / z - 200) + 'px'; };
  let sizing; new ResizeObserver(() => { clearTimeout(sizing); sizing = setTimeout(() => { grow(); onScroll(); showOn(); }, 100); }).observe($('scroll'), { box: 'border-box' }); // 输入框的高度随宽度变化
  $('scroll').tabIndex = -1; $('outline').onbeforetoggle = e => { if (e.newState === 'open') drawToc(); }; $('outline').ontoggle = e => { if (e.newState === 'open') { const b = $('outline').querySelector('.on') || $('outline').firstChild; b?.focus(); b?.scrollIntoView({ block: 'center' }); } }; $('findUp').append(icon(I.up)); $('findDown').append(icon(I.down)); $('findClose').append(icon(I.close));
  $('findUp').onclick = () => findStep(-1); $('findDown').onclick = () => findStep(1); $('findClose').onclick = () => { closeFind(); $('scroll').focus({ preventScroll: true }); };
  let finding; const look = () => { clearTimeout(finding); finding = setTimeout(() => { refind(true); findStep(1); }, 150); };
  $('findText').oninput = e => { if (!e.isComposing) look(); }; $('findText').addEventListener('compositionend', look);
  systemDark.onchange = applyPrefs;
  document.addEventListener('keydown', e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName), inFind = $('finder').contains(e.target); if (e.isComposing) return;
    if (e.key === 'Escape' && !$('prefs').open && !document.querySelector(':popover-open')) { if (inFind || !typing && !$('finder').hidden) $('findClose').onclick(); else if (!typing) hidePanel(); }
    if (e.key === 'F3' || e.key === 'Enter' && e.target === $('findText')) { e.preventDefault(); if (!$('finder').hidden) return findStep(e.shiftKey ? -1 : 1); if (e.key === 'F3') return openFind(); }
    // 焦点在侧栏或按钮上时，翻页键也滚动正文
    if (/^Page(Up|Down)$/.test(e.key) && !typing && !$('prefs').open && !e.target.closest('#scroll,#panel,#outline,#arrange')) { e.preventDefault(); $('scroll').scrollBy(0, (e.key === 'PageDown' ? .9 : -.9) * $('scroll').clientHeight); }
    if (e.altKey && /^Arrow(Up|Down)$/.test(e.key) && !$('asks').hidden) { e.preventDefault(); return askStep(e.key === 'ArrowUp' ? -1 : 1); }
    if (e.altKey && e.key === 'ArrowLeft') { e.preventDefault(); if (!$('crumbs').hidden) goBack(); return; }
    const k = e.ctrlKey && !e.altKey && { f: () => { if (e.shiftKey) { if (!P.aside) showSide(true); $('search').focus(); $('search').select(); } else openFind(); }, n: $('new').onclick, b: () => showSide(!P.aside), ',': openPrefs, '=': () => stepFont(1), '+': () => stepFont(1), '-': () => stepFont(-1), '0': () => stepFont(0) }[e.key.toLowerCase()]; // 大写锁定开着时也一样
    if (k) { e.preventDefault(); k(); }
  });
  applyPrefs(); drawAll(); poll(); loadModels();
}
window.pywebview?.api?.overview ? start() : window.addEventListener('pywebviewready', start, { once: true });
