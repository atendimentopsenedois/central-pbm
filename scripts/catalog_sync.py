#!/usr/bin/env python3
"""Bounded imports from published official sources, plus independent module audit."""
import os, re, io, json, time, hashlib, zipfile, unicodedata
from pathlib import Path
from datetime import datetime, timezone, date, timedelta
from urllib.parse import urlparse, urljoin, unquote
from bs4 import BeautifulSoup
from openpyxl import load_workbook
import requests
from fp_sync_official import D1

CMED_INDEX="https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/cmed/precos"
DIFFU="https://diffucare.epharma.com.br/"
REPORT=Path("catalogos-report.json")
MAX_WRITES=5000
MAX_DAILY=10000
UA="CentralPBM/0.8.0 consulta documental programada"
# These are pre-existing public links in the project's directory, not discount APIs.
MONITOR_HOSTS={
 "www.abraceavida.com.br","www.acessarchiesi.com.br","www.cuidadospelavida.com.br",
 "diffucare.epharma.com.br","www.emssaude.com.br","eurocuidapre.interplayers.com.br",
 "www.programafazbem.com.br","www.lilly.com","www.programanovodia.com.br",
 "www.saudeemevolucao.com.br","soumaisvida.com.br","uniaocomvoce.com.br",
 "valemaissaude.com.br","pd.interplayers.com.br","rede-inova-drogarias-public.s3.us-east-1.amazonaws.com",
 "www.redeinovadrogarias.com.br","www.gov.br"
}
COLS=("source_pk","name","presentation","ingredient","manufacturer","ean","registration","ggrem","indication","program","authorizer","discount","published","source_url","status","searchable")
MODULES=("medicamentos","programas","cadastros","geral","monitor")
def now(): return datetime.now(timezone.utc).isoformat()
def canon(x):return re.sub(r"[^a-z0-9]","",unicodedata.normalize("NFKD",str(x or "")).encode("ascii","ignore").decode().lower())
def clean(x):
    if x is None:return ""
    if isinstance(x,float) and x.is_integer():x=int(x)
    s=re.sub(r"\s+"," ",str(x)).strip()
    return "" if s.upper() in {"-","N/A","NA","NAN","SEM GTIN"} else s
def searchable(*v):
    text=" ".join(clean(x) for x in v).lower()
    return unicodedata.normalize("NFKD",text).encode("ascii","ignore").decode()
def rows(db,sql,params=None):return db.query(sql,params)[0].get("results",[])
def state(s,**kw):return {"state":s,"checked_at":now(),**kw}
def chunked(items,n=180):
    for i in range(0,len(items),n):yield items[i:i+n]
def safe_url(url,hosts):
    p=urlparse(url)
    if p.scheme!="https" or p.hostname not in hosts or p.username or p.password or p.port:
        raise RuntimeError("Destino fora da lista autorizada")
    return url
def get(url,hosts,limit=1000000,method="GET"):
    for i in range(3):
        safe_url(url,hosts)
        with requests.request(method,url,headers={"User-Agent":UA,"Accept":"*/*"},timeout=(5,20),allow_redirects=False,stream=True) as r:
            if r.status_code in (301,302,303,307,308):
                nxt=urljoin(url,r.headers.get("Location",""));safe_url(nxt,hosts);url=nxt;continue
            if method=="HEAD":return r.status_code,dict(r.headers),b"",url
            if r.status_code!=200:raise RuntimeError("Fonte HTTP "+str(r.status_code))
            data=bytearray()
            for b in r.iter_content(65536):
                data.extend(b)
                if len(data)>limit:raise RuntimeError("Arquivo excede limite autorizado")
            return r.status_code,dict(r.headers),bytes(data),url
    raise RuntimeError("Redirecionamentos em excesso")
def api(base,path,token=None):
    safe_url(base,{urlparse(base).hostname})
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+\.workers\.dev",base):raise RuntimeError("URL da API invalida")
    h={"Accept":"application/json","User-Agent":UA}
    if token:h["X-PBM-Sync-Token"]=token
    with requests.request("POST" if token else "GET",base+path,headers=h,timeout=(5,25),allow_redirects=False,stream=True) as r:
        if r.status_code!=200:raise RuntimeError("API HTTP "+str(r.status_code))
        data=bytearray()
        for b in r.iter_content(65536):
            data.extend(b)
            if len(data)>2000000:raise RuntimeError("Resposta API excede limite")
        j=json.loads(data)
        if not isinstance(j,dict):raise RuntimeError("Resposta API invalida")
        return j
def cmed_link(html):
    soup=BeautifulSoup(html,"html.parser")
    found=[]
    for a in soup.find_all("a",href=True):
        if canon(a.get_text(" ",strip=True)) not in {"pmcxls","pmcxlsx"}:continue
        url=urljoin(CMED_INDEX+"/",a["href"])
        url=unquote(url)
        p=urlparse(url)
        safe_url(url,{"www.gov.br"})
        if not p.path.startswith("/anvisa/pt-br/assuntos/medicamentos/cmed/precos/arquivos/"):continue
        m=re.search(r"lista_pmc_(20\d{6})_\d+\.xlsx(?:/@@download/file)?$",p.path,re.I)
        if m:
            dt=datetime.strptime(m.group(1),"%Y%m%d").date().isoformat()
            found.append((dt,url if url.endswith("/@@download/file") else url+"/@@download/file"))
    found=list(set(found))
    if len(found)!=1:raise RuntimeError("Publicacao PMC oficial nao identificada de forma unica")
    return found[0]
def gtins(v):
    s=clean(v)
    return [x for x in re.findall(r"(?<!\d)\d{8,14}(?!\d)",s) if len(x) in (8,12,13,14) and set(x)!={"0"}]
def parse_cmed(blob,dt,url):
    if not blob.startswith(b"PK"):raise RuntimeError("Fonte nao e planilha XLSX")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if sum(x.file_size for x in z.infolist())>200000000:raise RuntimeError("Planilha descompactada excede limite")
    wb=load_workbook(io.BytesIO(blob),read_only=True,data_only=True)
    found=None
    expected={"produto","apresentacao","substancia","laboratorio","registro","codigoggrem","ean1"}
    try:
        for ws in wb.worksheets[:5]:
            for n,r in enumerate(ws.iter_rows(min_row=1,max_row=40,values_only=True),1):
                h={canon(v):i for i,v in enumerate(r) if v is not None}
                if expected.issubset(h):
                    if found is not None:raise RuntimeError("Mais de um cabecalho PMC")
                    found=(ws,n,h);break
        if found is None:raise RuntimeError("Cabecalho PMC nao reconhecido")
        ws,n,h=found;result={};n_input=0
        def val(r,k):return clean(r[h[k]]) if k in h and h[k]<len(r) else ""
        for r in ws.iter_rows(min_row=n+1,values_only=True):
            name=val(r,"produto");gg=val(r,"codigoggrem")
            if not name and not gg:continue
            if not name or not re.fullmatch(r"\d{6,20}",gg):continue
            n_input+=1
            if n_input>65000:raise RuntimeError("Quantidade de apresentacoes excede limite")
            presentation=val(r,"apresentacao");ingredient=val(r,"substancia");lab=val(r,"laboratorio");reg=val(r,"registro")
            if not presentation or not lab:raise RuntimeError("Linha PMC sem apresentacao ou laboratorio")
            eans=list(dict.fromkeys(e for k in ("ean1","ean2","ean3") for e in gtins(val(r,k))))
            for ean in eans or [""]:
                pk=gg+":"+ean
                item=dict(zip(COLS,[pk,name,presentation,ingredient,lab,ean,reg,gg,"","","","",dt,url,"Apresentacao publicada na CMED; nao comprova participacao PBM",searchable(name,presentation,ingredient,lab,reg,gg,*eans)]))
                if pk in result and result[pk]!=item:raise RuntimeError("Apresentacoes conflitantes com mesmo GGREM/EAN")
                result[pk]=item
        if n_input<1000 or not 1000<=len(result)<=150000:raise RuntimeError("Catalogo incompleto ou formato inesperado")
        return result
    finally:wb.close()
def upsert(db,source_key,items):
    if not items:return
    cols=",".join(COLS)
    extract=",".join("json_extract(j.value,'$."+k+"')" for k in COLS)
    assignments=",".join(k+"=excluded."+k for k in COLS if k!="source_pk")
    sql="INSERT INTO items(source_key,"+cols+") SELECT ?,"+extract+" FROM json_each(?) j WHERE 1 ON CONFLICT(source_key,source_pk) DO UPDATE SET "+assignments
    for c in chunked(items):
        db.query(sql,[source_key,json.dumps(c,ensure_ascii=False,separators=(",",":"))])
# The existing Worker apiItems(general) accepts only cmed, anvisa and catalogo_geral.
# The official PMC dataset belongs to the canonical 'cmed' source.
CMED_KEY="cmed"
def catalog_key(db):
    conflicting=rows(db,"SELECT source_key,COUNT(*) AS n FROM items WHERE source_key IN ('cmed_anvisa','cmed_pmc','anvisa_cmed') GROUP BY source_key")
    if conflicting:raise RuntimeError("Registros CMED com identificador antigo exigem revisao; nenhuma duplicacao efetuada")
    return CMED_KEY
def prior_repair_snapshot(prev,audit):
    """One early retry for the known, failed first integration only."""
    if not prev or not audit or prev.get("state")!="pendencias":return None
    if prev.get("id")!=str(audit.get("run_id"))+"-"+str(audit.get("attempt")):return None
    modules=audit.get("modules",{})
    general=modules.get("geral",{})
    if general.get("state")!="falha" or general.get("note")!="API /api/general nao reconheceu a fonte CMED: cmed_anvisa" or general.get("api",{}).get("total")!=0:return None
    if not all(isinstance(modules.get(m),dict) for m in MODULES):return None
    return modules
def current_cmed_rows(db,key):
    result={};after=""
    while True:
        page=rows(db,"SELECT "+",".join(COLS)+" FROM items WHERE source_key=? AND source_pk>? ORDER BY source_pk LIMIT 2000",[key,after])
        if not page:return result
        for r in page:result[r["source_pk"]]=r
        if len(result)>150000:raise RuntimeError("Base CMED excede o limite de leitura")
        after=page[-1]["source_pk"]
        if len(page)<2000:return result
def sync_cmed(db,base,allowance):
    _,_,html,_=get(CMED_INDEX,{"www.gov.br"},2000000)
    dt,url=cmed_link(html)
    if dt>date.today().isoformat():raise RuntimeError("Data da publicacao futura")
    key=catalog_key(db)
    meta=rows(db,"SELECT dataset_date,records,coverage FROM sources WHERE source_key=?",[key])
    if meta:
        old=clean(meta[0].get("dataset_date"))
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}",old) and old>dt:raise RuntimeError("Base CMED possui revisao posterior")
    _,_,blob,_=get(url,{"www.gov.br"},30000000)
    rev=hashlib.sha256(blob).hexdigest()
    expected=parse_cmed(blob,dt,url)
    current=current_cmed_rows(db,key)
    pending=[x for pk,x in expected.items() if any(clean(current.get(pk,{}).get(k))!=clean(x[k]) for k in COLS)]
    chosen=pending[:allowance]
    # First validate the real API can expose the existing source key. Do not populate an inaccessible catalog.
    if not current and chosen:
        first=chosen[0];upsert(db,key,[first])
        try:
            probe=api(base,"/api/general?source=cmed&size=1")
            if not any(r.get("source_key")==key and r.get("source_pk")==first["source_pk"] for r in probe.get("items",[])):raise RuntimeError("API /api/general nao reconheceu a fonte CMED: "+key)
        except Exception:
            db.query("DELETE FROM items WHERE source_key=? AND source_pk=?",[key,first["source_pk"]]);raise
        chosen=chosen[1:];initial=1
    else:initial=0
    upsert(db,key,chosen)
    writes=initial+len(chosen)
    remaining=len(pending)-writes
    # Preserve previously imported items until the entire revision is available. No bulk deletions.
    obsolete=len(set(current)-set(expected))
    check=api(base,"/api/general?source=cmed&size=1")
    count=int(check.get("total",0))
    actual=int(rows(db,"SELECT COUNT(*) AS n FROM items WHERE source_key=?",[key])[0]["n"])
    if count<1 or count!=actual:raise RuntimeError("Contagem CMED D1/API divergente")
    if chosen:
        sample=chosen[-1]
        from urllib.parse import quote
        # Query the just-imported official identifier, not only the total.
        ident=sample["ean"] or sample["ggrem"]
        fetched=api(base,"/api/general?source=cmed&size=100&q="+quote(ident))
        if not any(x.get("source_pk")==sample["source_pk"] and x.get("source_key")==key for x in fetched.get("items",[])):raise RuntimeError("Registro CMED importado nao localizado pela API")
    complete=remaining==0 and obsolete==0 and count==len(expected)
    s="sem_mudanca" if complete and writes==0 else "importado" if complete else "parcial"
    db.query("INSERT INTO sources(source_key,title,url,dataset_date,imported_at,records,coverage,note,last_error) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(source_key) DO UPDATE SET title=excluded.title,url=excluded.url,dataset_date=excluded.dataset_date,imported_at=CASE WHEN excluded.records<>sources.records OR excluded.dataset_date<>sources.dataset_date OR ?=\'1\' THEN excluded.imported_at ELSE sources.imported_at END,records=excluded.records,coverage=excluded.coverage,note=excluded.note,last_error=excluded.last_error",[key,"CMED/Anvisa - lista PMC",url,dt,now(),count,"completo" if complete else "parcial","Catalogo regulatorio. Nao comprova participacao PBM.","","1" if writes else "0"])
    return state(s,total=count,source_records=len(expected),changed=writes,remaining=remaining,retained_obsolete=obsolete,source_url=url,source_date=dt,revision=rev[:24],note="Base oficial CMED; importacao em lotes. Registros de revisoes anteriores preservados para auditoria." if obsolete else "Base regulatoria, nao comprova desconto PBM.")
def diffu_offers(blob):
    soup=BeautifulSoup(blob,"html.parser")
    txt=re.sub(r"\s+"," ",soup.get_text(" ",strip=True))
    if not re.search(r"programa\s+DIFFUCARE",txt,re.I) or not re.search(r"autorizador\s+epharma",txt,re.I):raise RuntimeError("Programa ou autorizador nao confirmado")
    pattern=r"Detalhe\s*:\s*(.{3,140}?)\s+EAN\s*:\s*(\d{13})\s+CONDI[CÇ][AÃ]O\s+PACIENTE\s*:\s*(\d{1,2}(?:[,.]\d{1,2})?|100)\s*%\s+DE\s+DESCONTO\s+NA\s+COMPRA\s+DE\s+(UMA|DUAS|TR[EÊ]S|\d{1,2})\s+CAIXAS?\b"
    found={}
    for m in re.finditer(pattern,txt,re.I):
        presentation,ean,pct,qty=m.groups()
        if ean in found:raise RuntimeError("EAN duplicado na fonte")
        qty={"uma":1,"duas":2,"tres":3}.get(canon(qty),int(qty) if qty.isdigit() else 0)
        if not 1<=qty<=20:raise RuntimeError("Quantidade de caixas inesperada")
        found[ean]={"presentation":presentation,"discount":pct.replace(".",",")+"% para "+str(qty)+(" caixa" if qty==1 else " caixas")}
    if not 1<=len(found)<=100:raise RuntimeError("Condicoes comerciais publicas nao reconhecidas")
    return found
def sync_diffu(db):
    _,_,blob,_=get(DIFFU,{"diffucare.epharma.com.br"},2000000)
    offer=diffu_offers(blob)
    existing=rows(db,"SELECT "+",".join(COLS)+" FROM items WHERE source_key='pbm_diffucare'")
    if not existing:raise RuntimeError("Fonte DiffuCare sem registros de referencia")
    matched=[];changes=0;unmatched=set(offer)
    for x in existing:
        ean=x["ean"]
        if ean not in offer:continue
        y=offer[ean];unmatched.discard(ean)
        # Match the same EAN; no invented products, benefits or eligibility.
        if not clean(x["name"]) or not clean(x["manufacturer"]):raise RuntimeError("Cadastro DiffuCare incompleto")
        old=x["discount"];new=y["discount"]
        changed=old!=new
        if changed:
            db.query("UPDATE items SET discount=?,published=?,source_url=?,status=? WHERE source_key='pbm_diffucare' AND source_pk=? AND ean=? AND discount=?",[new,"Pagina oficial consultada em "+date.today().isoformat(),DIFFU,"Condicao publicada; sujeita a cadastro, rede e autorizacao",x["source_pk"],ean,old])
            changes+=1
        matched.append({"ean":ean,"name":x["name"],"discount":new,"changed":changed})
    if not matched:raise RuntimeError("Nenhum EAN publicado corresponde a base")
    after={x["ean"]:x["discount"] for x in rows(db,"SELECT ean,discount FROM items WHERE source_key='pbm_diffucare'")}
    if any(after.get(x["ean"])!=x["discount"] for x in matched):raise RuntimeError("Gravacao DiffuCare nao confirmada")
    prog=rows(db,"SELECT source_key,manufacturer,program,platform FROM program_directory WHERE lower(program)='diffucare' AND lower(platform)='epharma'")
    for x in prog:
        db.query("UPDATE program_directory SET checked_at=?,evidence=? WHERE source_key=? AND manufacturer=? AND program=? AND platform=?",[now(),"Autorizador ePharma confirmado em FAQ oficial do programa",x["source_key"],x["manufacturer"],x["program"],x["platform"]])
    return state("parcial",verified=len(matched),changed=changes,source_records=len(offer),unmatched=len(unmatched),not_in_publication=len(existing)-len(matched),programs_verified=len(prog),source_url=DIFFU,examples=matched,note="DiffuCare conferido na fonte oficial; outros PBMs precisam de conector publico ou dados revisados. Ausencias nao implicam cancelamento.")
def reviewed_import(base):
    obj=json.loads(Path("dados/pbm_aprovados.json").read_text(encoding="utf-8"))
    if obj.get("schema_version")!=1 or not isinstance(obj.get("items"),list) or not isinstance(obj.get("programs"),list):raise RuntimeError("Arquivo PBM aprovado invalido")
    if not obj["items"] and not obj["programs"]:return state("sem_dados_aprovados",note="Nenhum novo conjunto comercial aprovado.")
    token=os.getenv("PBM_SYNC_TOKEN","")
    if not token:return state("bloqueado",note="Token de importacao PBM ausente")
    j=api(base,"/api/admin/sync-approved",token)
    if j.get("ok") is not True:raise RuntimeError("Importacao aprovada recusada")
    return state("importado" if j.get("changed") else "sem_mudanca",revision=j.get("revision"),items=j.get("items"),programs=j.get("programs"),imported_at=j.get("imported_at"),note="Importacao de dados revisados; nao consulta autorizacoes comerciais.")
def monitor(db):
    # Correct the broken Anvisa link while preserving prior check history.
    old=CMED_INDEX+"/precos"
    if rows(db,"SELECT url FROM monitor_sources WHERE url=?",[old]):
        if not rows(db,"SELECT url FROM monitor_sources WHERE url=?",[CMED_INDEX]):
            db.query("UPDATE monitor_sources SET url=? WHERE url=?",[CMED_INDEX,old])
        else:db.query("UPDATE monitor_sources SET enabled=0 WHERE url=?",[old])
    src=rows(db,"SELECT s.url,s.label,s.category,c.checked_at,c.fingerprint,c.last_changed,c.state FROM monitor_sources s LEFT JOIN monitor_checks c ON c.url=s.url WHERE s.enabled=1 ORDER BY s.url")
    if len(src)>30:raise RuntimeError("Quantidade de fontes excede limite homologado")
    checks=[];tested=0;links=0
    for x in src:
        url=x["url"];label=x["label"];cat=x["category"]
        if urlparse(url).hostname not in MONITOR_HOSTS:
            checks.append({"label":label,"state":"nao_homologado","category":cat});continue
        try:recent=datetime.fromisoformat(clean(x["checked_at"]).replace("Z","+00:00"))
        except ValueError:recent=None
        if recent and (datetime.now(timezone.utc)-recent).total_seconds()<1800:
            checks.append({"label":label,"state":"limitado","category":cat,"checked_at":x["checked_at"],"previous":x["state"]});continue
        checked=now();http=0;err="";fp="";last=clean(x.get("last_changed"));size=0
        try:
            host=urlparse(url).hostname
            # At most one HEAD per source (plus same-host redirects); no login or form submission.
            http,h,_,_=get(url,{host},method="HEAD")
            lower={k.lower():v for k,v in h.items()}
            meta=[lower.get(k,"") for k in ("etag","last-modified","content-length")]
            if meta[2].isdigit():size=int(meta[2])
            if 200<=http<300:
                if any(meta):
                    fp="httpmeta-v1:"+hashlib.sha256("|".join(meta).encode()).hexdigest()
                    changed=clean(x.get("fingerprint")).startswith("httpmeta-v1:") and x["fingerprint"]!=fp
                    status="alterado" if changed else "acessivel"
                    if changed:last=checked
                else:status="sem_metadados"
            else:status="indisponivel";err="HTTP "+str(http)
        except Exception as e:status="indisponivel";err=str(e)[:160] if isinstance(e,RuntimeError) else type(e).__name__
        # Failed probes do not erase prior metadata or claim a change.
        if not fp:fp=clean(x.get("fingerprint"))
        db.query(batch=[
          {"sql":"INSERT INTO monitor_checks(url,label,checked_at,last_changed,fingerprint,state,http_status,error,content_size) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET label=excluded.label,checked_at=excluded.checked_at,last_changed=excluded.last_changed,fingerprint=excluded.fingerprint,state=excluded.state,http_status=excluded.http_status,error=excluded.error,content_size=excluded.content_size","params":[url,label,checked,last,fp,status,str(http),err,str(size)]},
          {"sql":"INSERT INTO monitor_history(checked_at,label,state,description) VALUES(?,?,?,?)","params":[checked,label,status,err or "Verificacao tecnica HTTP; nao valida condicao comercial"]}
        ])
        tested+=1
        if cat=="cadastro" and status in {"acessivel","alterado","sem_metadados"}:
            # This date is only a technical URL check, not proof of enrollment.
            n=rows(db,"SELECT COUNT(*) AS n FROM registration_links WHERE registration_url=?",[url])[0]["n"]
            db.query("UPDATE registration_links SET checked_at=? WHERE registration_url=?",[checked,url]);links+=int(n)
        checks.append({"label":label,"category":cat,"state":status,"http":http,"checked_at":checked})
        time.sleep(.25)
    failed=sum(x["state"] in {"indisponivel","nao_homologado"} for x in checks)
    limited=sum(x["state"]=="limitado" for x in checks)
    return state("parcial" if failed or limited else "verificado",total=len(src),verified=tested,unavailable=failed,limited=limited,links_verified=links,checks=checks,note="Disponibilidade tecnica de URLs; nao comprova adesao ou desconto.")
def main():
    result={"run_id":os.getenv("GITHUB_RUN_ID","local"),"attempt":os.getenv("GITHUB_RUN_ATTEMPT","1"),"checked_at":now(),"state":"pendencias","modules":{}}
    modules=result["modules"]
    try:
        db=D1();base=os.environ["PBM_API_URL"].rstrip("/")
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+\.workers\.dev",base):raise RuntimeError("URL API invalida")
        db.query("CREATE TABLE IF NOT EXISTS catalog_sync_runs(id TEXT PRIMARY KEY,checked_at TEXT NOT NULL,day TEXT NOT NULL,reserved INTEGER NOT NULL,state TEXT NOT NULL)")
        prev=rows(db,"SELECT id,checked_at,state FROM catalog_sync_runs ORDER BY checked_at DESC LIMIT 1")
        repair=None
        if prev and (datetime.now(timezone.utc)-datetime.fromisoformat(prev[0]["checked_at"])).total_seconds()<1800:
            try:
                audit=json.loads(Path("docs/data/status-catalogos.json").read_text(encoding="utf-8"))
                repair=prior_repair_snapshot(prev[0],audit.get("last_collection") or audit.get("latest"))
            except (ValueError,OSError):repair=None
            if repair:
                n=rows(db,"SELECT COUNT(*) AS n FROM items WHERE source_key IN ('cmed','cmed_anvisa')")[0]["n"]
                if int(n)!=0:repair=None
            if not repair:
                result["state"]="limitado"
                for m in MODULES:modules[m]=state("limitado",note="Intervalo minimo de 30 minutos entre coletas; dados preservados.")
                return 0
            result["repair"]="Repeticao isolada da CMED apos correcao do identificador; demais fontes nao consultadas novamente."
        day=datetime.now(timezone.utc).date().isoformat()
        used=int(rows(db,"SELECT coalesce(sum(reserved),0) AS n FROM catalog_sync_runs WHERE day=?",[day])[0]["n"])
        allowance=max(0,min(MAX_WRITES,MAX_DAILY-used))
        run=result["run_id"]+"-"+result["attempt"]
        db.query("INSERT INTO catalog_sync_runs(id,checked_at,day,reserved,state) VALUES(?,?,?,?,?)",[run,now(),day,allowance,"em_execucao"])
        def perform(fn):
            try:return fn()
            except Exception as e:return state("falha",note=str(e)[:240] if isinstance(e,RuntimeError) else type(e).__name__)
        modules["geral"]=perform(lambda:sync_cmed(db,base,allowance)) if allowance else state("limitado",note="Limite diario de importacao; dados preservados.")
        if repair:
            for m in MODULES:
                if m!="geral":modules[m]={**repair[m],"reused_audit":True}
        else:
            diffu=perform(lambda:sync_diffu(db))
            approved=perform(lambda:reviewed_import(base))
            modules["medicamentos"]={**diffu,"approved":approved}
            modules["programas"]={**diffu,"verified":diffu.get("programs_verified",0),"approved":approved,"note":"Vinculos oficialmente conferidos; demais programas aguardam fonte documentada."}
            modules["monitor"]=perform(lambda:monitor(db))
            mon=modules["monitor"]
            modules["cadastros"]=state("falha" if mon["state"]=="falha" else "parcial" if mon["state"]!="verificado" else "verificado",verified=mon.get("links_verified",0),note="Links testados tecnicamente; nao valida cadastro de pacientes.")
        for m,path in {"geral":"/api/general?size=1","medicamentos":"/api/medicines?size=1","programas":"/api/programs?size=1","cadastros":"/api/registrations?size=1","monitor":"/api/monitor"}.items():
            try:
                r=api(base,path)
                if not isinstance(r.get("items"),list):raise RuntimeError("Lista invalida")
                modules[m]["api"]={"state":"disponivel","total":r.get("total",len(r["items"]))}
            except Exception as e:modules[m]["api"]={"state":"falha","note":str(e)[:120] if isinstance(e,RuntimeError) else type(e).__name__}
        result["state"]="pendencias" if any(v["state"] in {"falha","bloqueado"} or v.get("api",{}).get("state")=="falha" for v in modules.values()) else "parcial" if any(v["state"] in {"parcial","limitado"} for v in modules.values()) else "validado"
        db.query("UPDATE catalog_sync_runs SET state=? WHERE id=?",[result["state"],run])
        return 1 if result["state"]=="pendencias" else 0
    except Exception as e:
        result["message"]=str(e)[:240] if isinstance(e,RuntimeError) else type(e).__name__
        for m in MODULES:modules.setdefault(m,state("falha",note=result["message"]))
        return 1
    finally:
        result["finished_at"]=now()
        REPORT.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(result,ensure_ascii=False))
        summary=os.getenv("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary,"a",encoding="utf-8") as f:
                f.write("# Atualizacao dos catalogos\n\n| Modulo | Resultado | Registros API |\n|---|---|---:|\n")
                for k,v in modules.items():f.write("| "+k+" | "+v.get("state","nao_executado")+" | "+str(v.get("api",{}).get("total","—"))+" |\n")
if __name__=="__main__":raise SystemExit(main())
