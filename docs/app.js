const el=id=>document.getElementById(id);
const state={view:'medicamentos',q:'',page:1,total:0,size:25,filter:'todos',uf:'SP',fpMode:'values',role:'consulta',requestId:0};
const configs={
  programas:{title:'Programas e plataformas',kicker:'DIRETÓRIO PBM',section:'Programas e autorizadores',desc:'Vínculos publicados e respectiva origem. Não é confirmação de que o programa esteja ativo hoje.',placeholder:'Nome do programa, laboratório ou plataforma…',endpoint:'/api/programs',columns:['PROGRAMA','LABORATÓRIO','PLATAFORMA','DATA E EVIDÊNCIA','FONTE','CADASTRO']},
  medicamentos:{title:'Medicamentos PBM',kicker:'APRESENTAÇÕES',section:'Medicamentos participantes',desc:'EAN, fabricante, programa e descontos publicados por fontes identificadas. O benefício efetivo depende do autorizador.',placeholder:'Nome, EAN, princípio ativo ou laboratório…',endpoint:'/api/medicines',columns:['MEDICAMENTO / APRESENTAÇÃO','FABRICANTE','PROGRAMA','PLATAFORMA','EAN','DESCONTO','REFERÊNCIA','CADASTRO']},
  cadastros:{title:'Cadastros dos programas',kicker:'ACESSO AOS PROGRAMAS',section:'Links de cadastro',desc:'Canais publicados pelos próprios programas, com identificação quando se trata de portal institucional.',placeholder:'Programa ou laboratório…',endpoint:'/api/registrations',columns:['PROGRAMA','LABORATÓRIO','TIPO DE ACESSO','DATA DE REFERÊNCIA','LINK']},
  geral:{title:'Catálogo geral',kicker:'BASE REGULATÓRIA',section:'Cadastro de medicamentos',desc:'Registros da CMED/Anvisa, quando importados. A existência na CMED não comprova participação em PBM.',placeholder:'Medicamento, EAN, apresentação ou fabricante…',endpoint:'/api/general',columns:['MEDICAMENTO','PRINCÍPIO ATIVO','FABRICANTE','EAN / REGISTRO','FONTE']},
  fp:{title:'Farmácia Popular',kicker:'PROGRAMA PÚBLICO',section:'Produtos e valores de referência por UF',desc:'Módulo separado dos PBMs privados. Gratuidade ao beneficiário, condicionada às regras de elegibilidade e autorização do programa.',placeholder:'Medicamento ou EAN…',endpoint:'/api/fp',columns:['MEDICAMENTO','PRINCÍPIO ATIVO','FABRICANTE','EAN','FONTE']},
  monitor:{title:'Fontes e monitoramento',kicker:'RASTREABILIDADE',section:'Histórico das fontes',desc:'Verificações técnicas a cada 6 horas. Alteração de página não comprova alteração comercial e não atualiza os descontos automaticamente.',placeholder:'Filtrar nome da fonte…',endpoint:'/api/monitor',columns:['FONTE','ÚLTIMA VERIFICAÇÃO','SITUAÇÃO','ÚLTIMA ALTERAÇÃO','OBSERVAÇÃO']}
};
const regCache=[];const slug=s=>String(s??'').normalize('NFD').replace(/\p{M}/gu,'').toLowerCase().replace(/[^a-z0-9]/g,'');
const valueColumns=['PRODUTO / REFERÊNCIA','INDICAÇÃO','UNIDADE','UF','VALOR UNITÁRIO','FONTE'];
function registrationFor(program,manufacturer){const pk=slug(program),mk=slug(manufacturer);if(!pk)return null;return regCache.find(r=>{let aliases=[r.program,...String(r.aliases||'').split('|')].map(slug);let m=slug(r.manufacturer);return aliases.includes(pk)&&(!mk || mk.includes(m)||m.includes(mk));});}
const fmtDate=s=>{if(!s)return 'Não verificado';const d=new Date(s);return Number.isNaN(d.getTime())?s:d.toLocaleString('pt-BR',{dateStyle:'short',timeStyle:'short'});};
function create(tag,cls='',text=''){const x=document.createElement(tag);if(cls)x.className=cls;if(text!==undefined && text!==null)x.textContent=String(text);return x;}
function addTextCell(tr,text,cls=''){let td=create('td',cls,text);tr.append(td);return td;}
function addMixed(tr,main,sub){const td=create('td');td.append(create('div','primary-cell',main));if(sub)td.append(create('div','sub',sub));tr.append(td);}
function safeHref(v){try{const u=new URL(String(v));if(u.protocol==='https:'&&!u.username&&!u.password&&u.hostname.includes('.')&&!/^(localhost|127\.|10\.|192\.168\.)/.test(u.hostname))return u.href;}catch{}return '';}
function linkCell(tr,url,label='Abrir fonte'){const td=create('td');const href=safeHref(url);if(href){const a=create('a','btn-link',label);a.href=href;a.target='_blank';a.rel='noopener noreferrer nofollow';td.append(a);}else td.append(create('span','muted','Indisponível'));tr.append(td);}
function dotStatus(s){const cl=String(s||'').replace(/[^a-z_]/g,'');return create('span','monitor-state state-'+cl,s||'Não verificado');}
function renderRow(tr,x){switch(state.view){
  case 'programas':addMixed(tr,x.program,x.category);addTextCell(tr,x.manufacturer);addTextCell(tr,x.platform,'primary-cell');addMixed(tr,x.dataset_date||'Data não informada',x.evidence||'Vigência pendente');linkCell(tr,x.source_url);const r=registrationFor(x.program,x.manufacturer);linkCell(tr,r?.registration_url,'Cadastro ↗');break;
  case 'medicamentos':addMixed(tr,x.name,x.presentation||x.ingredient||x.status);addTextCell(tr,x.manufacturer);addTextCell(tr,x.program||'Não informado');addTextCell(tr,x.authorizer||'Não informado');addTextCell(tr,x.ean||'—');addMixed(tr,x.discount||'Sujeito a consulta',x.source_key==='pbm_capturas_portaldopbm'?'Estimativa histórica — não garantida':x.source_key?.includes('rede_inova')?'Informado por rede — confirmar':'Confirmar no programa');linkCell(tr,x.source_url,'Fonte');const rm=registrationFor(x.program,x.manufacturer);linkCell(tr,rm?.registration_url,'Cadastro ↗');break;
  case 'geral':addMixed(tr,x.name,x.presentation);addTextCell(tr,x.ingredient||'—');addTextCell(tr,x.manufacturer||'—');addMixed(tr,x.ean||'—',x.registration||'');linkCell(tr,x.source_url);break;
  case 'fp':if(state.fpMode==='values'){addTextCell(tr,x.item,'primary-cell');addTextCell(tr,x.indication||'—');addTextCell(tr,x.unit);addTextCell(tr,x.uf);addMixed(tr,Number(x.cents/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'}),x.dataset_date||'Tabela de referência; não é preço ao paciente');linkCell(tr,x.source_url);}else{addMixed(tr,x.name,x.presentation);addTextCell(tr,x.ingredient||'—');addTextCell(tr,x.manufacturer||'—');addTextCell(tr,x.ean||'—');linkCell(tr,x.source_url);}break;
  case 'cadastros':addMixed(tr,x.program,x.note);addTextCell(tr,x.manufacturer);addTextCell(tr,x.kind);addTextCell(tr,x.checked_at||'Não informada');linkCell(tr,x.registration_url,'Acessar cadastro ↗');break;
  case 'monitor':addMixed(tr,x.label,x.category||'');addTextCell(tr,fmtDate(x.checked_at));const td=create('td');td.append(dotStatus(x.state));tr.append(td);addTextCell(tr,fmtDate(x.last_changed));addTextCell(tr,x.error||'—');break;
}}
async function api(path,opts){const base=(window.PBM_API_BASE||'').trim().replace(/\/+$/,'');if(!/^https:\/\/[a-z0-9.-]+$/i.test(base))throw Error('Configure a URL HTTPS da API em config.js');const u=new URL(path,location.origin);const r=await fetch(base+u.pathname+u.search,{cache:'no-store',...opts});let data;try{data=await r.json();}catch{throw Error('Resposta inesperada do servidor');}if(!r.ok)throw Error(data.erro||'Falha HTTP '+r.status);return data;}
function banner(text,warning=false){const e=el('notice');e.textContent=text;e.className='notice'+(warning?' warning':'');}
async function loadStatus(){try{const d=await api('/api/status');el('n-programs').textContent=d.counts.programas.toLocaleString('pt-BR');el('n-items').textContent=d.counts.medicamentos_pbm.toLocaleString('pt-BR');el('n-links').textContent=d.counts.cadastros.toLocaleString('pt-BR');el('n-sources').textContent=d.counts.fontes.toLocaleString('pt-BR');}catch(e){banner('Banco central ainda não inicializado. '+e.message,true);}}
async function loadUser(){try{const d=await api('/api/me');state.role=d.role;el('role').textContent=d.role==='admin'?'Administrador':'Consulta';el('session').textContent=d.email;}catch(e){el('session').textContent='Sem acesso: '+e.message;}}
async function loadPlatforms(){try{let d=await api('/api/programs?size=1');const sel=el('filter');sel.replaceChildren(new Option('Todas as plataformas','todos'));for(const p of d.platforms){sel.add(new Option(p,p));}}catch{}}
function selectView(name){if(!configs[name])return;state.view=name;state.page=1;state.q='';state.filter='todos';state.fpMode=name==='fp'?'values':'products';el('q').value='';document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===name));const c=configs[name];el('page-title').textContent=c.title;el('section-eyebrow').textContent=c.kicker;el('section-title').textContent=name==='fp'?'Valores de referência por UF':c.section;el('section-description').textContent=c.desc;el('q').placeholder=name==='fp'?'Buscar medicamento na tabela de valores por UF…':c.placeholder;el('filter-wrap').classList.toggle('hidden',name!=='programas');el('uf-wrap').classList.toggle('hidden',name!=='fp' || state.fpMode!=='values');el('fp-tabs').classList.toggle('hidden',name!=='fp');el('fp-operations').classList.toggle('hidden',name!=='fp');document.querySelectorAll('[data-fp-mode]').forEach(b=>b.className='btn '+(b.dataset.fpMode===state.fpMode?'primary':'subtle'));el('stats').classList.toggle('hidden',name==='monitor');banner(name==='fp'?'Os valores de referência por UF são exibidos somente quando importados; não são valores pagos pelo consumidor.':name==='geral'?'O cadastro CMED/Anvisa não comprova participação em PBM.':name==='monitor'?'Monitoramento verifica fontes e detecta alterações, mas não autentica condições comerciais.': 'Dados conforme fontes disponíveis; confirme vigência e desconto no programa.');
  if(name==='monitor'&&state.role==='admin')addMonitorButton();else document.getElementById('monitor-actions')?.remove();
  void load();}
function addMonitorButton(){document.getElementById('monitor-actions')?.remove();const box=create('div','monitor-box');box.id='monitor-actions';box.append(create('span','','Somente administrador: executar conferência de até 6 fontes públicas.'));const btn=create('button','btn primary','Verificar agora');btn.onclick=async()=>{btn.disabled=true;btn.textContent='Verificando…';try{const data=await api('/api/admin/check-now',{method:'POST',headers:{'X-PBM-Action':'check'}});banner(`${data.n} fonte(s) verificadas. Alterações exigem revisão antes de importar.`);await load();}catch(e){banner(e.message,true);}finally{btn.disabled=false;btn.textContent='Verificar agora';}};box.append(btn);el('notice').after(box);}
async function load(){const current=++state.requestId;const c=configs[state.view];let u=new URL(state.view==='fp'&&state.fpMode==='values'?'/api/fp-values':c.endpoint,location.origin);if(state.view!=='monitor'){u.searchParams.set('q',state.q);u.searchParams.set('page',state.page);u.searchParams.set('size',state.size);}
  if(state.view==='programas'&&state.filter!=='todos')u.searchParams.set('platform',state.filter);
  if(state.view==='fp'&&state.fpMode==='values')u.searchParams.set('uf',state.uf);
  el('results').querySelector('thead').replaceChildren();el('results').querySelector('tbody').replaceChildren();el('empty').classList.add('hidden');el('total').textContent='…';
  try{
    let d=await api(u.toString());if(current!==state.requestId)return;
    if(state.view==='monitor'){d={total:d.items.length,items:d.items.filter(x=>!state.q||(x.label+' '+x.url).toLowerCase().includes(state.q.toLowerCase())),page:1,page_size:d.items.length};}
    const tr=create('tr');for(const text of (state.view==='fp'&&state.fpMode==='values'?valueColumns:c.columns))tr.append(create('th','',text));el('results').querySelector('thead').append(tr);
    const body=el('results').querySelector('tbody');for(const item of d.items??[]){const row=create('tr');renderRow(row,item);body.append(row);}
    const total=state.view==='monitor'?d.items.length:d.total;state.total=total;el('total').textContent=total.toLocaleString('pt-BR');el('empty').classList.toggle('hidden',total===0);
    const max=Math.max(1,Math.ceil((d.total||0)/(d.page_size||state.size)));
    el('page').textContent=`Página ${state.view==='monitor'?1:state.page} de ${state.view==='monitor'?1:max}`;
    el('prev').disabled=state.view==='monitor'||state.page<=1;el('next').disabled=state.view==='monitor'||state.page>=max;
    el('meta').textContent=state.view==='monitor'?'Últimas verificações técnicas':'Registros com origem identificada';
  }catch(e){if(current!==state.requestId)return;banner('Não foi possível consultar a base: '+e.message,true);el('total').textContent='—';}
}
let wait;el('q').addEventListener('input',e=>{clearTimeout(wait);wait=setTimeout(()=>{state.q=e.target.value.trim().slice(0,100);state.page=1;void load();},260);});
el('filter').addEventListener('change',e=>{state.filter=e.target.value;state.page=1;void load();});
el('clear').addEventListener('click',()=>{state.q='';state.filter='todos';state.page=1;el('q').value='';el('filter').value='todos';void load();});
el('prev').addEventListener('click',()=>{if(state.page>1){state.page--;void load();}});el('next').addEventListener('click',()=>{if(state.page*state.size<state.total){state.page++;void load();}});
for(const b of document.querySelectorAll('[data-view]'))b.addEventListener('click',()=>selectView(b.dataset.view));
for(const b of document.querySelectorAll('[data-fp-mode]'))b.addEventListener('click',()=>{state.fpMode=b.dataset.fpMode;state.page=1;el('uf-wrap').classList.toggle('hidden',state.fpMode!=='values');el('section-title').textContent=state.fpMode==='values'?'Valores de referência por UF':'Medicamentos / EAN';el('q').placeholder=state.fpMode==='values'?'Buscar medicamento na tabela de valores por UF…':'Medicamento ou EAN…';document.querySelectorAll('[data-fp-mode]').forEach(x=>x.className='btn '+(x.dataset.fpMode===state.fpMode?'primary':'subtle'));void load();});
const uf=el('uf');for(const x of 'AC AL AP AM BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO'.split(' '))uf.add(new Option(x,x));uf.value='SP';uf.addEventListener('change',e=>{state.uf=e.target.value;state.page=1;void load();});
await loadUser();await Promise.all([loadStatus(),loadPlatforms(),api('/api/registrations?size=100').then(x=>regCache.push(...x.items)).catch(()=>{})]);selectView('medicamentos');


/* Farmácia Popular: painel de status somente leitura.
   Não possui token, endpoint de escrita ou acionamento público. */
const FP_ACTIONS_URL='https://api.github.com/repos/atendimentopsenedois/central-pbm/actions/workflows/atualizar-farmacia-popular.yml/runs?per_page=1';
const FP_MIN_INTERVAL_MS=60000;
let fpLastStatusAt=0, fpStatusBusy=false;
function fpStatusText(msg){const e=el('fp-status-output');if(e)e.textContent=msg;}
async function fpFetchSafe(url,limitMs=12000){
  const ctl=new AbortController();const tid=setTimeout(()=>ctl.abort(),limitMs);
  try{const res=await fetch(url,{signal:ctl.signal,cache:'no-store',headers:{Accept:'application/vnd.github+json'}});
    if(!res.ok)throw Error('HTTP '+res.status);
    return await res.json();
  }finally{clearTimeout(tid)}
}
el('fp-check-status')?.addEventListener('click',async ()=>{
  if(fpStatusBusy)return;
  const now=Date.now();
  if(now-fpLastStatusAt<FP_MIN_INTERVAL_MS){fpStatusText('Consulta limitada a uma por minuto. Use os dados da verificação anterior e tente novamente depois.');return;}
  fpStatusBusy=true;fpLastStatusAt=now;const btn=el('fp-check-status');btn.disabled=true;
  const badge=el('fp-update-state');badge.textContent='Verificando';
  fpStatusText('Verificando GitHub Actions, saúde da API e valor de referência no D1...');
  try{
    const base=String(window.PBM_API_BASE||'').trim().replace(/\/+$/,'');
    if(!/^https:\/\/[a-z0-9.-]+\.workers\.dev$/i.test(base))throw Error('URL da API inválida em config.js');
    const queries=await Promise.allSettled([
      fpFetchSafe(FP_ACTIONS_URL),
      fpFetchSafe(base+'/api/health'),
      fpFetchSafe(base+'/api/fp-values?q=dapagliflozina&uf=SP&page=1&size=30')
    ]);
    const run=queries[0].status==='fulfilled'?queries[0].value.workflow_runs?.[0]:null;
    const health=queries[1].status==='fulfilled'?queries[1].value:null;
    const catalog=queries[2].status==='fulfilled'?queries[2].value:null;
    const errors=queries.map((x,i)=>x.status==='rejected'?['GitHub Actions','API','Valores FP'][i]+': '+x.reason.message:'').filter(Boolean);
    const working=health?.db==='vinculado' && health?.schema==='ok';
    const rows=Array.isArray(catalog?.items)?catalog.items:[];
    const dapa=rows.find(x=>/dapagliflozina/i.test(String(x.item||'')) && String(x.uf)==='SP');
    const price=dapa?Number(dapa.cents/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'}):'Não localizado';
    const runLabel=run?(run.status==='completed'?(run.conclusion==='success'?'Sucesso':'Falha ('+run.conclusion+')'):'Em andamento ('+run.status+')'):'Sem execução registrada';
    const date=run?.created_at?new Date(run.created_at).toLocaleString('pt-BR',{timeZone:'America/Sao_Paulo'}):'Não informada';
    const oldValue=dapa&&Number(dapa.cents)!==205;
    badge.textContent=errors.length?'Indisponibilidade parcial':!working?'API indisponível':oldValue?'Valor desatualizado':run?.conclusion==='success'?'Execução OK':'Verificação necessária';
    fpStatusText('GitHub Actions: '+runLabel+' — '+date+' | API/D1: '+(working?'Disponível':'Indisponível ou não verificada')+
      ' | Dapagliflozina 10 mg/SP: '+price+(dapa?' (referência '+String(dapa.dataset_date||'não informada')+')':'')+
      (oldValue?' | Atenção: não corresponde a R$ 2,05 da Portaria 12.613/2026.':'')+
      (errors.length?' | Erros: '+errors.join('; '):'')+
      ' | Execução verde não comprova importação: confira a revisão e a data dos dados no D1.');
  }catch(e){badge.textContent='Falha na consulta';fpStatusText('Não foi possível concluir a verificação: '+e.message);}
  finally{fpStatusBusy=false;btn.disabled=false;}
});

