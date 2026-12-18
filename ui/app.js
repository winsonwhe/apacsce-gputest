'use strict';
const state = {nodes: [], runs: [], catalog: null, catalogChecksByName: null, catalogRenderedSku: null, current: null, timer: null, compare: new Set(), titleEditing: false, titleOriginal: '', environmentDetected: false, sshPrepared: false, wizardStep: 1};
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const catalogDetails = [
  ['System validation','preflight','bom_inventory','SKU-configured CPU, memory, NIC and local storage BOM inventory','lscpu; free -b; lspci -D; lsblk; nvme list'],
  ['System validation','preflight','software_versions','Driver, firmware and installed software versions','nvidia-smi --query-gpu=driver_version,vbios_version --format=csv,noheader; nvcc --version; ofed_info -s; dcgmi --version; ibv_devinfo --version','All'],
  ['System validation','preflight','oca_version','Oracle Cloud Agent package version on each host; configurable minimum version','cat /etc/os-release; rpm -q, dpkg-query, and snap list for oracle-cloud-agent','All; Linux package installations; missing or uncomparable versions WARN'],
  ['System validation','preflight','numa_topology','CPU and memory NUMA topology','numactl --hardware','All'],
  ['System validation','preflight','ssh_connectivity','SSH access and launcher-to-peer connectivity','hostname over SSH; ssh -o BatchMode=yes hostname','All; multi-host'],
  ['GPU validation','preflight','nvidia_smi','GPU inventory, driver, memory and ECC mode','nvidia-smi --query-gpu=index,name,driver_version,memory.total,ecc.mode.current --format=csv,noheader,nounits','All'],
  ['GPU validation','preflight','gpu_topology','GPU and NIC topology inventory','nvidia-smi topo -m','All'],
  ['GPU validation','preflight','numa_affinity','GPU CPU/NUMA affinity reported by the driver','nvidia-smi topo -m CPU/NUMA affinity columns','All; warns when the driver does not expose affinity'],
  ['GPU validation','preflight','pcie_link','GPU PCIe link status and negotiated characteristics','nvidia-smi -q','All'],
  ['GPU validation','preflight','nvlink','GPU NVLink status','nvidia-smi nvlink -s','A100, H100, H200, B200, GB200 and GB300; others SKIP'],
  ['GPU validation','preflight','fabricmanager','Fabric Manager service state','systemctl is-active nvidia-fabricmanager','A100, H100, H200, B200, GB200, B300, GB300; others SKIP'],
  ['GPU validation','preflight','kernel_xid','NVIDIA Xid events in the current boot log','journalctl -k --no-pager -b','All'],
  ['GPU validation','preflight','ecc_remap','ECC errors, retired pages and row remapping','nvidia-smi -q -d ECC,REMAP,RETIRED_PAGES','All'],
  ['GPU validation','preflight','clocks_throttle','GPU hardware slowdown, thermal and power-brake events','nvidia-smi --query-gpu=index,clocks_event_reasons.active --format=csv,noheader','All'],
  ['GPU validation','diagnostics','dcgmi','DCGM diagnostic suite','dcgmi diag -r <level> -j','All'],
  ['GPU validation','bandwidth','babelstream','GPU memory bandwidth workloads','cuda-stream --device <gpu>','All'],
  ['GPU validation','bandwidth','nvbandwidth','Configured GPU memory and interconnect bandwidth workloads','nvbandwidth -t <configured-test>; optional mpirun for multi-node','All; multi-node is GB300 only and requires at least two hosts'],
  ['GPU validation','burn','gpu_burn','Sustained GPU compute stress and health monitoring','gpu_burn -m <percent>% [-tc] [-d] <seconds>','All'],
  ['GPU validation','burn','gpu_fryer','Sustained GPU compute stress using Hugging Face gpu-fryer','gpu-fryer [options] <seconds>','All'],
  ['Network validation','preflight','network_mode','Detect or confirm the OCI RDMA network mode','curl -fsSL --max-time <seconds> -H Authorization: Bearer Oracle <IMDS-host-URL>','All'],
  ['Network validation','diagnostics','network_config','Check the selected IP family address and default route','ip -j -4/-6 address and route','Extended'],
  ['Network validation','diagnostics','network_oci','Check configured OCI HTTPS endpoints using the selected IP family','curl -4/-6','Extended; configure endpoints'],
  ['Network validation','diagnostics','nic_inventory','NIC carrier, negotiated speed and optional expected LLDP peer','ethtool <interface>; optional lldpcli','All; enable and configure interfaces'],
  ['Network validation','preflight','rdma_iface','Active RDMA devices, netdevs and multiplanar VRF bindings','rdma link; ip -j -d link show in multiplanar mode','All; requires suitable RDMA devices'],
  ['Network validation','preflight','rdma_link','Active RDMA devices and VRF bindings','rdma link; ip -j -d link show in multiplanar mode','All; requires suitable RDMA devices'],
  ['Network validation','diagnostics','network_ping','Configured local or cross-host IP paths and packet loss','ping with configured source, family and optional VRF','All; enable and configure paths'],
  ['Network validation','rdma','gpudirect_rdma','GPUDirect RDMA prerequisites','lsmod; ib_write_bw --help','All; requires GPUDirect RDMA prerequisites'],
  ['Network validation','rdma','rdma_bw','Per-rail RDMA write bandwidth','ib_write_bw [options] -d <device> [server-address]','All; multi-host, suitable RDMA devices required'],
  ['Network validation','rdma','rdma_lat','Per-rail RDMA write latency','ib_write_lat [options] -d <device> [server-address]','All; multi-host, suitable RDMA devices required'],
  ['Network validation','rdma','rdma_perf','Per-rail RDMA write bandwidth and latency','ib_write_bw; ib_write_lat','All; multi-host, suitable RDMA devices required'],
  ['Network validation','rdma','rdma_read','Per-rail RDMA read bandwidth','ib_read_bw [options] -d <device> [server-address]','All; multi-host, suitable RDMA devices required'],
  ['Network validation','rdma','rdma_send','Per-rail RDMA send bandwidth','ib_send_bw [options] -d <device> [server-address]','All; multi-host, suitable RDMA devices required'],
  ['Network validation','rdma','gdr_perf','Per-rail RDMA write bandwidth using GPU memory','ib_write_bw [options] --use_cuda -d <device> [server-address]','All; multi-host, CUDA-enabled perftest and GPUDirect RDMA required'],
  ['Network validation','diagnostics','tcp_bandwidth','Frontend or backend TCP throughput','iperf3 client with source binding and optional VRF','All; enable and configure paths and running target servers'],
  ['Storage validation','diagnostics','storage','Filesystem capacity and striping; optional read-only I/O','df -hT <path>; xfs_info <path>; lfs df -h <path>; optional fio','All; disabled until configured'],
  ['Storage validation','diagnostics','lustre_client','Lustre mount, capacity and stripe configuration','findmnt; lfs df; lfs getstripe','All; enable and configure a mounted Lustre path'],
  ['Storage validation','diagnostics','filesystem_perf','Local storage, shared filesystem or Lustre read/write throughput and IOPS','fio on configured files or dedicated test directories','All; enable and configure jobs, paths and workload'],
  ['Storage validation','diagnostics','object_storage','OCI Object Storage download throughput','oci os object get; wc; temporary-file cleanup','All; enable and configure bucket and scratch directory'],
  ['Storage validation','diagnostics','object_upload','OCI Object Storage upload throughput and temporary object cleanup','oci os object put; oci os object delete','All; enable and configure source file, bucket and access'],
  ['Distributed GPU validation','nccl','nccl_single_alltoall','One-host GPU-to-GPU all-to-all: GPUs exchange data directly; no MPI','alltoall_perf -b 8 -e 8G -f 2 -g <gpu-count>','All GPUs on the local host'],
  ['Distributed GPU validation','nccl','nccl_single_allreduce','One-host GPU-to-GPU all-reduce: GPUs reduce values and share the result; no MPI','all_reduce_perf -b 8 -e 8G -f 2 -g <gpu-count>','All GPUs on the local host'],
  ['Distributed GPU validation','preflight','imex','IMEX service and configured multi-host membership','cat /etc/nvidia-imex/nodes_config.cfg; systemctl is-active nvidia-imex','GB200, GB300; multi-host'],
  ['Distributed GPU validation','nccl','nccl_multi_allreduce','Cross-host MPI all-reduce: one rank per GPU reduces values and shares the result','mpirun ... all_reduce_perf -b 1G -e 16G -f 2 -g 1 -n 50','Selected hosts; one MPI rank per GPU'],
  ['Distributed GPU validation','nccl','nccl_multi_alltoall','Cross-host MPI all-to-all: one rank per GPU exchanges data with every other rank','mpirun ... alltoall_perf -b 1G -e 16G -f 2 -g 1 -n 50','Selected hosts; one MPI rank per GPU'],
];
const catalogSlug = value => String(value).toLowerCase().replace(/[^a-z0-9]+/g, '-');
async function api(path, payload) {
  const response = await fetch(path, payload === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}
function notice(message) { const t=$('toast'); t.textContent=message; t.classList.add('show'); setTimeout(()=>t.classList.remove('show'),4000); }
function renderControllerLog(lines){ if($('environment-log')) $('environment-log').textContent=(lines||[]).join('\n') || 'No commands logged yet.'; }
async function refreshControllerLog(){ try { renderControllerLog((await api('/api/log')).lines); } catch (_) {} }
function view(name) { document.querySelectorAll('.view').forEach(el=>el.classList.toggle('active-view',el.id===`view-${name}`)); document.querySelectorAll('.nav-item').forEach(el=>el.classList.toggle('active',el.dataset.view===name)); $('page-title').textContent=({overview:'Overview',nodes:'GPU nodes','new-run':'New test run',catalog:'Test catalog',history:'Run history'})[name]; if(name==='catalog') renderCatalog(); if(name==='new-run' && $('wizard-next')) setWizardStep(state.wizardStep || 1); }
function renderNodes() {
  const input=$('node-input'), save=$('save-nodes'), edit=$('edit-nodes');
  input.value=state.nodes.map(n=>`${n.user ? n.user+'@' : ''}${n.host}${n.port!==22 ? ':'+n.port : ''}`).join('\n');
  const locked=state.nodes.length>0;
  input.disabled=locked;
  save.hidden=locked;
  edit.hidden=!locked;
  $('node-grid').innerHTML=state.nodes.map(n=>`<article class="panel node-card"><div class="node-card-header"><div class="node-card-title"><span class="node-avatar">G</span><div><h3>${escapeHtml(n.host)}</h3><p>${escapeHtml(n.user || 'Default SSH user')} · port ${n.port}</p></div></div><span class="status-pill skip">Configured</span></div></article>`).join('') || '<p class="help">No nodes configured yet.</p>';
  if ($('node-select-list')) $('node-select-list').innerHTML=state.nodes.map(n=>`<label class="node-checkbox"><input type="checkbox" value="${escapeHtml(n.host)}" checked> ${escapeHtml(n.host)}</label>`).join('') || '<p class="help">No target nodes configured. <button class="text-button" type="button" data-view="nodes">Configure nodes</button></p>';
  if ($('run-nodes')) $('run-nodes').value=state.nodes.map(n=>`${n.user ? n.user+'@' : ''}${n.host}${n.port!==22 ? ':'+n.port : ''}`).join('\n');
  if ($('probe-node')) $('probe-node').innerHTML=state.nodes.map(n=>`<option value="${escapeHtml(n.host)}">${escapeHtml(n.host)}</option>`).join('');
}
function renderChecks() {
  const level = $('level').value;
  const prefix = $('os-family')?.value === 'custom' ? 'custom_image_' : 'ubuntu_';
  const resolvedLevel = ['basic','extended'].includes(level) ? prefix + level : level;
  const selected = new Set(state.catalog.levels[`${$('sku').value}_${resolvedLevel}`] || state.catalog.levels[resolvedLevel] || []);
  $('checks-list').innerHTML=state.catalog.checks.filter(c=>selected.has(c.name) && (!c.skus || c.skus.includes($('sku').value))).map(c=>`<div class="check-row readonly"><div><strong>${escapeHtml(c.name)}</strong><small>${c.multi_host?'Multi-host · ':''}${escapeHtml(c.skus ? c.skus.join(', ') : 'All SKUs')}</small></div><span class="check-category">${escapeHtml(c.category)}</span></div>`).join('') || '<p class="help">No checks are configured for this selection.</p>';
  updateCount();
}
function updateCount(){ $('check-count').textContent=document.querySelectorAll('#checks-list .check-row').length; }
function updateReview(){
  if (!$('review-title')) return;
  $('review-title').textContent=$('run-title').value.trim() || 'Untitled run';
  $('review-nodes').textContent=parseNodes($('run-nodes').value).map(n=>n.host).join(', ') || 'No nodes';
  const prefix=$('os-family').value==='custom'?'custom_image_':'ubuntu_';
  $('review-profile').textContent=`${$('sku').value.toUpperCase()} · ${prefix}${$('level').value} · ${$('network').value}`;
}
function setWizardStep(step){
  state.wizardStep=Math.max(1,Math.min(5,step));
  document.querySelectorAll('.wizard-panel').forEach(panel=>panel.classList.toggle('active',panel.dataset.panel===String(state.wizardStep)));
  document.querySelectorAll('.wizard-step').forEach(item=>{const n=Number(item.dataset.step);item.classList.toggle('active',n===state.wizardStep);item.classList.toggle('complete',n<state.wizardStep);});
  $('wizard-prev').disabled=state.wizardStep===1;
  $('wizard-next').textContent=state.wizardStep===5?'Start run':'Next';
  $('wizard-progress').textContent=`${state.wizardStep-1} of 5 completed`;
  if(state.wizardStep===5) updateReview();
}
async function advanceWizard(){
  const step=state.wizardStep;
  if(step===1){const nodes=parseNodes($('run-nodes').value);if(!nodes.length)throw new Error('Add at least one GPU node.');await api('/api/nodes',{nodes});await refresh();}
  if(step===3 && !state.environmentDetected) throw new Error('Detect the environment before continuing.');
  if(step===5){const nodes=parseNodes($('run-nodes').value).map(n=>n.host);if(!confirm('Start real GPU tests on the selected nodes?'))return;const result=await api('/api/runs',{title:$('run-title').value.trim(),sku:$('sku').value,os_family:$('os-family').value,level:$('level').value,network_mode:$('network').value,nodes,dry_run:false,mock:false});await refresh();await details(result.job.id);return;}
  setWizardStep(step+1);
}
async function saveAndDistributeKey(key){
  const nodes=parseNodes($('run-nodes').value);
  if(!nodes.length) throw new Error('Add at least one GPU node first.');
  if(!key || !key.trim()) throw new Error('Choose a private key file or paste a private key first.');
  $('run-ssh-status').textContent='Saving nodes and private key…';
  await api('/api/ssh-key',{private_key:key.trim()+'\n'});
  await api('/api/nodes',{nodes});
  await refresh();
  $('run-ssh-status').textContent='Installing the private key on all selected nodes…';
  const result=await api('/api/setup-ssh',{nodes:nodes.map(n=>n.host)});
  state.sshPrepared=result.ok;
  if(!result.ok){$('run-ssh-status').textContent=result.output||'SSH key distribution failed.';throw new Error('SSH key distribution failed.');}
  $('run-ssh-status').textContent='Private key saved and installed on all selected nodes.';
  notice('SSH access configured.');
}
function renderCatalogDetails(){
  if ($('catalog-details').dataset.rendered === 'true') return;
  $('catalog-details').innerHTML=catalogDetails.map(([section,category,name,content,commands])=>`<tr id="catalog-detail-${catalogSlug(name)}"><td><span class="catalog-section-label">${escapeHtml(section)}</span><span class="catalog-category">${escapeHtml(category)}</span></td><td><strong>${escapeHtml(name)}</strong></td><td>${escapeHtml(content)}</td><td><code>${escapeHtml(commands)}</code></td></tr>`).join('');
  $('catalog-details').dataset.rendered = 'true';
}
function renderCatalog(){
  if(!state.catalog) return;
  const levels=state.catalog.level_options || ['ubuntu_basic','ubuntu_extended','custom_image_basic','custom_image_extended'];
  const sku=$('catalog-sku')?.value || state.catalog.skus[0];
  if (state.catalogRenderedSku === sku && $('catalog-list').childElementCount) return;
  const levelLabels={ubuntu_basic:'Ubuntu · Basic',ubuntu_extended:'Ubuntu · Extended',custom_image_basic:'Custom image · Basic',custom_image_extended:'Custom image · Extended'};
  if (!state.catalogChecksByName) state.catalogChecksByName = new Map(state.catalog.checks.map(check=>[check.name,check]));
  const checksByName=state.catalogChecksByName;
  const namesByLevel = levels.map(level => (state.catalog.levels[`${sku}_${level}`] || state.catalog.levels[level] || []).filter(name => {
    const check = checksByName.get(name);
    return !check?.skus || check.skus.includes(sku);
  }));
  const frequency = new Map();
  const firstSeen = new Map();
  const ownerLevel = new Map();
  namesByLevel.forEach(names => names.forEach((name, index) => {
    frequency.set(name, (frequency.get(name) || 0) + 1);
    if (!firstSeen.has(name)) firstSeen.set(name, index);
    if (!ownerLevel.has(name)) ownerLevel.set(name, namesByLevel.findIndex(levelNames => levelNames.includes(name)));
  }));
  const orderedNames = [...frequency.keys()].sort((a, b) =>
    (frequency.get(a) === levels.length ? 1 : 0) - (frequency.get(b) === levels.length ? 1 : 0) ||
    ownerLevel.get(a) - ownerLevel.get(b) || firstSeen.get(a) - firstSeen.get(b) || a.localeCompare(b));
  const headers=levels.map(level=>{
    const names=namesByLevel[levels.indexOf(level)];
    return `<div class="catalog-level-heading"><div><span class="catalog-level-kicker">${escapeHtml(level.split('_').pop())}</span><h2>${escapeHtml(levelLabels[level] || level)}</h2></div><span class="catalog-level-count">${names.length} checks</span></div>`;
  }).join('');
  const columns=namesByLevel.map(names=>new Set(names));
  const cells=orderedNames.map(name=>columns.map((names, levelIndex)=>{
    if (!names.has(name)) return '<span class="catalog-test-link catalog-test-placeholder" aria-hidden="true"></span>';
    const check=checksByName.get(name);
    const target=`catalog-detail-${catalogSlug(name)}`;
    const differentClass = frequency.get(name) < levels.length ? ` catalog-unique-level-${levelIndex}` : '';
    return `<a class="catalog-test-link" href="#${target}"><span class="catalog-test-label${differentClass}">${escapeHtml(name)}</span><small>${escapeHtml(check?.category || 'check')}</small></a>`;
  }).join('')).join('');
  const sections=`<div class="catalog-level-grid">${headers}${cells}</div>`;
  $('catalog-list').innerHTML=sections;
  $('catalog-count').textContent=`${sku.toUpperCase()} · ${new Set(levels.flatMap(level=>state.catalog.levels[`${sku}_${level}`] || state.catalog.levels[level] || [])).size} unique checks`;
  renderCatalogDetails();
  state.catalogRenderedSku = sku;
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
  const metricLines = c => Object.entries(c.metrics || {}).map(([key, value]) => `<span class="compare-metric"><strong>${escapeHtml(key)}</strong>: ${escapeHtml(typeof value === 'object' ? JSON.stringify(value) : String(value))}</span>`).join('');
  const thresholdLines = c => (c.thresholds || []).map(t => `<span class="compare-metric threshold"><strong>${escapeHtml(t.metric || '')}</strong> ${escapeHtml(t.rule || '')} ${escapeHtml(String(t.value ?? ''))}</span>`).join('');
  $('compare-table').innerHTML=`<table><thead><tr><th>Check</th>${names.map(n=>`<th>${escapeHtml(n)}</th>`).join('')}</tr></thead><tbody>${checks.map(name=>`<tr><td><strong>${escapeHtml(name)}</strong></td>${maps.map(m=>{const c=m[name]; return `<td>${c?`<span class="status-pill ${escapeHtml(String(c.status).toLowerCase())}">${escapeHtml(c.status)}</span><small class="compare-message">${escapeHtml(c.message||'')}</small><div class="compare-metrics">${metricLines(c) || '<span class="muted">No measured metrics</span>'}${thresholdLines(c)}</div>`:'<span class="muted">—</span>'}</td>`}).join('')}</tr>`).join('')}</tbody></table>`;
  $('compare-pdf-link').href=`/api/compare/pdf?ids=${encodeURIComponent([...state.compare].join(','))}`;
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
  $('result-checks').innerHTML=checks.map(c=>{
    const hosts=c.metrics?.host_results;
    let body;
    if(hosts && typeof hosts==='object'){
      const groups=groupHostResults(hosts);
      body=`<div class="node-result-summary"><p class="help">${groups.length} unique outcomes across ${Object.keys(hosts).length} nodes. Details are shown once per outcome.</p>${groups.map((g,i)=>{
        const names=g.nodes.length>8?`${g.nodes.length} nodes` : g.nodes.join(', ');
        const nodeList=g.nodes.length>8?`<details class="node-name-list"><summary>Show node names</summary><p>${escapeHtml(g.nodes.join(', '))}</p></details>`:'';
        const payload={metrics:g.payload.metrics,thresholds:g.payload.thresholds,hints:g.payload.hints};
        return `<section class="node-outcome"><h4><span class="status-pill ${escapeHtml(String(g.payload.status||'').toLowerCase())}">${escapeHtml(g.payload.status||'')}</span> ${escapeHtml(names)}</h4><p>${escapeHtml(g.payload.message||'')}</p>${nodeList}<details open><summary>Metrics</summary><pre>${escapeHtml(JSON.stringify(payload.metrics||{},null,2))}</pre></details><details open><summary>Thresholds</summary><pre>${escapeHtml(JSON.stringify(payload.thresholds||[],null,2))}</pre></details>${payload.hints?.length?`<details open><summary>Troubleshooting</summary><pre>${escapeHtml(JSON.stringify(payload.hints,null,2))}</pre></details>`:''}</section>`;
      }).join('')}</div>`;
    } else {
      body=`<details open><summary>Metrics</summary><pre>${escapeHtml(JSON.stringify(c.metrics||{},null,2))}</pre></details><details open><summary>Thresholds</summary><pre>${escapeHtml(JSON.stringify(c.thresholds||[],null,2))}</pre></details>${c.hints?.length?`<details open><summary>Troubleshooting</summary><pre>${escapeHtml(JSON.stringify(c.hints,null,2))}</pre></details>`:''}`;
    }
    const commands=Array.isArray(c.command_outputs)&&c.command_outputs.length
      ? c.command_outputs.join('\n')
      : 'No command was recorded (the check may have been skipped or stopped before execution).';
    body+=`<details open><summary>Commands run</summary><pre>${escapeHtml(commands)}</pre></details>`;
    const rawOutput=typeof c.raw_output==='string'&&c.raw_output
      ? c.raw_output
      : 'No raw output was recorded for this check.';
    body+=`<details open><summary>Raw output</summary><pre>${escapeHtml(rawOutput)}</pre></details>`;
    const summaryMessage=hosts&&typeof hosts==='object'?`${Object.keys(hosts).length} nodes; ${groupHostResults(hosts).map(g=>`${g.nodes.length} node(s): ${g.payload.message||''}`).join('; ')}`:c.message;
    return `<details class="result-check"><summary><span class="status-pill ${escapeHtml(String(c.status || '').toLowerCase())}">${escapeHtml(c.status)}</span> ${escapeHtml(c.name)} <small>${Number(c.duration_s || 0).toFixed(1)}s</small> — ${escapeHtml(summaryMessage)}</summary>${body}${c.raw_output_file?`<a class="text-button" target="_blank" rel="noopener" href="/api/runs/${idForRaw()}/raw?file=${encodeURIComponent(c.raw_output_file)}">Open raw command and output →</a>`:''}</details>`;
  }).join('');
}
function groupHostResults(hosts){
  const groups=[]; const byKey=new Map();
  Object.entries(hosts).forEach(([node,payload])=>{
    const value=payload||{};
    const key=JSON.stringify({status:value.status,message:value.message,metrics:value.metrics,thresholds:value.thresholds,hints:value.hints});
    let group=byKey.get(key);
    if(!group){group={nodes:[],payload:value};byKey.set(key,group);groups.push(group);}
    group.nodes.push(node);
  });
  return groups;
}
function environmentSummary(data, escape) {
  const system = data.system || {}, checks = data.checks || {};
  const value = key => system[key]?.status === 'collected' ? system[key].value : null;
  const metrics = key => checks[key]?.metrics || {};
  const cpu = value('cpu') || {}, memory = value('memory') || {}, os = value('os') || {};
  const gpu = metrics('nvidia_smi'), nic = metrics('bom_nic_inventory'), disk = metrics('local_storage');
  const software = metrics('software_versions');
  const versions = software.versions || {};
  const unique = values => [...new Set((values || []).filter(v => v !== null && v !== undefined && v !== ''))].join(', ');
  const versionOutput = name => Object.entries(versions).find(([key]) => key.split('/').pop() === name)?.[1];
  const version = (text, pattern) => text ? (String(text).match(pattern)?.[1] || null) : null;
  const cuda = version(versionOutput('nvcc'), /release\s+([\d.]+)/i);
  const ofed = version(versionOutput('ofed_info'), /(?:OFED[-\s]*)([\d.\-]+)/i);
  const dcgm = version(versionOutput('dcgmi'), /(?:version\s*[: ]\s*)([\d.]+)/i);
  const fabric = version(versionOutput('nvidia-fabricmanager'), /(?:version\s*[: ]\s*)([\d.]+)/i);
  const vbios = unique(software.vbios_versions);
  const nicFirmware = (data.system?.nic_firmware?.value || []).map(item => item.firmware_version ? `${item.interface}: ${item.firmware_version}` : null).filter(Boolean).join(', ');
  const gb = n => Number.isFinite(Number(n)) && Number(n)>0 ? `${(Number(n)/1024**3).toFixed(1)} GiB` : null;
  const gpuNames = unique(gpu.gpu_models || (gpu.gpus || []).map(g => g.name));
  const gpuMemory = unique((gpu.gpus || []).map(g => g.memory_total_mib != null ? `${g.memory_total_mib} MiB` : null));
  const fmtGbps = value => Number.isFinite(Number(value)) ? String(Number(value)) : null;
  const rdmaPcie = nic.rdma_nic_pcie_generation ? `, PCIe Gen ${nic.rdma_nic_pcie_generation}` : '';
  const rdmaNic = nic.rdma_nic_count != null ? `${nic.rdma_nic_count} ${fmtGbps(nic.rdma_nic_speed_gbps) ? `${fmtGbps(nic.rdma_nic_speed_gbps)} Gb/s ` : ''}${nic.rdma_nic_model || 'RDMA'} NICs${rdmaPcie}${nic.rdma_nic_per_gpu ? ', one per GPU' : ''}${fmtGbps(nic.rdma_nic_aggregate_gbps) ? `, ${(nic.rdma_nic_aggregate_gbps / 1000).toFixed(2).replace(/\.00$/, '')} Tb/s aggregate RDMA bandwidth per host` : ''}` : null;
  const frontendNic = nic.host_nic_count != null ? `${nic.host_nic_count} ${fmtGbps(nic.host_nic_speed_gbps) ? `${fmtGbps(nic.host_nic_speed_gbps)} Gb/s ` : ''}${nic.host_nic_model || 'frontend network'} connections` : null;
  const smartNic = nic.smart_nic_count != null ? `${nic.smart_nic_count} ${fmtGbps(nic.smart_nic_speed_gbps) ? `${fmtGbps(nic.smart_nic_speed_gbps)} Gb/s ` : ''}${nic.smart_nic_model || 'Smart NIC'}s` : null;
  const genericNic = nic.network_adapter_count != null && nic.network_adapter_count > 0 ? `${nic.network_adapter_count} ${unique(nic.network_adapter_models) || 'network'} adapter${nic.network_adapter_count === 1 ? '' : 's'}` : null;
  const nicParts = [rdmaNic, frontendNic, smartNic].filter(Boolean);
  if (!nicParts.length && genericNic) nicParts.push(genericNic);
  const diskTotalGb = Number(disk.disk_capacity_total_gb);
  const diskSummary = disk.disk_count != null ? `${disk.disk_count} local disks${Number.isFinite(diskTotalGb) ? `, ${diskTotalGb >= 1024 ? `${(diskTotalGb / 1024).toFixed(2).replace(/\.00$/, '')} TB` : `${Number(diskTotalGb.toFixed(1))} GB`} total` : ''}` : null;
  const groups = [
    ['Hardware Specifications', [['CPU', cpu.model], ['CPU topology', cpu.logical_cpus != null ? `${cpu.logical_cpus} logical CPUs${cpu.sockets != null ? ` · ${cpu.sockets} sockets` : ''}` : null], ['System memory', gb(memory.total_bytes)], ['GPU', gpuNames ? `${gpu.gpu_count != null ? gpu.gpu_count+' × ' : ''}${gpuNames}` : null], ['GPU memory', gpuMemory || null], ['Network adapters', nicParts.join(' · ') || null], ['Local storage', diskSummary]]],
    ['Operating Systems', [['Operating system', os.pretty_name || os.id], ['Kernel', value('kernel')]]],
    ['Software Versions', [['NVIDIA driver', unique(gpu.driver_versions) || unique(software.driver_versions) || null], ['VBIOS', vbios || null], ['CUDA compiler', cuda], ['OFED', ofed], ['DCGM', dcgm], ['Fabric Manager', fabric], ['NCCL package', value('nccl_package')], ['NIC firmware', nicFirmware || null]]]
  ];
  return groups.map(([title,rows])=>`<section class="environment-group"><h4>${escape(title)}</h4><dl>${rows.map(([label,item])=>`<div><dt>${escape(label)}</dt><dd>${escape(item ?? 'Not available')}</dd></div>`).join('')}</dl></section>`).join('');
}
function renderEnvironment(environment, jobStatus) {
  const container = $('result-environment');
  if (!environment?.nodes) {
    container.innerHTML = `<h3>Test environment</h3><p class="help">${['created','running'].includes(jobStatus) ? 'Environment information will appear when the run finishes.' : 'No environment snapshot is available for this report.'}</p>`;
    return;
  }
  container.innerHTML = `<h3>Test environment</h3><p class="help">Key information collected per node. Availability depends on the selected checks and tools.</p>` + Object.entries(environment.nodes).map(([node, data]) => `<details class="environment-node" open><summary>${escapeHtml(node)}</summary>${environmentSummary(data, escapeHtml)}</details>`).join('');
}
function idForRaw() { return encodeURIComponent(state.current); }
function renderProgress(progress, jobStatus) {
  const data = progress.check_progress;
  if (!data) { $('run-progress').innerHTML = ''; return; }
  const total = Number(data.total || 0), completed = Number(data.completed || 0);
  const percent = total ? Math.round(completed / total * 100) : 0;
  const current = data.current ? ` · running ${escapeHtml(data.current)}` : '';
  const rows = (data.checks || []).map(c => `<span class="progress-check"><span class="status-pill ${escapeHtml(String(c.status).toLowerCase())}">${escapeHtml(c.status)}</span> ${escapeHtml(c.name)} <small>${Number(c.duration_s || 0).toFixed(1)}s</small></span>`).join('');
  $('run-progress').innerHTML = `<div class="progress-heading"><strong>Test progress</strong><span>${completed}/${total} · ${percent}%${current}</span></div><div class="progress-track"><div class="progress-fill" style="width:${percent}%"></div></div><div class="progress-checks">${rows}</div>`;
}
function setTitleDisplay(title){ $('detail-title-display').textContent=title; $('detail-title-input').value=title; }
function beginTitleEdit(){
  if (state.titleEditing) return;
  state.titleOriginal = $('detail-title-display').textContent;
  state.titleEditing = true;
  $('detail-title-display').hidden = true;
  $('detail-title-input').hidden = false;
  $('detail-title-input').focus();
  $('detail-title-input').select();
}
async function saveTitle(){
  if (!state.titleEditing) return;
  const input = $('detail-title-input');
  const title = input.value.trim();
  if (!title) { input.value = state.titleOriginal; cancelTitleEdit(); return; }
  const result = await api(`/api/runs/${state.current}`, {title});
  state.runs = state.runs.map(r => r.id === state.current ? result.job : r);
  setTitleDisplay(result.job.title);
  state.titleEditing = false;
  $('detail-title-input').hidden = true;
  $('detail-title-display').hidden = false;
  renderRuns();
  notice('Title saved.');
}
function cancelTitleEdit(){
  setTitleDisplay(state.titleOriginal);
  state.titleEditing = false;
  $('detail-title-input').hidden = true;
  $('detail-title-display').hidden = false;
}
async function details(id){
  const editing = state.titleEditing && state.current === id;
  state.current=id; const [data, progress]=await Promise.all([api(`/api/runs/${id}`), api(`/api/runs/${id}/progress`)]); const job=data.job; view('history'); $('run-detail').hidden=false; if (!editing) { setTitleDisplay(job.title || `Run ${id.slice(0,12)}`); $('detail-title-input').hidden=true; $('detail-title-display').hidden=false; } $('detail-status').textContent=`${job.status} · ${job.sku} / ${job.level}`; $('progress-status').textContent = progress.last_output_at ? `Elapsed ${Math.floor(progress.elapsed_seconds || 0)}s · ${progress.log_bytes} log bytes · last output ${new Date(progress.last_output_at * 1000).toLocaleTimeString()}` : `Elapsed ${Math.floor(progress.elapsed_seconds || 0)}s · waiting for output`; renderProgress(progress, job.status); $('run-log').textContent=data.log || 'Waiting for output…'; $('report-link').href=`/api/runs/${id}/markdown`; $('report-link').hidden=!data.result; $('pdf-link').href=`/api/runs/${id}/pdf`; $('pdf-link').hidden=!data.result;
  renderEnvironment(data.result?.environment, job.status);
  renderResults(data.result?.checks || [], job.status);
  clearTimeout(state.timer); if(['created','running'].includes(job.status)) state.timer=setTimeout(()=>details(id).catch(e=>notice(e.message)),2000);
}
function parseNodes(text){return text.split(/\n/).map(x=>x.trim()).filter(Boolean).map(line=>{const m=line.match(/^(?:([A-Za-z0-9_][A-Za-z0-9_.-]*)@)?([A-Za-z0-9_][A-Za-z0-9_.-]*)(?::(\d+))?$/); if(!m)throw new Error(`Invalid target: ${line}`); return {host:m[2],user:m[1]||'',port:m[3]?Number(m[3]):22};});}
document.addEventListener('click',async e=>{try{if(state.titleEditing && !e.target.closest('#detail-title-input') && !e.target.closest('#detail-title-display')) await saveTitle();const nav=e.target.closest('[data-view]');if(nav){view(nav.dataset.view);return}const wizardStep=e.target.closest('[data-step]');if(wizardStep){const requested=Number(wizardStep.dataset.step);if(requested<state.wizardStep)setWizardStep(requested);return}if(e.target.id==='wizard-prev'){setWizardStep(state.wizardStep-1);return}if(e.target.id==='wizard-next'){await advanceWizard();return}const run=e.target.closest('[data-run]');if(run){await details(run.dataset.run);return}if(e.target.id==='detail-title-display'){beginTitleEdit();return}if(e.target.id==='save-nodes'){await api('/api/nodes',{nodes:parseNodes($('node-input').value)});await refresh();notice('Nodes saved.')}if(e.target.id==='edit-nodes'){$('node-input').disabled=false;$('save-nodes').hidden=false;$('edit-nodes').hidden=true;$('node-input').focus();}if(e.target.id==='upload-key'){const file=$('ssh-key').files[0];if(!file)throw new Error('Choose a private key file first.');await api('/api/ssh-key',{private_key:await file.text()});$('ssh-key').value='';notice('Private key stored on controller.')}if(e.target.id==='save-key-content'){const key=$('private-key-content').value.trim();if(!key)throw new Error('Paste a private key first.');await api('/api/ssh-key',{private_key:key+'\n'});$('private-key-content').value='';notice('Private key stored on controller.')}if(e.target.id==='save-run-nodes'){const file=$('run-ssh-key').files[0];if(file)await api('/api/ssh-key',{private_key:await file.text()});await api('/api/nodes',{nodes:parseNodes($('run-nodes').value)});await refresh();notice(file?'Nodes and private key saved.':'Nodes saved.')}if(e.target.id==='prepare-run-ssh'){const nodes=parseNodes($('run-nodes').value).map(n=>n.host);const result=await api('/api/setup-ssh',{nodes});$('run-ssh-status').textContent=result.ok?'SSH key installed on all selected nodes.':result.output;state.sshPrepared=result.ok;notice(result.ok?'SSH setup complete.':'SSH setup failed.')}if(e.target.id==='detect-run-env'){if(!$('probe-node').value)throw new Error('Save at least one node first.');const button=e.target;button.disabled=true;$('environment-status').textContent='Detecting environment…';try{const nodes=parseNodes($('run-nodes').value).map(n=>n.host);const result=await api('/api/discover',{nodes});renderControllerLog(result.log);const detected=result.detected||{};const gpu=String(detected.gpu_name||'').toLowerCase();const sku=state.catalog.skus.find(s=>gpu.includes(s))||$('sku').value;const os=String(detected.os_id||'').toLowerCase();$('sku').value=sku;if(os && os!=='ubuntu')$('os-family').value='custom';if(detected.network_mode)$('network').value=detected.network_mode;renderChecks();if(!result.consistent)throw new Error(`Nodes differ: ${Object.keys(result.mismatches).join(', ')}`);state.environmentDetected=true;$('environment-status').textContent=`Detected ${detected.gpu_name||'unknown GPU'} · ${detected.os_id||'unknown OS'} · ${detected.network_mode||'network mode unavailable'} on all selected nodes.`;notice('Environment detected.')}finally{button.disabled=false}}if(e.target.id==='compare-runs'){await compareRuns();return}if(e.target.matches('.run-compare')){if(e.target.checked)state.compare.add(e.target.dataset.compare);else state.compare.delete(e.target.dataset.compare);renderRuns();return}if(e.target.id==='start-run'){const nodes=parseNodes($('run-nodes').value).map(n=>n.host);if(!nodes.length)throw new Error('Add at least one target node.');if(!state.environmentDetected)throw new Error('Detect the GPU, OS and network before starting.');if(!confirm('Start real GPU tests on the selected nodes?'))return;const result=await api('/api/runs',{title:$('run-title').value.trim(),sku:$('sku').value,os_family:$('os-family').value,level:$('level').value,network_mode:$('network').value,nodes,dry_run:false,mock:false});await refresh();await details(result.job.id)}}catch(error){notice(error.message);refreshControllerLog()}});
document.addEventListener('keydown',async e=>{if(e.target.id!=='detail-title-input')return;try{if(e.key==='Enter'){e.preventDefault();await saveTitle();}else if(e.key==='Escape'){e.preventDefault();cancelTitleEdit();}}catch(error){notice(error.message)}});
document.addEventListener('change',e=>{if(e.target.id==='level'||e.target.id==='sku'||e.target.id==='os-family')renderChecks();if(e.target.id==='catalog-sku')renderCatalog();});
(async()=>{try{state.catalog=await api('/api/checks');const skuOptions=state.catalog.skus.map(s=>`<option value="${escapeHtml(s)}" ${s==='gb300'?'selected':''}>${escapeHtml(s.toUpperCase())}</option>`).join('');$('sku').innerHTML=skuOptions;$('catalog-sku').innerHTML=skuOptions;renderChecks();renderCatalog();await refresh();setWizardStep(1);$('connection-status').textContent='Connected';}catch(error){$('connection-status').textContent='Unavailable';notice(`Controller unavailable: ${error.message}`)}})();
