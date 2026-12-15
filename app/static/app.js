'use strict';
// Todo texto vindo das lojas passa por esc() antes de entrar no HTML.
const $ = s => document.querySelector(s);
const brl = v => Number(v).toLocaleString('pt-BR', {style: 'currency', currency: 'BRL'});
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
// Segunda barreira (o servidor já filtra): só links http(s).
// Cabeçalho exigido pela API (impede que outros sites a usem pelo seu navegador).
const API_HEADERS = {'X-Comparador': '1'};
// Servidor da API: vazio = mesmo endereço da página; no GitHub Pages vem de config.js.
const API = String(window.COMPARADOR_API || '').replace(/\/+$/, '');
const apiUrl = path => new URL(API + path, location.href);
const onPagesWithoutApi = !API && /\.github\.io$/.test(location.hostname);
const safeUrl = u => { try { const x = new URL(u); return /^https?:$/.test(x.protocol) ? x.href : null; } catch { return null; } };

// Cor estável por loja (mesma loja, mesma cor).
const hue = s => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
const swatch = s => `hsl(${hue(s)} 62% 48%)`;

const STATUS = {
  ok: n => `${n} ${n === 1 ? 'item' : 'itens'}`,
  blocked: () => 'bloqueou agora',
  error: () => 'erro',
  config: () => 'não configurado',
  quota: () => 'limite diário atingido',
};

let last = null;           // última resposta da API
let sortMode = 'price';    // 'price' | 'discount'
let shown = 24;            // quantos cards aparecem antes de "Mostrar mais"
const PAGE = 24;
let inflight = null;       // busca em andamento (cancelada se outra começar)

// ---------- Filtros de fonte ----------
if (!onPagesWithoutApi) {
  fetch(apiUrl('/api/stores'), {headers: API_HEADERS}).then(r => r.json()).then(list => {
    $('#opts').insertAdjacentHTML('afterbegin', list.map(s =>
      `<label class="toggle"><input type="checkbox" class="st" value="${esc(s.key)}" checked><span class="dot"></span>${esc(s.label)}</label>`).join(''));
  }).catch(() => { /* servidor fora do ar: a busca mostra a mensagem */ });
}

// ---------- Eventos ----------
$('#f').addEventListener('submit', e => { e.preventDefault(); run(); });
$('#suggest').addEventListener('click', e => {
  if (e.target.matches('.chip-btn')) { $('#q').value = e.target.textContent; run(); }
});
$('#results').addEventListener('click', e => {
  const b = e.target.closest('[data-sort]');
  if (b && last) { sortMode = b.dataset.sort; shown = PAGE; render(last); }
  if (e.target.closest('#more') && last) { shown += PAGE; render(last); }
});

const params = new URLSearchParams(location.search);
if (params.get('q')) { $('#q').value = params.get('q').slice(0, 120); setTimeout(run, 0); }

// ---------- Busca ----------
function setBusy(busy) {
  $('#go').disabled = busy;
  $('#go-label').textContent = busy ? 'Buscando' : 'Comparar';
}

function skeleton() {
  const card = `<div class="card loading" aria-hidden="true"><div class="thumb skel"></div><div class="skel l1"></div><div class="skel l2"></div><div class="skel l3"></div><div class="skel l4"></div></div>`;
  $('#status').innerHTML = '<span class="pill"><i></i>Consultando as lojas…</span>';
  $('#results').innerHTML = `<div class="grid">${card.repeat(8)}</div>`;
}

async function run() {
  const q = $('#q').value.trim(); if (q.length < 2) return;
  const sel = [...document.querySelectorAll('.st:checked')].map(i => i.value);
  const url = apiUrl('/api/search');
  url.searchParams.set('q', q);
  url.searchParams.set('strict', $('#strict').checked);
  url.searchParams.set('used', $('#used').checked);
  if (sel.length) url.searchParams.set('stores', sel.join(','));
  history.replaceState(null, '', '?q=' + encodeURIComponent(q));
  document.title = `${q} · Comparador de Preços`;
  $('#hero').classList.add('compact');
  if (onPagesWithoutApi) {
    $('#results').innerHTML = emptyState('Servidor ainda não configurado',
      'Esta página precisa do servidor de busca. Defina a variável API_URL no repositório (veja o README).');
    return;
  }
  // Cancela a busca anterior: a resposta antiga nunca sobrescreve a nova.
  if (inflight) inflight.abort();
  const ctrl = inflight = new AbortController();
  setBusy(true); skeleton();
  try {
    const r = await fetch(url, {signal: ctrl.signal, headers: API_HEADERS});
    let d = {};
    try { d = await r.json(); } catch { /* resposta não-JSON */ }
    if (ctrl !== inflight) return;
    if (!r.ok) {
      if (r.status === 429 || r.status === 400) throw new Error(typeof d.detail === 'string' ? d.detail : 'Busca inválida.');
      if (r.status === 422) throw new Error('Digite entre 2 e 120 caracteres.');
      throw new Error('O servidor teve um problema. Tente de novo em instantes.');
    }
    last = d; shown = PAGE; render(d);
  } catch (err) {
    if (err.name === 'AbortError' || ctrl !== inflight) return;
    $('#status').innerHTML = '';
    const msg = navigator.onLine === false ? 'Sem conexão com a internet.'
      : err instanceof TypeError ? (API
          ? 'Não foi possível falar com o servidor de busca. Ele pode estar iniciando (o plano gratuito "dorme"); tente de novo em 1 minuto.'
          : 'Não foi possível falar com o servidor. Ele está rodando? (.\\run.ps1)')
      : err.message;
    $('#results').innerHTML = emptyState('Não foi possível buscar', esc(msg));
  } finally {
    if (ctrl === inflight) { inflight = null; setBusy(false); }
  }
}

// ---------- Pedaços de HTML ----------
const emptyState = (title, text) => `<div class="empty">
  <div class="icon"><svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg></div>
  <h3>${title}</h3><p>${text}</p></div>`;

const thumb = p => {
  const u = safeUrl(p.image);
  return u ? `<div class="thumb"><img src="${esc(u)}" alt="" loading="lazy" referrerpolicy="no-referrer"></div>`
           : `<div class="thumb empty">sem foto</div>`;
};
const store = p => `<div class="store"><i class="sw" style="background:${swatch(p.store)}"></i><span>${esc(p.store)}</span></div>`;
const discount = p => p.regular_price && p.regular_price > p.price ? Math.round((1 - p.price / p.regular_price) * 100) : 0;
const tags = p => [
  discount(p) >= 3 ? `<span class="tag off">-${discount(p)}%</span>` : '',
  p.extra?.pix ? '<span class="tag pix">Pix</span>' : '',
  p.used ? '<span class="tag used">usado</span>' : '',
].join('');
const metaText = p => [p.installments, p.seller ? 'vendido por ' + p.seller : '', p.extra?.via ? 'via ' + p.extra.via : '']
  .filter(Boolean).map(esc).join(' · ');

function card(p, isBest) {
  const u = safeUrl(p.url);
  const tag = u ? 'a' : 'div';
  const href = u ? ` href="${esc(u)}" target="_blank" rel="noopener noreferrer"` : '';
  return `<${tag} class="card${isBest ? ' is-best' : ''}"${href}>
    ${thumb(p)}
    ${store(p)}
    <div class="t" title="${esc(p.title)}">${esc(p.title)}</div>
    <div class="meta">${tags(p)}${metaText(p)}</div>
    <div class="bottom">
      <div>${p.regular_price && p.regular_price > p.price ? `<div class="old">${brl(p.regular_price)}</div>` : ''}<div class="price">${brl(p.price)}</div></div>
      ${u ? '<span class="go">Ver loja →</span>' : ''}
    </div>
  </${tag}>`;
}

function bestBlock(b, all) {
  const u = safeUrl(b.url);
  const other = all.find(p => p.store !== b.store);
  const save = other ? `<div class="save">Economia de <b>${brl(other.price - b.price)}</b> em relação à próxima loja (${esc(other.store)})</div>` : '';
  return `<section class="best" aria-label="Melhor oferta">
    <div class="thumb">${safeUrl(b.image) ? `<img src="${esc(safeUrl(b.image))}" alt="" referrerpolicy="no-referrer">` : 'sem foto'}</div>
    <div>
      <span class="ribbon">★ Menor preço</span>
      <h2>${esc(b.title)}</h2>
      ${store(b)}
      ${save}
    </div>
    <div class="cta">
      <div>${b.regular_price && b.regular_price > b.price ? `<div class="old" style="text-decoration:line-through;color:var(--muted);font-size:13px">${brl(b.regular_price)}</div>` : ''}<div class="price-big">${brl(b.price)}</div></div>
      ${u ? `<a class="btn-link" href="${esc(u)}" target="_blank" rel="noopener noreferrer">Ir para a loja →</a>` : ''}
    </div>
  </section>`;
}

function storeRanking(ps) {
  const min = new Map();
  for (const p of ps) if (!min.has(p.store) || p.price < min.get(p.store)) min.set(p.store, p.price);
  const rows = [...min].sort((a, b) => a[1] - b[1]).slice(0, 12);
  if (rows.length < 2) return '';
  const max = rows[rows.length - 1][1];
  return `<aside class="side"><div class="panel">
    <h3>Menor preço por loja</h3><p>${min.size} lojas com este produto</p>
    <ol class="rank">${rows.map(([s, v]) => `<li>
      <div class="row"><span>${esc(s)}</span><b>${brl(v)}</b></div>
      <div class="bar"><i style="width:${Math.max(6, (v / max) * 100).toFixed(1)}%;background:${swatch(s)}"></i></div>
    </li>`).join('')}</ol>
  </div></aside>`;
}

function popularBlock(list) {
  if (!list || !list.length) return '';
  const firstFound = list.find(s => s.found);
  return `<section class="popular" aria-label="Lojas populares">
    <h3>Nas lojas populares <span>· menor preço encontrado em cada uma</span></h3>
    <div class="pop-grid">${list.map(s => {
      const u = safeUrl(s.url); if (!u) return '';
      const cls = s.found ? (s === firstFound ? 'pop cheapest' : 'pop') : 'pop missing';
      return `<a class="${cls}" href="${esc(u)}" target="_blank" rel="noopener noreferrer" title="${esc(s.title || 'Buscar na ' + s.name)}">
        <span class="name"><i style="background:${swatch(s.name)}"></i>${esc(s.name)}</span>
        ${s.found ? `<span class="val">${brl(s.price)}</span><span class="hint">Ver oferta →</span>`
                  : `<span class="val">Sem preço nesta busca</span><span class="hint">Buscar na loja →</span>`}
      </a>`;
    }).join('')}</div>
  </section>`;
}

// ---------- Render ----------
function render(d) {
  $('#status').innerHTML = d.stores.map(s =>
    `<span class="pill ${esc(s.status)}" title="${esc(s.error || '')}"><i></i>${esc(s.store)} <b>${esc((STATUS[s.status] || STATUS.error)(s.count))}</b></span>`).join('')
    + (d.cached ? '<span class="pill"><i></i>resultado recente (cache)</span>' : '');

  const ps = d.products;
  if (!ps.length) {
    $('#results').innerHTML = emptyState('Nenhum produto encontrado', 'Tente um termo mais simples ou desligue o filtro “Todas as palavras”.')
      + `<div style="margin-top:22px">${popularBlock(d.popular)}</div>`;
    return;
  }
  const byPrice = [...ps].sort((a, b) => a.price - b.price);
  const list = sortMode === 'discount' ? [...ps].sort((a, b) => discount(b) - discount(a) || a.price - b.price) : byPrice;
  const best = byPrice[0];
  const side = storeRanking(ps);

  $('#results').innerHTML = `${bestBlock(best, byPrice)}
    ${popularBlock(d.popular)}
    <div class="layout${side ? '' : ' single'}">
      <section>
        <div class="toolbar">
          <h3>Todas as ofertas <span class="count">(${ps.length})</span></h3>
          <div class="seg" role="group" aria-label="Ordenar">
            <button type="button" data-sort="price" aria-pressed="${sortMode === 'price'}">Menor preço</button>
            <button type="button" data-sort="discount" aria-pressed="${sortMode === 'discount'}">Maior desconto</button>
          </div>
        </div>
        <div class="grid">${list.slice(0, shown).map(p => card(p, p === best)).join('')}</div>
        ${list.length > shown ? `<div class="more-wrap"><button type="button" class="more" id="more">Mostrar mais ofertas (${list.length - shown} restantes)</button></div>` : ''}
      </section>
      ${side}
    </div>`;
}
