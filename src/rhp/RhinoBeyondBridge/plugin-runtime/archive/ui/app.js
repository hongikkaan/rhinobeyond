import {readPreference, savePreference} from './preferences.mjs';
import './preview-display.js';
import {modelPlacementAction, placementNotice} from './placement-state.mjs';
const $ = (id) => document.getElementById(id);
// The Rhino panel uses the same catalogue and viewer in a compact workspace.
const panelMode = new URLSearchParams(location.search).get('panel') === '1';
if (panelMode) document.documentElement.classList.add('rhino-panel');
if (panelMode) {
  document.querySelector('.panel-tools').hidden = false;
  $('panel-reload').addEventListener('click', () => location.reload());
  const browserLink = () => { $('panel-browser').href = '/' + location.hash; };
  window.addEventListener('hashchange', browserLink);
  browserLink();
}
const bridge = new URLSearchParams(location.search).get('bridge') || '';
const nativePlacement = panelMode && /^[a-f0-9]{32}$/.test(bridge);
if (nativePlacement) document.documentElement.classList.add('rhino-placement');
const canPlace = a => nativePlacement && Boolean(modelPlacementAction(a));
function placementButton(a) {
  return canPlace(a) ? '<button class="place-model" data-place="' + esc(a.id) + '" aria-label="' + esc(modelPlacementAction(a) + ' ' + a.name + ' in Rhino') + '">' + esc(modelPlacementAction(a)) + '</button>' :
    placementNotice(a) ? '<span class="placement-notice">' + esc(placementNotice(a)) + '</span>' : '';
}
function placeModel(id, drag = false) {
  const a = data?.assets.find(a => a.id === id);
  if (!a || !canPlace(a)) return;
  if ($('object-dialog').open) $('object-dialog').close();
  // Only the dock panel intercepts this navigation; no HTTP write API.
  location.href = '/rhinobeyond-action/' + bridge + '/' + (drag ? 'drag' : 'place') + '/original/' + encodeURIComponent(id);
}

const esc = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const human = (value) => String(value || '').replaceAll('_', ' ');
const external = (url) => { try { const u = new URL(url); return ['http:', 'https:'].includes(u.protocol) ? u.href : ''; } catch { return ''; } };
const link = (url, title, cls = '') => url ? `<a class="download ${cls}" href="${esc(url)}?download=1" ${panelMode ? 'target="_blank" rel="noopener"' : 'download'}>${esc(title)} ↙</a>` : '';
let data, selected, currentView = '3d', filter = 'all';
const drawingTabs = [['plan','Plan'],['front','Front'],['right','Right'],['sheet','A3 sheet']];
let saved;
try { saved = new Set(JSON.parse(readPreference('collection') || '[]')); } catch { saved = new Set(); }
const featured = ['gen-stool-bent-birch-3leg-1', 'gen-office-chair-1', 'gen-sofa-3-seat-1', 'gen-tree-conifer-1', 'gen-park-bench-1', 'gen-dining-table-rect-1', 'gen-person-standing-1', 'gen-washbasin-pedestal-1'];
const featuredOrder = new Map(featured.map((id, index) => [id, index]));
const catalogueNumbers = new WeakMap();

function updateSavedCount() {
  $('saved-total').textContent = [...saved].filter(id => data.assets.some(a => a.id === id)).length;
}
function toggleSaved(id) {
  saved.has(id) ? saved.delete(id) : saved.add(id);
  savePreference('collection', JSON.stringify([...saved]));
  updateSavedCount(); render();
  if (selected) updateSaveButton();
}
function updateSaveButton() {
  $('save-object').textContent = saved.has(selected.id) ? 'Saved to your collection −' : 'Save to your collection +';
  $('save-object').setAttribute('aria-pressed', saved.has(selected.id));
}
function render() {
  if (!data) return;
  const terms = $('search').value.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const category = $('category').value;
  const sort = $('sort').value;
  const assets = data.assets.filter(a => {
    const text = [a.name, a.id, a.category, a.variant, a.metadata.render_material_id, ...a.tags, ...a.roles].join(' ').toLowerCase();
    return terms.every(t => text.includes(t)) && (category === 'all' || a.category === category)
      && (filter === 'all' || filter === a.kind || filter === 'ready' && a.drawing || filter === 'saved' && saved.has(a.id));
  });
  assets.sort((a, b) => {
    if (sort === 'az') return a.name.localeCompare(b.name);
    if (sort === 'za') return b.name.localeCompare(a.name);
    return (featuredOrder.get(a.id) ?? 100) - (featuredOrder.get(b.id) ?? 100) || a.name.localeCompare(b.name);
  });
  $('result-count').textContent = `${String(assets.length).padStart(2,'0')} OF ${data.counts.assets} OBJECTS${filter === 'saved' ? ' / SAVED IN THIS BROWSER' : ''}`;
  $('empty').hidden = assets.length > 0;
  $('grid').innerHTML = assets.map(a => `<article class="card">
    <button class="card-save" data-save="${esc(a.id)}" aria-label="${saved.has(a.id) ? 'Unsave' : 'Save'} ${esc(a.name)}" aria-pressed="${saved.has(a.id)}">${saved.has(a.id) ? '−' : '+'}</button>
    <button class="card-open" data-open="${esc(a.id)}" aria-label="Explore ${esc(a.name)}">
      <div class="card-stage" ${a.kind === 'model' ? `data-asset-id="${esc(a.id)}"` : ''} ${canPlace(a) ? `data-drag="${esc(a.id)}" title="Drag into a Rhino viewport; Esc cancels"` : ''}><span class="card-index">${catalogueNumbers.get(a)}</span>${a.preview ? `<img src="${esc(a.preview)}" alt="${esc(a.name)}" loading="lazy" draggable="false">` : `<div class="placeholder">${esc(a.format.toUpperCase())}<small>${a.available ? 'LOCAL FILE' : 'FILE NOT INSTALLED'}</small></div>`}<span class="card-format">${esc(a.format.toUpperCase())}</span>${a.drawing ? '<span class="card-status">' + (a.drawing_ready ? 'DRAWING-READY' : 'DRAWING PACKAGE') + '</span>' : ''}</div>
      <div class="card-name"><span>${esc(a.name)}</span><span aria-hidden="true">↗</span></div><div class="card-sub"><span>${esc(human(a.category))}</span><span>${a.kind === 'model' ? '3D MODEL' : 'DRAWING ELEMENT'}</span></div>
    </button>${placementButton(a)}</article>`).join('');
  $('grid').querySelectorAll('img').forEach(img => img.addEventListener('error', () => {
    img.replaceWith(Object.assign(document.createElement('span'), {className:'placeholder', textContent:'No preview'}));
  }, {once:true}));
  window.rhinoBeyondPreviewCards(assets);
}

function meshEvidence(a) {
  const captured = a.provenance?.recorded_generation?.captured_generation;
  if (!captured) return '';
  const d = captured.derivation, q = d.quality;
  const count = n => Number(n).toLocaleString('en');
  return `<details open><summary>Mesh detail</summary><dl><dt>Library triangles</dt><dd>${count(q.triangles)}</dd><dt>Source triangles</dt><dd>${count(d.source_triangles)}</dd><dt>Connected parts</dt><dd>${count(q.connected_components)}</dd><dt>Open boundary edges</dt><dd>${count(q.boundary_edges)}</dd><dt>Other non-manifold edges</dt><dd>${count(q.nonmanifold_edges_excluding_boundary)}</dd></dl><p>This original source mesh is available for conversion to a registered 3DM asset.</p><p>Geometry edition with RhinoBeyond material colours. Fine woven, bark or leaf textures are not included. Self-intersections have not been tested.</p><p>${esc(captured.reference_review)}</p>${link(a.generation_image,'Generated reference image')}</details>`;
}
function evidence(a) {
  const p = a.provenance;
  const g = p?.recorded_generation || {};
  const origin = external(a.source_url);
  const dl = (label, value) => value ? `<dt>${esc(label)}</dt><dd>${esc(value)}</dd>` : '';
  return `<details open><summary>Source & attribution</summary><p>${esc(a.publisher)}<br>${esc(a.license)}</p>${origin ? `<p><a href="${esc(origin)}" target="_blank" rel="noopener noreferrer">${a.kind === 'model' ? 'Generation provider' : 'Original source'} ↗</a></p>` : '<p>No external source link recorded.</p>'}${p ? `<dl>${dl('Generated', g.generated_at)}${dl('Mesh model',g.mesh_model)}${dl('Mesh task ID', g.mesh_task_id)}${dl('Image provider',p.image_generation?.provider)}${dl('Image task / job ID',p.image_generation?.id)}</dl><p>${esc(p.rights_evidence)}</p>` : '<p>Representation-only element. Check the original source terms for project use. Downloaded community files are local to this installation and are excluded from the distributable plugin.</p>'}</details>
    ${p ? `<details><summary>Generation prompt & evidence gaps</summary><p>${esc(g.prompt || 'Prompt not recorded.')}</p><ul>${p.evidence_gaps.map(gap => `<li>${esc(gap)}</li>`).join('')}</ul><p>Reference directories are research leads; they are not evidence of inputs used for this model.</p></details>` : ''}
    ${a.drawing ? `<details><summary>Drawing method & limitations</summary><p>SVGs carry paper scale. DXF geometry uses full-size millimetres. On-screen previews fit the viewer.</p><ul>${a.drawing.source.limitations.map(s => `<li>${esc(s)}</li>`).join('')}</ul><p>Geometry fingerprint: ${esc(a.drawing.source.geometry_sha256)}</p>${link(a.drawing.record,'Drawing record')}</details>` : '<details><summary>Drawing availability</summary><p>No derived drawing package is attached to this object. Register or refresh the source 3DM to generate its projection package.</p></details>'}
    <details><summary>Object record</summary><dl>${dl('Object ID',a.id)}${dl('MCP resource',a.uri)}${dl('Drawing roles',a.roles.map(human).join(', '))}${dl('Model SHA-256',a.metadata.sha256)}</dl><p>The record connects this object’s files, dimensions and source history.</p>${link(a.record_url,'Complete record JSON')}${link(a.contract,'Spatial contract')}</details>`;
}
function drawingOptions(drawing, view) {
  if (!drawing) return [];
  if (view === 'sheet') return drawing.sheets.filter(rep => rep.svg);
  return drawing.views.filter(rep => rep.view === view && (rep.svg || rep.dxf));
}
function openObject(id) {
  const a = data.assets.find(a => a.id === id);
  if (!a) return;
  selected = a;
  currentView = a.format === 'glb' && (a.model || a.source_file) ? '3d' : 'preview';
  $('object-number').textContent = `OBJECT / ${catalogueNumbers.get(a)}`;
  $('object-kind').textContent = `${a.format === '3dm' ? 'MODEL ASSET / 3D' : a.kind === 'model' ? 'GLB MODEL' : 'DRAWING ELEMENT'} / ${human(a.category).toUpperCase()}`;
  $('object-title').textContent = a.name;
  $('object-variant').textContent = a.variant;
  $('object-tags').innerHTML = a.tags.map(t => `<span>${esc(t)}</span>`).join('');
  $('dimensions').innerHTML = ['width','depth','height'].map(k => `<div><b>${a.dimensions_mm[k] == null ? '—' : Number(a.dimensions_mm[k]).toLocaleString('en', {maximumFractionDigits:1})}</b><span>${k.toUpperCase()} / MM</span></div>`).join('');
  $('dimension-basis').textContent = human(a.dimension_basis) + '. ' + (a.kind === 'model' ? 'Model dimensions; not a product specification.' : 'Verify scale before placement.');
  $('object-evidence').innerHTML = meshEvidence(a) + evidence(a);
  const tabs = [[currentView, currentView === '3d' ? '3D model' : a.format === 'svg' ? '2D element' : 'File'],
    ...drawingTabs.filter(([view]) => drawingOptions(a.drawing, view).length)];
  $('scale').replaceChildren();
  $('view-tabs').innerHTML = tabs.map(([id,title]) => `<button data-view="${id}" aria-pressed="false">${title}</button>`).join('');
  updateSaveButton(); renderViewer();
  if (!$('object-dialog').open) $('object-dialog').showModal();
  $('object-dialog').scrollTop = 0;
}
function renderViewer() {
  const a = selected, scaleInput = $('scale'), viewer = $('viewer');
  const isDrawing = !['3d','preview'].includes(currentView);
  const options = drawingOptions(a.drawing, currentView);
  const scales = [...new Set(options.map(rep => rep.scale))].sort((a, b) => a - b);
  const previousScale = Number(scaleInput.value);
  const scale = scales.includes(previousScale) ? previousScale : scales[0];
  if (isDrawing) {
    scaleInput.replaceChildren(...scales.map(s => new Option(`1:${s}`, s)));
    scaleInput.value = scale;
  }
  const rep = options.find(rep => rep.scale === scale);
  $('object-preview-status').hidden = currentView !== '3d';
  viewer.replaceChildren();
  viewer.classList.toggle('drawing-view', isDrawing || a.format === 'svg');
  $('scale-wrap').hidden = !isDrawing;
  $('view-tabs').querySelectorAll('button').forEach(b => { b.classList.toggle('active', b.dataset.view === currentView); b.setAttribute('aria-pressed', b.dataset.view === currentView); });
  if (currentView === '3d') {
    const model = document.createElement('model-viewer');
    model.setAttribute('src',a.model || a.source_file); model.setAttribute('alt',`Interactive 3D model of ${a.name}`);
    model.setAttribute('camera-controls',''); model.setAttribute('touch-action','pan-y');
    model.setAttribute('shadow-intensity','0.5'); model.setAttribute('exposure','1.1');
    model.setAttribute('scale','0.001 0.001 0.001'); model.setAttribute('interaction-prompt','none');
    model.setAttribute('camera-orbit','35deg 70deg auto');
    if(a.preview) model.setAttribute('poster',a.preview);
    $('viewer-caption').textContent = 'Loading model…';
    model.addEventListener('load',() => { if(currentView === '3d') $('viewer-caption').textContent='DRAG TO ORBIT · SCROLL TO ZOOM'; },{once:true});
    model.addEventListener('error',() => { if(currentView === '3d') { const notice=document.createElement('p');notice.className='viewer-notice';notice.textContent='3D preview unavailable. You can still download the GLB.';viewer.append(notice);$('viewer-caption').textContent='Preview unavailable'; } },{once:true});
    viewer.append(model);
    window.rhinoBeyondPreviewModel(model);
  } else {
    const url = isDrawing ? rep?.svg : a.preview;
    if(url) { const img=document.createElement('img');img.src=url;img.alt=`${a.name} — ${currentView === 'preview' ? 'drawing element' : currentView}, ${isDrawing ? '1:'+scale : ''}`;viewer.append(img); }
    else { viewer.innerHTML=`<div class="placeholder">${esc(a.format.toUpperCase())}<small>${a.available ? 'OPEN THE LOCAL FILE IN YOUR CAD APPLICATION' : 'FILE NOT INSTALLED'}</small></div>`; }
    $('viewer-caption').textContent = isDrawing ? `${currentView.toUpperCase()} / 1:${scale} · FITTED PREVIEW${rep?.method === 'raster_projection' ? ' · APPROXIMATED' : ''}` : a.preview ? 'DRAWING ELEMENT · FITTED PREVIEW' : 'No browser preview for this file.';
  }
  const drawingLinks = isDrawing ? (currentView === 'sheet' ? link(rep?.svg,`A3 sheet 1:${scale}`,'primary') : link(rep?.svg,`${human(currentView)} SVG`,'primary')+link(rep?.dxf,`${human(currentView)} DXF`)) : '';
  $('downloads').innerHTML = placementButton(a) + drawingLinks + link(a.model || a.source_file, (a.source_only ? 'Download source ' : 'Download ') + a.format.toUpperCase(), isDrawing ? '' : 'primary') + link(a.record_url,'Record JSON') + (!a.available && !a.source_available ? '<p class="small-note">Source file is not installed. See the original source below.</p>' : '');
}

function renderSources() {
  $('source-list').innerHTML = data.sources.map((s,i) => `<article class="source-row"><span>${String(i+1).padStart(2,'0')}</span><div><h2>${esc(s.title)}</h2><p class="source-meta">${esc(s.formats.join(' / ').toUpperCase())}</p></div><div><p>${esc(s.notes)}</p><p class="source-meta">ACCESS / ${esc(s.access)}<br>REUSE / ${esc(s.redistribution)}</p></div><div class="source-links">${external(s.url) ? `<a href="${esc(external(s.url))}" target="_blank" rel="noopener noreferrer">Visit source ↗</a>` : ''}${external(s.terms_url) ? `<a href="${esc(external(s.terms_url))}" target="_blank" rel="noopener noreferrer">Source terms ↗</a>` : ''}</div></article>`).join('');
}
function route() {
  const hash = location.hash.slice(1), page = ['home','library','karamba','sources','about'].includes(hash) ? hash : hash.startsWith('asset=') || hash === 'collection' ? 'library' : 'home';
  for(const name of ['home','library','karamba','sources','about']) $(name+'-page').hidden = name !== page;
  document.querySelectorAll('[data-page]').forEach(a => { if(a.dataset.page === page) a.setAttribute('aria-current','page');else a.removeAttribute('aria-current'); });
  if(data && hash.startsWith('asset=')) { let id;try{id=decodeURIComponent(hash.slice(6));}catch{return;}openObject(id); }
  else if($('object-dialog').open) $('object-dialog').close();
  if(['home','library','karamba','sources','about'].includes(hash)) window.scrollTo(0,0);
}
async function load() {
  $('load-error').hidden=true;
  try {
    const response = await fetch('/api/catalogue');
    if(!response.ok) throw new Error(`Archive responded with ${response.status}.`);
    data = await response.json();
    data.assets.forEach((asset, index) => catalogueNumbers.set(asset, String(index + 1).padStart(3, '0')));
    $('library-status').hidden = data.library_status?.status !== 'error';
    $('library-status').textContent = data.library_status?.message || '';
    if(data.distribution === 'rhino') document.querySelector('.technical').textContent = 'Run BeyondLibrary in Rhino to open the dockable panel. Reload reads registered assets on this computer and keeps the included source files available. Keep Rhino open while browsing.';
    $('asset-count').textContent=String(data.counts.assets).padStart(3,'0');
    $('all-total').textContent=data.counts.assets;
    $('model-count').textContent=String(data.counts.models).padStart(2,'0');
    $('home-model-count').textContent=data.counts.models+' MODELS · LINKED DRAWINGS · SOURCE RECORDS';
    $('element-count').textContent=String(data.counts.elements).padStart(2,'0');
    $('view-count').textContent=String(data.counts.views).padStart(2,'0');
    $('edition-version').textContent='V. '+data.version.toUpperCase();
    $('footer-version').textContent='RhinoBeyond / '+data.version.toUpperCase();
    $('category').innerHTML='<option value="all">All categories</option>'+[...new Set(data.assets.map(a=>a.category))].sort().map(c=>`<option value="${esc(c)}">${esc(human(c))}</option>`).join('');
    $('placement-tools').hidden = !nativePlacement;
    if (panelMode) {
      $('search').placeholder = 'Search models & drawings…';
      document.querySelector('[data-filter="model"]').textContent = '3D';
      document.querySelector('[data-filter="ready"]').textContent = 'With views';
      document.querySelector('[data-filter="element"]').textContent = '2D';
    }
    updateSavedCount();render();renderSources();route();
  } catch(error) { $('load-error').hidden=false;$('error-message').textContent=error.message;$('result-count').textContent='Archive unavailable'; }
}
$('search').addEventListener('input',render);
$('category').addEventListener('change',render);
$('sort').addEventListener('change',render);
document.querySelector('.filters').addEventListener('click',e=> {const b=e.target.closest('[data-filter]');if(!b)return;filter=b.dataset.filter;document.querySelectorAll('[data-filter]').forEach(x=>{x.classList.toggle('active',x===b);x.setAttribute('aria-pressed',x===b);});render();});
let dragCandidate = null, suppressClickUntil = 0;
$('grid').addEventListener('pointerdown', e => {
  const target = e.target.closest('[data-drag]');
  if (e.button === 0 && target) dragCandidate = {id:target.dataset.drag,x:e.clientX,y:e.clientY};
});
document.addEventListener('pointermove', e => {
  if (!dragCandidate) return;
  if (!(e.buttons & 1)) { dragCandidate = null; return; }
  if (Math.hypot(e.clientX-dragCandidate.x,e.clientY-dragCandidate.y) < 6) return;
  const id = dragCandidate.id; dragCandidate = null; suppressClickUntil = Date.now()+800;
  e.preventDefault(); placeModel(id, true);
});
document.addEventListener('pointerup', () => { dragCandidate = null; });
document.addEventListener('pointercancel', () => { dragCandidate = null; });
$('grid').addEventListener('dragstart', e => e.preventDefault());
$('grid').addEventListener('click',e=>{
  if (Date.now() < suppressClickUntil) { e.preventDefault(); return; }
  const place=e.target.closest('[data-place]');if(place){placeModel(place.dataset.place);return;}
  const save=e.target.closest('[data-save]');if(save){toggleSaved(save.dataset.save);return;}
  const open=e.target.closest('[data-open]');if(open)location.hash='asset='+encodeURIComponent(open.dataset.open);
});
$('downloads').addEventListener('click', e => { const b=e.target.closest('[data-place]');if(b)placeModel(b.dataset.place); });
$('view-tabs').addEventListener('click',e=>{const b=e.target.closest('[data-view]');if(b){currentView=b.dataset.view;renderViewer();}});
$('scale').addEventListener('change',renderViewer);
$('save-object').addEventListener('click',()=>toggleSaved(selected.id));
$('close-dialog').addEventListener('click',()=>$('object-dialog').close());
$('object-dialog').addEventListener('close',()=>{$('viewer').replaceChildren();if(location.hash.startsWith('#asset='))history.replaceState(null,'','#library');});
$('reset-filters').addEventListener('click',()=>{$('search').value='';$('category').value='all';document.querySelector('[data-filter="all"]').click();$('search').focus();});
$('retry').addEventListener('click',load);
document.addEventListener('keydown',e=>{if(e.key==='/'&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName)&&!$('object-dialog').open){e.preventDefault();location.hash='collection';$('search').focus();}});
window.addEventListener('hashchange',route);
route();
load();
