// One document view: layout, page drawing, text layer, overlays, selection handles.
import { call, el, svg, fail } from './core.js';
const GAP = 14, CSS_PT = 96 / 72;

export class Pane {
  constructor(app) {
    this.app = app; this.doc = null; this.pages = new Map(); this.fit = 'width'; this.zoom = 1; this.cur = 0;
    this.canvas = el('div.canvas'); this.root = el('div.pane', { tabindex: '0', role: 'document' }, this.canvas);
    this.data = new Map();
    this.root.addEventListener('scroll', () => { this.track(); this.paint(); this.app.synced(this); }, { passive: true });
    this.root.addEventListener('wheel', e => { if (e.ctrlKey) { e.preventDefault(); this.zoomTo(this.zoom * Math.exp(-e.deltaY / 400), e.clientX, e.clientY); } else if (app.mode() === 'single') this.wheelPage(e); }, { passive: false });
    this.root.addEventListener('pointerdown', () => app.activate(this), true);
    new ResizeObserver(() => { if (this.doc) this.layout(true); }).observe(this.root);
  }
  get px() { return this.zoom * CSS_PT; }
  setDoc(doc) {
    if (this.doc) this.remember();
    this.doc = doc; this.sel = null; this.pages.forEach(p => p.el.remove()); this.pages.clear();
    if (!doc) return;
    const v = doc.view || {};
    this.fit = v.fit ?? 'width'; this.zoom = v.zoom || 1; this.cur = Math.min(v.page || 0, doc.st.pages.length - 1);
    this.root.classList.toggle('nocopy', !doc.st.allow.copy);
    this.layout(false); this.goTo(this.cur, v.off || 0);
  }
  remember() { if (this.doc) this.doc.view = { fit: this.fit, zoom: this.zoom, page: this.cur, off: this.offset() }; }
  offset() { const b = this.box?.[this.cur]; return b ? Math.max(0, (this.root.scrollTop - b.y) / this.px) : 0; }

  /** Recompute positions. keep=true holds the reading position. */
  layout(keep) {
    if (!this.root.clientWidth) return;                              // hidden behind the Organize view
    const pp = this.doc.st.pages, mode = this.app.mode(), two = mode === 'two';
    if (this.cur >= pp.length) this.cur = pp.length - 1;
    const off = keep ? this.offset() : 0, W = this.root.clientWidth - 2 * GAP, H = this.root.clientHeight - 2 * GAP;
    const at = two ? this.cur - this.cur % 2 : this.cur;
    if (this.fit !== 'none') {
      const s = pp[at], n = two ? pp[at + 1] : null, w = s[0] + (n ? n[0] : 0), h = Math.max(s[1], n ? n[1] : 0);
      const f = this.fit === 'width' ? (W - (n ? GAP : 0)) / w : Math.min((W - (n ? GAP : 0)) / w, H / h);
      this.zoom = Math.max(.05, f / CSS_PT);
    }
    const k = this.px, step = two ? 2 : 1; this.box = [];
    let y = GAP, wide = 0; const rows = [];
    for (let i = mode === 'single' ? this.cur : 0; i < pp.length; i += step) {
      const g = pp.slice(i, i + step), w = g.reduce((a, p) => a + p[0] * k, 0) + (g.length - 1) * GAP, h = Math.max(...g.map(p => p[1])) * k;
      rows.push([i, g, w, h, y]); wide = Math.max(wide, w); y += h + GAP;
      if (mode === 'single') break;
    }
    const cw = Math.max(wide + 2 * GAP, this.root.clientWidth);
    for (const [i, g, w, h, y0] of rows) { let x = (cw - w) / 2; g.forEach((p, j) => { this.box[i + j] = { x, y: y0 + (h - p[1] * k) / 2, w: p[0] * k, h: p[1] * k }; x += p[0] * k + GAP; }); }
    const tall = Math.max(y, this.root.clientHeight);
    if (mode === 'single' || rows.length === 1) { const d = Math.max(0, (this.root.clientHeight - y) / 2); this.box.forEach(b => b.y += d); }
    this.canvas.style.width = cw + 'px'; this.canvas.style.height = tall + 'px';
    if (keep && this.box[this.cur]) this.root.scrollTop = this.box[this.cur].y + off * k;
    this.paint(); this.app.viewChanged(this);
  }
  zoomTo(z, cx, cy) {
    if (!this.doc) return;
    z = Math.max(.1, Math.min(16, z));
    const r = this.root.getBoundingClientRect(); cx ??= r.left + r.width / 2; cy ??= r.top + r.height / 2;
    const hit = this.pageAt(cx, cy, true);
    this.fit = 'none'; this.zoom = z; this.layout(false);
    if (hit) { const b = this.box[hit.i]; if (b) { this.root.scrollLeft = b.x + hit.x * this.px - (cx - r.left); this.root.scrollTop = b.y + hit.y * this.px - (cy - r.top); } }
  }
  setFit(f) { this.fit = f; this.layout(true); }
  goTo(i, off = 0) {
    if (!this.doc) return;
    i = Math.max(0, Math.min(this.doc.st.pages.length - 1, i));
    if (this.app.mode() === 'single') { this.cur = i; this.layout(false); }
    const b = this.box[i]; if (!b) return;
    this.root.scrollTop = off ? b.y + off * this.px - 20 : b.y - GAP; this.cur = i; this.paint(); this.app.viewChanged(this);
  }
  reveal(i, r) { this.goTo(i); const b = this.box[i], y = b.y + r[1] * this.px; this.root.scrollTop = y - this.root.clientHeight / 3; this.root.scrollLeft = b.x + r[0] * this.px - this.root.clientWidth / 3; }
  wheelPage(e) {
    const r = this.root, end = e.deltaY > 0 ? r.scrollTop + r.clientHeight >= r.scrollHeight - 2 : r.scrollTop <= 1;
    if (!end || Date.now() - (this.lw || 0) < 220) return;
    const n = this.cur + Math.sign(e.deltaY); if (n < 0 || n >= this.doc.st.pages.length) return;
    this.lw = Date.now(); this.goTo(n); if (e.deltaY < 0) r.scrollTop = r.scrollHeight;
  }
  track() {
    if (!this.doc || this.app.mode() === 'single') return;
    const mid = this.root.scrollTop + this.root.clientHeight * .35, n = this.box.length;
    let lo = 0, hi = n - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (this.box[m].y + this.box[m].h < mid) lo = m + 1; else hi = m; }
    if (this.app.mode() === 'two') lo -= lo % 2;
    if (lo !== this.cur) { this.cur = lo; this.app.viewChanged(this); }
  }
  visible() {
    const t = this.root.scrollTop - 500, b = this.root.scrollTop + this.root.clientHeight + 700, out = [];
    let lo = 0, hi = this.box.length - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (!this.box[m] || this.box[m].y + this.box[m].h < t) lo = m + 1; else hi = m; }
    for (let i = Math.max(0, lo - 1); i < this.box.length; i++) { const x = this.box[i]; if (!x) continue; if (x.y > b) break; if (x.y + x.h >= t) out.push(i); }
    return out;
  }
  paint() {
    if (!this.doc || !this.box) return;
    const vis = new Set(this.visible());
    for (const [i, p] of this.pages) if (!vis.has(i) && !p.el.querySelector('.ed')) { p.el.remove(); this.pages.delete(i); }
    for (const i of vis) {
      let p = this.pages.get(i);
      if (!p) {
        p = { i, el: el('div.page', { 'aria-label': 'Page ' + (i + 1) }), txt: el('div.txt'), ov: svg('svg', { class: 'ov' }) };
        p.el.append(p.txt, p.ov); p.el.dataset.i = i; this.canvas.append(p.el); this.pages.set(i, p);
      }
      const b = this.box[i]; Object.assign(p.el.style, { left: b.x + 'px', top: b.y + 'px', width: b.w + 'px', height: b.h + 'px' });
      const [w, h, ver] = this.doc.st.pages[i];
      p.ov.setAttribute('viewBox', `0 0 ${w} ${h}`);
      const s = Math.min(this.px * devicePixelRatio, 12), key = `${this.doc.id}/${ver}/${i}?s=${s.toFixed(3)}`;
      if (p.key !== key) { p.key = key; clearTimeout(p.tm); p.tm = setTimeout(() => this.image(p, key), p.img ? 90 : 0); }
      if (p.ver !== ver || p.tz !== this.px) this.fill(p, ver);
      this.overlay(p);
    }
  }
  image(p, key) {
    const im = new Image(); im.alt = '';
    im.onload = () => { if (p.key !== key) return; p.img?.remove(); p.img = im; p.el.prepend(im); };
    im.onerror = () => { if (p.key === key && (p.tries = (p.tries || 0) + 1) < 4) setTimeout(() => this.image(p, key), 250); };
    im.src = '/page/' + key;
  }
  /** Text, links and annotations for one page, cached per page version. */
  info(i) {
    const ver = this.doc.st.pages[i][2], k = this.doc.id + ver + '/' + i;
    if (!this.data.has(k)) {
      const id = this.doc.id;
      const d = { text: call('text', { id, page: i }), annots: call('annots', { id, page: i }), links: call('links', { id, page: i }) };
      Object.values(d).forEach(p => p.catch(() => this.data.delete(k)));
      this.data.set(k, d); if (this.data.size > 80) this.data.delete(this.data.keys().next().value);
    }
    return this.data.get(k);
  }
  async fill(p, ver) {
    p.ver = ver; p.tz = this.px; const k = this.px;
    try {
      const inf = this.info(p.i), [t, a, l] = await Promise.all([inf.text, inf.annots, inf.links]);
      if (p.ver !== ver || p.tz !== k) return;
      p.annots = a; p.links = l;
      const spans = t.runs.map(r => {
        const h = r.r[3] - r.r[1], s = el('span', { textContent: r.t + (r.e ? '\n' : ' '), dir: 'auto', style: `left:${r.r[0] * k}px;top:${r.r[1] * k}px;font-size:${h * k * .84}px;line-height:${h * k}px` });
        s._w = (r.r[2] - r.r[0]) * k; return s;
      });
      p.txt.replaceChildren(...spans);
      const w = spans.map(s => { const g = document.createRange(); g.setStart(s.firstChild, 0); g.setEnd(s.firstChild, s.firstChild.length - 1); return g.getBoundingClientRect().width; });
      spans.forEach((s, i) => { if (w[i] > 0) s.style.transform = `scaleX(${s._w / w[i]})`; });
      this.overlay(p);
    } catch { /* page changed while loading; the next paint asks again */ }
  }
  pageAt(cx, cy, near) {
    let best = null, bd = 1e9;
    for (const p of this.pages.values()) {
      const r = p.el.getBoundingClientRect(), dx = Math.max(r.left - cx, 0, cx - r.right), dy = Math.max(r.top - cy, 0, cy - r.bottom), d = Math.hypot(dx, dy);
      if (d < bd) { bd = d; best = { i: p.i, p, x: (cx - r.left) / this.px, y: (cy - r.top) / this.px }; }
    }
    return near || bd === 0 ? best : null;
  }
  overlay(p) {
    const o = p.ov, add = (t, a) => { const e = svg(t, a); o.append(e); return e; }, k = 1 / this.px;
    const rc = (r, cls) => add('rect', { x: r[0], y: r[1], width: Math.max(0, r[2] - r[0]), height: Math.max(0, r[3] - r[1]), class: cls, 'vector-effect': 'non-scaling-stroke' });
    o.replaceChildren();
    (p.links || []).forEach(l => { const e = rc(l.rect, 'lnk'); e.append(svg('title')); e.firstChild.textContent = l.uri || 'Go to page ' + (l.page + 1); e.addEventListener('click', () => l.uri ? this.app.link(l.uri) : this.goTo(l.page)); });
    const s = this.doc.search; s?.hits.forEach((h, n) => { if (h.page === p.i) h.rects.forEach(r => rc(r, 'hit' + (n === s.cur ? ' cur' : ''))); });
    this.doc.diff?.[this.doc.diffSide]?.get(p.i)?.forEach(([r, c]) => rc(r, c));
    (this.doc.redact?.[p.i] || []).forEach((r, n) => { const e = rc(r, 'red live'); e.style.cursor = 'pointer'; e.addEventListener('pointerdown', ev => { if (this.app.tool === 'redact' && ev.altKey) return; ev.stopPropagation(); this.doc.redact[p.i].splice(n, 1); this.overlay(p); this.app.props(); }); e.append(svg('title')); e.firstChild.textContent = 'Marked for redaction. Click to unmark.'; });
    if (this.app.tool === 'text' && !this.app.editing) this.blocks(p, rc);
    if (this.sel?.page === p.i) {
      const r = this.sel.rect; rc(r, 'sel');
      if (this.sel.resize) for (const [hx, hy, c] of [[0, 0, 'nwse'], [.5, 0, 'ns'], [1, 0, 'nesw'], [1, .5, 'ew'], [1, 1, 'nwse'], [.5, 1, 'ns'], [0, 1, 'nesw'], [0, .5, 'ew']]) {
        const e = add('rect', { x: r[0] + (r[2] - r[0]) * hx - 4 * k, y: r[1] + (r[3] - r[1]) * hy - 4 * k, width: 8 * k, height: 8 * k, class: 'h live', 'vector-effect': 'non-scaling-stroke' });
        e.style.cursor = c + '-resize'; e._h = [hx, hy];
      }
    }
    this.app.drawPreview?.(p, o, k);
  }
  async blocks(p, rc) {
    const ver = p.ver + this.app.blockMode;
    if (p.bver !== ver) { p.bver = ver; p.blocks = null; try { p.blocks = await call('text_blocks', { id: this.doc.id, page: p.i, mode: this.app.blockMode }); } catch (e) { return fail(e); } if (p.bver === ver) this.overlay(p); return; }
    (p.blocks || []).forEach(b => { const e = rc([b.rect[0] - 1, b.rect[1], b.rect[2] + 1, b.rect[3]], 'blk'); e._block = b; });
  }
  refresh() { this.pages.forEach(p => this.overlay(p)); }
}
