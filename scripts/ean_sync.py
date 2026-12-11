#!/usr/bin/env python3
"""Import published FP barcode lists and public PBM catalogs; exact product identity only."""
import io,os,re,json,hashlib,time,unicodedata,zipfile
from collections import Counter,defaultdict
from datetime import datetime,timezone,date
from decimal import Decimal,InvalidOperation
from pathlib import Path
from urllib.parse import urljoin,urlparse,unquote,quote
from bs4 import BeautifulSoup
import pdfplumber
from openpyxl import load_workbook
from catalog_sync import D1,COLS,clean,canon,searchable,rows,api,get,cmed_link,parse_cmed,CMED_INDEX,chunked,now

FP_ROOT="https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/codigos-de-barras"
REDE="https://www.redeinovadrogarias.com.br/pbm"
REDE_FILE="https://rede-inova-drogarias-public.s3.us-east-1.amazonaws.com/pbm/pbm.xlsx"
VALE="https://www.valemaissaude.com.br/medicamentos-participantes-vale-mais-saude"
REPORT=Path("ean-report.json")
MONTHS="janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()
KIND={"medicamentos":"medicamentos","fraldasgeriatricas":"fraldas","absorventehigienicos":"absorventes","absorventeshigienicos":"absorventes"}
BASELINE={"medicamentos":657,"fraldas":1175,"absorventes":230}
SOURCE_COLS=("source_key",)+COLS
REVIEWED_SOURCES=("pbm_capturas_portaldopbm","pbm_novartis")
VALE_BRANDS=("AZORGA","DIOVAN AMLO FIX","DIOVAN HCT","DIOVAN","EXFORGE HCT","ENTRESTO","FEMARA","GALVUS MET","GALVUS","ONBRIZE","PATANOL S","RITALINA LA","SEEBRI","SIMBRINZA","TEGRETOL CR","TRAVATAN BAK-FREE","TRILEPTAL","ULTIBRO")
def report(s,**kw):return {"state":s,"checked_at":now(),**kw}
def digest(s):return hashlib.sha256(s.encode()).hexdigest()[:32]
def valid_gtin(s):
    s=str(s or "")
    if not re.fullmatch(r"\d{8}|\d{12}|\d{13}|\d{14}",s) or set(s)=={"0"}:return False
    return (sum(int(c)*(3 if i%2==0 else 1) for i,c in enumerate(reversed(s[:-1])))+int(s[-1]))%10==0
def gtin_cell(v):
    # Preserve string zeroes. Never pad, truncate or fix a source code.
    s=clean(v)
    return s if re.fullmatch(r"\d{8}|\d{12}|\d{13}|\d{14}",s) else ""
def fold(s):
    return unicodedata.normalize("NFKD",clean(s)).encode("ascii","ignore").decode().upper().replace(",",".")
def desc(s):
    return " ".join(re.findall(r"\d+(?:\.\d+)?|[A-Z]+|[+/]",fold(s)))
def lab(s):
    v=canon(s)
    # Explicit alias verified on the Novartis programme's official site.
    return "novartisbiociencias" if v in {"novartis","novartisbiocienciassa"} else re.sub(r"(?:limitada|ltda|sa)$","",v)
def blank_item(pk,**kw):
    x={k:"" for k in COLS};x.update(source_pk=pk,**kw);return x
def official_fp_links(html,year):
    soup=BeautifulSoup(html,"html.parser")
    result={}
    for a in soup.find_all("a",href=True):
        url=urljoin(FP_ROOT+"/"+str(year)+"/",a["href"])
        p=urlparse(url)
        if p.scheme!="https" or p.hostname!="www.gov.br" or p.username or p.password or p.port or p.query or p.fragment:continue
        if not p.path.startswith(urlparse(FP_ROOT).path+"/"+str(year)+"/"):continue
        m=re.search(r"/lista-de-(.+?)-ean-([a-z-]+)-(\d{4})\.pdf(?:/view|/@@download/file)?/?$",unquote(p.path),re.I)
        if not m or int(m[3])!=year:continue
        kind=KIND.get(canon(m[1]));month=canon(m[2])
        if not kind or month not in MONTHS:continue
        rev=(year,MONTHS.index(month)+1)
        url=re.sub(r"(/view|/@@download/file)?/?$","",url)+"/@@download/file"
        # avoid the optional regex applying twice at string end
        url=re.sub(r"/@@download/file/@@download/file$","/@@download/file",url)
        prior=result.get(kind)
        if prior and prior[0]==rev and prior[1]!=url:raise RuntimeError("Duas publicacoes FP na mesma competencia")
        if not prior or prior[0]<rev:result[kind]=(rev,url)
    return result
def discover_fp():
    _,_,root,_=get(FP_ROOT,{"www.gov.br"},2000000)
    soup=BeautifulSoup(root,"html.parser")
    years=set()
    for a in soup.find_all("a",href=True):
        y=clean(a.get_text(" ",strip=True))
        if re.fullmatch(r"20\d{2}",y) and int(y)<=date.today().year:years.add(int(y))
    if not years:raise RuntimeError("Indice anual PFPB nao reconhecido")
    latest=max(years)
    result={}
    for year in sorted(years,reverse=True)[:2]:
        _,_,html,_=get(FP_ROOT+"/"+str(year),{"www.gov.br"},2000000)
        for k,val in official_fp_links(html,year).items():result.setdefault(k,val)
        if len(result)==3:break
    if set(result)!=set(BASELINE):raise RuntimeError("Tres categorias oficiais nao localizadas")
    return result
def parse_fp_pdf(blob,kind,rev,url):
    if not blob.startswith(b"%PDF-"):raise RuntimeError("Lista de EAN nao e PDF")
    output=[];dates=set();raw_count=0
    with pdfplumber.open(io.BytesIO(blob)) as pdf:
        if not 1<=len(pdf.pages)<=100:raise RuntimeError("Quantidade de paginas FP invalida")
        for i,p in enumerate(pdf.pages,1):
            text=p.extract_text() or ""
            page_dates=re.findall(r"Atualizada\s+em\s+(\d{2}/\d{2}/\d{4})",text,re.I)
            if not page_dates:raise RuntimeError("Pagina FP sem data de atualizacao")
            dates.update(page_dates)
            codes=Counter(m.group(1) for line in text.splitlines() if (m:=re.search(r"(?<!\d)(\d{8,14})\s*$",line)))
            tabcodes=Counter()
            for table in p.extract_tables():
                header=None
                for row in table:
                    r=[clean(c) for c in row]
                    if "produto" in [canon(x) for x in r] and "indicacao" in [canon(x) for x in r] and "codigodebarras" in [canon(x) for x in r]:
                        header={canon(x):i for i,x in enumerate(r)};continue
                    if not header:continue
                    n,ind,ean=(r[header[x]] if header[x]<len(r) else "" for x in ("produto","indicacao","codigodebarras"))
                    if not re.fullmatch(r"\d{8,14}",ean):
                        if n and re.search(r"\d{8,14}", " ".join(r)):raise RuntimeError("Linha FP com codigo ambiguo")
                        continue
                    if not n:raise RuntimeError("EAN FP sem produto")
                    if kind=="fraldas" and canon(n)!="fraldageriatrica":raise RuntimeError("Produto fora da lista de fraldas")
                    if kind=="absorventes" and canon(n)!="absorventehigienico":raise RuntimeError("Produto fora da lista de absorventes")
                    tabcodes[ean]+=1
                    output.append((n,ind,ean))
            if not codes or codes!=tabcodes:raise RuntimeError("Divergencia de EAN entre texto e grade FP, pagina "+str(i))
            raw_count+=sum(codes.values())
    if len(dates)!=1:raise RuntimeError("Datas divergentes no PDF FP")
    dt=datetime.strptime(next(iter(dates)),"%d/%m/%Y").date()
    if (dt.year,dt.month)!=rev or dt>date.today():raise RuntimeError("Data FP divergente da competencia")
    if rev==(2026,10) and raw_count!=BASELINE[kind]:raise RuntimeError("Lista oficial de outubro incompleta: "+kind+" "+str(raw_count))
    if raw_count<{"medicamentos":100,"fraldas":100,"absorventes":30}[kind]:raise RuntimeError("Lista FP inesperadamente pequena")
    return output,dt.isoformat()
def cmed_index(cmed):
    by_ean=defaultdict(list);by_lab=defaultdict(list)
    for r in cmed.values():
        if valid_gtin(r["ean"]):
            by_ean[r["ean"]].append(r);by_lab[lab(r["manufacturer"])].append(r)
    return by_ean,by_lab
def unique_identity(entries):
    unique={(r["ean"],canon(r["name"]),desc(r["presentation"]),lab(r["manufacturer"]),r["registration"],r["ggrem"]):r for r in entries}
    return next(iter(unique.values())) if len(unique)==1 else None
def fp_rows(documents,by_ean):
    result={};stats={}
    for kind,(entries,dt,url) in documents.items():
        stat={"source_records":len(entries),"unique":0,"cmed_matches":0,"invalid_gtin":0,"source_date":dt,"source_url":url}
        for name,ind,ean in entries:
            pk=ean+":"+digest(canon(name)+"|"+canon(ind))
            if pk in result:continue
            valid=valid_gtin(ean)
            hit=unique_identity(by_ean.get(ean,[])) if valid and kind=="medicamentos" else None
            extra="EAN publicado pelo Ministerio da Saude; confirmar autorizacao."
            if not valid:extra="Codigo publicado com digito/formato divergente; nao utilizar automaticamente na autorizacao."
            elif hit:extra+=" Identificacao comercial por EAN exato na CMED ("+hit["published"]+")."
            x=blank_item(pk,name=name,presentation=(hit["name"]+" — "+hit["presentation"]) if hit else "",ingredient=hit["ingredient"] if hit else name if kind=="medicamentos" else "",manufacturer=hit["manufacturer"] if hit else "",ean=ean,registration=hit["registration"] if hit else "",ggrem=hit["ggrem"] if hit else "",indication=ind,program="Farmacia Popular",published=dt,source_url=url,status=extra,searchable=searchable(name,ind,ean,hit["name"] if hit else "",hit["presentation"] if hit else "",hit["manufacturer"] if hit else "",hit["ingredient"] if hit else ""))
            result[pk]=x;stat["unique"]+=1;stat["cmed_matches"]+=bool(hit);stat["invalid_gtin"]+=not valid
        stats[kind]=stat
    return list(result.values()),stats
def parse_rede(blob,dt,url):
    if not blob.startswith(b"PK"):raise RuntimeError("Lista Rede Inova nao e XLSX")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        if sum(i.file_size for i in z.infolist())>50000000:raise RuntimeError("Planilha PBM excede limite")
    wb=load_workbook(io.BytesIO(blob),read_only=True,data_only=True)
    data={};invalid=0;bad_discount=0;raw=0;conflicts=0
    try:
        ws=wb.active
        it=ws.iter_rows(values_only=True)
        hdr={canon(v):i for i,v in enumerate(next(it))}
        need={"ean","medicamento","laboratorio","programa","provedor","descontopmccliente"}
        if not need.issubset(hdr):raise RuntimeError("Cabecalho da Rede Inova mudou")
        for row in it:
            def cell(k):return row[hdr[k]] if k in hdr and hdr[k]<len(row) else None
            name=clean(cell("medicamento"));manufacturer=clean(cell("laboratorio"));program=clean(cell("programa"));authorizer=clean(cell("provedor"));ean=gtin_cell(cell("ean"))
            if not any(clean(cell(k)) for k in need):continue
            raw+=1
            if raw>5000:raise RuntimeError("Lista Rede Inova excede limite")
            if not name:raise RuntimeError("Linha comercial sem nome na planilha Rede Inova")
            valid=valid_gtin(ean);invalid+=not valid
            pk=digest("|".join([ean,desc(name),canon(manufacturer),canon(program),canon(authorizer)]))
            val=cell("descontopmccliente");discount=""
            try:
                if isinstance(val,(float,int)) and not isinstance(val,bool):
                    n=Decimal(str(val))*100
                elif isinstance(val,str) and val.strip().endswith("%"):
                    n=Decimal(val.strip()[:-1].replace(",","."))
                else:n=None
                if n is not None:
                    if 0<=n<=100:discount=format(n.quantize(Decimal("0.01")),"f").replace(".",",")+"% (informado pela rede)"
                    else:bad_discount+=1
            except (InvalidOperation,ValueError):bad_discount+=1
            status="Lista publica Rede Inova; nao representa autorizacao do PBM. EAN "+("publicado pela rede." if valid else "ausente ou divergente; confirmar.")
            if not discount:status+=" Desconto nao validado."
            if not all((manufacturer,program,authorizer)):status+=" Cadastro comercial incompleto; confirmar no programa."
            x=blank_item(pk,name=name,manufacturer=manufacturer,ean=ean if valid else "",program=program,authorizer=authorizer,discount=discount if all((manufacturer,program,authorizer)) else "",published=dt,source_url=url,status=status,searchable=searchable(name,manufacturer,program,authorizer,ean if valid else ""))
            if pk in data:
                if data[pk]["discount"]!=x["discount"]:
                    data[pk]["discount"]="";data[pk]["status"]+=" Condicoes conflitantes; consultar autorizador.";conflicts+=1
                continue
            data[pk]=x
    finally:wb.close()
    if raw<500 or len(data)<400:raise RuntimeError("Planilha PBM incompleta")
    return list(data.values()),{"source_records":raw,"unique":len(data),"invalid_gtin":invalid,"discount_rejected":bad_discount,"discount_conflicts":conflicts,"source_date":dt,"source_url":url}
def read_rede():
    _,_,html,_=get(REDE,{"www.redeinovadrogarias.com.br","redeinovadrogarias.com.br"},4000000)
    soup=BeautifulSoup(html,"html.parser")
    txt=soup.get_text(" ",strip=True)
    m=re.search(r"Atualizado\s+em\s*:\s*(\d{2}/\d{2}/\d{4})",txt,re.I)
    links=[urljoin(REDE,a["href"]) for a in soup.find_all("a",href=True) if "baixar lista pbm" in clean(a.get_text(" ",strip=True)).lower()]
    if not m or REDE_FILE not in links:raise RuntimeError("Data ou arquivo Rede Inova nao confirmados na pagina publica")
    dt=datetime.strptime(m[1],"%d/%m/%Y").date()
    if dt>date.today():raise RuntimeError("Data Rede Inova futura")
    _,_,blob,_=get(REDE_FILE,{urlparse(REDE_FILE).hostname},10000000)
    return parse_rede(blob,dt.isoformat(),REDE)
def parse_vale(html):
    soup=BeautifulSoup(html,"html.parser")
    txt=soup.get_text(" ",strip=True)
    if "MEDICAMENTOS PARTICIPANTES" not in fold(txt) or "NOVARTIS" not in fold(txt):raise RuntimeError("Lista oficial Vale Mais Saude nao reconhecida")
    found={}
    for li in soup.find_all("li"):
        name=clean(li.get_text(" ",strip=True))
        if len(name)>160:continue
        v=fold(name)
        if not any(v.startswith(b+" ") for b in VALE_BRANDS):continue
        if not re.search(r"\d",name) and "TRILEPTAL . SOL IND PEDIAT" not in v:continue
        found[desc(name)]=name
    if not 40<=len(found)<=150:raise RuntimeError("Lista Vale Mais Saude incompleta: "+str(len(found)))
    return [blank_item(digest(desc(n)),name=n,manufacturer="Novartis",program="Vale Mais Saúde",authorizer="",published="Consulta oficial "+date.today().isoformat(),source_url=VALE,status="Apresentacao publicada pelo programa; EAN nao informado na fonte.",searchable=searchable(n,"Novartis","Vale Mais Saúde")) for n in sorted(found.values())]
def oral_signature(p,reference=False):
    # Narrow match: oral solid form, explicit strength, pack quantity, exact brand/lab.
    # Other formulations and incomplete descriptions remain unresolved.
    x=fold(p)
    if re.search(r"\b(?:SUBL|SUBLINGUAL|EFERV|EFERVESCENTE|MAST|MASTIGAVEL|LIB|LP|RETARD|SOL|SUSP|INJ|GOT|AER|DISP)\b",x):return None
    form_re=r"\b(?:COMPRIMIDOS?|COMP|COM|CPR|CP|CAPSULAS?|CAPS|CAP|CPS)\b"
    x=re.sub(r"(?<=\d)(?=[A-Z])"," ",x)
    m=re.match(r"^\s*(\d+(?:\.\d+)?\s*(?:MG|MCG|G|UI)?(?:\s*[+/]\s*\d+(?:\.\d+)?\s*(?:MG|MCG|G|UI)?)*)(?=\s|$)",x)
    if not m:return None
    pieces=re.findall(r"(\d+(?:\.\d+)?)\s*(MG|MCG|G|UI)?",m[1])
    units=[u for _,u in pieces if u]
    if not units or (any(not u for _,u in pieces) and len(set(units))!=1):return None
    doses=tuple((str(Decimal(n).normalize()),u or units[-1]) for n,u in pieces)
    remainder=x[m.end():].strip()
    form=re.search(form_re,remainder)
    if not form:return None
    kind="capsule" if form[0].startswith(("CA","CPS")) else "tablet"
    if reference:
        qty=re.findall(r"\bX\s*(\d+)\b",remainder)
        if len(qty)!=1:return None
    else:
        qty=re.findall(r"\b(\d+)\s*"+form_re,remainder)
        if not qty:qty=re.findall(form_re+r"\s*(?:REV\s*)?(?:C/|X)?\s*(\d+)\b",remainder)
        if len(qty)!=1:return None
    if int(qty[0])<1 or int(qty[0])>1000:return None
    return doses,kind,int(qty[0])
def cmed_match(row,by_lab):
    full=desc(row["name"]+" "+row.get("presentation",""))
    if not lab(row.get("manufacturer")):return None
    candidates=[]
    for c in by_lab.get(lab(row["manufacturer"]),[]):
        brand=desc(c["name"])
        if not full.startswith(brand+" "):continue
        rest=full[len(brand):].strip()
        if desc(c["presentation"])==rest:
            candidates.append(c);continue
        one=oral_signature(rest)
        two=oral_signature(c["presentation"],True)
        if one is not None and one==two:candidates.append(c)
    return unique_identity(candidates)
def network_match(row,network,by_ean):
    matches=[]
    for n in network:
        if not valid_gtin(n["ean"]) or desc(n["name"])!=desc(row["name"]+" "+row.get("presentation","")) or not canon(n["program"]) or canon(n["program"])!=canon(row["program"]):continue
        if row.get("authorizer") and canon(n["authorizer"])!=canon(row["authorizer"]):continue
        c=unique_identity(by_ean.get(n["ean"],[]))
        if lab(row["manufacturer"])!=lab(n["manufacturer"]) and (not c or lab(c["manufacturer"])!=lab(row["manufacturer"])):continue
        matches.append(n)
    eans={n["ean"] for n in matches}
    return matches[0] if len(eans)==1 else None
def enrich(row,by_lab,by_ean,network):
    if clean(row.get("ean")):return row,None
    n=network_match(row,network,by_ean)
    c=cmed_match(row,by_lab)
    if n and c and n["ean"]!=c["ean"]:return row,None
    if not n and not c:return row,None
    r=dict(row)
    code=n["ean"] if n else c["ean"]
    evidence={"ean":code,"method":"rede_descricao_programa" if n else "cmed_identidade_unica","url":n["source_url"] if n else c["source_url"],"date":n["published"] if n else c["published"]}
    r["ean"]=code
    if c:
        r["registration"]=c["registration"];r["ggrem"]=c["ggrem"];r["ingredient"]=c["ingredient"]
    r["status"]=clean(r.get("status"))+" EAN identificado por "+("lista da rede (mesmo produto/programa)" if n else "CMED (identidade regulatoria unica)")+"; confirmar o codigo no autorizador."
    r["searchable"]=searchable(r["searchable"],code,r["registration"],r["ggrem"])
    return r,evidence
def sync_partition(db,source_key,aliases,items,meta,base,endpoint):
    """Stage and verify an entire independent published source before atomic replacement."""
    if not items or len(items)>10000 or len({x["source_pk"] for x in items})!=len(items):raise RuntimeError("Conjunto de importacao invalido")
    scope=(source_key,)+tuple(aliases);marks=",".join("?" for _ in scope)
    def read_partition(keys):
        out=[]
        for k in keys:
            after=""
            while True:
                page=rows(db,"SELECT "+",".join(SOURCE_COLS)+" FROM items WHERE source_key=? AND source_pk>? ORDER BY source_pk LIMIT 500",[k,after])
                if not page:break
                out.extend(page)
                if len(out)>12000:raise RuntimeError("Particao excede limite de leitura")
                after=page[-1]["source_pk"]
                if len(page)<500:break
        return out
    old=read_partition(scope)
    dates=[r.get("published","") for r in old if re.fullmatch(r"\d{4}-\d{2}-\d{2}",r.get("published") or "")]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}",meta.get("source_date","")) and dates and max(dates)>meta["source_date"]:raise RuntimeError("Publicacao anterior a base existente")
    desired=[{"source_key":source_key,**x} for x in items]
    canonical=lambda q:sorted([tuple(clean(x.get(k)) for k in SOURCE_COLS) for x in q])
    if canonical(old)==canonical(desired):changed=0
    else:
        run=now()+"-"+source_key
        db.query("CREATE TABLE IF NOT EXISTS ean_import_stage AS SELECT '' AS run_id,items.* FROM items WHERE 0")
        db.query("CREATE TABLE IF NOT EXISTS ean_import_archive AS SELECT '' AS archived_at,items.* FROM items WHERE 0")
        db.query("CREATE TABLE IF NOT EXISTS ean_import_guard(id INTEGER PRIMARY KEY CHECK(id=1),ok INTEGER NOT NULL CHECK(ok=1))")
        db.query("DELETE FROM ean_import_stage WHERE source_key=?",[source_key])
        extract=",".join("json_extract(j.value,'$."+k+"')" for k in SOURCE_COLS)
        sql="INSERT INTO ean_import_stage(run_id,"+",".join(SOURCE_COLS)+") SELECT ?,"+extract+" FROM json_each(?) j"
        for batch in chunked(desired,150):db.query(sql,[run,json.dumps(batch,ensure_ascii=False,separators=(",",":"))])
        stage=rows(db,"SELECT COUNT(*) n FROM ean_import_stage WHERE run_id=?",[run])[0]["n"]
        if int(stage)!=len(items):raise RuntimeError("Staging incompleto")
        db.query(batch=[
          {"sql":"INSERT OR REPLACE INTO ean_import_guard(id,ok) SELECT 1,CASE WHEN (SELECT COUNT(*) FROM items WHERE source_key IN ("+marks+"))=CAST(? AS INTEGER) AND (SELECT COUNT(*) FROM ean_import_stage WHERE run_id=?)=CAST(? AS INTEGER) THEN 1 ELSE 0 END","params":[*scope,str(len(old)),run,str(len(items))]},
          {"sql":"INSERT INTO ean_import_archive(archived_at,"+",".join(SOURCE_COLS)+") SELECT ?,"+",".join(SOURCE_COLS)+" FROM items WHERE source_key IN ("+marks+")","params":[run,*scope]},
          {"sql":"DELETE FROM items WHERE source_key IN ("+marks+")","params":list(scope)},
          {"sql":"INSERT INTO items("+",".join(SOURCE_COLS)+") SELECT "+",".join(SOURCE_COLS)+" FROM ean_import_stage WHERE run_id=?","params":[run]},
          {"sql":"INSERT OR REPLACE INTO ean_import_guard(id,ok) SELECT 1,CASE WHEN (SELECT COUNT(*) FROM items WHERE source_key=?)=CAST(? AS INTEGER) THEN 1 ELSE 0 END","params":[source_key,str(len(items))]},
          {"sql":"DELETE FROM ean_import_stage WHERE run_id=?","params":[run]}
        ])
        changed=len(items)
    # Validate every row in D1 and then query the public API by a real code/name.
    after=read_partition((source_key,))
    if canonical(after)!=canonical(desired):raise RuntimeError("Base apos importacao difere da fonte")
    sample=next((x for x in items if valid_gtin(x["ean"])),items[0])
    query=sample["ean"] or sample["name"]
    # /api/fp has no explicit source filter; /api/medicines accepts the network key.
    probe=api(base,endpoint+"?size=100&q="+quote(query))
    if not any(x.get("source_key")==source_key and x.get("source_pk")==sample["source_pk"] for x in probe.get("items",[])):raise RuntimeError("Registro importado nao localizado pela API")
    dt=meta.get("source_date","")
    db.query("INSERT INTO sources(source_key,title,url,dataset_date,imported_at,records,coverage,note,last_error) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(source_key) DO UPDATE SET title=excluded.title,url=excluded.url,dataset_date=excluded.dataset_date,imported_at=excluded.imported_at,records=excluded.records,coverage=excluded.coverage,note=excluded.note,last_error=excluded.last_error",[source_key,meta["title"],meta["source_url"],dt,now(),str(len(items)),"publicacao_integral",meta.get("note",""),""])
    for alias in aliases:db.query("UPDATE sources SET coverage='arquivado',records=0,note='Amostra substituida pela publicacao integral; backup preservado' WHERE source_key=?",[alias])
    return {"previous":len(old),"total":len(items),"changed":changed,"api_verified":True}
def enrich_historical(db,base,by_lab,by_ean,network):
    old=rows(db,"SELECT "+",".join(SOURCE_COLS)+" FROM items WHERE source_key='pbm_capturas_portaldopbm'")
    changes=[];unresolved=[];verified=0
    db.query("CREATE TABLE IF NOT EXISTS ean_link_audit(source_key TEXT NOT NULL,source_pk TEXT NOT NULL,ean TEXT NOT NULL,method TEXT NOT NULL,source_url TEXT NOT NULL,source_date TEXT,checked_at TEXT NOT NULL,PRIMARY KEY(source_key,source_pk))")
    for x in old:
        if clean(x["ean"]):
            verified+=1;continue
        r,ev=enrich(x,by_lab,by_ean,network)
        if not ev:
            unresolved.append({"name":x["name"],"manufacturer":x["manufacturer"],"program":x["program"]});continue
        db.query(batch=[
          {"sql":"UPDATE items SET ean=?,registration=?,ggrem=?,ingredient=?,status=?,searchable=? WHERE source_key=? AND source_pk=? AND coalesce(ean,'')=''","params":[r["ean"],r["registration"],r["ggrem"],r["ingredient"],r["status"],r["searchable"],x["source_key"],x["source_pk"]]},
          {"sql":"INSERT INTO ean_link_audit(source_key,source_pk,ean,method,source_url,source_date,checked_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(source_key,source_pk) DO UPDATE SET ean=excluded.ean,method=excluded.method,source_url=excluded.source_url,source_date=excluded.source_date,checked_at=excluded.checked_at","params":[x["source_key"],x["source_pk"],ev["ean"],ev["method"],ev["url"],ev["date"],now()]}
        ])
        v=api(base,"/api/medicines?size=100&q="+quote(r["ean"]))
        if not any(z.get("source_key")==x["source_key"] and z.get("source_pk")==x["source_pk"] and z.get("ean")==r["ean"] for z in v.get("items",[])):raise RuntimeError("EAN vinculado nao consultavel")
        changes.append({"name":x["name"],**ev})
    return {"total":len(old),"new_links":len(changes),"already_had_ean":verified,"pending":len(unresolved),"examples":changes[:30],"unresolved":unresolved[:60]}
def main():
    result={"run_id":os.getenv("GITHUB_RUN_ID","local"),"attempt":os.getenv("GITHUB_RUN_ATTEMPT","1"),"checked_at":now(),"state":"pendencias","modules":{}}
    mods=result["modules"]
    try:
        db=D1();base=os.environ["PBM_API_URL"].rstrip("/")
        db.query("CREATE TABLE IF NOT EXISTS ean_sync_runs(id TEXT PRIMARY KEY,checked_at TEXT NOT NULL,state TEXT NOT NULL)")
        prior=rows(db,"SELECT checked_at FROM ean_sync_runs ORDER BY checked_at DESC LIMIT 1")
        if prior and (datetime.now(timezone.utc)-datetime.fromisoformat(prior[0]["checked_at"])).total_seconds()<1800:
            result["state"]="limitado";return 0
        run=result["run_id"]+"-"+result["attempt"]
        db.query("INSERT INTO ean_sync_runs VALUES(?,?,?)",[run,now(),"em_execucao"])
        def perform(fn):
            try:return fn()
            except Exception as e:return report("falha",note=str(e)[:250] if isinstance(e,RuntimeError) else type(e).__name__)
        # Use the actual newest official XLSX, independently of incomplete D1 batches.
        by_ean={};by_lab={};cmed_date=""
        try:
            _,_,html,_=get(CMED_INDEX,{"www.gov.br"},2000000);dt,url=cmed_link(html)
            _,_,blob,_=get(url,{"www.gov.br"},30000000)
            if dt>date.today().isoformat():raise RuntimeError("CMED futura")
            by_ean,by_lab=cmed_index(parse_cmed(blob,dt,url));cmed_date=dt
            mods["cmed"]=report("verificado",source_date=dt,source_url=url,unique_eans=len(by_ean))
        except Exception as e:mods["cmed"]=report("falha",note=str(e)[:150] if isinstance(e,RuntimeError) else type(e).__name__)
        def fp():
            if not cmed_date:raise RuntimeError("CMED nao verificada; preservando catalogo FP e identificacoes anteriores")
            documents={}
            for kind,(rev,url) in discover_fp().items():
                _,_,blob,_=get(url,{"www.gov.br"},6000000)
                vals,dt=parse_fp_pdf(blob,kind,rev,url);documents[kind]=(vals,dt,url)
            items,stats=fp_rows(documents,by_ean)
            for x in items:
                if not x["ean"]:raise RuntimeError("Codigo ausente da lista oficial")
            meta={"title":"Farmacia Popular - listas oficiais de EAN","source_url":FP_ROOT,"source_date":max(v[1] for v in documents.values()),"note":"Listas de medicamentos, fraldas e absorventes; dados comerciais por EAN CMED quando univoco."}
            summary=sync_partition(db,"fp",("fp_amostra",),items,meta,base,"/api/fp")
            # Query all public API pages, compare exact keys and EANs to the published list.
            got=[]
            for p in range(1,(len(items)+99)//100+1):
                q=api(base,f"/api/fp?size=100&page={p}")
                if q.get("total")!=len(items):raise RuntimeError("Contagem API FP divergente")
                got.extend(q.get("items",[]))
            if Counter((x.get("source_pk"),x.get("ean")) for x in got)!=Counter((x["source_pk"],x["ean"]) for x in items):raise RuntimeError("Cobertura API EAN FP divergente")
            return report("importado" if summary["changed"] else "sem_mudanca",**summary,categories=stats,source_records=sum(x["source_records"] for x in stats.values()),coverage_complete=True,source_url=FP_ROOT,cmed_date=cmed_date,source_date=meta["source_date"],invalid_gtin=sum(x["invalid_gtin"] for x in stats.values()),cmed_matches=sum(x["cmed_matches"] for x in stats.values()))
        mods["fp_ean"]=perform(fp)
        network=[]
        def rede():
            nonlocal network
            if not cmed_date:raise RuntimeError("CMED nao verificada; preservando catalogo comercial anterior")
            network,st=read_rede()
            for x in network:
                c=unique_identity(by_ean.get(x["ean"],[])) if x["ean"] else None
                if c:
                    x["presentation"]=c["presentation"];x["ingredient"]=c["ingredient"];x["registration"]=c["registration"];x["ggrem"]=c["ggrem"]
                    x["searchable"]=searchable(x["searchable"],c["name"],c["ingredient"],c["presentation"])
            summary=sync_partition(db,"pbm_rede_inova",("pbm_rede_inova_amostra",),network,{"title":"Rede Inova - lista comercial publicada",**st},base,"/api/medicines")
            return report("importado" if summary["changed"] else "sem_mudanca",**st,**summary,note="Fonte documental da rede; nao confirma autorizacao universal nem condicoes atuais do PBM.")
        mods["rede"]=perform(rede)
        def vale():
            if not cmed_date:raise RuntimeError("CMED nao verificada; preservando identificacoes anteriores")
            _,_,html,_=get(VALE,{"www.valemaissaude.com.br","valemaissaude.com.br"},4000000)
            vals=parse_vale(html)
            old=rows(db,"SELECT "+",".join(COLS)+" FROM items WHERE source_key='pbm_novartis'")
            prior_by_name={desc(x["name"]):x for x in old}
            linked=[];links=[]
            for x in vals:
                oldrow=prior_by_name.get(desc(x["name"]))
                if oldrow:
                    x["source_pk"]=oldrow["source_pk"]
                    # Retain a previously documented authorizer but never claim new validation.
                    x["authorizer"]=oldrow.get("authorizer") or ""
                    if x["authorizer"]:x["status"]+=" Autorizador historico; confirmar."
                r,e=enrich(x,by_lab,by_ean,network)
                if e:links.append({"name":r["name"],**e})
                linked.append(r)
            summary=sync_partition(db,"pbm_novartis",(),linked,{"title":"Vale Mais Saude - lista oficial de medicamentos participantes","source_url":VALE,"source_date":"","note":"Lista consultada; sem data de publicacao explicita."},base,"/api/medicines")
            return report("importado" if summary["changed"] else "sem_mudanca",**summary,source_records=len(vals),ean_links=len(links),pending=len(vals)-len(links),examples=links[:30],source_url=VALE,note="Programa publica nomes e apresentacoes; EAN vinculado apenas quando identidade univoca.")
        mods["vale"]=perform(vale)
        mods["historico"]=perform(lambda:report("parcial",**enrich_historical(db,base,by_lab,by_ean,network))) if cmed_date else report("falha",note="CMED nao verificada; nenhum EAN historico alterado.")
        total=rows(db,"SELECT COUNT(*) n,SUM(CASE WHEN trim(coalesce(ean,''))='' THEN 1 ELSE 0 END) missing FROM items WHERE source_key LIKE 'pbm\\_%' ESCAPE '\\'")[0]
        public=api(base,"/api/medicines?size=1")
        mods["medicamentos"]=report("parcial",total=int(total["n"]),with_ean=int(total["n"])-int(total["missing"] or 0),missing_ean=int(total["missing"] or 0),api_total=public.get("total"),note="Cobertura documental, nao autoriza dispensacao; fontes privadas exigem acesso autorizado.")
        result["state"]="pendencias" if any(x["state"]=="falha" for x in mods.values()) or public.get("total")!=total["n"] else "parcial"
        db.query("UPDATE ean_sync_runs SET state=? WHERE id=?",[result["state"],run])
        return 1 if result["state"]=="pendencias" else 0
    except Exception as e:
        result["message"]=str(e)[:250] if isinstance(e,RuntimeError) else type(e).__name__
        return 1
    finally:
        result["finished_at"]=now();REPORT.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
        print(json.dumps(result,ensure_ascii=False))
if __name__=="__main__":raise SystemExit(main())
