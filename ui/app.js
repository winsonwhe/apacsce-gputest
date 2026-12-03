'use strict';
const state = {nodes: [], runs: [], catalog: null, current: null, timer: null, compare: new Set()};
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
async function api(path, payload) {
  const response = await fetch(path, payload === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}
function notice(message) { const t=$('toast'); t.textContent=message; t.classList.add('show'); setTimeout(()=>t.classList.remove('show'),4000); }
function view(name) { document.querySelectorAll('.view').forEach(el=>el.classList.toggle('active-view',el.id===`view-${name}`)); document.querySelectorAll('.nav-item').forEach(el=>el.classList.toggle('active',el.dataset.view===name)); $('page-title').textContent=({overview:'Overview',nodes:'GPU nodes','new-run':'New test run',catalog:'Test catalog',history:'Run history'})[name]; if(name==='catalog') renderCatalog(); }
function renderNodes() {
  const input=$('node-input'), save=$('save-nodes'), edit=$('edit-nodes');
  input.value=state.nodes.map(n=>`${n.user ? n.user+'@' : ''}${n.host}${n.port!==22 ? ':'+n.port : ''}`).join('\n');
  const locked=state.nodes.length>0;
  input.disabled=locked;
  save.hidden=locked;
  edit.hidden=!locked;
  $('node-grid').innerHTML=state.nodes.map(n=>`<article class="panel node-card"><div class="node-card-header"><div class="node-card-title"><span class="node-avatar">G</span><div><h3>${escapeHtml(n.host)}</h3><p>${escapeHtml(n.user || 'Default SSH user')} · port ${n.port}</p></div></div><span class="status-pill skip">Configured</span></div></article>`).join('') || '<p class="help">No nodes configured yet.</p>';
  $('node-select-list').innerHTML=state.nodes.map(n=>`<label class="node-checkbox"><input type="checkbox" value="${escapeHtml(n.host)}" checked> ${escapeHtml(n.host)}</label>`).join('') || '<p class="help">No target nodes configured. <button class="text-button" type="button" data-view="nodes">Configure nodes</button></p>';
}
function renderChecks() {
  const level = $('level').value;
  const selected = new Set(state.catalog.levels[`${$('sku').value}_${level}`] || state.catalog.levels[level] || []);
  $('checks-list').innerHTML=state.catalog.checks.filter(c=>selected.has(c.name)).map(c=>`<div class="check-row readonly"><div><strong>${escapeHtml(c.name)}</strong><small>${c.multi_host?'Multi-host · ':''}${escapeHtml(c.skus ? c.skus.join(', ') : 'All SKUs')}</small></div><span class="check-category">${escapeHtml(c.category)}</span></div>`).join('') || '<p class="help">No checks are configured for this selection.</p>';
  updateCount();
}
function updateCount(){ $('check-count').textContent=document.querySelectorAll('#checks-list .check-row').length; }
function renderCatalog(){
  if(!state.catalog) return;
  const levels=state.catalog.level_options || ['ubuntu_basic','ubuntu_extended','custom_image_basic','custom_image_extended'];
  const grouped=state.catalog.checks.reduce((map, check)=>{(map[check.category] ||= []).push(check); return map;}, {});
  $('catalog-list').innerHTML=Object.entries(grouped).map(([category, checks])=>`<section class="catalog-group"><div class="catalog-group-header"><h3>${escapeHtml(category)}</h3><span>${checks.length} checks</span></div>${checks.map(c=>{
    const configured=[];
    for(const sku of state.catalog.skus){ for(const level of levels){ if((c.levels?.[sku]?.[level]||[]).includes(c.name)) configured.push(`${sku} · ${level}`); } }
    return `<div class="catalog-row"><div><strong>${escapeHtml(c.name)}</strong><small>${c.multi_host?'Multi-host':'Single-host'}${c.skus?.length?' · '+escapeHtml(c.skus.join(', ')):''}</small></div><div class="catalog-levels">${configured.length?configured.map(x=>`<span>${escapeHtml(x)}</span>`).join(''):'<span>Not in a preset</span>'}</div></div>`;
  }).join('')}</section>`).join('') || '<p class="empty">No checks registered.</p>';
}
function renderRuns(){
  const rows=state.runs.map(r=>`<tr><td><input class="run-compare" type="checkbox" data-compare="${escapeHtml(r.id)}" ${state.compare.has(r.id)?'checked':''} aria-label="Select ${escapeHtml(r.title || r.id.slice(0,12))} for comparison"></td><td><button class="text-button" data-run="${escapeHtml(r.id)}">${escapeHtml(r.title || r.id.slice(0,12))}</button></td><td>${new Date(r.created_at*1000).toLocaleString()}</td><td>${escapeHtml(r.sku)} / ${escapeHtml(r.level)}</td><td>${r.nodes.length}</td><td>${escapeHtml(r.status)}</td></tr>`).join('');
  const table=`<div class="history-toolbar"><span>Select 2 or 3 runs to compare</span><button class="button secondary" id="compare-runs" ${state.compare.size < 2 || state.compare.size > 3 ? 'disabled' : ''}>Compare selected</button></div><table><thead><tr><th>Select</th><th>Title</th><th>Created</th><th>Profile</th><th>Nodes</th><th>Job status</th></tr></thead><tbody>${rows}</tbody></table>`;
  $('history-table').innerHTML=state.runs.length?table:'<p class="empty">No runs yet.</p>';
  $('recent-runs').innerHTML=state.runs.length?table:'<p class="empty">No runs yet. Configure a node and start a validation run.</p>';
  $('stats').innerHTML=[['Configured nodes',state.nodes.length],['Total runs',state.runs.length],['Running',state.runs.filter(r=>['created','running'].includes(r.status)).length],['Completed jobs',state.runs.filter(r=>r.status==='completed').length]].map(([label,value])=>`<article class="stat-card"><div class="stat-label">${label}</div><div class="stat-value">${value}</div></article>`).join('');
}
async function compareRuns(){
  if(state.compare.size < 2 || state.compare.size > 3) return notice('Select 2 or 3 runs to compare.');
  const runs=await Promise.all([...state.compare].map(id=>api(`/api/runs/${id}`)));
  const names=[...runs].map(x=>x.job.title || x.job.id.slice(0,12));
  const maps=runs.map(x=>Object.fromEntries((x.result?.checks||[]).map(c=>[c.name,c])));
  const checks=[...new Set(maps.flatMap(m=>Object.keys(m)))].sort();
  $('compare-table').innerHTML=`<table><thead><tr><th>Check</th>${names.map(n=>`<th>${escapeHtml(n)}</th>`).join('')}</tr></thead><tbody>${checks.map(name=>`<tr><td><strong>${escapeHtml(name)}</strong></td>${maps.map(m=>{const c=m[name]; return `<td>${c?`<span class="status-pill ${escapeHtml(String(c.status).toLowerCase())}">${escapeHtml(c.status)}</span><small class="compare-message">${escapeHtml(c.message||'')}</small>`:'<span class="muted">—</span>'}</td>`}).join('')}</tr>`).join('')}</tbody></table>`;
  $('compare-panel').hidden=false;
}

async function refresh(){ const [n,r]=await Promise.all([api('/api/nodes'),api('/api/runs')]); state.nodes=n.nodes; state.runs=r.runs; renderNodes(); renderRuns(); }
function renderResults(checks, jobStatus) {
  if (!checks.length) {
    $('result-summary').innerHTML = `<p class="result-empty">${['created', 'running'].includes(jobStatus) ? 'Results will appear when the run finishes.' : 'No check results available for this run. See the run log for details.'}</p>`;
    $('result-checks').innerHTML = '';
    return;
  }
  const groups = [
    {status:'PASS', label:'Passed', color:'#18845a'},
    {status:'FAIL', label:'Failed', color:'#b5474f'},
    {status:'WARN', label:'Warnings', color:'#a96d12'},
    {status:'SKIP', label:'Skipped', color:'#8795a2'},
  ];
  const known = new Set(groups.map(group => group.status));
  if (checks.some(check => !known.has(check.status))) groups.push({status:'OTHER', label:'Other', color:'#596777'});
  let offset = 0;
  const segments = groups.map(group => {
    group.count = checks.filter(check => group.status === 'OTHER' ? !known.has(check.status) : check.status === group.status).length;
    const start = offset;
    offset += group.count / checks.length * 100;
    return `${group.color} ${start}% ${offset}%`;
  });
  const description = groups.map(group => `${group.label}: ${group.count}`).join(', ');
  $('result-summary').innerHTML = `<div class="result-overview"><div class="result-chart" role="img" aria-label="${escapeHtml(`Check results: ${description}`)}" style="background:conic-gradient(${segments.join(',')})"><div class="result-chart-center"><strong>${checks.length}</strong><span>checks</span></div></div><div class="result-breakdown"><div><h3>Check results</h3><p>Results by check status</p></div><div class="result-counts">${groups.map(group => `<div class="result-count"><span class="result-swatch" style="background:${group.color}"></span><span>${group.label}</span><strong>${group.count}</strong></div>`).join('')}</div></div></div><h3 class="result-list-title">Check details <span>${checks.length}</span></h3>`;
  $('result-checks').innerHTML=checks.map(c=>`<details class="result-check"><summary><span class="status-pill ${escapeHtml(String(c.status || '').toLowerCase())}">${escapeHtml(c.status)}</span> ${escapeHtml(c.name)} — ${escapeHtml(c.message)}</summary><pre>${escapeHtml(JSON.stringify({metrics:c.metrics,thresholds:c.thresholds,hints:c.hints},null,2))}</pre>${c.raw_output_file?`<a class="text-button" target="_blank" rel="noopener" href="/api/runs/${idForRaw()}/raw?file=${encodeURIComponent(c.raw_output_file)}">Open raw command and output →</a>`:''}</details>`).join('');
}
function idForRaw() { return encodeURIComponent(state.current); }
async function details(id){
  state.current=id; const data=await api(`/api/runs/${id}`); const job=data.job; view('history'); $('run-detail').hidden=false; $('detail-title-input').value=job.title || `Run ${id.slice(0,12)}`; $('detail-status').textContent=`${job.status} · ${job.sku} / ${job.level}`; $('run-log').textContent=data.log || 'Waiting for output…'; $('report-link').href=`/api/runs/${id}/markdown`; $('report-link').hidden=!data.result;
  renderResults(data.result?.checks || [], job.status);
  clearTimeout(state.timer); if(['created','running'].includes(job.status)) state.timer=setTimeout(()=>details(id).catch(e=>notice(e.message)),2000);
}
function parseNodes(text){return text.split(/\n/).map(x=>x.trim()).filter(Boolean).map(line=>{const m=line.match(/^(?:([A-Za-z0-9_][A-Za-z0-9_.-]*)@)?([A-Za-z0-9_][A-Za-z0-9_.-]*)(?::(\d+))?$/); if(!m)throw new Error(`Invalid target: ${line}`); return {host:m[2],user:m[1]||'',port:m[3]?Number(m[3]):22};});}
document.addEventListener('click',async e=>{try{const nav=e.target.closest('[data-view]');if(nav){view(nav.dataset.view);return}const run=e.target.closest('[data-run]');if(run){await details(run.dataset.run);return}if(e.target.id==='save-nodes'){await api('/api/nodes',{nodes:parseNodes($('node-input').value)});await refresh();notice('Nodes saved.')}if(e.target.id==='edit-nodes'){$('node-input').disabled=false;$('save-nodes').hidden=false;$('edit-nodes').hidden=true;$('node-input').focus();}if(e.target.id==='upload-key'){const file=$('ssh-key').files[0];if(!file)throw new Error('Choose a private key file first.');await api('/api/ssh-key',{private_key:await file.text()});$('ssh-key').value='';notice('Private key stored on controller.')}if(e.target.id==='save-key-content'){const key=$('private-key-content').value.trim();if(!key)throw new Error('Paste a private key first.');await api('/api/ssh-key',{private_key:key+'\n'});$('private-key-content').value='';notice('Private key stored on controller.')}if(e.target.id==='compare-runs'){await compareRuns();return}if(e.target.matches('.run-compare')){if(e.target.checked)state.compare.add(e.target.dataset.compare);else state.compare.delete(e.target.dataset.compare);renderRuns();return}if(e.target.id==='save-title'){const title=$('detail-title-input').value.trim();const result=await api(`/api/runs/${state.current}`,{title});state.runs=state.runs.map(r=>r.id===state.current?result.job:r);renderRuns();$('detail-title-input').value=result.job.title;notice('Title saved.');return}if(e.target.id==='start-run'){const nodes=[...document.querySelectorAll('#node-select-list input:checked')].map(x=>x.value);if(!nodes.length)throw new Error('Select at least one target node. Configure nodes under GPU nodes if the list is empty.');if(!confirm('Start real GPU tests on the selected nodes?'))return;const result=await api('/api/runs',{title:$('run-title').value.trim(),sku:$('sku').value,level:$('level').value,network_mode:$('network').value,nodes,dry_run:false,mock:false});await refresh();await details(result.job.id)}}catch(error){notice(error.message)}});
document.addEventListener('change',e=>{if(e.target.id==='level'||e.target.id==='sku')renderChecks();});
(async()=>{try{state.catalog=await api('/api/checks');$('sku').innerHTML=state.catalog.skus.map(s=>`<option value="${escapeHtml(s)}" ${s==='gb300'?'selected':''}>${escapeHtml(s)}</option>`).join('');const levels=state.catalog.level_options || ['ubuntu_basic','ubuntu_extended','custom_image_basic','custom_image_extended'];$('level').innerHTML=levels.filter(l=>state.catalog.levels[l]).map(l=>`<option value="${l}" ${l==='ubuntu_extended'?'selected':''}>${l}</option>`).join('');renderChecks();renderCatalog();await refresh();$('connection-status').textContent='Connected';}catch(error){$('connection-status').textContent='Unavailable';notice(`Controller unavailable: ${error.message}`)}})();
