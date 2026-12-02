/* Central PBM 0.6.1: atualização segura (sem endpoint público de escrita). */
(() => {
  'use strict';
  const WORKFLOW='https://github.com/atendimentopsenedois/central-pbm/actions/workflows/atualizar-farmacia-popular.yml';
  const RUNS='https://api.github.com/repos/atendimentopsenedois/central-pbm/actions/workflows/atualizar-farmacia-popular.yml/runs?per_page=1';
  let official=null,last=0;
  const norm=s=>String(s||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/\s+/g,' ').trim();
  const active=()=>!!document.querySelector('[data-view="fp"].active') && !!document.querySelector('[data-fp-mode="values"].primary');
  const money=n=>(n/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'});
  function updateRows(){
    if(!active()||!official)return;
    const rec=official.records?.find(x=>norm(x.item)==='dapagliflozina 10 mg');
    if(!rec||rec.dataset_date!=='2026-12-01')return;
    document.querySelectorAll('#results tbody tr').forEach(tr=>{
      const td=tr.querySelectorAll('td');
      if(td.length<6||norm(td[0].textContent)!=='dapagliflozina 10 mg')return;
      const uf=td[3].textContent.trim();
      if(rec.values?.[uf]!==205)return;
      const sub=td[4].querySelector('.sub');
      const oldDate=(sub?.textContent||'').match(/20\d{2}-\d{2}-\d{2}/)?.[0];
      if(oldDate&&oldDate>=rec.dataset_date)return;
      const price=td[4].querySelector('.primary-cell')||td[4];
      if(tr.dataset.fpOfficial==='1'&&price.textContent.trim()===money(205))return;
      price.textContent=money(205);
      const note=sub||document.createElement('div');note.className='sub';
      note.textContent='Valor oficial 01/12/2026; D1 pode aguardar sincronização';
      if(!sub)td[4].append(note);
      const a=td[5].querySelector('a');
      if(a){a.href=rec.source_url;a.target='_blank';a.rel='noopener noreferrer nofollow';}
      tr.dataset.fpOfficial='1';
    });
  }
  async function status(button,out){
    if(Date.now()-last<60000){out.textContent='Consulta limitada: 1 vez por minuto neste navegador.';return;}
    last=Date.now();button.disabled=true;out.textContent='Conferindo status da API e da sincronização...';
    const fetchJson=async url=>{
      const c=new AbortController(),tm=setTimeout(()=>c.abort(),9000);
      try{const r=await fetch(url,{signal:c.signal,cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return await r.json();}
      finally{clearTimeout(tm);}
    };
    const base=String(window.PBM_API_BASE||'').replace(/\/+$/,'');
    const [gh,db]=await Promise.allSettled([
      fetchJson(RUNS),
      /^https:\/\/[a-z0-9.-]+$/i.test(base)?fetchJson(base+'/api/fp-values?q=dapagliflozina&uf=SP&size=10'):Promise.reject(Error('API indisponível'))
    ]);
    const run=gh.status==='fulfilled'?gh.value.workflow_runs?.[0]:null;
    const fp=db.status==='fulfilled'?db.value.items?.find(x=>norm(x.item)==='dapagliflozina 10 mg'):null;
    const dbValue=fp?money(fp.cents):'não confirmado';
    const when=run?.created_at?new Date(run.created_at).toLocaleString('pt-BR'):'—';
    const job=run?run.status+(run.conclusion?' / '+run.conclusion:''):'não disponível';
    out.textContent='Fonte oficial: R$ 2,05 (01/12/2026) · D1 / SP: '+dbValue+' · GitHub: '+job+' · Última execução: '+when+' · Verificação limitada a 1/min por navegador.';
    button.disabled=false;
  }
  function init(){
    const tabs=document.getElementById('fp-tabs');if(!tabs)return;
    const box=document.createElement('div');box.id='fp-utilities';
    box.style.cssText='display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin:0 0 16px';
    const force=document.createElement('a');force.href=WORKFLOW;force.target='_blank';force.rel='noopener noreferrer';
    force.className='btn primary';force.style.cssText='text-decoration:none;display:inline-flex;align-items:center';
    force.title='Acesso autenticado: clique em Run workflow para solicitar a atualização. Nenhuma execução é disparada por visitante anônimo.';
    force.textContent='↻ Forçar atualização';
    const check=document.createElement('button');check.className='btn subtle';check.type='button';check.textContent='◷ Consultar status';
    const out=document.createElement('div');out.style.cssText='flex-basis:100%;font-size:12px;color:#a6c6c9;line-height:1.5';
    out.setAttribute('role','status');out.textContent='A atualização manual exige conta autorizada no GitHub; os valores são consultáveis sem login.';
    check.addEventListener('click',()=>void status(check,out));box.append(force,check,out);tabs.after(box);
    const show=()=>{box.style.display=document.querySelector('[data-view="fp"].active')?'flex':'none';};
    document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>{setTimeout(show,0);setTimeout(updateRows,100);}));
    const tbody=document.querySelector('#results tbody');
    if(tbody)new MutationObserver(updateRows).observe(tbody,{childList:true,subtree:true});
    fetch('./data/fp-valores-oficiais.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('Catálogo indisponível');return r.json();}).then(j=>{
      if(j.schema!==1||!Array.isArray(j.records))throw Error('Formato inválido');
      official=j;updateRows();
    }).catch(e=>{out.textContent='Referência oficial complementar indisponível; consulte a fonte: '+e.message;});
    show();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();