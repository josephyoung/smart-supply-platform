'use strict';
const $ = id => document.getElementById(id);
const paths = {
  market:'M3 18V6M3 18h18M6 13l5-5 4 3 6-7m-5 0h5v5',
  news:'M5 3h13v16a2 2 0 0 0 4 0V8h-4M5 3a2 2 0 0 0-2 2v13a3 3 0 0 0 3 3h14M7 8h7M7 12h7M7 16h4',
  building:'M2 21h20M5 21V5l10-3v19m0-13 5 2v11M9 8h2m-2 4h2m-2 4h2',
  person:'M17 7.5a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM3 21a9 7 0 0 1 18 0Z',
  search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5',
  filter:'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z',
  lock:'M5 10h14v11H5ZM8 10V7a4 4 0 1 1 8 0v3m-4 5v1',
  warehouse:'M3 21V8l9-5 9 5v13H3Zm4 0V11h10v10M7 14h10M7 17h10',
  globe:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM2 12h20M12 2Q3 12 12 22 21 12 12 2Z',
  wallet:'M20 7H5a2 2 0 0 1 0-4h12v4M3 5v14q0 2 2 2h15V7m0 5h-5v4h5',
  bill:'M5 3h14v18l-4-2-3 2-3-2-4 2ZM9 8h6m-6 5h4',
  truck:'M2 17V5h12v12H9m5-9h4l4 5v4h-2m-4 0h-2M9 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Zm11 0a2.5 2.5 0 1 1-5 0 2.5 2.5 0 0 1 5 0Z',
  support:'M4 13v-2a8 8 0 1 1 16 0v6q0 4-7 4M4 12h4v5H4Zm16 0h-4v5h4Z',
  service:'M4 5v6h6M4 11a8.5 8.5 0 1 1 2 7',
  left:'m15 5-7 7 7 7', up:'m5 12 7-7 7 7m-7-7v15',
  close:'m6 6 12 12M6 18 18 6',
  right:'m9 5 7 7-7 7',
  award:'M17 8a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM9 12 6 21l6-3 6 3-3-9',
  shield:'M12 2 3 6v5q0 7 9 11 9-4 9-11V6ZM8 11l3 3 5-5',
  trophy:'M7 3h10v6a5 5 0 0 1-10 0ZM7 5H3q0 7 5 7M17 5h4q0 7-5 7M12 14v6m-5 1h10',
  zoom:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5M7 10.5h7M10.5 7v7',
};
function icon(name) {
  return `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}
document.querySelectorAll('[data-icon]').forEach(el => el.insertAdjacentHTML('afterbegin',icon(el.dataset.icon)));

const tabs = [
  ['market','行情','market'], ['news','资讯','news'],
  ['company','企业','building'], ['services','我的','person']
];
$('nav').innerHTML = tabs.map(([key,label,symbol]) =>
  `<a href="#${key}" data-tab="${key}">${icon(symbol)}${label}</a>`).join('');
const services = [['wallet','支付结算'],['bill','开发票'],['truck','物流'],['support','客服'],['service','售后']];
$('shortcuts').innerHTML = services.map(([key,label]) =>
  `<button data-service="${key}"><span>${icon(key)}</span>${label}</button>`).join('');

let page, detailId;
const defaults = {series:'全部', stock:'不限', order:'默认排序'};
let filters = {...defaults};
let category = '全部';
const number = n => n.toLocaleString('en-US');
const qty = n => n == null ? '暂无' : n+' 台';
const photo = p => `<img src="assets/${p.image}.webp" alt="${p.name}">`;
const price = p => `<strong class="price"><small>¥</small>${number(p.price)}</strong>`;
function reference(p) {
  const quotes = p.references.filter(v => v != null);
  return quotes.length ? '$'+number(Math.min(...quotes))+(quotes.length>1?' 起':'') : '暂无';
}
function stocks(p) {
  return `<div class="stocks">
    <span>${icon('warehouse')}国内仓 <b>${qty(p.domestic)}</b></span>
    <span>${icon('globe')}海外仓 <b>${qty(p.overseas)}</b></span>
  </div>`;
}
const stamp = `<span class="stamp">${quote.updated} 更新</span>`;
const rate = `<span class="rate" title="1 USD = ${quote.rate} CNY">${icon('lock')}美元汇率 ${quote.rate.toFixed(4)}</span>`;
$('headline').innerHTML = `<h1>算力行情</h1><div class="meta">${stamp}${rate}</div>`;

function choices(id,items,selected) {
  const focused = $(id).contains(document.activeElement);
  $(id).innerHTML = items.map(item =>
    `<button data-value="${item}" aria-label="${item}" aria-pressed="${item===selected}">${item==='Ada Lovelace'?'Ada<span> Lovelace</span>':item}</button>`).join('');
  const picked = $(id).querySelector('[aria-pressed=true]');
  if (focused) picked.focus({preventScroll:true});
  $(id).scrollLeft = Math.max(0,picked.offsetLeft - $(id).clientWidth/2);
}
$('series').onclick = e => {
  const choice = e.target.closest('button');
  if (!choice) return;
  filters.series = choice.dataset.value;
  renderCatalog();
};
function renderCatalog() {
  const query = $('query').value;
  const terms = query.toLowerCase().trim().split(/\s+/);
  $('clear').hidden = !query;
  choices('series',['全部',...new Set(products.map(p=>p.series))],filters.series);
  const active = Object.keys(defaults).filter(key=>filters[key]!==defaults[key]);
  $('active-filters').hidden = !active.length;
  $('filters').classList.toggle('on',active.length>0);
  $('active-filters').innerHTML = active.map(key=>{
    const label = filters[key];
    return `<button data-remove-filter="${key}" aria-label="清除${label}">${label}${icon('close')}</button>`;
  }).join('')+'<button data-reset>清除筛选</button>';
  const matches = products.filter(p=>{
    if (filters.series!=='全部' && filters.series!==p.series) return false;
    if (filters.stock==='国内仓有货' && !(p.domestic>0)) return false;
    if (filters.stock==='海外仓有货' && !(p.overseas>0)) return false;
    if (filters.stock==='仅看有货' && !(p.domestic>0 || p.overseas>0)) return false;
    return terms.every(term=>('nvidia '+p.name+' '+p.series).toLowerCase().includes(term));
  });
  if (filters.order!=='默认排序') matches.sort((a,b)=>(a.price-b.price)*(filters.order==='价格从低到高'?1:-1));
  $('catalog').innerHTML = matches.length ? productCards(matches) :
    `<div class="empty">${icon('search')}<h2>未找到匹配的型号</h2><button data-reset>查看全部型号</button></div>`;
}
function productCards(items) {
  return items.map(p=>`<div class="model">
    <a id="model-${p.id}" href="#product/${p.id}">
      <div class="thumb">${photo(p)}</div>
      <div class="info"><div class="name"><h2>${p.name}</h2><span class="tag">${p.series}</span></div>
        <div>${price(p)}<small> / 台</small></div>
        <p>全球参考价　${reference(p)}</p></div>
      ${stocks(p)}
    </a>
  </div>`).join('');
}

function productView(p) {
  const places = ['中国大陆','北美','欧洲','亚太（不含中国大陆）'];
  $('product').innerHTML = `<div class="primary panel">
    <button class="zoom" aria-label="放大 ${p.name} 图片">${photo(p)}${icon('zoom')}</button>
    <div class="copy">
      <span class="tag">${p.series}</span><h1 tabindex="-1">${p.name}</h1>
      <p>${p.intro}</p>
      <div class="quote"><span>平台报价</span>${price(p)} / 台</div>
      ${stocks(p)}
    </div>
  </div>
  <section class="panel refs"><h2>全球参考价</h2>${rate}
    <dl>${places.map((place,i)=>{
      const v = p.references[i];
      return `<div><dt>${place}</dt><dd>${v==null?'暂无':`$${number(v)}<small>约 ¥${number(Math.round(v*quote.rate))}</small>`}</dd></div>`;
    }).join('')}</dl>
  </section>`;
  $('product').querySelector('.zoom').onclick = ()=>openSheet(p.name,photo(p),'viewer');
}
function storyPhoto(id,body=false) {
  return `<img src="assets/${body?'body-':''}${id}.webp" alt="${body?editorialAlt[id]:''}" data-backup="${body?'':'body-'}${id}">`;
}
document.addEventListener('error', e=>{
  const img = e.target;
  if (!img.matches?.('img[data-backup]')) return;
  const name = img.dataset.backup;
  if (name==='rack') delete img.dataset.backup;
  else img.dataset.backup = 'rack';
  img.alt = '资讯配图';
  img.src = 'assets/'+name+'.webp';
},true);
function byline(id) {
  const [,keyword,source,time] = articleMeta[id];
  return `<div class="byline"><span># ${keyword}</span>${source}<time datetime="2026-${time.replace(' ','T')}">${time}</time></div>`;
}
function newsView() {
  choices('categories',['全部','算力趋势','英伟达动态','海关政策','中美贸易'],category);
  const items = stories.filter(s=>category==='全部' || articleMeta[s.id][0]===category);
  $('stories').innerHTML = items.map(s=>
    `<a class="story" href="#article/${s.id}" id="story-${s.id}">${storyPhoto(s.id)}
      <div><h2>${s.title}</h2><p>${s.paragraphs[0]}</p>${byline(s.id)}</div>
    </a>`).join('');
}
$('categories').onclick = e=>{
  if (!e.target.matches('button')) return;
  category = e.target.textContent;
  newsView();
};
function articleView(s) {
  $('article').innerHTML = `<h1 tabindex="-1">${s.title}</h1>${byline(s.id)}
    <p>${s.paragraphs[0]}</p>${storyPhoto(s.id,true)}<p>${s.paragraphs[1]}</p>`;
}
function companyButton(item, className) {
  const button = document.createElement('button');
  button.className = className;
  const title = document.createElement('strong');
  title.textContent = item.title;
  button.append(title);
  button.onclick = () => {
    const body = document.createElement('div');
    body.className = 'company-copy';
    if (item.date) {
      const meta = document.createElement('p');
      meta.className = 'event-meta';
      meta.textContent = eventDescription(item);
      body.append(meta);
    }
    body.append(renderMarkdown(item.markdown));
    openSheet(item.title,body,'company-detail');
  };
  return button;
}

function renderTimeline(type) {
  choices('exhibition-types',['全部',...exhibitionTypes],type);
  const events = company.exhibitions.items.filter(item=>type==='全部' || item.type===type);
  $('timeline').replaceChildren(...events.map(item=>{
    const row = document.createElement('li');
    const button = companyButton(item,'event');
    const date = document.createElement('time');
    date.dateTime = date.textContent = item.date;
    const place = document.createElement('span');
    place.textContent = item.place;
    button.prepend(date);
    button.append(place);
    button.insertAdjacentHTML('beforeend',icon('right'));
    row.append(button);
    return row;
  }));
  if (!events.length) $('timeline').textContent = '暂无参展动态';
}

function strengthCard(item) {
  const card = document.createElement('article');
  card.className = 'strength';
  const title = document.createElement('h3');
  title.textContent = item.title;
  if (item.icon) title.insertAdjacentHTML('afterbegin',icon(item.icon));
  const body = document.createElement('div');
  body.className = 'company-copy';
  body.append(renderMarkdown(item.markdown));
  const cover = body.querySelector('img');
  if (cover) {
    const parent = cover.parentElement;
    card.append(cover);
    if (parent.matches('p') && !parent.childElementCount && !parent.textContent.trim()) parent.remove();
  }
  card.append(title,body);
  return card;
}

function renderCompany() {
  for (const key of ['intro','overview']) {
    $(key).replaceChildren(renderMarkdown(company[key].markdown));
  }
  $('strengths').replaceChildren(...company.strengths.items.map(strengthCard));
  $('credential-count').textContent = '共 '+company.credentials.items.length+' 项';
  $('credentials').replaceChildren(...company.credentials.items.map(item=>{
    const button = companyButton(item,'credential');
    button.insertAdjacentHTML('afterbegin',icon(item.icon || 'award'));
    button.insertAdjacentHTML('beforeend',icon('right'));
    return button;
  }));
  $('exhibition-types').onclick = e=>{
    const choice = e.target.closest('button');
    if (choice) renderTimeline(choice.dataset.value);
  };
  renderTimeline('全部');
}

function openSheet(title,content,mode='') {
  $('sheet-title').textContent = title;
  if (typeof content==='string') $('sheet-body').innerHTML = content;
  else $('sheet-body').replaceChildren(content);
  $('sheet').className = mode;
  $('sheet').showModal();
  $('sheet').scrollTop = 0;
}
$('close').onclick = ()=>$('sheet').close();
$('sheet').onclick = e=>{
  if (e.target!==$('sheet')) return;
  const r = $('sheet').getBoundingClientRect();
  if (e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) $('sheet').close();
};
$('filters').onclick = ()=>{
  function group(key,title,options) {
    return `<fieldset><legend>${title}</legend>${options.map(option=>
      `<label><input type="radio" name="${key}" value="${option}" ${filters[key]===option?'checked':''}><span>${option}</span></label>`).join('')}</fieldset>`;
  }
  openSheet('筛选与排序',`<form id="options">
    ${group('stock','仓库库存',['不限','仅看有货','国内仓有货','海外仓有货'])}
    ${group('order','平台报价',['默认排序','价格从低到高','价格从高到低'])}
    <div class="actions"><button type="button" data-reset>重置</button><button>确定</button></div>
  </form>`);
  $('options').onsubmit = e=>{
    e.preventDefault();
    const data = new FormData(e.target);
    filters = {...filters,stock:data.get('stock'),order:data.get('order')};
    $('sheet').close();
    renderCatalog();
  };
};
$('query').oninput = renderCatalog;
$('search').onsubmit = e=>{e.preventDefault(); $('query').blur();};
$('clear').onclick = ()=>{
  $('query').value='';
  renderCatalog();
  $('query').focus();
};
document.addEventListener('click', e=>{
  const b = e.target.closest('button');
  if (!b) return;
  if (b.dataset.service) {
    openSheet(b.textContent,`<p class="notice">${b.textContent}功能暂未开放</p>`);
  } else if (b.dataset.removeFilter) {
    const key = b.dataset.removeFilter;
    filters[key] = defaults[key];
    renderCatalog();
    const target = $('active-filters').querySelector('[data-remove-filter]') || $('filters');
    target.focus({preventScroll:true});
  } else if (b.hasAttribute('data-reset')) {
    if (b.closest('#options')) {
      $('options').elements.stock.value = defaults.stock;
      $('options').elements.order.value = defaults.order;
    } else {
      filters = {...defaults};
      $('query').value = '';
      renderCatalog();
    }
  }
});

function renderPage() {
  const detailTitle = {product:'型号详情',article:'资讯详情'}[page];
  document.body.classList.toggle('detail',!!detailTitle);
  $('back').hidden = $('subtitle').hidden = !detailTitle;
  $('subtitle').textContent = detailTitle || '';
  $('nav').querySelectorAll('a').forEach(a=>{
    if (a.dataset.tab===page) a.setAttribute('aria-current','page');
    else a.removeAttribute('aria-current');
  });
  for (const section of $('main').children) section.hidden = section.id!==page;
  if (page==='market') renderCatalog();
  if (page==='company' && !$('intro').hasChildNodes()) renderCompany();
  if (page==='product') productView(products.find(p=>p.id===detailId));
  if (page==='news') newsView();
  if (page==='article') articleView(stories.find(s=>s.id===detailId));
}
let pendingDetail;
document.addEventListener('click',e=>{
  const a = e.target.closest('a');
  if (!a || e.button!==0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  if (a.hash===location.hash) window.scrollTo(0,0);
  if (!/^#(product|article)\//.test(a.hash)) return;
  const list = {top:scrollY,focus:a.id,filters,query:$('query').value,category};
  history.replaceState(list,'');
  pendingDetail = a.hash;
});
function route() {
  $('sheet').close();
  const [key,id] = location.hash.slice(1).split('/');
  const isProduct = key==='product' && products.some(p=>p.id===id);
  const isArticle = key==='article' && stories.some(s=>s.id===id);
  page = isProduct || isArticle || tabs.some(([tab])=>tab===key) ? key : 'market';
  detailId = id;
  if (pendingDetail===location.hash) history.replaceState({fromList:true},'');
  pendingDetail = null;
  const state = history.state;
  if (state?.focus) {
    filters = state.filters;
    category = state.category;
    $('query').value = state.query;
  }
  renderPage();
  window.scrollTo(0,state?.top||0);
  const target = state?.focus ? $(state.focus) : $('main').querySelector(':scope > :not([hidden]) h1[tabindex]');
  target?.focus({preventScroll:true});
  updateTop();
}
$('back').onclick = ()=>{
  if (history.state?.fromList) history.back();
  else location.replace(page==='product'?'#market':'#news');
};
function updateTop() {
  $('to-top').hidden = scrollY < innerHeight/2;
}
$('to-top').onclick = ()=>{
  $('main').focus({preventScroll:true});
  window.scrollTo({top:0,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
};
window.addEventListener('scroll',updateTop,{passive:true});
window.addEventListener('resize',updateTop);
history.scrollRestoration='manual';
window.addEventListener('hashchange',route);
route();
