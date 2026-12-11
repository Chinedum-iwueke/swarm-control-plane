/* Observation-backed attention. Presentation rotates selection, never manufactures work. */
(() => {
  const el = id => document.getElementById(id), esc = escapeHtml;
  let data = null, selected = null, page = null, rows = [], busy = false, generation = 0;
  let presentation = false, lastRefresh = 0, lastRotation = 0, recordRequest = 0;
  const hidden = new Set();
  try { for (const key of JSON.parse(localStorage.getItem('cognitive-hidden') || '[]')) hidden.add(key); } catch (_) {}
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const uuid = /^[a-f0-9-]{36}$/i;
  const visible = () => !document.hidden && state.activeView === 'knowledge';
  const arc = (start, end) => {
    const p = a => [160 + 123*Math.cos(a),160 + 123*Math.sin(a)];
    const a=p(start), b=p(end);
    return `M ${a[0]} ${a[1]} A 123 123 0 ${end-start>Math.PI?1:0} 1 ${b[0]} ${b[1]}`;
  };
  function controls() {
    const b=el('cognitive-presentation');
    b.innerHTML=missionIcon(presentation?'Pause':'Play');
    b.setAttribute('aria-pressed',String(presentation));
    b.title=b.ariaLabel=presentation?'Pause attention presentation':'Start attention presentation';
  }
  function paint() {
    if (!data) return;
    const focus=document.activeElement;
    const focusKey=focus?.dataset?.cognitiveMetric;
    const focusContainer=focus?.closest('#cognitive-ring,#cognitive-categories,#cognitive-learning')?.id;
    const activity=data.measurements.filter(m=>m.section==='activity');
    const shown=activity.filter(m=>!hidden.has(m.key));
    const center=data.measurements.find(m=>m.section==='center');
    el('cognitive-count').textContent=center?.count ?? '\u2014';
    el('cognitive-unit').textContent=center?.available ? center.unit : 'Activity unavailable';
    el('cognitive-status').textContent=`Observed ${formatDate(data.as_of)}. Counts include currently accessible records only.`;
    el('cognitive-learning-window').textContent=`Published records: ${formatDate(data.since)} to ${formatDate(data.as_of)}${data.window==='current'?' (last 15 minutes)':''}.`;
    const button = m => `<button type="button" data-cognitive-metric="${esc(m.key)}" aria-pressed="${m.key===selected}" title="${esc(m.note || m.unit)}"><span>${esc(m.label)}</span><b>${m.count ?? '\u2014'}</b><small>${esc(m.unit)}</small></button>`;
    el('cognitive-categories').innerHTML=shown.map(button).join('');
    el('cognitive-ring').innerHTML=shown.map((m,i)=>`<path d="${arc(i*2*Math.PI/shown.length-Math.PI/2+.04,(i+1)*2*Math.PI/shown.length-Math.PI/2-.04)}" class="${m.count>0?'has-records':''} ${m.available?'':'unavailable'}" data-cognitive-metric="${esc(m.key)}" role="button" tabindex="0" aria-pressed="${m.key===selected}" aria-label="${esc(m.label)}: ${m.count ?? 'unavailable'} ${esc(m.unit)}"><title>${esc(m.label)}: ${m.count ?? 'unavailable'} ${esc(m.unit)}</title></path>`).join('');
    el('cognitive-learning').innerHTML=data.measurements.filter(m=>m.section==='learning').map(m=>`<button type="button" data-cognitive-metric="${esc(m.key)}" aria-pressed="${m.key===selected}" title="${esc(m.note || m.unit)}"><strong>${m.count ?? '\u2014'}</strong><span>${esc(m.label)}</span><small>${esc(m.unit)}</small></button>`).join('');
    el('cognitive-dimensions').innerHTML=activity.map(m=>`<label><input type="checkbox" data-cognitive-dimension="${esc(m.key)}" ${hidden.has(m.key)?'':'checked'}>${esc(m.label)}</label>`).join('');
    el('cognitive-highlight').textContent=data.measurements.find(m=>m.key===selected)?.label || 'No category selected';
    if(focusKey && focusContainer) el(focusContainer).querySelector(`[data-cognitive-metric="${CSS.escape(focusKey)}"]`)?.focus({preventScroll:true});
  }
  function clearObservation(message) {
    data=null;rows=[];page=null;el('cognitive-count').textContent='\u2014';el('cognitive-status').textContent=message;
    for(const id of ['cognitive-ring','cognitive-categories','cognitive-learning','cognitive-dimensions']) el(id).innerHTML='';
    el('cognitive-highlight').textContent='No category selected';el('cognitive-learning-window').textContent='';ledger();
  }
  function ledger() {
    const m=page || data?.measurements.find(m=>m.key===selected);
    el('cognitive-record-title').textContent=m?.label || 'Underlying records';
    el('cognitive-record-note').textContent=m ? `${m.note || m.unit}${m.available ? ` · ${rows.length} of ${page?.count ?? m.count} records loaded` : ''}` : 'No selection';
    el('cognitive-records').innerHTML=rows.map(r=>`<div class="cognitive-record"><div><strong>${esc(r.label)}</strong><small>${esc(r.id)} · ${esc(formatDate(r.occurred_at))}</small></div>${r.kind==='task'?`<button data-cognitive-task="${esc(r.id)}">Open task</button>`:r.object_id?`<button data-cognitive-object="${esc(r.object_id)}">Inspect evidence</button>`:''}</div>`).join('') || (m?.available?'<p class="muted">No records in this observation window.</p>':'');
    el('cognitive-more').hidden=page?.next_offset == null;
  }
  async function records(key, more=false) {
    if (!data) return;
    selected=key;
    const requestId=++recordRequest, version=generation;
    const params=new URLSearchParams({window:data.window,as_of:data.as_of,metric:key,offset:more?String(page?.next_offset || 0):'0'});
    if (!more) {rows=[];page=null;}
    paint();ledger();
    el('cognitive-more').disabled=true;
    try {
      const result=await request(`/api/knowledge/cognition?${params}`);
      if (version!==generation || key!==selected || requestId!==recordRequest) return;
      page=result.measurements[0];rows=more?rows.concat(page.records):page.records;ledger();
    } catch (_) {
      if (version===generation && requestId===recordRequest) {rows=[];page=null;ledger();el('cognitive-record-note').textContent='Record lookup unavailable. No complete evidence count can be inferred from this view.';}
    } finally { if (requestId===recordRequest) el('cognitive-more').disabled=false; }
  }
  async function refresh(force=false) {
    if (busy || !visible() || (!force && Date.now()-lastRefresh<60000)) return;
    if (state.demo) {clearObservation('Synthetic demonstration: live institutional measurements are not loaded.');return;}
    busy=true;lastRefresh=Date.now();const version=++generation;++recordRequest;
    try {
      const next=await request(`/api/knowledge/cognition?window=${el('cognitive-window').value}`);
      if (version!==generation) return;
      if(next.schema_version!=='cognitive-activity-v1') throw new Error('Unsupported projection');
      data=next;paint();if(selected) await records(selected);
    } catch (_) {
      if(version===generation) clearObservation('Cognitive observations unavailable. Activity is unknown, not zero.');
    } finally {busy=false;}
  }
  el('cognitive-observatory').addEventListener('click', e=>{
    const target=e.target.closest('[data-cognitive-metric],[data-cognitive-task],[data-cognitive-object]');
    if(!target)return;
    if(target.dataset.cognitiveMetric) {presentation=false;controls();records(target.dataset.cognitiveMetric);}
    if(uuid.test(target.dataset.cognitiveTask || '')) openTask(target.dataset.cognitiveTask);
    if(uuid.test(target.dataset.cognitiveObject || '')) {setResearchMode('explore');queryGraphRoot(target.dataset.cognitiveObject);}
  });
  el('cognitive-ring').addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key) && e.target.dataset.cognitiveMetric){e.preventDefault();e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}));}});
  el('cognitive-dimensions').addEventListener('change',e=>{const key=e.target.dataset.cognitiveDimension;if(!key)return;e.target.checked?hidden.delete(key):hidden.add(key);try{localStorage.setItem('cognitive-hidden',JSON.stringify([...hidden]));}catch(_){}paint();});
  el('cognitive-window').onchange=()=>{++generation;selected=null;clearObservation('Loading observation window');lastRefresh=0;refresh(true);};
  el('cognitive-more').onclick=()=>records(selected,true);
  el('cognitive-clear').onclick=()=>{selected=null;++recordRequest;rows=[];page=null;paint();ledger();};
  el('cognitive-presentation').onclick=()=>{presentation=!presentation;lastRotation=Date.now();controls();};
  el('cognitive-observatory').addEventListener('focusin',e=>{if(e.target.id!=='cognitive-presentation'){presentation=false;controls();}});
  setInterval(()=>{
    refresh();
    if(!presentation || !visible() || reduced.matches || document.body.dataset.motion==='quiet' || Date.now()-lastRotation<10000 || !data)return;
    const active=data.measurements.filter(m=>m.section==='activity' && m.count>0 && !hidden.has(m.key));
    if(!active.length)return;
    lastRotation=Date.now();records(active[(active.findIndex(m=>m.key===selected)+1)%active.length].key);
  },5000);
  controls();
})();
