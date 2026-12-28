// Side panels: thumbnails, bookmarks, search, attachments, comments, and the properties panel.
import { call, el, icon, fail, toast, base, size, menu, field, input, select, check, swatches, dialog, confirmBox, $ } from './core.js';
import { TOOLS } from './tools.js';

const NAMES = { thumbs: ['Pages', 'thumbs'], bookmarks: ['Bookmarks', 'bookmark'], search: ['Search', 'search'], attach: ['Attachments', 'clip'], comments: ['Comments', 'comments'] };
export function install(app) {
  let which = 'thumbs';
  const btn = (ic, title, run) => el('button.tb', { title, 'aria-label': title, html: icon(ic), onclick: run });
  const rail = $('#rail'), left = $('#left'), head = $('#leftHead'), body = $('#leftBody');
  for (const k in NAMES) rail.append(el('button.tb', { title: NAMES[k][0], 'aria-label': NAMES[k][0], html: icon(NAMES[k][1]), 'data-k': k, onclick: () => (which === k && !left.classList.contains('shut')) ? toggle(false) : app.panel(k) }));
  const toggle = on => { left.classList.toggle('shut', !on); app.save({ left_open: on }); marks(); };
  const marks = () => rail.childNodes.forEach(b => b.classList.toggle('on', b.dataset.k === which && !left.classList.contains('shut')));
  app.panel = k => { which = k || which; toggle(true); app.leftPanel(); if (which === 'search') body.querySelector('input')?.select(); };
  app.togglePanel = () => toggle(left.classList.contains('shut'));
  $('#leftSplit').addEventListener('pointerdown', e => { const s = e.target; s.setPointerCapture(e.pointerId); const w = left.offsetWidth, x = e.clientX; s.onpointermove = v => left.style.width = Math.max(170, Math.min(620, w + v.clientX - x)) + 'px'; s.onpointerup = () => s.onpointermove = null; });

  let shown = '';
  app.leftPanel = (only) => {
    const d = app.doc; marks();
    if (only === 'state' && which === 'search' && shown === which + d?.id) return;
    shown = which + d?.id; head.replaceChildren(el('span.grow', { textContent: NAMES[which][0] }));
    if (!d) return body.replaceChildren(el('div.empty', { textContent: 'Open a document to use this panel.' }));
    const y = body.scrollTop; ({ thumbs, bookmarks, search, attach, comments })[which](d); if (only) body.scrollTop = y;
  };

  // ---- pages
  /** Thumbnail grid with multi-select and drag to reorder. Used in the sidebar and in the Organize view. */
  app.thumbGrid = (d, box) => {
    const sel = d.selPages ||= new Set(), grid = el('div.thumbs', { role: 'listbox', 'aria-multiselectable': 'true', 'aria-label': 'Pages', tabindex: '0' });
    const io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting && !e.target._ok) { const t = e.target, i = t._i, p = d.st.pages[i]; t._ok = 1; const im = el('img', { alt: '', draggable: false, src: `/page/${d.id}/${p[2]}/${i}?s=${(300 / Math.max(p[0], p[1])).toFixed(3)}` }); t.firstChild.replaceChildren(im); } }), { root: box, rootMargin: '400px' });
    let anchor = 0, dragging = null;
    const mark = () => [...grid.children].forEach((t, i) => { t.classList.toggle('on', sel.has(i)); t.classList.toggle('cur', i === app.pane.cur && app.pane.doc === d); t.setAttribute('aria-selected', sel.has(i)); });
    d.st.pages.forEach((p, i) => {
      const t = el('div.th', { role: 'option', draggable: true, 'aria-label': 'Page ' + (i + 1) }, el('div.im'), el('div.n', { textContent: i + 1 })); t._i = i;
      t.addEventListener('click', e => { if (e.shiftKey) { sel.clear(); for (let k = Math.min(anchor, i); k <= Math.max(anchor, i); k++) sel.add(k); } else if (e.ctrlKey || e.metaKey) { sel.has(i) ? sel.delete(i) : sel.add(i); anchor = i; } else { sel.clear(); sel.add(i); anchor = i; if (!app.organizing) app.pane.goTo(i); } mark(); app.syncTools(); });
      t.addEventListener('dblclick', () => { app.organize(false); app.pane.goTo(i); });
      t.addEventListener('contextmenu', e => { e.preventDefault(); if (!sel.has(i)) { sel.clear(); sel.add(i); mark(); } const c = app.cmd; menu([c.rotateLeft, c.rotateRight, c.duplicatePages, c.deletePages, '-', c.insertBlank, c.insertFile, c.replacePages, c.extractPages].map(x => x === '-' ? x : app.item(x)), e.clientX, e.clientY); });
      t.addEventListener('dragstart', e => { if (!sel.has(i)) { sel.clear(); sel.add(i); mark(); } dragging = [...sel].sort((a, b) => a - b); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/x-pages', '1'); });
      t.addEventListener('dragover', e => { if (!dragging) return; e.preventDefault(); const r = t.getBoundingClientRect(), after = e.clientX > r.left + r.width / 2; clear(); t.classList.add(after ? 'after' : 'before'); });
      t.addEventListener('drop', async e => { if (!dragging) return; e.preventDefault(); e.stopPropagation(); const at = i + (t.classList.contains('after') ? 1 : 0), mv = dragging; dragging = null; clear(); const rest = d.st.pages.map((_, k) => k).filter(k => !mv.includes(k)), before = rest.filter(k => k < at); const order = [...before, ...mv, ...rest.filter(k => k >= at)]; if (order.every((v, k) => v === k)) return; sel.clear(); mv.forEach((_, k) => sel.add(before.length + k)); app.edit(() => call('page_op', { id: d.id, op: 'reorder', order }), { keepPages: true }).catch(fail); });
      t.addEventListener('dragend', () => { dragging = null; clear(); });
      grid.append(t); io.observe(t);
    });
    const clear = () => grid.querySelectorAll('.before,.after').forEach(x => x.classList.remove('before', 'after'));
    grid.addEventListener('keydown', e => { if (e.key === 'Delete') { e.stopPropagation(); app.run('deletePages'); } if (e.key === 'a' && e.ctrlKey) { e.preventDefault(); e.stopPropagation(); d.st.pages.forEach((_, i) => sel.add(i)); mark(); } });
    mark(); grid._mark = mark; return grid;
  };
  function thumbs(d) {
    head.append(btn('rotr', 'Rotate selected pages', () => app.run('rotateRight')), btn('trash', 'Delete selected pages', () => app.run('deletePages')), btn('thumbs', 'Organize pages', () => app.organize(true)));
    const g = app.thumbGrid(d, body); body.replaceChildren(g); app.curThumb = g; app.markThumb(true);
  }
  app.markThumb = jump => { if (which !== 'thumbs' || !app.curThumb?.isConnected) return; app.curThumb._mark(); const t = app.curThumb.children[app.pane.cur]; if (!t) return; const r = t.getBoundingClientRect(), b = body.getBoundingClientRect(); if (jump || r.top < b.top || r.bottom > b.bottom) t.scrollIntoView({ block: 'nearest' }); };

  // ---- bookmarks
  async function bookmarks(d) {
    let tree; try { tree = await call('outline', { id: d.id }); } catch (e) { return fail(e); }
    if (app.doc !== d || which !== 'bookmarks') return;
    const save = () => app.edit(() => call('set_outline', { id: d.id, tree })).catch(fail);
    let cur = null;
    const name = async (t, v) => { const i = input(v); return await dialog(t, field('Name', i), [{ label: 'Cancel' }, { label: 'OK', main: true, run: () => i.value.trim() || false }]); };
    head.append(btn('plus', 'Add bookmark for this page', async () => { const s = getSelection().toString().trim().slice(0, 80), n = await name('Add bookmark', s || `Page ${app.pane.cur + 1}`); if (!n) return; const item = { title: n, page: app.pane.cur, top: app.pane.offset(), open: true, kids: [] }; cur ? cur.arr.splice(cur.arr.indexOf(cur.n) + 1, 0, item) : tree.push(item); save(); }));
    const draw = (arr, depth, parent) => arr.flatMap(n => {
      const r = el('div.li', { style: `padding-left:${.3 + depth * .95}rem`, tabindex: '0' }, n.kids.length ? el('button.x', { 'aria-label': 'Expand', textContent: n.open ? '▾' : '▸', onclick: e => { e.stopPropagation(); n.open = !n.open; list(); } }) : el('span', { style: 'width:1.5rem' }), el('div', { textContent: n.title, dir: 'auto' }), n.page != null ? el('small', { textContent: n.page + 1 }) : null);
      r.onclick = () => { cur = { n, arr }; body.querySelectorAll('.li.on').forEach(x => x.classList.remove('on')); r.classList.add('on'); if (n.page != null) app.pane.goTo(n.page, n.top || 0); };
      r.onkeydown = e => { if (e.key === 'Enter') r.click(); };
      r.oncontextmenu = e => {
        e.preventDefault(); const i = arr.indexOf(n);
        menu([{ label: 'Rename…', run: async () => { const v = await name('Rename bookmark', n.title); if (v) { n.title = v; save(); } } }, { label: 'Point to current view', run: () => { n.page = app.pane.cur; n.top = app.pane.offset(); save(); } }, '-',
          { label: 'Move up', disabled: !i, run: () => { arr.splice(i, 1); arr.splice(i - 1, 0, n); save(); } }, { label: 'Move down', disabled: i === arr.length - 1, run: () => { arr.splice(i, 1); arr.splice(i + 1, 0, n); save(); } },
          { label: 'Nest under previous', disabled: !i, run: () => { arr.splice(i, 1); arr[i - 1].kids.push(n); arr[i - 1].open = true; save(); } }, { label: 'Move out one level', disabled: !parent, run: () => { arr.splice(i, 1); parent.arr.splice(parent.arr.indexOf(parent.n) + 1, 0, n); save(); } }, '-', { label: 'Delete', run: () => { arr.splice(i, 1); save(); } }], e.clientX, e.clientY);
      };
      return [r, ...(n.open ? draw(n.kids, depth + 1, { n, arr }) : [])];
    });
    const list = () => body.replaceChildren(...(tree.length ? draw(tree, 0) : [el('div.empty', { textContent: 'No bookmarks yet. Use + to mark the page you are reading.' })]));
    list();
  }

  // ---- search
  let run = 0;
  function search(d) {
    const s = d.search ||= { q: '', hits: [], cur: -1 }, q = el('input', { type: 'search', placeholder: 'Find in document', value: s.q, dir: 'auto', 'aria-label': 'Find' });
    const cs = check('Match case', s.case), wh = check('Whole words', s.whole), info = el('div.note', { role: 'status' }), list = el('div');
    const go = async () => {
      const me = ++run; Object.assign(s, { q: q.value, case: cs.input.checked, whole: wh.input.checked, hits: [], cur: -1 }); list.replaceChildren(); info.textContent = ''; app.panes.forEach(p => p.doc && p.refresh());
      if (!s.q.trim()) return; let at = 0;
      try {
        while (at != null) { const r = await call('search', { id: d.id, query: s.q, start: at, case: s.case, whole: s.whole }); if (me !== run) return; add(r.hits); at = r.next; info.textContent = at != null ? `Searching page ${at + 1} of ${d.st.pages.length}… ${s.hits.length} found` : s.hits.length ? `${s.hits.length} found` : 'No matches. If this is a scan, run OCR first (Convert menu).'; if (s.cur < 0 && s.hits.length) { const n = s.hits.findIndex(h => h.page >= app.pane.cur); jump(n < 0 ? 0 : n, false); } }
      } catch (e) { fail(e); }
    };
    const add = hits => { for (const h of hits) { const n = s.hits.push(h) - 1; if (n < 1000) list.append(row(h, n)); } };
    const row = (h, n) => el('div.li', { onclick: () => jump(n), tabindex: '0', onkeydown: e => { if (e.key === 'Enter') jump(n); } }, el('div', { dir: 'auto' }, el('small', { textContent: 'Page ' + (h.page + 1) }), h.before, el('mark', { textContent: h.hit }), h.after));
    const jump = (n, move = true) => { if (!s.hits.length) return; s.cur = (n + s.hits.length) % s.hits.length; const h = s.hits[s.cur]; list.querySelector('.on')?.classList.remove('on'); const r = list.children[s.cur]; r?.classList.add('on'); r?.scrollIntoView({ block: 'nearest' }); app.pane.reveal(h.page, h.rects[0] || [0, 0]); app.pane.refresh(); };
    app.findStep = k => { if (which !== 'search' || !s.hits.length) return app.panel('search'); jump(s.cur + k); };
    head.append(btn('left', 'Previous match', () => jump(s.cur - 1)), btn('right', 'Next match', () => jump(s.cur + 1)));
    let tm; q.oninput = () => { clearTimeout(tm); tm = setTimeout(go, 300); }; q.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); if (q.value !== s.q) go(); else jump(s.cur + (e.shiftKey ? -1 : 1)); } e.key !== 'F3' && e.key !== 'Escape' && e.stopPropagation(); };
    cs.input.onchange = wh.input.onchange = go;
    body.replaceChildren(q, cs, wh, info, list); const old = s.hits; s.hits = []; add(old); if (old.length) info.textContent = `${old.length} found`;
    if (s.ver && s.ver !== d.st.rev && s.q) go(); s.ver = d.st.rev;
  }
  app.findStep = () => app.panel('search');

  // ---- attachments
  async function attach(d) {
    let l; try { l = await call('attachments', { id: d.id }); } catch (e) { return fail(e); } if (which !== 'attach' || app.doc !== d) return;
    head.append(btn('plus', 'Attach a file', async () => { const f = await call('ask_open', { types: ['any'] }); if (f[0]) app.edit(() => call('attach', { id: d.id, path: f[0] })).catch(fail); }));
    body.replaceChildren(...(l.length ? l.map(a => el('div.li', {}, el('div', { dir: 'auto' }, a.file, el('small', { textContent: size(a.size) })), btn('save', 'Save attachment as…', async () => { const t = await call('ask_save', { name: a.file, type: 'any' }); if (t) call('attachment_save', { id: d.id, name: a.name, target: t }).then(() => toast('Saved ' + base(t))).catch(fail); }), btn('trash', 'Remove', () => app.edit(() => call('detach', { id: d.id, name: a.name })).catch(fail)))) : [el('div.empty', { textContent: 'No files are attached to this document.' })]));
  }
  // ---- comments
  async function comments(d) {
    let l; try { l = await call('all_comments', { id: d.id }); } catch (e) { return fail(e); } if (which !== 'comments' || app.doc !== d) return;
    const nm = { text: 'Text box', note: 'Comment', ink: 'Drawing', strikeout: 'Strikethrough', stamp: 'Picture or signature', rect: 'Rectangle' };
    body.replaceChildren(...(l.length ? l.map(a => el('div.li', { onclick: async () => { app.setTool('select'); app.pane.reveal(a.page, a.rect); const x = (await app.pane.info(a.page).annots).find(b => b.index === a.index); app.pick(app.pane, { kind: 'annot', page: a.page, a: x, rect: x.rect, resize: !['highlight', 'underline', 'strikeout', 'note'].includes(x.kind) }); } }, el('span', { style: `width:.8rem;height:.8rem;border-radius:50%;flex:none;background:${a.color || '#999'}` }), el('div', { dir: 'auto' }, a.contents || el('em', { textContent: 'No comment' }), el('small', { textContent: `${nm[a.kind] || a.kind[0].toUpperCase() + a.kind.slice(1)} · page ${a.page + 1}${a.author ? ' · ' + a.author : ''}` })))) : [el('div.empty', { textContent: 'No comments or markup yet.' })]));
  }

  // ---- properties
  const right = $('#right');
  app.toggleProps = () => { right.classList.toggle('shut'); app.save({ right_open: !right.classList.contains('shut') }); };
  const slider = (label, v, min, max, step, on, fmt = x => x) => { const o = el('span', { textContent: ' ' + fmt(v), style: 'float:right;color:var(--mute);font-weight:400' }); return el('label.f', {}, el('b', {}, label, o), el('input', { type: 'range', min: String(min), max: String(max), step: String(step), value: String(v), oninput: e => o.textContent = ' ' + fmt(+e.target.value), onchange: e => on(+e.target.value) })); };
  const group = (label, x) => el('div.f', { role: 'group', 'aria-label': label }, el('b', { textContent: label }), x);
  const pct = x => Math.round(x * 100) + '%', pts = x => x + ' pt';
  const wide = (label, run, cls = '') => el('button.btn.wide' + cls, { textContent: label, onclick: run });
  function typo(st, on) {
    const t = (k, l, css) => { const b = el('button', { type: 'button', textContent: l, title: { bold: 'Bold', italic: 'Italic', underline: 'Underline', strike: 'Strikethrough' }[k], style: css, class: st[k] ? 'on' : '', onmousedown: e => e.preventDefault(), onclick: () => { st[k] = !st[k]; b.classList.toggle('on', st[k]); on(); } }); return b; };
    return [field('Font', select(app.fonts?.families || [], st.font, { onchange: e => { st.font = e.target.value; on(); } })),
      field('Size', el('input', { type: 'number', min: '1', max: '500', step: '0.5', value: String(st.size), onkeydown: e => e.stopPropagation(), onchange: e => { st.size = +e.target.value || 12; on(); } })),
      group('Style', el('div.tg', {}, t('bold', 'B', 'font-weight:700'), t('italic', 'I', 'font-style:italic'), t('underline', 'U', 'text-decoration:underline'), t('strike', 'S', 'text-decoration:line-through'))),
      field('Alignment', select([['auto', 'Automatic'], ['left', 'Left'], ['center', 'Centre'], ['right', 'Right'], ['justify', 'Justify']], st.align, { onchange: e => { st.align = e.target.value; on(); } })),
      group('Text colour', swatches(st.color, c => { st.color = c; on(); }))];
  }
  app.props = () => {
    const d = app.doc, out = [], h = t => out.push(el('h2', { textContent: t })), ed = app.editing, s = app.pane.sel, t = app.tool, o = app.opt(t);
    if (!d) { h('Properties'); out.push(el('div.empty', { textContent: 'Nothing open.' })); }
    else if (ed) {
      h(ed.remove ? 'Edit text' : 'New text'); if (ed.info) out.push(el('p.note', { textContent: ed.info })); out.push(...typo(ed.style, ed.restyle));
      if (ed.box) out.push(group('Fill', swatches(ed.box.fill, c => { ed.box.fill = c; }, true)), group('Border', swatches(ed.box.border, c => { ed.box.border = c; }, true)));
      out.push(wide('Apply', () => ed.commit(), '.main'), wide('Cancel', () => ed.end())); if (ed.remove) out.push(wide('Delete this text', ed.remove, '.danger')); out.push(el('p.note', { textContent: 'Ctrl+Enter applies, Esc cancels.' }));
    } else if (s?.kind === 'annot') {
      const a = s.a, set = c => app.edit(() => call('annot_update', { id: d.id, page: s.page, index: a.index, nm: a.nm, changes: c }), { keep: { ...s, rect: s.rect } }).catch(fail);
      h({ text: 'Text box', ink: 'Drawing', note: 'Comment', stamp: 'Picture', strikeout: 'Strikethrough' }[a.kind] || a.kind[0].toUpperCase() + a.kind.slice(1));
      if (a.kind === 'text') { if (a.style) { const st = { ...a.style }; out.push(...typo(st, () => set({ style: st })), group('Fill', swatches(a.fill, c => set({ fill: c }), true)), group('Border', swatches(a.border, c => set({ border: c }), true))); } }
      else if (a.kind !== 'stamp') { out.push(group('Colour', swatches(a.color, c => set({ color: c })))); if (['ink', 'rect', 'ellipse', 'line', 'arrow'].includes(a.kind)) out.push(slider('Thickness', a.width, .5, 30, .5, v => set({ width: v }), pts)); if (['rect', 'ellipse'].includes(a.kind)) out.push(group('Fill', swatches(a.fill, c => set({ fill: c }), true))); if (a.kind !== 'note') out.push(slider('Opacity', a.opacity, .1, 1, .05, v => set({ opacity: v }), pct)); }
      if (a.kind !== 'text') { const x = el('textarea', { value: a.contents, dir: 'auto', onkeydown: e => e.stopPropagation(), onchange: () => set({ contents: x.value }) }); out.push(field('Comment', x)); }
      if (a.author) out.push(el('p.note', { textContent: 'By ' + a.author })); out.push(wide('Delete', () => app.deleteSel(), '.danger'));
    } else if (s?.kind === 'image') {
      const e = x => app.edit(() => call('image_edit', { id: d.id, page: s.page, index: s.a.index, ...x })).catch(fail), [x0, y0, x1, y1] = s.rect, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
      const rot = g => { const r = g * Math.PI / 180, c = Math.cos(r), n = Math.sin(r); return e({ action: 'transform', matrix: [c, n, -n, c, cx - c * cx + n * cy, cy - n * cx - c * cy] }); }, ang = el('input', { type: 'number', value: '0', min: '-360', max: '360', onkeydown: k => k.stopPropagation() });
      h('Picture'); out.push(el('p.note', { textContent: `${s.a.width} × ${s.a.height} pixels. Drag to move, use the handles to resize.` }), wide('Rotate left', () => rot(-90)), wide('Rotate right', () => rot(90)), el('div.row', { style: 'margin-top:.6rem' }, ang, el('button.btn', { textContent: 'Rotate by degrees', onclick: () => +ang.value && rot(+ang.value) })),
        wide('Crop…', () => { app.cropping = { page: s.page, index: s.a.index }; app.setTool('crop'); toast('Drag a box over the part of the picture to keep.'); }), wide('Replace…', async () => { const f = await call('ask_open', { types: ['image'] }); if (f[0]) e({ action: 'replace', path: f[0] }); }), wide('Delete', () => app.deleteSel(), '.danger'));
    } else if (t === 'text') {
      h('Text'); out.push(el('p.note', { textContent: 'Click text in the document to change it, or an empty spot to add new text.' }), group('Select text by', el('div.tg', {}, ...['paragraph', 'line'].map(m => el('button', { type: 'button', class: app.blockMode === m ? 'on' : '', textContent: m[0].toUpperCase() + m.slice(1), onclick: () => { app.blockMode = m; app.panes.forEach(p => p.doc && p.refresh()); app.props(); } })))));
      app.textStyle ||= { size: 12, color: '#111111', bold: false, italic: false, underline: false, strike: false, align: 'auto', font: app.fonts?.default }; out.push(el('hr'), el('h2', { textContent: 'New text' }), ...typo(app.textStyle, () => {}));
    } else if (t === 'redact') {
      const n = Object.values(d.redact || {}).reduce((a, b) => a + b.length, 0), lb = input(app.redLabel || '', { onchange: e => app.redLabel = e.target.value, onkeydown: e => e.stopPropagation() });
      h('Redact'); out.push(el('p.note', { textContent: 'Drag over anything to mark it, or search and mark every match. Nothing is removed until you apply.' }), el('p', { textContent: n === 1 ? '1 area marked' : `${n} areas marked` }), field('Label on the boxes (optional)', lb), wide('Mark all search matches', () => { const hs = d.search?.hits || []; if (!hs.length) { toast('Search for a word first, then come back here.'); return app.panel('search'); } hs.forEach(x => ((d.redact ||= {})[x.page] ||= []).push(...x.rects)); app.pane.refresh(); app.props(); }), wide('Clear marks', () => { d.redact = {}; app.pane.refresh(); app.props(); }));
      const b = wide('Apply redactions…', () => app.applyRedactions(lb.value), '.main'); b.disabled = !n; out.push(b);
    } else if (o && TOOLS[t].p) {
      h({ pen: 'Pen', marker: 'Marker', eraser: 'Eraser', textbox: 'Text box', strikeout: 'Strikethrough', note: 'Comment' }[t] || t[0].toUpperCase() + t.slice(1)); const keep = (k, v) => { o[k] = v; };
      if (t === 'eraser') out.push(slider('Size', o.size, 2, 40, 1, v => keep('size', v), pts), el('p.note', { textContent: 'Rubs out parts of drawings and removes other markup it touches. Page content is not affected.' }));
      if (o.color) out.push(group('Colour', swatches(o.color, c => keep('color', c)))); if (o.style) out.push(...typo(o.style, () => {}), group('Border', swatches(o.border, c => keep('border', c), true))); if ('fill' in o) out.push(group('Fill', swatches(o.fill, c => keep('fill', c), true)));
      if (o.width) out.push(slider('Thickness', o.width, .5, t === 'marker' ? 40 : 20, .5, v => keep('width', v), pts)); if (o.opacity) out.push(slider('Opacity', o.opacity, .1, 1, .05, v => keep('opacity', v), pct));
      if (t === 'callout') out.push(el('p.note', { textContent: 'Drag from the thing you are pointing at to where the text should go.' }));
    } else if (t === 'image') { h('Pictures'); out.push(el('p.note', { textContent: 'Click a picture in the document to move, resize, crop, rotate, replace or delete it.' }), wide('Insert picture…', () => app.run('insertImage'), '.main')); }
    else {
      const p = d.st.pages[app.pane.cur]; h('Document'); const mm = v => Math.round(v * 25.4 / 72);
      const line = (a, b) => el('div.f', {}, el('small', { textContent: a }), el('div', { textContent: b, dir: 'auto', style: 'overflow-wrap:anywhere;user-select:text' }));
      out.push(line('File', d.st.name), line('Location', d.st.path || 'Not saved yet'), line('Pages', d.st.pages.length), line('Page size', `${mm(p[0])} × ${mm(p[1])} mm`), line('Working size', size(d.st.size)));
      if (d.st.encrypted) out.push(line('Security', d.st.owner ? 'Password protected' : 'Restricted by its author')); if (d.st.signed) out.push(el('p.note', { textContent: 'This file carries a digital signature. Saving changes will invalidate it.' })); out.push(wide('Properties…', () => app.run('properties')));
    }
    right.replaceChildren(...out);
  };
}
