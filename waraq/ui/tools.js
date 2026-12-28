// Pointer tools: what happens when you press, drag and release on a page.
import { call, el, svg, fail, toast, input, field, dialog, menu } from './core.js';

export const TOOLS = {
  select: { cat: 'select' }, hand: { cat: 'hand' }, text: { cat: 'text' }, highlight: { cat: 'mark', p: { color: '#ffd400', opacity: 1 } },
  underline: { cat: 'mark', p: { color: '#d62828', opacity: 1 } }, strikeout: { cat: 'mark', p: { color: '#d62828', opacity: 1 } },
  pen: { cat: 'draw', p: { color: '#1d4ed8', width: 2, opacity: 1 } }, marker: { cat: 'draw', p: { color: '#7ed957', width: 14, opacity: .6 } },
  eraser: { cat: 'eraser', p: { size: 8 } }, rect: { cat: 'draw', p: { color: '#d62828', width: 2, opacity: 1, fill: null } }, ellipse: { cat: 'draw', p: { color: '#d62828', width: 2, opacity: 1, fill: null } },
  line: { cat: 'draw', p: { color: '#d62828', width: 2, opacity: 1 } }, arrow: { cat: 'draw', p: { color: '#d62828', width: 2, opacity: 1 } },
  note: { cat: 'draw', p: { color: '#ffd400' } }, textbox: { cat: 'draw', p: { fill: null, border: null, width: 1, style: { size: 14, color: '#111111' } } },
  callout: { cat: 'draw', p: { fill: '#ffffff', border: '#d62828', width: 1.5, style: { size: 12, color: '#111111' } } },
  image: { cat: 'draw' }, stamp: { cat: 'draw' }, redact: { cat: 'draw' }, crop: { cat: 'draw' },
};
const nr = (a, b) => [Math.min(a.x, b.x), Math.min(a.y, b.y), Math.max(a.x, b.x), Math.max(a.y, b.y)];
const inside = (r, x, y, m = 0) => x >= r[0] - m && x <= r[2] + m && y >= r[1] - m && y <= r[3] + m;

export function install(app) {
  let drag = null;
  app.drawPreview = (p, o, k) => {
    for (const g of p.ghosts || []) o.append(shape(g));
    if (drag?.ghost && drag.page === p.i) o.append(shape(drag.ghost));
    if (drag?.tool === 'eraser' && drag.page === p.i) o.append(svg('circle', { cx: drag.at.x, cy: drag.at.y, r: app.opt('eraser').size, fill: '#8883', stroke: '#666', 'vector-effect': 'non-scaling-stroke' }));
  };
  function shape(g) {
    const s = { fill: g.fill || 'none', stroke: g.color, 'stroke-width': g.width, opacity: g.opacity ?? 1 };
    if (g.kind === 'ink') return svg('path', { ...s, fill: 'none', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', d: 'M' + g.pts.map(p => p.join(' ')).join('L') });
    if (g.kind === 'ellipse') { const [a, b, c, d] = g.rect; return svg('ellipse', { ...s, cx: (a + c) / 2, cy: (b + d) / 2, rx: (c - a) / 2, ry: (d - b) / 2 }); }
    if (g.kind === 'line') return svg('line', { ...s, x1: g.a[0], y1: g.a[1], x2: g.b[0], y2: g.b[1], 'stroke-linecap': 'round' });
    const [a, b, c, d] = g.rect; return svg('rect', { ...s, x: a, y: b, width: c - a, height: d - b, ...(g.dash ? { 'stroke-dasharray': '4 3' } : {}) });
  }
  const ghost = (pane, i, g) => { const p = pane.pages.get(i); if (p) { (p.ghosts ||= []).push(g); pane.overlay(p); } };

  app.bindPane = pane => {
    const root = pane.root;
    root.addEventListener('pointerdown', e => {
      if (!pane.doc || e.button > 1 || e.target.closest('.ed')) return;
      const r = root.getBoundingClientRect();
      if (e.clientX > r.left + root.clientWidth || e.clientY > r.top + root.clientHeight) return;     // scrollbar
      const tool = app.tool, h = pane.pageAt(e.clientX, e.clientY);
      if (tool === 'hand' || e.button === 1) { drag = { tool: 'hand', x: e.clientX, y: e.clientY, l: root.scrollLeft, t: root.scrollTop }; root.classList.add('drag'); root.setPointerCapture(e.pointerId); e.preventDefault(); return; }
      if (app.editing) { app.editing.commit(); if (tool !== 'text') return; }
      if (e.target._h && pane.sel) { drag = { tool: 'resize', h: e.target._h, page: pane.sel.page, r0: pane.sel.rect, from: h || pane.pageAt(e.clientX, e.clientY, true) }; root.setPointerCapture(e.pointerId); e.preventDefault(); return; }
      if (!h) { app.pick(pane, null); return; }
      const p = h.p;
      if (tool === 'select') return pickAnnot(e, p, h);
      if (TOOLS[tool].cat === 'mark') { app.pick(pane, null); return; }
      e.preventDefault(); root.focus({ preventScroll: true });
      if (tool === 'text') { const b = e.target._block; return b ? editBlock(pane, p, b) : newText(pane, p, h); }
      if (tool === 'image') return pickImage(e, p, h);
      root.setPointerCapture(e.pointerId);
      drag = { tool, page: h.i, a: h, at: h, pts: [[h.x, h.y]] };
      if (tool === 'note') { drag = null; return newNote(h); }
      if (tool === 'stamp') { drag = null; return app.placeStamp(h); }
      move(e);
    });
    async function pickAnnot(e, p, h) {
      if (e.target.closest('.lnk')) return;
      const m = 4 / pane.px, a = [...(p.annots || [])].reverse().find(a => inside(a.rect, h.x, h.y, m) && !(['highlight', 'underline', 'strikeout'].includes(a.kind) && e.detail < 2 && !e.altKey && false));
      const mark = a && ['highlight', 'underline', 'strikeout'].includes(a.kind);
      if (!a) return app.pick(pane, null);
      app.pick(pane, { kind: 'annot', page: p.i, a, rect: a.rect, resize: !mark && a.kind !== 'note' });
      if (mark) return;                                             // text under it stays selectable
      e.preventDefault();
      drag = { tool: 'move', page: p.i, r0: a.rect, from: h }; root.setPointerCapture(e.pointerId);
    }
    async function pickImage(e, p, h) {
      root.setPointerCapture(e.pointerId);
      const list = await app.images(pane, p.i), im = [...list].reverse().find(i => inside(i.rect, h.x, h.y));
      app.pick(pane, im ? { kind: 'image', page: p.i, a: im, rect: im.rect, resize: true } : null);
      if (im && e.buttons !== 0 && root.hasPointerCapture(e.pointerId)) drag = { tool: 'move', page: p.i, r0: im.rect, from: h };
      if (!im) toast('No picture here. Use Insert picture to add one.');
    }
    function newNote(h) {
      const t = el('textarea', { rows: 5, dir: 'auto' });
      dialog('Add comment', field('Comment', t), [{ label: 'Cancel' }, { label: 'Add', main: true, run: () => app.annot(pane, h.i, [{ kind: 'note', rect: [h.x, h.y], contents: t.value, ...app.opt('note') }]) }]);
    }
    const local = e => { const p = pane.pages.get(drag.page); if (!p) return drag.at; const r = p.el.getBoundingClientRect(), s = pane.doc.st.pages[drag.page]; return { x: Math.max(0, Math.min(s[0], (e.clientX - r.left) / pane.px)), y: Math.max(0, Math.min(s[1], (e.clientY - r.top) / pane.px)) }; };
    function move(e) {
      if (!drag) return;
      if (drag.tool === 'hand') { root.scrollLeft = drag.l - e.clientX + drag.x; root.scrollTop = drag.t - e.clientY + drag.y; return; }
      const p = pane.pages.get(drag.page); if (!p) return;
      const t = drag.tool, o = app.opt(t);
      if (t === 'pen' || t === 'marker' || t === 'eraser') for (const c of e.getCoalescedEvents?.() || [e]) { const q = local(c), l = drag.pts.at(-1); if (Math.hypot(q.x - l[0], q.y - l[1]) > .7) drag.pts.push([+q.x.toFixed(2), +q.y.toFixed(2)]); }
      const q = drag.at = local(e);
      if (t === 'pen' || t === 'marker') drag.ghost = { kind: 'ink', pts: drag.pts, ...o };
      else if (t === 'rect' || t === 'ellipse') { let r = nr(drag.a, q); if (e.shiftKey) { const s = Math.max(r[2] - r[0], r[3] - r[1]); r = [q.x < drag.a.x ? drag.a.x - s : drag.a.x, q.y < drag.a.y ? drag.a.y - s : drag.a.y]; r.push(r[0] + s, r[1] + s); } drag.ghost = { kind: t, rect: r, ...o }; }
      else if (t === 'line' || t === 'arrow' || t === 'callout') { let b = [q.x, q.y]; if (e.shiftKey) { const an = Math.round(Math.atan2(q.y - drag.a.y, q.x - drag.a.x) / (Math.PI / 4)) * Math.PI / 4, l = Math.hypot(q.x - drag.a.x, q.y - drag.a.y); b = [drag.a.x + l * Math.cos(an), drag.a.y + l * Math.sin(an)]; } drag.ghost = { kind: 'line', a: [drag.a.x, drag.a.y], b, color: o.color || o.border || '#d62828', width: o.width }; }
      else if (['textbox', 'redact', 'crop'].includes(t)) drag.ghost = { kind: 'rect', rect: nr(drag.a, q), color: t === 'redact' ? '#b3261e' : '#0b6b74', width: 1 / pane.px * 1.5, dash: t !== 'redact', fill: t === 'redact' ? '#b3261e33' : null };
      else if (t === 'move' && pane.sel) { const dx = q.x - drag.from.x, dy = q.y - drag.from.y; if (Math.hypot(dx, dy) * pane.px > 3) drag.moved = true; if (drag.moved) pane.sel.rect = [drag.r0[0] + dx, drag.r0[1] + dy, drag.r0[2] + dx, drag.r0[3] + dy]; }
      else if (t === 'resize' && pane.sel) {
        const r = [...drag.r0], [hx, hy] = drag.h, dx = q.x - drag.from.x, dy = q.y - drag.from.y; drag.moved = true;
        if (hx === 0) r[0] = Math.min(r[0] + dx, r[2] - 4); if (hx === 1) r[2] = Math.max(r[2] + dx, r[0] + 4);
        if (hy === 0) r[1] = Math.min(r[1] + dy, r[3] - 4); if (hy === 1) r[3] = Math.max(r[3] + dy, r[1] + 4);
        if (hx !== .5 && hy !== .5 && (pane.sel.kind === 'image' || pane.sel.a.kind === 'stamp') !== e.shiftKey) { const f = (drag.r0[2] - drag.r0[0]) / (drag.r0[3] - drag.r0[1]), h2 = (r[2] - r[0]) / f; if (hy === 0) r[1] = r[3] - h2; else r[3] = r[1] + h2; }
        pane.sel.rect = r;
      }
      pane.overlay(p);
    }
    root.addEventListener('pointermove', e => {
      if (drag) return move(e);
      if (app.tool === 'eraser' && pane.doc) { const h = pane.pageAt(e.clientX, e.clientY); pane.refresh(); if (h) h.p.ov.append(svg('circle', { cx: h.x, cy: h.y, r: app.opt('eraser').size, fill: '#8882', stroke: '#666', 'vector-effect': 'non-scaling-stroke' })); }
    });
    root.addEventListener('pointercancel', () => { drag = null; pane.refresh(); });
    root.addEventListener('pointerup', async e => {
      const d = drag; drag = null; root.classList.remove('drag');
      if (!d) { if (TOOLS[app.tool].cat === 'mark') app.markSelection(app.tool); return; }
      if (d.tool === 'hand') return;
      const i = d.page, o = app.opt(d.tool), q = d.at, r = d.a ? nr(d.a, q) : null, big = r && Math.hypot(r[2] - r[0], r[3] - r[1]) * pane.px > 5;
      if (d.ghost && ['pen', 'marker', 'rect', 'ellipse', 'line', 'arrow'].includes(d.tool) && (big || d.tool === 'pen')) ghost(pane, i, d.ghost);
      pane.refresh();
      const add = s => app.annot(pane, i, [s]);
      try {
        if (d.tool === 'pen' || d.tool === 'marker') { if (d.pts.length > 1 || d.tool === 'pen') await add({ kind: 'ink', strokes: [d.pts], marker: d.tool === 'marker', ...o }); }
        else if (d.tool === 'eraser') await app.edit(() => call('erase', { id: pane.doc.id, page: i, trail: d.pts, radius: o.size }));
        else if (d.tool === 'rect' || d.tool === 'ellipse') { if (big) await add({ kind: d.tool, ...o, rect: d.ghost.rect }); }
        else if (d.tool === 'line' || d.tool === 'arrow') { if (big) await add({ kind: d.tool, ...o, points: [d.ghost.a, d.ghost.b] }); }
        else if (d.tool === 'redact') { if (big) { ((pane.doc.redact ||= {})[i] ||= []).push(r); pane.refresh(); app.props(); } }
        else if (d.tool === 'crop') { if (big && app.cropping) { const c = app.cropping; app.cropping = null; app.setTool('image'); await app.edit(() => call('image_edit', { id: pane.doc.id, page: c.page, index: c.index, action: 'crop', rect: r })); } }
        else if (d.tool === 'textbox') boxEditor(pane, i, big ? r : [d.a.x, d.a.y, d.a.x + 180, d.a.y + 30], null);
        else if (d.tool === 'callout') boxEditor(pane, i, [q.x, q.y, q.x + 150, q.y + 30], big ? [d.a.x, d.a.y] : [Math.max(0, q.x - 60), q.y + 60]);
        else if ((d.tool === 'move' || d.tool === 'resize') && d.moved && pane.sel) {
          const s = pane.sel, n = s.rect;
          if (s.kind === 'annot') await app.edit(() => call('annot_update', { id: pane.doc.id, page: i, index: s.a.index, nm: s.a.nm, changes: { rect: n } }), { keep: s });
          else { const a = d.r0, sx = (n[2] - n[0]) / (a[2] - a[0]), sy = (n[3] - n[1]) / (a[3] - a[1]); await app.edit(() => call('image_edit', { id: pane.doc.id, page: i, index: s.a.index, action: 'transform', matrix: [sx, 0, 0, sy, n[0] - a[0] * sx, n[1] - a[1] * sy] }), { keep: s }); }
        }
      } catch (err) { fail(err); const p = pane.pages.get(i); if (p) p.ghosts = []; pane.refresh(); }
    });
    root.addEventListener('dblclick', e => {
      const s = pane.sel; if (app.tool !== 'select' || s?.kind !== 'annot') return;
      if (s.a.kind === 'text') boxEditor(pane, s.page, s.a.rect, s.a.callout, s.a); else app.editComment(pane, s);
    });
    root.addEventListener('contextmenu', e => {
      if (!pane.doc) return; e.preventDefault();
      const t = getSelection().toString().trim(), s = pane.sel, c = app.cmd, items = [];
      if (t) items.push(c.copy, c.markHighlight, c.markUnderline, c.markStrikeout, c.redactSel, '-');
      if (s) items.push({ label: 'Delete', key: 'Del', run: () => app.deleteSel() }, ...(s.kind === 'annot' ? [{ label: 'Edit comment…', run: () => app.editComment(pane, s) }] : []), '-');
      items.push(c.undo, c.redo, '-', c.rotateRight, c.fitWidth, c.fitPage, '-', c.properties);
      menu(items.map(i => i === '-' ? i : app.item(i)), e.clientX, e.clientY);
    });
  };

  // ---- typing on the page
  function inline(pane, i, { x, y, w, h, text, style, onCommit, drag: canDrag = true, wrap }) {
    const p = pane.pages.get(i), k = pane.px; if (!p) return;
    const ta = el('textarea', { value: text, dir: 'auto', spellcheck: false, wrap: wrap ? 'soft' : 'off', 'aria-label': 'Text' });
    const grip = el('div.grip', { textContent: 'Drag to move' }), box = el('div.ed', { style: `left:${x * k}px;top:${y * k}px` }, canDrag ? grip : null, ta);
    const ed = { pane, page: i, style, move: [0, 0], ta, initial: text, first: JSON.stringify(style), blockMove: canDrag };
    const paint = () => { ta.style.cssText += `;font:${style.italic ? 'italic ' : ''}${style.bold ? '700 ' : '400 '}${style.size * k}px "${style.font || 'Arial'}",Arial,"Liberation Sans",sans-serif;line-height:1.25;color:${style.color};text-align:${style.align === 'auto' || !style.align ? 'start' : style.align};text-decoration:${[style.underline && 'underline', style.strike && 'line-through'].filter(Boolean).join(' ') || 'none'}`; if ((style.color || '').toLowerCase() === '#ffffff') ta.style.background = '#777'; };
    ta.style.width = Math.max(w * k + 6, 40) + 'px'; ta.style.height = Math.max(h * k + 6, style.size * k * 1.4) + 'px'; paint();
    const grow = () => { if (ta.scrollHeight > ta.clientHeight) ta.style.height = ta.scrollHeight + 4 + 'px'; if (!wrap && ta.scrollWidth > ta.clientWidth) ta.style.width = ta.scrollWidth + 12 + 'px'; };
    ta.addEventListener('input', grow);
    grip.addEventListener('pointerdown', e => {
      e.preventDefault(); grip.setPointerCapture(e.pointerId); const sx = e.clientX, sy = e.clientY, m = [...ed.move];
      grip.onpointermove = v => { ed.move = [m[0] + (v.clientX - sx) / k, m[1] + (v.clientY - sy) / k]; box.style.left = (x + ed.move[0]) * k + 'px'; box.style.top = (y + ed.move[1]) * k + 'px'; };
      grip.onpointerup = () => { grip.onpointermove = null; ta.focus(); };
    });
    let w0 = 0;
    ed.restyle = () => { paint(); grow(); }; ed.width = () => ta.offsetWidth / k; ed.resized = () => Math.abs(ta.offsetWidth - w0) > 6;
    ed.end = () => { if (app.editing !== ed) return false; app.editing = null; box.remove(); pane.refresh(); app.props(); return true; };
    ed.commit = async () => { const v = ta.value, W = ed.width(), H = ta.offsetHeight / k, R = ed.resized(); ed.width = () => W; ed.height = () => H; ed.resized = () => R; const dirty = v !== text || JSON.stringify(style) !== ed.first || ed.move[0] || ed.move[1] || (wrap && ed.resized()); if (!ed.end() || !dirty) return; try { await onCommit(v, ed); } catch (e) { fail(e); } };
    ta.addEventListener('keydown', e => { e.stopPropagation(); if (e.key === 'Escape') ed.end(); if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); ed.commit(); } });
    p.el.style.overflow = 'visible'; p.el.append(box); w0 = ta.offsetWidth; app.editing = ed; pane.refresh(); ta.focus({ preventScroll: true }); app.props();
    return ed;
  }
  async function editBlock(pane, p, b) {
    try {
      const st = await call('text_style', { id: pane.doc.id, page: p.i, rect: b.lines[0] });
      if (!st) return;
      if (!st.upright) return toast('Rotated text cannot be edited in place. Rotate the page so the text is upright, or cover it with a text box.', { err: true });
      const multi = b.lines.length > 1, r = b.rect, style = { font: st.font, size: st.size, color: st.color, bold: st.bold, italic: st.italic, underline: false, strike: false, align: 'auto' };
      if (multi && app.blockMode === 'paragraph') style.leading = Math.max(1, Math.min(2.5, (b.lines[1][1] - b.lines[0][1]) / st.size));
      const id = pane.doc.id, ed = inline(pane, p.i, { x: r[0], y: r[1], w: r[2] - r[0], h: r[3] - r[1], text: b.text, style, wrap: multi,
        onCommit: (v, ed) => app.edit(() => call('text_replace', { id, page: p.i, lines: b.lines, text: v, style, x: r[0], baseline: st.baseline, width: multi ? Math.max(ed.resized() ? ed.width() : r[2] - r[0] + 1, 10) : null, move: ed.move })) });
      ed.info = st.exact ? null : `This document uses “${st.font_name.split('+').pop()}”, which is not installed. ${st.font} is used for your changes.`;
      ed.remove = () => { ed.ta.value = ''; ed.commit(); }; app.props();
    } catch (e) { fail(e); }
  }
  function newText(pane, p, h) {
    const style = app.textStyle ||= { size: 12, color: '#111111', bold: false, italic: false, underline: false, strike: false, align: 'auto', font: app.fonts?.default };
    const y = h.y - style.size * .6, id = pane.doc.id;
    inline(pane, p.i, { x: h.x, y, w: 160, h: style.size * 1.3, text: '', style, onCommit: (v, ed) => v.trim() && app.edit(() => call('text_add', { id, page: p.i, text: v, style, x: h.x + ed.move[0], y: y + ed.move[1], width: null })) });
  }
  function boxEditor(pane, i, r, tip, a) {
    const o = app.opt(tip ? 'callout' : 'textbox'), style = { font: app.fonts?.default, bold: false, italic: false, align: 'auto', ...(a?.style || o.style) }, id = pane.doc.id;
    if (a && !a.style) return toast('This text box was made by another program. You can move, resize or delete it.');
    const ed = inline(pane, i, { x: r[0], y: r[1], w: r[2] - r[0], h: r[3] - r[1], text: a?.text || '', style, wrap: true, drag: false, onCommit: (v, ed) => {
      if (a) return app.edit(() => call('annot_update', { id, page: i, index: a.index, nm: a.nm, changes: { text: v, style, rect: [r[0], r[1], r[0] + ed.width(), r[1] + ed.height()] } }));
      if (!v.trim()) return; o.style = { ...style };
      return app.annot(pane, i, [{ kind: 'text', text: v, style, fill: o.fill, border: o.border, width: o.width, callout: tip || undefined, rect: [r[0], r[1], r[0] + ed.width(), r[1] + 10] }]);
    } });
    if (ed) ed.box = o;
  }
}

/** Rectangles covered by the current text selection: Map(page -> rects in points). */
export function selectionRects(pane) {
  const s = getSelection(), out = new Map(); if (!s.rangeCount || s.isCollapsed) return out;
  const rg = s.getRangeAt(0);
  for (const p of pane.pages.values()) {
    if (!rg.intersectsNode(p.txt)) continue;
    const b = p.el.getBoundingClientRect(), rs = [];
    for (const sp of p.txt.children) {
      if (!rg.intersectsNode(sp)) continue;
      const t = sp.firstChild, r = document.createRange(), L = t.length - 1;
      const a = rg.startContainer === t ? Math.min(rg.startOffset, L) : 0, z = rg.endContainer === t ? Math.min(rg.endOffset, L) : L;
      if (rg.endContainer === sp && rg.endOffset === 0) continue;
      if (z <= a) continue; r.setStart(t, a); r.setEnd(t, z);
      for (const q of r.getClientRects()) if (q.width > .5) rs.push([(q.left - b.left) / pane.px, (q.top - b.top) / pane.px, (q.right - b.left) / pane.px, (q.bottom - b.top) / pane.px]);
    }
    if (rs.length) out.set(p.i, rs);
  }
  return out;
}
