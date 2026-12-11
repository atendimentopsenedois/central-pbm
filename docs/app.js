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
function eanCell(tr,x){const s=String(x.status||'');let sub='';if(!x.ean)sub='EAN não identificado';else if(s.includes('digito/formato divergente'))sub='Código publicado divergente';else if(s.includes('EAN identificado por CMED'))sub='EAN CMED · confirmar no PBM';else if(s.includes('EAN identificado por lista'))sub='EAN por lista da rede';else if(s.includes('Identificacao comercial por EAN exato'))sub='EAN oficial · cadastro CMED';else if(x.source_key?.includes('rede_inova'))sub='EAN publicado pela rede';else if(x.source_key==='fp')sub='EAN publicado pelo MS';addMixed(tr,x.ean||'—',sub);tr.lastElementChild.title=s;}
function renderRow(tr,x){switch(state.view){
  case 'programas':addMixed(tr,x.program,x.category);addTextCell(tr,x.manufacturer);addTextCell(tr,x.platform,'primary-cell');addMixed(tr,x.dataset_date||'Data não informada',x.evidence||'Vigência pendente');linkCell(tr,x.source_url);const r=registrationFor(x.program,x.manufacturer);linkCell(tr,r?.registration_url,'Cadastro ↗');break;
  case 'medicamentos':addMixed(tr,x.name,x.presentation||x.ingredient||x.status);addTextCell(tr,x.manufacturer);addTextCell(tr,x.program||'Não informado');addTextCell(tr,x.authorizer||'Não informado');eanCell(tr,x);addMixed(tr,x.discount||'Sujeito a consulta',x.source_key==='pbm_capturas_portaldopbm'?'Estimativa histórica — não garantida':x.source_key?.includes('rede_inova')?'Informado por rede — confirmar':'Confirmar no programa');linkCell(tr,x.source_url,'Fonte');const rm=registrationFor(x.program,x.manufacturer);linkCell(tr,rm?.registration_url,'Cadastro ↗');break;
  case 'geral':addMixed(tr,x.name,x.presentation);addTextCell(tr,x.ingredient||'—');addTextCell(tr,x.manufacturer||'—');addMixed(tr,x.ean||'—',x.registration||'');linkCell(tr,x.source_url);break;
  case 'fp':if(state.fpMode==='values'){addTextCell(tr,x.item,'primary-cell');addTextCell(tr,x.indication||'—');addTextCell(tr,x.unit);addTextCell(tr,x.uf);addMixed(tr,Number(x.cents/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'}),x.dataset_date||'Tabela de referência; não é preço ao paciente');linkCell(tr,x.source_url);}else{addMixed(tr,x.name,x.presentation);addTextCell(tr,x.ingredient||'—');addTextCell(tr,x.manufacturer||'—');eanCell(tr,x);linkCell(tr,x.source_url);}break;
  case 'cadastros':addMixed(tr,x.program,x.note);addTextCell(tr,x.manufacturer);addTextCell(tr,x.kind);addTextCell(tr,x.checked_at||'Não informada');linkCell(tr,x.registration_url,'Acessar cadastro ↗');break;
  case 'monitor':addMixed(tr,x.label,x.category||'');addTextCell(tr,fmtDate(x.checked_at));const td=create('td');td.append(dotStatus(x.state));tr.append(td);addTextCell(tr,fmtDate(x.last_changed));addTextCell(tr,x.error||'—');break;
}}
async function api(path,opts){const base=(window.PBM_API_BASE||'').trim().replace(/\/+$/,'');if(!/^https:\/\/[a-z0-9.-]+$/i.test(base))throw Error('Configure a URL HTTPS da API em config.js');const u=new URL(path,location.origin);const r=await fetch(base+u.pathname+u.search,{cache:'no-store',...opts});let data;try{data=await r.json();}catch{throw Error('Resposta inesperada do servidor');}if(!r.ok)throw Error(data.erro||'Falha HTTP '+r.status);return data;}
function banner(text,warning=false){const e=el('notice');e.textContent=text;e.className='notice'+(warning?' warning':'');}
async function loadStatus(){try{const d=await api('/api/status');el('n-programs').textContent=d.counts.programas.toLocaleString('pt-BR');el('n-items').textContent=d.counts.medicamentos_pbm.toLocaleString('pt-BR');el('n-links').textContent=d.counts.cadastros.toLocaleString('pt-BR');el('n-sources').textContent=d.counts.fontes.toLocaleString('pt-BR');}catch(e){banner('Banco central ainda não inicializado. '+e.message,true);}}
async function loadUser(){try{const d=await api('/api/me');state.role=d.role;el('role').textContent=d.role==='admin'?'Administrador':'Consulta';el('session').textContent=d.email;}catch(e){el('session').textContent='Sem acesso: '+e.message;}}
async function loadPlatforms(){try{let d=await api('/api/programs?size=1');const sel=el('filter');sel.replaceChildren(new Option('Todas as plataformas','todos'));for(const p of d.platforms){sel.add(new Option(p,p));}}catch{}}
function selectView(name){if(!configs[name])return;state.view=name;state.page=1;state.q='';state.filter='todos';state.fpMode=name==='fp'?'values':'products';el('q').value='';document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===name));const c=configs[name];el('page-title').textContent=c.title;el('section-eyebrow').textContent=c.kicker;el('section-title').textContent=name==='fp'?'Valores de referência por UF':c.section;el('section-description').textContent=c.desc;el('q').placeholder=name==='fp'?'Buscar medicamento na tabela de valores por UF…':c.placeholder;el('filter-wrap').classList.toggle('hidden',name!=='programas');el('uf-wrap').classList.toggle('hidden',name!=='fp' || state.fpMode!=='values');el('fp-tabs').classList.toggle('hidden',name!=='fp');el('fp-operations').classList.remove('hidden');document.querySelectorAll('[data-fp-mode]').forEach(b=>b.className='btn '+(b.dataset.fpMode===state.fpMode?'primary':'subtle'));el('stats').classList.toggle('hidden',name==='monitor'||name==='fp'||name==='geral');el('home-hero').classList.toggle('hidden',name==='fp'||name==='geral'||name==='monitor');configureModuleControls(name);banner(name==='fp'?'Os valores de referência por UF são exibidos somente quando importados; não são valores pagos pelo consumidor.':name==='geral'?'Catálogo oficial CMED/Anvisa, independente dos PBMs. As apresentações não comprovam adesão a programas de desconto.':name==='monitor'?'Monitoramento verifica fontes e detecta alterações, mas não autentica condições comerciais.': 'Dados conforme fontes disponíveis; confirme vigência e desconto no programa.');
  document.getElementById('monitor-actions')?.remove();
  void load();}
async function load(){const current=++state.requestId;const c=configs[state.view];let u=new URL(state.view==='fp'&&state.fpMode==='values'?'/api/fp-values':c.endpoint,location.origin);if(state.view!=='monitor'){u.searchParams.set('q',state.q);u.searchParams.set('page',state.page);u.searchParams.set('size',state.size);}
  if(state.view==='programas'&&state.filter!=='todos')u.searchParams.set('platform',state.filter);
  if(state.view==='fp'&&state.fpMode==='values')u.searchParams.set('uf',state.uf);
  el('results').querySelector('thead').replaceChildren();el('results').querySelector('tbody').replaceChildren();el('empty').classList.add('hidden');el('total').textContent='…';
  try{
    let d=await api(u.toString());if(current!==state.requestId)return;
    if(state.view==='monitor'){d={total:d.items.length,items:d.items.filter(x=>!state.q||(x.label+' '+x.url).toLowerCase().includes(state.q.toLowerCase())),page:1,page_size:d.items.length};}
    const tr=create('tr');for(const text of (state.view==='fp'&&state.fpMode==='values'?valueColumns:c.columns))tr.append(create('th','',text));el('results').querySelector('thead').append(tr);
    const body=el('results').querySelector('tbody');for(const item of d.items??[]){const row=create('tr');renderRow(row,item);body.append(row);}
    const total=state.view==='monitor'?d.items.length:d.total;state.total=total;el('total').textContent=total.toLocaleString('pt-BR');el('empty').classList.toggle('hidden',total===0);el('empty').textContent=state.view==='fp'?'Nenhum registro encontrado na base consultada. Confira filtros e Status; a ausência não comprova exclusão do programa.':'Nenhum registro nesta consulta. Verifique os filtros ou a cobertura da fonte.';
    const max=Math.max(1,Math.ceil((d.total||0)/(d.page_size||state.size)));
    el('page').textContent=`Página ${state.view==='monitor'?1:state.page} de ${state.view==='monitor'?1:max}`;
    el('prev').disabled=state.view==='monitor'||state.page<=1;el('next').disabled=state.view==='monitor'||state.page>=max;
    el('meta').textContent=state.view==='monitor'?'Últimas verificações técnicas':'Registros com origem identificada';
    if(state.view==='geral'&&total===0&&!state.q)banner('A base CMED ainda não possui registros disponíveis. Use Atualizar para importar a lista oficial e Status para acompanhar.',true);
  }catch(e){if(current!==state.requestId)return;banner('Não foi possível consultar a base: '+e.message,true);el('total').textContent='—';}
}
let wait;el('q').addEventListener('input',e=>{clearTimeout(wait);wait=setTimeout(()=>{state.q=e.target.value.trim().slice(0,100);state.page=1;void load();},260);});
el('filter').addEventListener('change',e=>{state.filter=e.target.value;state.page=1;void load();});
el('clear').addEventListener('click',()=>{state.q='';state.filter='todos';state.page=1;el('q').value='';el('filter').value='todos';void load();});
el('prev').addEventListener('click',()=>{if(state.page>1){state.page--;void load();}});el('next').addEventListener('click',()=>{if(state.page*state.size<state.total){state.page++;void load();}});
for(const b of document.querySelectorAll('[data-view]'))b.addEventListener('click',()=>selectView(b.dataset.view));
for(const b of document.querySelectorAll('[data-fp-mode]'))b.addEventListener('click',()=>{state.fpMode=b.dataset.fpMode;state.page=1;el('uf-wrap').classList.toggle('hidden',state.fpMode!=='values');el('section-title').textContent=state.fpMode==='values'?'Valores de referência por UF':'Medicamentos / EAN';el('q').placeholder=state.fpMode==='values'?'Buscar medicamento na tabela de valores por UF…':'Medicamento ou EAN…';document.querySelectorAll('[data-fp-mode]').forEach(x=>x.className='btn '+(x.dataset.fpMode===state.fpMode?'primary':'subtle'));configureModuleControls('fp');banner(state.fpMode==='values'?'Valores de referência por UF; não são valores pagos pelo consumidor.':'EANs publicados pelo Ministério da Saúde; identificação comercial CMED quando inequívoca. Consulte o autorizador.');void load();});
const uf=el('uf');for(const x of 'AC AL AP AM BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO'.split(' '))uf.add(new Option(x,x));uf.value='SP';uf.addEventListener('change',e=>{state.uf=e.target.value;state.page=1;void load();});





/* Compact authenticated update links and read-only, module-specific status. */
const GH='https://github.com/atendimentopsenedois/central-pbm';
const RAW='https://raw.githubusercontent.com/atendimentopsenedois/central-pbm/main/docs/data/';
const GH_API='https://api.github.com/repos/atendimentopsenedois/central-pbm/actions/workflows/';
const UPDATE_CONFIG={
  fp:{family:'fp',workflow:'atualizar-farmacia-popular.yml',file:'status-atualizacao.json',source:'https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao'},
  catalogos:{family:'catalogos',workflow:'atualizar-catalogos.yml',file:'status-catalogos.json',source:'https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/cmed/precos'},
  ean:{family:'ean',workflow:'atualizar-eans.yml',file:'status-eans.json',source:'https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/codigos-de-barras'}
};
const labelMap={validado:'Validado',validado_escopo:'Validação concluída',pendencias:'Pendências',importado:'Importado',sem_mudanca:'Sem alteração',parcial:'Atualização parcial',falha:'Falha',limitado:'Limite de atualização',disponivel:'Disponível',confirmado:'Confirmado',nao_confirmado:'Não confirmado',verificado:'Verificado',acessivel:'Acessível',alterado:'Alteração detectada',sem_metadados:'Sem metadados',indisponivel:'Indisponível',nao_homologado:'Fonte não homologada',sem_dados_aprovados:'Sem novos dados aprovados',somente_manual:'Somente manual',bloqueado:'Configuração pendente',configuracao_pendente:'Configuração pendente',nao_executado:'Não executado'};
const label=x=>labelMap[x]||String(x||'Não verificado');
const statusView=()=>state.view==='fp'&&state.fpMode==='products'?'fp_ean':state.view;
const familyFor=v=>v==='fp'?'fp':v==='fp_ean'||v==='medicamentos'?'ean':'catalogos';
const updateFor=v=>UPDATE_CONFIG[familyFor(v)];
const money=c=>typeof c==='number'?(c/100).toLocaleString('pt-BR',{style:'currency',currency:'BRL'}):'não confirmado';
let busy=false,serial=0;
const statusCache=new Map();
function configureModuleControls(view){
  const config=updateFor(statusView());
  el('fp-row').classList.remove('hidden');
  el('fp-row').classList.toggle('is-fp',view==='fp');
  el('fp-force-update').href=GH+'/actions/workflows/'+config.workflow;
  el('fp-force-update').title='Atualização autenticada no GitHub: Run workflow → main';
  const source=el('module-source');source.href=config.source;
  source.classList.toggle('hidden',view!=='fp'&&view!=='geral');
  el('fp-status-panel').classList.add('hidden');
  el('fp-check-status').setAttribute('aria-expanded','false');
  el('fp-status-panel').querySelector('details').open=false;
  serial++;
}
async function fetchStatus(url){
  const ctl=new AbortController(),tm=setTimeout(()=>ctl.abort(),12000);
  try{const r=await fetch(url,{signal:ctl.signal,cache:'no-store'});if(!r.ok)throw Error('HTTP '+r.status);return await r.json();}
  finally{clearTimeout(tm);}
}
function textLine(parent,s,cls=''){parent.append(create('p',cls,s));}
function actionLink(parent,title,href){
  const a=create('a','fp-source',title);a.href=href;a.target='_blank';a.rel='noopener noreferrer';parent.append(a);
}
function moduleData(report,view){
  const latest=report?.latest;
  if(view==='fp'){
    const chosen=latest?.fp?.state==='limitado'?(report?.history||[]).find(x=>x.fp?.state!=='limitado')||latest:latest;
    return {audit:chosen,data:chosen?.fp};
  }
  const chosen=latest?.state==='limitado'?report?.last_collection||latest:latest;
  return {audit:chosen,data:chosen?.modules?.[view]};
}
function renderModuleStatus(view,pack){
  if(statusView()!==view)return;
  const {report,live,health,run}=pack;
  const latest=report?.latest,{audit,data:d}=moduleData(report,view),config=updateFor(view);
  const badge=el('fp-update-state'),out=el('fp-status-output'),detail=el('fp-audit-detail'),actions=el('fp-status-actions');
  const working=health?.db==='vinculado'&&health?.schema==='ok';
  const active=run&&['queued','in_progress','waiting','requested','pending'].includes(run.status);
  const fpUf=view==='fp'?(live?.items?.[0]?.uf||state.uf):null;
  const coverage=audit?.checks?.fp_api;
  const complete=view==='fp'&&d?.coverage_complete===true&&coverage?.coverage_verified===true&&coverage.verified_ufs===27&&coverage.verified_records===d.source_records&&live?.total===d.coverage_by_uf?.[fpUf]?.count&&live?.items?.length===live?.total&&live.items.every(x=>x.dataset_date===d.effective&&x.source_url===d.source_url);
  const stale=view==='fp'&&d?.checked_at&&Date.now()-Date.parse(d.checked_at)>36*3600000;
  const apiOk=working&&Array.isArray(live?.items);
  let s=!d?'Não verificado':label(d.state);
  if(view==='fp'&&d){
    if(d.state==='configuracao_pendente')s='Configuração pendente';
    else if(d.state==='falha')s='Falha na atualização';
    else if(complete&&apiOk&&!stale)s='Tabela integral validada';
    else if(stale)s='Verificação desatualizada';
    else s='Base incompleta ou não validada';
  }
  if(view==='fp_ean'&&d)s=d.coverage_complete&&live?.total===d.total&&apiOk?'Lista EAN integral conferida':d.state==='falha'?'Falha na atualização':'Cobertura EAN não confirmada';
  if(active)s=run.status==='queued'?'Na fila':'Em execução';
  else if(!apiOk)s='API não confirmada';
  badge.textContent=s;
  badge.dataset.state=active?'running':!apiOk||!d||d.state==='falha'?'warn':view==='fp'&&(!complete||stale)||view==='fp_ean'&&(!d.coverage_complete||live?.total!==d.total||d.invalid_gtin>0)||d.state==='parcial'||d.state==='limitado'?'partial':'ok';
  out.textContent='API: '+(apiOk?'disponível':'não confirmada')+' · Última coleta: '+fmtDate(d?.checked_at||audit?.finished_at||audit?.checked_at)
    +(view==='fp'?(typeof live?.total==='number'?' · '+fpUf+': '+live.total+' apresentações'+(d?.source_items?' de '+d.source_items:''):'')+(complete?' · 27 UFs conferidas':''):(typeof live?.total==='number'?' · '+live.total.toLocaleString('pt-BR')+' registros':Array.isArray(live?.items)&&view==='monitor'?' · '+live.items.length+' fontes':''));
  actions.replaceChildren();
  const runId=run?.id||latest?.run_id;
  if(/^\d+$/.test(String(runId)))actionLink(actions,active?'Acompanhar execução ↗':'Ver execução ↗',GH+'/actions/runs/'+runId);
  if(d?.source_url&&safeHref(d.source_url))actionLink(actions,'Fonte consultada ↗',safeHref(d.source_url));
  else if(view==='geral'||view==='fp')actionLink(actions,'Fonte oficial ↗',config.source);
  detail.replaceChildren();
  if(!d){textLine(detail,'Nenhuma auditoria publicada para este módulo. Atualize pelo GitHub e consulte novamente.','muted');return;}
  if(latest?.state==='limitado'||latest?.fp?.state==='limitado')textLine(detail,'A tentativa mais recente respeitou o intervalo de proteção. Os dados da coleta anterior foram preservados.','muted');
  if(view==='fp'){
    textLine(detail,'Farmácia Popular: '+label(d.state)+' · '+(d.verified??0)+' registros D1 verificados · '+(d.inserted??0)+' incluídos · '+(d.changed??0)+' valores alterados.');
    textLine(detail,complete?'Cobertura: '+d.source_items+' apresentações × 27 UFs = '+d.source_records+' registros. API conferida integralmente.':'Cobertura integral ainda não comprovada. Ausência de um medicamento na pesquisa não comprova exclusão do programa.','muted');
    if(d.sinvastatina_sp?.length)textLine(detail,'Teste Sinvastatina/SP: '+d.sinvastatina_sp.map(x=>x.item+' '+money(x.cents)).join(' · '));
    if(d.document)textLine(detail,d.document+' · Vigência: '+(d.effective||'não confirmada'));
    if(d.message)textLine(detail,d.message,'muted');
    if(d.changes?.length){const dt=create('details');dt.append(create('summary','','Alterações verificadas'));const ul=create('ul');for(const x of d.changes)ul.append(create('li','',x.item+' · '+x.uf+': '+money(x.old)+' → '+money(x.new)));dt.append(ul);detail.append(dt);}
  }else if(view==='fp_ean'){
    textLine(detail,(d.total??0)+' registros de códigos · '+(d.cmed_matches??0)+' identificações comerciais por EAN CMED · '+(d.invalid_gtin??0)+' códigos publicados com divergência de dígito/formato.');
    for(const [k,x] of Object.entries(d.categories||{})){textLine(detail,k+': '+x.unique+' vínculos · publicação '+x.source_date);if(safeHref(x.source_url))actionLink(detail,'Lista oficial ↗',safeHref(x.source_url));}
    if(d.note)textLine(detail,d.note,'muted');
  }else if(view==='medicamentos'){
    textLine(detail,(d.with_ean??0)+' registros com EAN · '+(d.missing_ean??0)+' sem EAN.');
    for(const [k,title] of [['rede','Rede Inova (lista da rede)'],['vale','Vale Mais Saúde (programa)'],['historico','Registros históricos'],['cmed','CMED/Anvisa']]){const x=audit?.modules?.[k];if(x){textLine(detail,title+': '+label(x.state)+(typeof x.total==='number'?' · '+x.total+' registros':'')+(typeof x.pending==='number'?' · '+x.pending+' EANs pendentes':'')+(x.source_date?' · '+x.source_date:''));if(x.note)textLine(detail,x.note,'muted');if(safeHref(x.source_url))actionLink(detail,'Fonte ↗',safeHref(x.source_url));}}
    textLine(detail,d.note||'Cobertura documental; confirme no autorizador.','muted');
    actionLink(detail,'Auditoria das demais fontes ↗',GH+'/actions/workflows/atualizar-catalogos.yml');
  }else{
    const parts=[];
    if(typeof d.verified==='number')parts.push(d.verified+' verificados');
    if(typeof d.changed==='number')parts.push(d.changed+' alterados');
    if(typeof d.source_records==='number')parts.push(d.source_records+' registros na fonte');
    if(typeof d.remaining==='number')parts.push(d.remaining+' pendentes de importação');
    if(typeof d.retained_obsolete==='number'&&d.retained_obsolete)parts.push(d.retained_obsolete+' registros anteriores preservados');
    if(typeof d.unavailable==='number')parts.push(d.unavailable+' indisponíveis');
    if(parts.length)textLine(detail,parts.join(' · '));
    if(d.source_date)textLine(detail,'Publicação de origem: '+d.source_date);
    if(d.note)textLine(detail,d.note,'muted');
    if(d.reused_audit)textLine(detail,'Resultado da coleta anterior preservado; esta execução corrigiu apenas o catálogo CMED.','muted');
    if(d.approved)textLine(detail,'Dados PBM revisados: '+label(d.approved.state)+(d.approved.note?' · '+d.approved.note:''),'muted');
    if(d.examples?.length&&view==='medicamentos'){const ul=create('ul');for(const x of d.examples)ul.append(create('li','',x.name+' · '+x.ean+' · '+x.discount));detail.append(ul);}
    if(d.checks?.length&&view==='monitor'){const ul=create('ul');for(const x of d.checks)ul.append(create('li','',x.label+': '+label(x.state)+(x.http?' (HTTP '+x.http+')':'')));detail.append(ul);}
  }
  const hist=create('details');hist.append(create('summary','','Histórico das últimas execuções'));const ul=create('ul');
  for(const r of (report?.history||[]).slice(0,30)){
    const data=view==='fp'?r.fp:r.modules?.[view];
    const li=create('li','',fmtDate(r.finished_at||r.checked_at)+' · '+label(data?.state||r.state)+' ');
    if(/^\d+$/.test(String(r.run_id)))actionLink(li,'Execução ↗',GH+'/actions/runs/'+r.run_id);
    ul.append(li);
  }
  hist.append(ul);detail.append(hist);
}
async function checkModuleStatus(){
  const view=statusView(),config=updateFor(view),panel=el('fp-status-panel'),btn=el('fp-check-status'),cacheKey=view==='fp'?view+'-'+state.uf:view;
  panel.classList.remove('hidden');btn.setAttribute('aria-expanded','true');
  const cached=statusCache.get(cacheKey);
  if(cached&&Date.now()-cached.at<60000){renderModuleStatus(view,cached);return;}
  const throttleKey='central-pbm-status-'+cacheKey;
  let prev=0;try{prev=Number(localStorage.getItem(throttleKey)||0)}catch{}
  if(Date.now()-prev<60000){if(cached)renderModuleStatus(view,cached);else el('fp-status-output').textContent='Consulta limitada a uma por minuto neste módulo. Acompanhe a execução pelo GitHub.';return;}
  if(busy)return;
  busy=true;const id=++serial;btn.disabled=true;
  try{localStorage.setItem(throttleKey,String(Date.now()))}catch{}
  el('fp-status-output').textContent='Consultando auditoria e API...';el('fp-update-state').textContent='Consultando';
  try{
    const base=String(window.PBM_API_BASE||'').trim().replace(/\/+$/,'');
    if(!/^https:\/\/[a-z0-9.-]+\.workers\.dev$/i.test(base))throw Error('URL da API inválida');
    const endpoint=view==='fp'?'/api/fp-values?uf='+encodeURIComponent(state.uf)+'&page=1&size=100':view==='fp_ean'?'/api/fp?size=1':configs[view].endpoint+(view==='monitor'?'':'?size=1');
    const result=await Promise.allSettled([fetchStatus(RAW+config.file),fetchStatus(base+endpoint),fetchStatus(base+'/api/health'),fetchStatus(GH_API+config.workflow+'/runs?per_page=1')]);
    const [report,live,health,runs]=result.map(x=>x.status==='fulfilled'?x.value:null);
    const pack={report,live,health,run:runs?.workflow_runs?.[0],at:Date.now()};
    statusCache.set(cacheKey,pack);
    if(id===serial&&statusView()===view){renderModuleStatus(view,pack);if(health&&live)void load();}
  }catch(e){if(id===serial)el('fp-status-output').textContent='Falha de consulta: '+e.message;}
  finally{busy=false;btn.disabled=false;}
}
el('fp-check-status').addEventListener('click',()=>void checkModuleStatus());
el('fp-close-status').addEventListener('click',()=>{el('fp-status-panel').classList.add('hidden');el('fp-check-status').setAttribute('aria-expanded','false');serial++;el('fp-check-status').focus();});

await loadUser();await Promise.all([loadStatus(),loadPlatforms(),api('/api/registrations?size=100').then(x=>regCache.push(...x.items)).catch(()=>{})]);selectView('medicamentos');
