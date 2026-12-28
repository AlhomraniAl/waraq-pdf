// Application state, commands, menus, toolbar, tabs and start-up.
import { call, el, icon, $, toast, fail, menu, closeMenu, dialog, confirmBox, field, check, input, base, stem, size, task } from './core.js';
import { Pane } from './viewer.js';
import * as tools from './tools.js';
import * as panels from './panels.js';
import * as dialogs from './dialogs.js';

export const app = { docs: [], panes: [], tool: 'select', editing: null, blockMode: 'paragraph', settings: {}, cmd: {} };
const opts = {};
for (const k in tools.TOOLS) if (tools.TOOLS[k].p) opts[k] = structuredClone(tools.TOOLS[k].p);
app.opt = t => opts[t] || {};
app.mode = () => app.settings.page_mode;
Object.defineProperty(app, 'pane', { get: () => app.panes[app.active || 0] });
Object.defineProperty(app, 'doc', { get: () => app.pane?.doc });
let saveT; const pending = {};
app.save = v => { Object.assign(app.settings, v); Object.assign(pending, v); clearTimeout(saveT); saveT = setTimeout(() => { const p = { ...pending }; for (const k in p) delete pending[k]; call('settings', { values: p }).catch(fail); }, 250); };

// ---------------------------------------------------------------- documents
let queue = Promise.resolve();
/** Run one change at a time and show its result. fn returns {state, result}. */
app.edit = (fn, { keep, keepPages } = {}) => {
  const p = queue.then(async () => { const r = await fn(); if (r?.state) { app.apply(r.state, keep, keepPages); } return r; });
  queue = p.catch(() => {}); return p;
};
app.apply = (st, keep, keepPages) => {
  const d = app.docs.find(x => x.id === st.id); if (!d) return;
  const n = d.st.pages.length, moved = n !== st.pages.length || st.pages.every((p, i) => p[2] !== d.st.pages[i][2]); d.st = st;
  if (moved && !keepPages) { d.selPages?.clear(); if (n !== st.pages.length) { d.redact = {}; d.diff = null; } }
  for (const p of app.panes) if (p.doc === d) {
    if (keep && p.sel) { const s = keep; p.info(s.page)[s.kind === 'image' ? 'text' : 'annots'].then(async l => { const list = s.kind === 'image' ? await app.images(p, s.page) : l, a = list.find(x => s.kind === 'annot' && x.nm ? x.nm === s.a.nm : x.index === s.a.index); p.sel = a ? { ...s, a, rect: a.rect } : null; p.refresh(); app.props(); }).catch(() => {}); } else p.sel = null;
    p.root.classList.toggle('nocopy', !st.allow.copy); p.layout(true);
  }
  setTimeout(() => app.panes.forEach(p => p.pages.forEach(x => { if (x.ghosts?.length) { x.ghosts = []; p.overlay(x); } })), 350);
  app.tabs(); app.syncTools(); app.leftPanel('state'); if (app.organizing) app.organize(true); app.props(); app.status();
};
app.annot = (pane, page, specs) => app.edit(() => call('annot_add', { id: pane.doc.id, page, specs }));
app.images = (pane, i) => call('images', { id: pane.doc.id, page: i });
app.pick = (pane, s) => { if (!s && !pane.sel) return; pane.sel = s; pane.refresh(); app.syncTools(); app.props(); };
app.deleteSel = () => { const p = app.pane, s = p.sel; if (!s) return; const id = p.doc.id; return app.edit(() => s.kind === 'annot' ? call('annot_delete', { id, page: s.page, index: s.a.index, nm: s.a.nm }) : call('image_edit', { id, page: s.page, index: s.a.index, action: 'delete' })).catch(fail); };
app.editComment = async (pane, s) => { const t = el('textarea', { rows: 5, dir: 'auto', value: s.a.contents }); await dialog('Comment', field('Comment', t), [{ label: 'Cancel' }, { label: 'Save', main: true, run: () => app.edit(() => call('annot_update', { id: pane.doc.id, page: s.page, index: s.a.index, nm: s.a.nm, changes: { contents: t.value } }), { keep: s }) }]); };
app.markSelection = async kind => { const p = app.pane, m = tools.selectionRects(p); if (!m.size) return; getSelection().removeAllRanges(); try { for (const [i, rects] of m) await app.annot(p, i, [{ kind, rects, ...app.opt(kind) }]); } catch (e) { fail(e); } };
app.link = async uri => { if (await confirmBox('Open this link?', uri, 'Open in browser')) call('open_link', { uri }).catch(fail); };

app.askPassword = async (name, wrong) => { const i = el('input', { type: 'password', autocomplete: 'off' }); return await dialog(`“${name}” is protected`, el('div', {}, field('Password', i), wrong ? el('p.note', { style: 'color:var(--danger)', textContent: 'That password is not correct.' }) : null), [{ label: 'Cancel', value: null }, { label: 'Open', main: true, run: () => i.value || false }]); };
/** Opens with a password prompt when needed. fn(password) performs the call. */
app.withPassword = async (name, fn) => { let pw = null, tried = false; for (;;) { try { return await fn(pw); } catch (e) { if (e.need !== 'password') throw e; pw = await app.askPassword(name, tried); if (!pw) return null; tried = true; } } };
app.open = async (path, { background, view } = {}) => { try { const st = await app.withPassword(base(path), password => call('open', { path, password })); if (st) app.adopt(st, background, view); return st; } catch (e) { fail(e); if (/not found/.test(e.message)) app.save({ recent: app.settings.recent.filter(r => r.path !== path) }); } };
app.adopt = (st, background, view) => {
  let d = app.docs.find(x => x.id === st.id);
  if (!d) { d = { id: st.id, st, view: view || app.settings.views[st.path] }; app.docs.push(d); if (st.path) app.settings.recent = [{ path: st.path, name: st.name }, ...app.settings.recent.filter(r => r.path !== st.path)].slice(0, 30); }
  if (!background) app.show(d); else app.tabs(); app.session();
};
app.show = (d, pane = app.pane) => { app.organize(false); if (app.editing) app.editing.end(); if (pane.doc !== d) pane.setDoc(d); app.refreshAll(); if (d) pane.root.focus({ preventScroll: true }); };
app.refreshAll = () => { $('#center').classList.toggle('split', app.panes.length > 1); app.start(); app.tabs(); app.syncTools(); app.leftPanel(); app.props(); app.status(); };
app.session = () => app.save({ session: app.docs.filter(d => d.st.path).map(d => d.st.path), active: Math.max(0, app.docs.indexOf(app.doc)) });
app.closeDoc = async d => {
  if (!d) return true; if (app.editing) await app.editing.commit(); await queue;
  if (d.st.dirty) { const r = await dialog('Save changes?', el('p', { dir: 'auto', textContent: `“${d.st.name}” has changes that are not saved.` }), [{ label: 'Cancel', value: null }, { label: "Don't save", danger: true, value: 'no' }, { label: 'Save', main: true, value: 'yes' }]); if (!r) return false; if (r === 'yes' && !await app.saveDoc(d)) return false; }
  app.keepView(d); const i = app.docs.indexOf(d); app.docs.splice(i, 1); await call('close', { id: d.id }).catch(fail);
  for (const p of app.panes) if (p.doc === d) p.setDoc(app.docs[Math.min(i, app.docs.length - 1)] || null);
  app.session(); app.refreshAll(); return true;
};
app.keepView = d => { app.panes.forEach(p => p.doc === d && p.remember()); if (d.st.path && d.view) { app.settings.views[d.st.path] = d.view; call('view', { path: d.st.path, view: d.view }).catch(() => {}); } };
app.saveDoc = async (d, as) => {
  try {
    if (app.editing) await app.editing.commit(); await queue; let target = null, overwrite = false;
    if (!as && d.st.path && d.st.needs_overwrite_ok) { const r = await dialog('Replace the original file?', el('p', { dir: 'auto', textContent: `Saving will replace “${d.st.name}”. You can keep the original and save a copy instead.` }), [{ label: 'Cancel', value: null }, { label: 'Save a copy…', value: 'as' }, { label: 'Replace original', main: true, value: 'yes' }]); if (!r) return false; r === 'as' ? as = true : overwrite = true; }
    if (as || !d.st.path) { target = await call('ask_save', { name: d.st.path && as ? stem(d.st.name) + ' copy.pdf' : d.st.name }); if (!target) return false; overwrite = true; }     // the system dialog already asked about replacing
    let r = await call('save', { id: d.id, target, overwrite });
    if (r.conflict) { if (!await confirmBox('The file changed on disk', 'Another program has modified this file since you opened it. Saving will replace that version.', 'Save anyway', true)) return false; r = await call('save', { id: d.id, target, overwrite: true, ignore_disk: true }); }
    app.apply(r.state); app.session(); toast('Saved ' + r.state.name); return true;
  } catch (e) { fail(e); return false; }
};

// ---------------------------------------------------------------- tools
app.setTool = t => { if (app.editing) app.editing.commit(); if (t !== 'crop') app.cropping = null; app.tool = t; app.panes.forEach(p => { p.root.dataset.tool = tools.TOOLS[t].cat; p.sel = null; if (p.doc) p.refresh(); }); app.syncTools(); app.props(); };
const pages = () => { const d = app.doc, s = d.selPages; return s?.size ? [...s].sort((a, b) => a - b) : [app.pane.cur]; };
app.selected = pages;
const pageOp = (op, extra) => { const idx = pages(); return app.edit(() => call('page_op', { id: app.doc.id, op, idx, ...extra }), { keepPages: op === 'rotate' }).catch(fail); };

// ---------------------------------------------------------------- commands
const C = (id, label, ic, run, key = '', o = {}) => app.cmd[id] = { id, label, icon: ic, run, key, needs: 'doc', ...o };
const T = (id, label, ic, key, tool = id) => C(id, label, ic, () => app.setTool(tool), key, { tool });
function commands() {
  const D = dialogs, any = { needs: null }, ed = { needs: 'edit' };
  C('open', 'Open…', 'open', async () => { for (const f of await call('ask_open', { types: ['pdf'], multiple: true })) await app.open(f); }, 'Ctrl+O', { ...any, short: 'Open' });
  C('save', 'Save', 'save', () => app.saveDoc(app.doc), 'Ctrl+S'); C('saveAs', 'Save as…', 'save', () => app.saveDoc(app.doc, true), 'Ctrl+Shift+S');
  C('print', 'Print…', 'print', () => D.print(app), 'Ctrl+P', { needs: 'print' }); C('close', 'Close', 'close', () => app.closeDoc(app.doc), 'Ctrl+W');
  C('favorite', 'Add to or remove from favourites', 'star', () => { const d = app.doc; if (!d.st.path) return toast('Save the document first.'); const f = app.settings.favorites, on = f.some(x => x.path === d.st.path); app.save({ favorites: on ? f.filter(x => x.path !== d.st.path) : [...f, { path: d.st.path, name: d.st.name }] }); toast(on ? 'Removed from favourites' : 'Added to favourites'); });
  C('properties', 'Document properties…', 'more', () => D.properties(app), 'Ctrl+D'); C('compress', 'Reduce file size…', 'zip', () => D.compress(app), '', ed);
  C('repair', 'Repair a damaged PDF…', 'check', () => D.repair(app), '', any); C('batch', 'Batch processing…', 'layers', () => D.batch(app), '', any); C('compare', 'Compare two documents…', 'compare', () => D.compare(app)); C('settings', 'Settings…', 'more', () => D.settings(app), 'Ctrl+,', any);
  C('undo', 'Undo', 'undo', () => app.edit(() => call('go', { id: app.doc.id, by: -1 })).catch(fail), 'Ctrl+Z', { on: () => app.doc?.st.undo }); C('redo', 'Redo', 'redo', () => app.edit(() => call('go', { id: app.doc.id, by: 1 })).catch(fail), 'Ctrl+Y', { on: () => app.doc?.st.redo });
  C('history', 'Undo history…', 'undo', () => { const s = app.doc.st; dialog('Undo history', el('div', {}, s.history.map((l, i) => el('div.li' + (i === s.position ? '.on' : ''), { textContent: l, tabindex: '0', onclick: e => { app.edit(() => call('go', { id: s.id, position: i })).catch(fail); e.target.closest('.back').close(); } })))); });
  C('copy', 'Copy', 'copy', () => app.copy(), 'Ctrl+C', { needs: 'copy' }); C('delete', 'Delete selection', 'trash', () => app.deleteSel(), 'Delete', { on: () => app.pane?.sel });
  C('find', 'Find…', 'search', () => app.panel('search'), 'Ctrl+F'); C('findNext', 'Next match', 'right', () => app.findStep(1), 'F3'); C('findPrev', 'Previous match', 'left', () => app.findStep(-1), 'Shift+F3');
  T('select', 'Select', 'select', 'V'); T('hand', 'Hand', 'hand', 'H'); T('text', 'Edit text', 'text', 'T'); app.cmd.text.needs = 'edit'; app.cmd.text.short = 'Text';
  T('image', 'Edit pictures', 'image', 'I'); app.cmd.image.needs = 'edit';
  C('insertImage', 'Insert picture…', 'image', async () => { const f = await call('ask_open', { types: ['image'] }); if (!f[0]) return; const i = await call('image_info', { path: f[0] }), p = app.doc.st.pages[app.pane.cur], w = Math.min(p[0] * .5, i.width * .75), h = w * i.height / i.width, k = Math.min(1, p[1] * .6 / h), id = app.doc.id, pg = app.pane.cur; app.setTool('image'); app.edit(() => call('image_insert', { id, page: pg, path: f[0], rect: [(p[0] - w * k) / 2, (p[1] - h * k) / 2, (p[0] + w * k) / 2, (p[1] + h * k) / 2] })).then(() => toast('Click the picture to move or resize it.')).catch(fail); }, '', ed);
  for (const [i, l, ic, k] of [['highlight', 'Highlight', 'highlight', 'U'], ['underline', 'Underline', 'underline', ''], ['strikeout', 'Strikethrough', 'strikeout', '']]) { C(i, l, ic, () => { if (getSelection().toString().trim() && !getSelection().isCollapsed) app.markSelection(i); else app.setTool(i); }, k, { tool: i, needs: 'annotate' }); }
  for (const [i, l, ic, k] of [['pen', 'Pen', 'pen', 'P'], ['marker', 'Marker', 'marker', 'M'], ['eraser', 'Eraser', 'eraser', 'E'], ['rect', 'Rectangle', 'rect', 'R'], ['ellipse', 'Ellipse', 'ellipse', 'O'], ['line', 'Line', 'line', 'L'], ['arrow', 'Arrow', 'arrow', 'A'], ['note', 'Comment', 'note', 'N'], ['textbox', 'Text box', 'textbox', 'B'], ['callout', 'Callout', 'callout', 'C']]) { T(i, l, ic, k); app.cmd[i].needs = 'annotate'; } app.cmd.pen.short = 'Draw';
  C('markHighlight', 'Highlight', 'highlight', () => app.markSelection('highlight'), '', { needs: 'annotate' }); C('markUnderline', 'Underline', 'underline', () => app.markSelection('underline'), '', { needs: 'annotate' }); C('markStrikeout', 'Strikethrough', 'strikeout', () => app.markSelection('strikeout'), '', { needs: 'annotate' });
  C('redactSel', 'Mark for redaction', 'redact', () => { for (const [i, r] of tools.selectionRects(app.pane)) ((app.doc.redact ||= {})[i] ||= []).push(...r); getSelection().removeAllRanges(); app.setTool('redact'); }, '', ed);
  C('sign', 'Signature…', 'sign', () => D.signature(app), 'G', { needs: 'annotate' }); C('nameField', 'Insert name', 'text', () => D.stampText(app, 'name'), '', { needs: 'annotate' }); C('dateField', "Insert today's date", 'text', () => D.stampText(app, 'date'), '', { needs: 'annotate' });
  C('flatten', 'Flatten annotations…', 'layers', async () => { if (await confirmBox('Flatten annotations?', 'Comments, drawings, signatures and form fields become part of the page and can no longer be edited separately. You can undo this until you close the document.', 'Flatten')) app.edit(() => call('flatten', { id: app.doc.id })).then(r => toast(`${r.result} flattened`)).catch(fail); }, '', ed);
  C('fitWidth', 'Fit width', 'fitw', () => app.pane.setFit('width'), 'Ctrl+2'); C('fitPage', 'Fit page', 'fitp', () => app.pane.setFit('page'), 'Ctrl+0'); C('actual', 'Actual size', 'rect', () => app.pane.zoomTo(1), 'Ctrl+1');
  C('zoomIn', 'Zoom in', 'plus', () => app.pane.zoomTo(app.pane.zoom * 1.2), 'Ctrl+='); C('zoomOut', 'Zoom out', 'minus', () => app.pane.zoomTo(app.pane.zoom / 1.2), 'Ctrl+-');
  const mode = (id, l, m, ic) => C(id, l, ic, () => { app.save({ page_mode: m }); app.panes.forEach(p => { if (p.doc) { const c = p.cur; p.layout(false); p.goTo(c); } }); }, '', { check: () => app.mode() === m, needs: null });
  mode('continuous', 'Continuous scrolling', 'continuous', 'fitw'); mode('single', 'Single page', 'single', 'fitp'); mode('two', 'Two pages', 'two', 'two');
  C('next', 'Next page', 'right', () => app.pane.goTo(app.pane.cur + (app.mode() === 'two' ? 2 : 1)), 'Ctrl+PageDown'); C('prev', 'Previous page', 'left', () => app.pane.goTo(app.pane.cur - (app.mode() === 'two' ? 2 : 1)), 'Ctrl+PageUp'); C('goto', 'Go to page…', 'right', () => $('#pageBox')?.select(), 'Ctrl+G');
  C('fullscreen', 'Full screen', 'full', () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen(), 'F11'); C('present', 'Presentation', 'play', () => D.present(app), 'F5');
  C('split', 'Split screen', 'split', () => app.split(app.panes.length < 2), 'Ctrl+\\', { check: () => app.panes.length > 1 }); C('syncScroll', 'Scroll both sides together', 'split', () => { app.sync = !app.sync; }, '', { check: () => !!app.sync, on: () => app.panes.length > 1 });
  const th = (id, l, v) => C(id, l, 'more', () => { app.save({ theme: v }); app.theme(); }, '', { ...any, check: () => app.settings.theme === v }); th('light', 'Light', 'light'); th('dark', 'Dark', 'dark'); th('system', 'Match Windows', 'system');
  C('night', 'Invert page colours', 'more', () => { const r = document.documentElement; r.dataset.night = r.dataset.night === 'on' ? '' : 'on'; }, '', { ...any, check: () => document.documentElement.dataset.night === 'on' });
  C('sidebar', 'Side panel', 'thumbs', () => app.togglePanel(), 'F4', { ...any, check: () => !$('#left').classList.contains('shut') }); C('propsPanel', 'Properties panel', 'panel', () => app.toggleProps(), 'F6', { ...any, check: () => !$('#right').classList.contains('shut') });
  const as = { needs: 'assemble' };
  C('organize', 'Organize pages', 'thumbs', () => app.organize(!app.organizing), '', { check: () => !!app.organizing });
  C('insertBlank', 'Insert blank page', 'insert', () => pageOp('blank', { at: Math.max(...pages()) + 1 }), '', as); C('insertFile', 'Insert pages from another PDF…', 'insert', () => D.insertPages(app), '', as); C('replacePages', 'Replace pages…', 'insert', () => D.insertPages(app, true), '', as);
  C('duplicatePages', 'Duplicate pages', 'copy', () => pageOp('duplicate'), '', as); C('deletePages', 'Delete pages', 'trash', async () => { const n = pages(); if (await confirmBox('Delete pages?', n.length === 1 ? `Page ${n[0] + 1} will be deleted.` : `${n.length} pages will be deleted.`, 'Delete', true)) pageOp('delete'); }, '', as);
  C('rotateLeft', 'Rotate left', 'rotl', () => pageOp('rotate', { deg: 270 }), 'Ctrl+Shift+-', as); C('rotateRight', 'Rotate right', 'rotr', () => pageOp('rotate', { deg: 90 }), 'Ctrl+Shift+=', as);
  C('extractPages', 'Extract pages…', 'extract', () => D.extract(app), '', { needs: 'copy' }); C('splitDoc', 'Split document…', 'split', () => D.splitDoc(app), '', { needs: 'copy' }); C('merge', 'Merge PDFs…', 'merge', () => D.merge(app), '', any);
  C('numbers', 'Page numbers, header and footer…', 'text', () => D.furniture(app), '', ed); C('watermark', 'Watermark…', 'layers', () => D.watermark(app), '', ed);
  const ex = (id, l, k) => C(id, l, 'extract', () => D.exportAs(app, k), '', { needs: 'copy' }); ex('toWord', 'PDF to Word…', 'docx'); ex('toImages', 'PDF to images…', 'image'); ex('toText', 'PDF to text…', 'txt');
  const mk = (id, l, k) => C(id, l, 'insert', () => D.create(app, k), '', any); mk('fromImages', 'Images to PDF…', 'image'); mk('fromWord', 'Word to PDF…', 'word'); mk('fromExcel', 'Excel to PDF…', 'excel'); mk('fromPpt', 'PowerPoint to PDF…', 'powerpoint'); mk('fromHtml', 'Web page (HTML) to PDF…', 'html');
  C('ocr', 'Recognise text (OCR)…', 'ocr', () => D.ocr(app), '', ed);
  C('protect', 'Protect with a password…', 'lock', () => D.protect(app), '', ed); C('unprotect', 'Remove protection', 'lock', async () => { if (await confirmBox('Remove protection?', 'After you save, anyone will be able to open and change this document.', 'Remove')) app.edit(() => call('unprotect', { id: app.doc.id })).then(() => toast('Protection removed. Save to keep this change.')).catch(fail); }, '', { on: () => app.doc?.st.encrypted && app.doc.st.owner });
  C('unlock', 'Unlock with owner password…', 'lock', () => { const i = el('input', { type: 'password' }); dialog('Unlock editing', field('Owner password', i), [{ label: 'Cancel' }, { label: 'Unlock', main: true, run: async () => { app.apply((await call('unlock', { id: app.doc.id, password: i.value })).state); toast('Editing unlocked'); } }]); }, '', { on: () => app.doc && !app.doc.st.owner });
  C('redact', 'Redact…', 'redact', () => app.setTool('redact'), '', { needs: 'edit', tool: 'redact' }); C('removeMeta', 'Remove metadata', 'trash', async () => { if (await confirmBox('Remove metadata?', 'The author, title, dates, software names and other hidden document properties will be removed.', 'Remove')) app.edit(() => call('remove_metadata', { id: app.doc.id })).then(() => toast('Metadata removed')).catch(fail); }, '', ed);
  C('shortcuts', 'Keyboard shortcuts…', 'more', () => D.shortcuts(app), 'F1', any); C('customize', 'Customise toolbar…', 'more', () => D.toolbar(app), '', any); C('about', 'About', 'more', () => D.about(app), '', any);
}
app.enabled = c => { const d = app.doc; if (c.on && !c.on()) return false; if (c.needs === null) return true; if (!d) return false; return c.needs === 'doc' || d.st.allow[c.needs] !== false; };
app.key = c => app.settings.shortcuts[c.id] ?? c.key;
app.item = c => ({ label: c.label + (c.id === 'undo' && app.doc?.st.undo ? ': ' + app.doc.st.undo : c.id === 'redo' && app.doc?.st.redo ? ': ' + app.doc.st.redo : ''), key: app.key(c), disabled: !app.enabled(c), check: c.check?.(), run: () => app.run(c.id) });
app.run = async id => {
  const c = app.cmd[id]; if (!c) return; if (!app.enabled(c)) { if (app.doc && !app.doc.st.owner && c.needs !== 'doc') toast('The author restricted this document. Use Security > Unlock if you have the owner password.', { err: true }); return; }
  if (c.tool) { const r = [id, ...app.settings.recent_tools.filter(x => x !== id)].slice(0, 6); app.save({ recent_tools: r }); }
  try { await c.run(); } catch (e) { fail(e); } app.syncTools();
};
const MENUS = {
  File: () => ['open', { label: 'Open recent', run: () => app.recentMenu('recent') }, { label: 'Favourites', run: () => app.recentMenu('favorites') }, '-', 'save', 'saveAs', 'print', 'favorite', '-', 'merge', 'compare', 'batch', 'compress', 'repair', '-', 'properties', 'settings', 'close'],
  Edit: () => ['undo', 'redo', 'history', '-', 'copy', 'delete', '-', 'text', 'image', 'insertImage', '-', 'find', 'findNext', 'findPrev'],
  View: () => ['zoomIn', 'zoomOut', 'actual', 'fitWidth', 'fitPage', '-', 'continuous', 'single', 'two', '-', 'next', 'prev', 'goto', '-', 'split', 'syncScroll', 'fullscreen', 'present', '-', 'light', 'dark', 'system', 'night', '-', 'sidebar', 'propsPanel'],
  Annotate: () => ['highlight', 'underline', 'strikeout', '-', 'pen', 'marker', 'eraser', '-', 'rect', 'ellipse', 'line', 'arrow', '-', 'note', 'textbox', 'callout', '-', 'sign', 'nameField', 'dateField', '-', 'flatten', ...(app.settings.recent_tools.length ? ['-', { label: 'Recently used', disabled: true, run() {} }, ...app.settings.recent_tools] : [])],
  Organize: () => ['organize', '-', 'insertBlank', 'insertFile', 'replacePages', 'duplicatePages', 'deletePages', '-', 'rotateLeft', 'rotateRight', '-', 'extractPages', 'splitDoc', 'merge', '-', 'numbers', 'watermark'],
  Convert: () => ['toWord', 'toImages', 'toText', '-', 'fromImages', 'fromWord', 'fromExcel', 'fromPpt', 'fromHtml', '-', 'ocr'],
  Security: () => ['protect', 'unprotect', 'unlock', '-', 'redact', '-', 'removeMeta'], Help: () => ['shortcuts', 'customize', 'about'],
};
app.recentMenu = k => { const l = app.settings[k], b = $('#menubar button').getBoundingClientRect(); menu(l.length ? l.slice(0, 20).map(r => ({ label: r.name, title: r.path, run: () => app.open(r.path) })) : [{ label: k === 'recent' ? 'No recent documents' : 'No favourites yet', disabled: true, run() {} }], b.left, b.bottom); };
function menubar() {
  const bar = $('#menubar'), show = b => { const r = b.getBoundingClientRect(); menu(MENUS[b.textContent]().map(i => typeof i === 'string' && i !== '-' ? app.item(app.cmd[i]) : i), r.left, r.bottom + 2, b); };
  for (const k in MENUS) bar.append(el('button', { textContent: k, role: 'menuitem', 'aria-haspopup': 'true', onclick: e => e.target.classList.contains('on') ? closeMenu() : show(e.target), onpointerenter: e => { if (bar.querySelector('.on') && !e.target.classList.contains('on')) show(e.target); }, onkeydown: e => { const n = e.key === 'ArrowRight' ? e.target.nextSibling || bar.firstChild : e.key === 'ArrowLeft' ? e.target.previousSibling || bar.lastChild : null; if (n) { n.focus(); } if (e.key === 'ArrowDown') { e.preventDefault(); show(e.target); } } }));
}
app.TOOLBAR = ['open', 'save', 'print', '|', 'undo', 'redo', '|', 'select', 'hand', 'text', '|', 'highlight', 'pen', 'eraser', 'note', 'textbox', 'rect', 'arrow', 'sign'];
app.toolbar = () => {
  const bar = $('#toolbar'), ids = app.settings.toolbar || app.TOOLBAR, named = new Set(['open', 'save', 'select', 'text', 'highlight', 'pen']);
  const z = el('select', { id: 'zoomBox', 'aria-label': 'Zoom', onchange: e => { const v = e.target.value; isNaN(v) ? app.pane.setFit(v) : app.pane.zoomTo(+v / 100); e.target.blur(); } });
  const b = c => el('button.tb', { 'data-c': c.id, title: c.label.replace('…', '') + (app.key(c) ? ` (${app.key(c)})` : ''), 'aria-label': c.label, html: icon(c.icon) + (named.has(c.id) ? `<span>${c.short || c.label}</span>` : ''), onmousedown: e => e.preventDefault(), onclick: () => app.run(c.id) });
  bar.replaceChildren(...ids.map(i => i === '|' ? el('div.sep') : app.cmd[i] && b(app.cmd[i])).filter(Boolean), el('div.grow'), b(app.cmd.zoomOut), z, b(app.cmd.zoomIn), b(app.cmd.fitWidth), b(app.cmd.fitPage), el('div.sep'), b(app.cmd.find), b(app.cmd.propsPanel)); app.syncTools();
};
app.syncTools = () => { for (const b of document.querySelectorAll('[data-c]')) { const c = app.cmd[b.dataset.c]; b.disabled = !app.enabled(c); b.classList.toggle('on', c.tool ? c.tool === app.tool && !b.disabled : !!c.check?.()); } };
app.tabs = () => {
  $('#tabs').replaceChildren(...app.docs.map(d => { const t = el('div.tab' + (d === app.doc ? '.on' : app.panes.some(p => p.doc === d) ? '.other' : ''), { role: 'tab', tabindex: '0', 'aria-selected': String(d === app.doc), title: d.st.path || d.st.name, onclick: () => app.show(d), onauxclick: e => e.button === 1 && app.closeDoc(d), onkeydown: e => { if (e.key === 'Enter') app.show(d); } }, d.st.dirty ? el('i', { title: 'Unsaved changes' }) : null, el('span', { textContent: d.st.name, dir: 'auto' }), el('button.x', { 'aria-label': 'Close ' + d.st.name, html: icon('close'), onclick: e => { e.stopPropagation(); app.closeDoc(d); } })); return t; }));
  document.title = (app.doc ? (app.doc.st.dirty ? '• ' : '') + app.doc.st.name + ' - ' : '') + 'Waraq PDF';
};
app.status = () => {
  const s = $('#status'), d = app.doc; if (!d) return s.replaceChildren('Ready'); const p = app.pane;
  if (s._d !== d.id || !s.querySelector('#pageBox')) { s._d = d.id; const i = el('input', { id: 'pageBox', type: 'text', 'aria-label': 'Page number', onkeydown: e => { e.stopPropagation(); if (e.key === 'Enter') { app.pane.goTo((parseInt(e.target.value) || 1) - 1); e.target.blur(); app.pane.root.focus(); } }, onfocus: e => e.target.select() }); s.replaceChildren(el('span', {}, 'Page ', i, el('span', { id: 'pc' })), el('span', { id: 'zp' }), el('span.grow'), el('span', { id: 'di', dir: 'auto' })); }
  if (document.activeElement !== $('#pageBox')) $('#pageBox').value = p.cur + 1; $('#pc').textContent = ' of ' + d.st.pages.length; $('#zp').textContent = Math.round(p.zoom * 100) + '%';
  $('#di').textContent = [d.st.dirty ? 'Unsaved changes' : 'Saved', size(d.st.size), d.st.encrypted ? (d.st.owner ? 'Protected' : 'Restricted') : ''].filter(Boolean).join('  ·  ');
  const z = $('#zoomBox'); if (z) { const v = Math.round(p.zoom * 100), o = [['width', 'Fit width'], ['page', 'Fit page'], ...[50, 75, 100, 125, 150, 200, 300, 400, 800].map(x => [x, x + '%'])]; if (!o.some(x => x[0] === v)) o.unshift([v, v + '%']); if (z._v !== v) { z._v = v; z.replaceChildren(...o.map(([a, b]) => el('option', { value: String(a), textContent: b }))); } z.value = String(v); }
};
app.viewChanged = p => { if (p !== app.pane) return; app.status(); app.markThumb(); clearTimeout(app.vt); app.vt = setTimeout(() => p.doc && app.keepView(p.doc), 1500); };
app.activate = p => { const i = app.panes.indexOf(p); if (i === app.active) return; if (app.editing) app.editing.commit(); app.active = i; app.panes.forEach(x => x.root.classList.toggle('active', x === p)); app.refreshAll(); };
const newPane = () => { const p = new Pane(app); p.root.dataset.tool = tools.TOOLS[app.tool].cat; app.bindPane(p); app.panes.push(p); $('#center').append(p.root); return p; };
app.split = on => { if (on && app.panes.length < 2) { const p = newPane(); const o = app.docs.find(d => d !== app.doc) || app.doc; if (o === app.doc) app.pane.remember(); p.setDoc(o); app.activate(app.pane); app.panes[0].root.classList.toggle('active', app.active === 0); } else if (!on && app.panes.length > 1) { const k = app.pane.doc; app.panes[1].root.remove(); app.panes.pop(); app.active = 0; app.panes[0].setDoc(k); app.docs.forEach(d => d.diff = null); } app.refreshAll(); };
let echo = 0;
app.synced = p => { if (!app.sync || app.panes.length < 2 || performance.now() < echo) return; const o = app.panes.find(x => x !== p); if (!o?.doc) return; echo = performance.now() + 60; o.goTo(app.map ? app.map(p, p.cur) ?? p.cur : p.cur, p.offset() + 20 / o.px); };
app.organize = on => {
  $('.grid-view')?.remove(); app.organizing = on && !!app.doc; $('#center').querySelectorAll('.pane').forEach(p => p.style.display = app.organizing ? 'none' : ''); if (!app.organizing) { if (on === false) app.syncTools(); return; }
  const b = i => { const c = app.cmd[i]; return el('button.tb', { 'data-c': i, title: c.label, html: icon(c.icon) + `<span>${c.label.replace('…', '')}</span>`, onclick: () => app.run(i) }); }, g = el('div.grid-view');
  g.append(el('div.bar', {}, ...['rotateLeft', 'rotateRight', 'deletePages', 'duplicatePages', 'insertBlank', 'insertFile', 'extractPages'].map(b), el('div.grow'), el('button.btn.main', { textContent: 'Done', onclick: () => app.organize(false) })), app.thumbGrid(app.doc, g)); $('#center').append(g); app.syncTools();
};
app.copy = () => { const t = getSelection().toString().replace(/ \n/g, '\n').replace(/[ \t]+$/gm, '').trimEnd(); if (!t) return; navigator.clipboard.writeText(t).then(() => toast('Copied', { ms: 1200 })).catch(() => { document.execCommand('copy'); }); };
document.addEventListener('copy', e => { const s = getSelection(); if (s.isCollapsed || !s.anchorNode?.parentElement?.closest('.txt')) return; e.preventDefault(); if (app.doc.st.allow.copy) e.clipboardData.setData('text/plain', s.toString().replace(/ \n/g, '\n').trimEnd()); });
app.applyRedactions = async label => {
  const d = app.doc; if (!await confirmBox('Apply redactions?', 'The marked text, pictures and hidden data will be permanently removed from this document, and the undo history is cleared so nothing can be recovered from it. Your original file stays unchanged until you save over it.', 'Remove permanently', true)) return;
  try { const r = await task(call('redact', { id: d.id, areas: d.redact, label })); if (!r) return; d.redact = {}; app.apply(r.state); app.setTool('select'); toast(r.result.length ? `Done. Page ${r.result.map(i => i + 1).join(', ')} could not be edited precisely, so it was turned into an image to be safe.` : 'Redacted. Save the document to keep the result.', { ms: 9000 }); } catch (e) { fail(e); }
};
app.start = () => {
  const c = $('#center'), on = !app.doc; c.querySelector('.start')?.remove(); app.panes[0].root.style.display = on ? 'none' : ''; if (!on) return;
  const li = r => el('div.li', { tabindex: '0', title: r.path, onclick: () => app.open(r.path), onkeydown: e => { if (e.key === 'Enter') app.open(r.path); } }, el('div', { dir: 'auto' }, r.name, el('small', { textContent: r.path })));
  const b = i => { const x = app.cmd[i]; return el('button.btn' + (i === 'open' ? '.main' : ''), { html: icon(x.icon) + `<span>${x.label.replace('…', '')}</span>`, onclick: () => app.run(i) }); }, s = app.settings;
  c.append(el('div.start', {}, el('h1', { textContent: 'Open a PDF to begin' }), el('div.note', { textContent: 'Drop files anywhere in this window. Everything stays on this computer.' }), el('div.acts', {}, ...['open', 'merge', 'fromImages', 'fromWord', 'batch'].map(b)),
    s.favorites.length ? [el('h3', { textContent: 'Favourites' }), ...s.favorites.map(li)] : null, s.recent.length ? [el('h3', { textContent: 'Recent' }), ...s.recent.slice(0, 10).map(li)] : null));
};
app.theme = () => { const t = app.settings.theme, d = t === 'dark' || (t === 'system' && matchMedia('(prefers-color-scheme:dark)').matches); document.documentElement.dataset.theme = d ? 'dark' : 'light'; document.documentElement.style.fontSize = 14 * app.settings.ui_scale / 100 + 'px'; };

// ---------------------------------------------------------------- keyboard and drops
export const combo = e => { let k = { ' ': 'Space', '+': '=', _: '-' }[e.key] || (/^Key[A-Z]$/.test(e.code) ? e.code[3] : /^Digit/.test(e.code) && !e.shiftKey ? e.code[5] : e.key); if (k.length === 1) k = k.toUpperCase(); return (e.ctrlKey || e.metaKey ? 'Ctrl+' : '') + (e.altKey ? 'Alt+' : '') + (e.shiftKey ? 'Shift+' : '') + k; };
document.addEventListener('keydown', e => {
  if (e.target.matches('input:not([type=range]):not([type=checkbox]),textarea') || $('.back') || $('#show')) { if (!['F3', 'Escape'].includes(e.key) && !(e.ctrlKey && 'spoSPO'.includes(e.key))) return; }
  const k = combo(e);
  if (k === 'Escape') { if (app.editing) app.editing.end(); else if (app.pane.sel) app.pick(app.pane, null); else if (app.organizing) app.organize(false); else app.setTool('select'); return; }
  if (k === 'Ctrl+Tab' && app.docs.length) { e.preventDefault(); return app.show(app.docs[(app.docs.indexOf(app.doc) + 1) % app.docs.length]); }
  if (k === 'Ctrl+C') return;                                     // the copy event handles it
  const c = Object.values(app.cmd).find(c => app.key(c) === k); if (c) { e.preventDefault(); return app.run(c.id); }
  if (!app.doc || e.ctrlKey) return; const r = app.pane.root, h = r.clientHeight * .9, s = app.pane.sel;
  if (s && s.resize && k.replace('Shift+', '').startsWith('Arrow')) { e.preventDefault(); const st = e.shiftKey ? 10 : 1, dx = { ArrowLeft: -st, ArrowRight: st }[e.key] || 0, dy = { ArrowUp: -st, ArrowDown: st }[e.key] || 0, q = s.rect, id = app.doc.id; return app.edit(() => s.kind === 'annot' ? call('annot_update', { id, page: s.page, index: s.a.index, nm: s.a.nm, changes: { rect: [q[0] + dx, q[1] + dy, q[2] + dx, q[3] + dy] } }) : call('image_edit', { id, page: s.page, index: s.a.index, action: 'transform', matrix: [1, 0, 0, 1, dx, dy] }), { keep: s }).catch(fail); }
  const mv = { PageDown: () => app.mode() === 'single' ? app.run('next') : r.scrollBy(0, h), PageUp: () => app.mode() === 'single' ? app.run('prev') : r.scrollBy(0, -h), Space: () => r.scrollBy(0, h), 'Shift+Space': () => r.scrollBy(0, -h), Home: () => app.pane.goTo(0), End: () => app.pane.goTo(1e9), ArrowDown: () => r.scrollBy(0, 60), ArrowUp: () => r.scrollBy(0, -60), ArrowRight: () => r.scrollWidth > r.clientWidth ? r.scrollBy(60, 0) : app.run('next'), ArrowLeft: () => r.scrollWidth > r.clientWidth ? r.scrollBy(-60, 0) : app.run('prev') }[k];
  if (mv) { e.preventDefault(); mv(); }
});
app.openAny = async paths => { const pdf = paths.filter(p => /\.pdf$/i.test(p)), rest = paths.filter(p => !/\.pdf$/i.test(p)); for (const p of pdf) await app.open(p); if (rest.length) dialogs.create(app, null, rest); };
const files = e => [...e.dataTransfer?.types || []].includes('Files');
document.addEventListener('dragover', e => { if (files(e)) { e.preventDefault(); document.body.classList.add('dropping'); } });
document.addEventListener('dragleave', e => { if (!e.relatedTarget) document.body.classList.remove('dropping'); });
document.addEventListener('drop', async e => {
  if (!files(e)) return; e.preventDefault(); document.body.classList.remove('dropping'); if (app.nativeDrop) { setTimeout(poll, 60); return; }
  for (const f of e.dataTransfer.files) { if (!/\.pdf$/i.test(f.name)) { toast('Use the Convert menu for files that are not PDFs.'); continue; } const data = await new Promise(r => { const x = new FileReader(); x.onload = () => r(x.result.split(',')[1]); x.readAsDataURL(f); }); try { const st = await app.withPassword(f.name, password => call('open_data', { name: f.name, data, password })); if (st) app.adopt(st); } catch (x) { fail(x); } }
});
let polling = false;
async function poll() { if (polling) return; polling = true; try { const ev = await call('poll'); const o = ev.filter(x => x.open || x.drop).map(x => x.open || x.drop); if (o.length) await app.openAny(o); } catch { /* window is closing */ } polling = false; }

// ---------------------------------------------------------------- start
(async () => {
  try {
    tools.install(app); const b = await call('boot'); app.info = b; app.settings = b.settings; app.signatures = b.signatures; app.nativeDrop = b.native_drop;
    app.active = 0; app.theme(); matchMedia('(prefers-color-scheme:dark)').addEventListener('change', app.theme); commands(); newPane().root.classList.add('active'); panels.install(app); menubar(); app.toolbar();
    $('#left').classList.toggle('shut', !b.settings.left_open); $('#right').classList.toggle('shut', !b.settings.right_open); app.refreshAll();
    call('fonts').then(f => { app.fonts = f; app.props(); }).catch(fail);
    for (const st of b.open) app.adopt(st);
    if (b.settings.restore_session && !b.open.length) { const s = [...b.settings.session], a = b.settings.active; for (const p of s) if (!b.recovery.some(r => r.path === p)) { try { app.adopt(await call('open', { path: p }), true); } catch { /* moved, deleted or protected: skip quietly */ } } if (app.docs.length) app.show(app.docs[Math.min(a, app.docs.length - 1)]); }
    if (b.recovery.length) await dialogs.recovery(app, b.recovery);
    poll(); setInterval(poll, 1000);
  } catch (e) { fail(e); }
})();
window.waraq = app;
