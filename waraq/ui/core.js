// Shared helpers: talking to the engine, building elements, dialogs, menus, progress.
export const KEY = new URLSearchParams(location.search).get('k') || '';
try { history.replaceState(null, '', '/'); } catch { /* cosmetic only */ }

export class ApiError extends Error { constructor(msg, need) { super(msg); this.need = need; } }
export async function call(name, args = {}) {
  const r = await fetch('/api/' + name, { method: 'POST', headers: { 'X-Key': KEY }, body: JSON.stringify(args) });
  const j = await r.json();
  if (!j.ok) throw new ApiError(j.error || 'The engine did not answer.', j.need);
  return j.data;
}
const P = {
  open: 'M3 7V5.5A1.5 1.5 0 0 1 4.5 4H9l2 2.5h7.5A1.5 1.5 0 0 1 20 8v1M3 7v11.5A1.5 1.5 0 0 0 4.5 20h14l2.5-9H6.5L4 19', save: 'M5 4h11l3 3v12a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM8 4v5h7V4M8 20v-6h8v6',
  print: 'M7 9V4h10v5M7 17H5a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1h-2M7 14h10v6H7z', undo: 'M8 5 4 9l4 4M4 9h10a5.5 5.5 0 0 1 0 11h-3', redo: 'M16 5l4 4-4 4M20 9H10a5.5 5.5 0 0 0 0 11h3',
  select: 'M6 3l12 9-5.2 1 3 6.2-2.4 1.1-2.9-6.2L6 17.5z', hand: 'M8 12V6.5a1.5 1.5 0 0 1 3 0V11V5a1.5 1.5 0 0 1 3 0v6-4.5a1.5 1.5 0 0 1 3 0V14a6 6 0 0 1-6 6.5c-2.6 0-4-1.2-5.2-3.2L3.700 14.500a1.500 1.500 0 0 1 2.500-1.600L8 15z',
  text: 'M5 7V5h14v2M12 5v14M9 19h6', highlight: 'M14 4l6 6-8 7H7v-5zM4 21h16M7 12l5 5', underline: 'M7 4v7a5 5 0 0 0 10 0V4M5 20h14', strikeout: 'M17 7c-.6-2-2.500-3-5-3-3 0-5 1.400-5 3.700 0 4.800 10.500 3 10.500 8 0 2.500-2.300 4.300-5.500 4.300S6.500 18.500 6 16M4 12h16',
  pen: 'M4 20l1.200-4.500L16.500 4.200a1.700 1.700 0 0 1 2.400 0l.9.9a1.700 1.700 0 0 1 0 2.400L8.500 18.800zM14.500 6.500l3 3', marker: 'M9 14l-3 3v3h5l2-2M9 14l7-10 5 4-8 10zM9 14l4 4', eraser: 'M8.500 19.500l-4.700-4.700a1.500 1.500 0 0 1 0-2.100L12.500 4a1.500 1.500 0 0 1 2.100 0l5.400 5.400a1.500 1.500 0 0 1 0 2.100l-8 8zM8.500 8l7.500 7.500M8 19.500h12',
  rect: 'M4 6h16v12H4z', ellipse: 'M12 6c4.700 0 8.500 2.700 8.500 6s-3.800 6-8.500 6-8.500-2.700-8.500-6S7.300 6 12 6z', line: 'M5 19L19 5', arrow: 'M5 19L19 5M10 5h9v9', note: 'M4 5h16v11h-7l-5 4v-4H4zM8 9h8M8 12h5',
  textbox: 'M4 5h16v14H4zM8 9h8M12 9v7', callout: 'M8 4h12v9H8zM8 11l-5 9M3 20l.4-3.500M3 20l3-1.800', image: 'M4 5h16v14H4zM8.500 11a1.500 1.500 0 1 0 0-3 1.500 1.500 0 0 0 0 3zM4 17l5-4 3.500 2.500L16 11l4 4', sign: 'M3 18c4 0 5-14 8-14 2.500 0-3 13 0 13 2 0 2.500-4 4-4s.5 4 6 4M3 21h18',
  redact: 'M4 7h16M4 17h9M4 10.500h16v3H4z', search: 'M10.500 17a6.500 6.500 0 1 0 0-13 6.500 6.500 0 0 0 0 13zM15.500 15.500L20 20', thumbs: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z', bookmark: 'M7 4h10v16l-5-4-5 4z', clip: 'M19 11l-7.500 7.500a4.500 4.500 0 0 1-6.400-6.400L13 4.300a3 3 0 0 1 4.300 4.300l-7.700 7.700a1.500 1.500 0 0 1-2.200-2.200L14 7.500',
  comments: 'M4 5h16v11h-7l-5 4v-4H4z', plus: 'M12 5v14M5 12h14', minus: 'M5 12h14', close: 'M6 6l12 12M18 6L6 18', trash: 'M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10.500 11v5M13.500 11v5', rotl: 'M5 4v5h5M5.500 9A7.500 7.500 0 1 1 4.500 13', rotr: 'M19 4v5h-5M18.500 9A7.500 7.500 0 1 0 19.500 13',
  copy: 'M9 9h11v11H9zM15 9V4H4v11h5', extract: 'M13 4H5v16h13v-7M12 12l8-8M15 4h5v5', insert: 'M6 4h8l4 4v12H6zM12 10v7M8.500 13.500h7', fitw: 'M4 5v14M20 5v14M7 12h10M9.500 9.500L7 12l2.500 2.500M14.500 9.500L17 12l-2.500 2.500', fitp: 'M7 3h10v18H7zM12 6.500v11M10 8.500l2-2 2 2M10 15.500l2 2 2-2', two: 'M4 5h7.500v14H4zM12.500 5H20v14h-7.500z', split: 'M4 4h16v16H4zM12 4v16', full: 'M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5', play: 'M4 5h16v11H4zM10 8.500v4l3.500-2zM12 16v4M8.500 20h7',
  star: 'M12 4l2.500 5.200 5.700.8-4.100 4 1 5.600-5.100-2.700-5.100 2.700 1-5.600-4.100-4 5.700-.8z', ocr: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M8 9h8M8 12h8M8 15h5', compare: 'M4 5h6v14H4zM14 5h6v14h-6zM12 3v18', lock: 'M6 11h12v9H6zM8.500 11V8a3.500 3.500 0 0 1 7 0v3', zip: 'M12 3v6M9 6.500L12 9.500l3-3M12 21v-6M9 17.500l3-3 3 3M4 12h16', merge: 'M5 4h6v6H5zM5 14h6v6H5zM11 7h4v10h-4M15 12h5', layers: 'M12 4l8 4-8 4-8-4zM4 12l8 4 8-4M4 16l8 4 8-4', more: 'M5 12h.01M12 12h.01M19 12h.01', panel: 'M4 5h16v14H4zM15 5v14', crop: 'M7 3v14h14M3 7h14v14', left: 'M15 5l-7 7 7 7', right: 'M9 5l7 7-7 7', check: 'M5 12.500l4.500 4.500L19 7',
};
export const icon = n => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${P[n] || P.more}"/></svg>`;

export function el(tag, props = {}, ...kids) {
  const [t, ...cls] = tag.split('.');
  const e = document.createElement(t || 'div');
  if (cls.length) e.className = cls.join(' ');
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'html') e.innerHTML = v;
    else if (k === 'style') e.style.cssText = v;
    else if (k in e && k !== 'list' && typeof v !== 'string') e[k] = v;
    else if (k === 'value' || k === 'textContent') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.flat().filter(k => k != null && k !== false));
  return e;
}
export const svg = (t, a = {}) => { const e = document.createElementNS('http://www.w3.org/2000/svg', t); for (const k in a) e.setAttribute(k, a[k]); return e; };
export const $ = s => document.querySelector(s);
export const base = p => p.split(/[\\/]/).pop();
export const stem = n => n.replace(/\.[^.]+$/, '');
export const size = b => b == null ? '' : b < 1024 ? b + ' B' : b < 1048576 ? (b / 1024).toFixed(0) + ' KB' : (b / 1048576).toFixed(1) + ' MB';

export function toast(msg, { err, action, run, ms } = {}) {
  const t = el('div.toast' + (err ? '.err' : ''), {}, el('span', { textContent: msg, dir: 'auto' }));
  if (action) t.append(el('button', { textContent: action, onclick: () => { t.remove(); run(); } }));
  $('#toasts').append(t);
  setTimeout(() => t.remove(), ms || (err ? 9000 : 4500));
}
export const fail = e => { console.error(e); toast(e.message || String(e), { err: true }); };

export function menu(items, x, y, owner) {
  closeMenu();
  const m = el('div.menu', { role: 'menu' });
  for (const it of items) {
    if (it === '-') { m.append(el('hr')); continue; }
    m.append(el('button', { role: 'menuitem', disabled: !!it.disabled, title: it.title, onclick: () => { closeMenu(); it.run(); } },
      it.check !== undefined ? el('span', { style: 'width:1.1rem;display:inline-flex', html: it.check ? icon('check') : '' }) : null,
      el('span', { textContent: it.label, dir: 'auto' }), it.key ? el('kbd', { textContent: it.key }) : null));
  }
  $('#layer').append(m);
  const r = m.getBoundingClientRect();
  m.style.left = Math.max(4, Math.min(x, innerWidth - r.width - 6)) + 'px';
  m.style.top = Math.max(4, Math.min(y, innerHeight - r.height - 6)) + 'px';
  m._owner = owner; owner?.classList.add('on');
  m.addEventListener('keydown', e => {
    const b = [...m.querySelectorAll('button:not(:disabled)')], i = b.indexOf(document.activeElement);
    if (e.key === 'ArrowDown') b[(i + 1) % b.length].focus(); else if (e.key === 'ArrowUp') b[(i - 1 + b.length) % b.length].focus();
    else if (e.key === 'Escape') { closeMenu(); owner?.focus(); } else return;
    e.preventDefault(); e.stopPropagation();
  });
  m.querySelector('button:not(:disabled)')?.focus({ preventScroll: true });
}
export function closeMenu() { const m = $('.menu'); if (m) { m._owner?.classList.remove('on'); m.remove(); } }
addEventListener('pointerdown', e => { if (!e.target.closest('.menu') && !e.target.closest('#menubar')) closeMenu(); }, true);

/** Modal dialog. Returns a promise of the pressed button's value; a button's run() may veto by returning false or throwing. */
export function dialog(title, body, buttons = [{ label: 'Close' }], { wide } = {}) {
  return new Promise(done => {
    const prev = document.activeElement;
    const close = v => { back.remove(); prev?.focus?.(); done(v); };
    const msg = el('div.note', { style: 'color:var(--danger)', role: 'alert' });
    const foot = el('footer', {}, buttons.map(b => el('button.btn' + (b.main ? '.main' : '') + (b.danger ? '.danger' : ''), {
      textContent: b.label, onclick: async ev => {
        if (!b.run) return close(b.value ?? null);
        msg.textContent = ''; ev.target.disabled = true;
        try { const v = await b.run(); if (v !== false) close(v ?? true); } catch (e) { msg.textContent = e.message; }
        ev.target.disabled = false;
      } })));
    const d = el('div.dlg' + (wide ? '.wide' : ''), { role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
      el('header', { textContent: title }), el('div.body', {}, body, msg), foot);
    const back = el('div.back', {}, d);
    back.close = close;
    d.addEventListener('keydown', e => {
      e.stopPropagation();
      if (e.key === 'Escape') close(null);
      if (e.key === 'Enter' && e.target.matches('input:not([type=checkbox]),select')) { e.preventDefault(); foot.querySelector('.main')?.click(); }
      if (e.key === 'Tab') {
        const f = [...d.querySelectorAll('button:not(:disabled),input,select,textarea')], i = f.indexOf(document.activeElement);
        if (e.shiftKey ? i <= 0 : i === f.length - 1) { e.preventDefault(); f[e.shiftKey ? f.length - 1 : 0].focus(); }
      }
    });
    $('#layer').append(back);
    (d.querySelector('.body input:not([type=checkbox]):not([type=radio]),.body textarea') || foot.querySelector('.main') || foot.lastChild)?.focus();
  });
}
export const confirmBox = (title, text, yes = 'OK', danger) => dialog(title, el('p', { textContent: text, dir: 'auto' }), [{ label: 'Cancel', value: false }, { label: yes, main: !danger, danger, value: true }]);
export const field = (label, input, hint) => el('label.f', {}, el('b', { textContent: label }), input, hint ? el('small', { textContent: hint }) : null);
export const check = (label, on, props = {}) => { const i = el('input', { type: 'checkbox', checked: !!on, ...props }); const l = el('label.chk', {}, i, el('span', { textContent: label })); l.input = i; return l; };
export const input = (v = '', p = {}) => el('input', { type: 'text', value: String(v), dir: 'auto', ...p });
export const select = (opts, v, p = {}) => { const s = el('select', p, opts.map(o => { const [a, b] = Array.isArray(o) ? o : [o, o]; return el('option', { value: String(a), textContent: b }); })); if (v != null) s.value = String(v); return s; };
export const COLORS = ['#ffd400', '#7ed957', '#ff8fab', '#5ec8f2', '#d62828', '#1d4ed8', '#111111', '#ffffff'];
export function swatches(v, on, none) {
  const w = el('div.sw');
  const draw = c => { w.replaceChildren(...(none ? [el('button', { type: 'button', title: 'None', class: !c ? 'on' : '', style: 'background:linear-gradient(135deg,#fff 46%,#d00 47%,#d00 53%,#fff 54%)', onclick: () => { draw(null); on(null); } })] : []),
    ...COLORS.map(x => el('button', { type: 'button', title: x, 'aria-label': 'Colour ' + x, class: x === c ? 'on' : '', style: 'background:' + x, onclick: () => { draw(x); on(x); } })),
    el('label', { title: 'Other colour' }, el('input', { type: 'color', value: c || '#000000', onchange: e => { draw(e.target.value); on(e.target.value); } }))); };
  draw(v); return w;
}

/** Runs a background task with a progress window. Resolves with its result, or null when cancelled. */
export async function task(promise) {
  const { job } = await promise;
  const bar = el('progress', { max: 1 }), note = el('div.note', { dir: 'auto' }), head = el('header', { textContent: 'Working…' });
  const btn = el('button.btn', { textContent: 'Cancel', onclick: () => { btn.disabled = true; note.textContent = 'Stopping…'; call('job_cancel', { job }); } });
  const back = el('div.back', {}, el('div.dlg', { role: 'dialog', 'aria-label': 'Progress' }, head, el('div.body', {}, bar, note), el('footer', {}, btn)));
  back.addEventListener('keydown', e => e.stopPropagation());
  let shown = false, wait = 60;
  try {
    for (;;) {
      const j = await call('job', { job });
      if (j.status === 'done') return j.result;
      if (j.status === 'cancelled') { toast('Cancelled. Nothing was changed.'); return null; }
      if (j.status === 'failed') throw new ApiError(j.error, j.code === 'NeedPassword' ? 'password' : undefined);
      if (!shown && wait > 150) { $('#layer').append(back); btn.focus(); shown = true; }
      head.textContent = j.title;
      if (!btn.disabled) note.textContent = (j.total ? `${Math.min(j.done + 1, j.total)} of ${j.total}. ` : '') + j.note;
      if (j.total) bar.value = j.done / j.total; else bar.removeAttribute('value');
      await new Promise(r => setTimeout(r, wait)); wait = Math.min(300, wait * 1.6);
    }
  } finally { back.remove(); }
}
