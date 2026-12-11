#!/usr/bin/env python3
"""Official FP full-annex synchronization; fail closed on unknown format or revision."""
import os, io, re, hashlib, json, unicodedata
from pathlib import Path
from collections import Counter
from urllib.parse import urlparse, urljoin
from datetime import datetime, timezone, date
import requests, pdfplumber
from bs4 import BeautifulSoup

INDEX="https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao"
UFS="AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
MONTHS="janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro".split()
REPORT=Path("fp-report.json")
def utc(): return datetime.now(timezone.utc).isoformat()
def clean(v): return re.sub(r"\s+", " ", str(v or "").strip()).lstrip(". ").strip()
def norm(v):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD",clean(v)).encode("ascii","ignore").decode().lower())
def key(r): return (norm(r["item"]),norm(r["unit"]),norm(r["indication"]),r["uf"])
def identity(r): return (norm(r["item"]),norm(r["unit"]),r["uf"])
def report(state,**data):
    result={"state":state,"checked_at":utc(),**data}
    REPORT.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="changes"},ensure_ascii=False))
    return result
def download(url,size):
    s=requests.Session()
    for _ in range(4):
        p=urlparse(url)
        if p.scheme!="https" or p.hostname!="www.gov.br" or p.username or p.password or p.port:raise RuntimeError("URL externa bloqueada")
        r=s.get(url,timeout=(8,35),allow_redirects=False,stream=True,headers={"User-Agent":"CentralPBM/0.7.0 consulta oficial agendada"})
        if r.status_code in (301,302,303,307,308):
            url=urljoin(url,r.headers["Location"]);r.close();continue
        if r.status_code!=200:raise RuntimeError("Fonte oficial HTTP "+str(r.status_code))
        b=bytearray()
        for chunk in r.iter_content(65536):
            b.extend(chunk)
            if len(b)>size:raise RuntimeError("Resposta excedeu tamanho maximo")
        return bytes(b)
    raise RuntimeError("Redirecionamentos demais")

def discover(html):
    soup=BeautifulSoup(html,"html.parser")
    found=[]
    for h in soup.find_all(["h2","h3"]):
        a=h.find("a",href=True)
        if not a: continue
        title=clean(a.get_text(" ",strip=True))
        m=re.match(r"Portaria\s+GM\s*/\s*MS\s+N[º°o.]*\s*(\d[\d.]*)",title,re.I)
        if m: found.append((int(m.group(1).replace(".","")),title,urljoin(INDEX+"/",a["href"])))
    if not found: raise RuntimeError("Indice oficial sem portaria reconhecida")
    number,title,url=found[0]
    if number<12613: raise RuntimeError("Indice oficial anterior a revisao minima conhecida")
    p=urlparse(url)
    if p.scheme!="https" or p.hostname!="www.gov.br" or p.username or p.password or p.port or p.query or p.fragment:
        raise RuntimeError("Documento oficial fora do formato homologado")
    url=re.sub(r"/view/?$","",url)
    if not url.lower().endswith(".pdf"):raise RuntimeError("Nova portaria nao publicada no formato PDF homologado; requer revisao")
    return number,title,url+"/@@download/file"
def parse_table_rows(tables):
    category=None; started=False; output=[]
    for table in tables:
        for raw in table:
            if len(raw)!=29: continue
            row=[clean(c) for c in raw]
            if row[2:]==UFS:
                started=True
                category=row[0]
                if not category:raise RuntimeError("Cabecalho sem indicacao")
                continue
            if not started: continue
            money=[re.fullmatch(r"\d{1,5},\d{2}",v) is not None for v in row[2:]]
            if not any(money): continue
            if not all(money) or not row[0] or not row[1] or not category:
                raise RuntimeError("Linha de valores incompleta ou ambigua")
            for uf,val in zip(UFS,row[2:]):
                cents=int(val.replace(",",""))
                if not 0<cents<=10000000:raise RuntimeError("Valor fora do intervalo admissivel")
                output.append({"item":row[0],"unit":row[1],"indication":category,"uf":uf,"cents":cents})
    if len(output)<30*27 or len(output)>200*27 or len(output)%27 or len({key(r) for r in output})!=len(output):
        raise RuntimeError("Anexo integral nao comprovado ou chaves duplicadas")
    return output
# The current DOU annex has 41 presentations, each with the same 27 UF columns.
# Compare the table cells to the independent plain-text price vectors before any write.
CATEGORIES=["Hipertensão arterial","Diabetes mellitus","Asma","Contracepção","Osteoporose","Dislipidemia","Rinite","Doença de Parkinson","Glaucoma","Dignidade menstrual","Incontinência","Diabetes mellitus associada a doença cardiovascular"]
CATEGORY_MAP={norm(x):x for x in CATEGORIES}
def text_vectors(text):
    out=[]
    pattern=r"\b1\s*\((?:um|uma)\)\s*[A-Za-zÀ-ÿ]+\s+((?:\.?[ \t]*\d{1,5},\d{2}[ \t]*){27})[ \t]*$"
    for line in text.splitlines():
        m=re.search(pattern,line,re.I)
        if m:
            values=tuple(int(x.replace(",","")) for x in re.findall(r"\d{1,5},\d{2}",m.group(1)))
            if len(values)==27:out.append(values)
    return out

def complete_annex(tables,raw_text,number):
    rows=parse_table_rows(tables)
    # The leading row of page 2 is absent from pdfplumber's grid for the
    # 12.613 PDF. Recover only that identified row from the SAME official PDF.
    # The name, unit and indication were also verified against the republication
    # of 12.091; the prices below are extracted from the current PDF, not copied.
    if number==12613 and len(rows)==40*27 and not any(norm(r["item"])=="noretisterona035mgcomprimido" for r in rows):
        matches=[]
        for line in raw_text.splitlines():
            if re.match(r"^[. \t]*Noretisterona[ \t]+0,35(?:[ \t]+mg(?:,?[ \t]+comprimido)?)?[ \t]+\.?1[ \t]*\(uma\)[ \t]+cartela\b",line,re.I):
                vec=text_vectors(line)
                if len(vec)==1:matches.append(vec[0])
        if len(matches)!=1:raise RuntimeError("Linha de noretisterona nao recuperada de forma unica no PDF oficial")
        # Ensure the concentration's continuation is present near its price row.
        m=re.search(r"(?im)^[. \t]*Noretisterona[ \t]+0,35[^\n]*",raw_text)
        if not m or "mgcomprimido" not in norm(raw_text[m.start():m.end()+120]):
            raise RuntimeError("Apresentacao de noretisterona incompleta no PDF")
        rows.extend({"item":"Noretisterona 0,35 mg, comprimido","unit":"1 (uma) cartela","indication":"Contracepção","uf":uf,"cents":cents} for uf,cents in zip(UFS,matches[0]))
    for r in rows:r["indication"]=CATEGORY_MAP.get(norm(r["indication"]),r["indication"])
    groups={}
    for r in rows:
        g=(norm(r["item"]),norm(r["unit"]),norm(r["indication"]))
        if r["uf"] in groups.setdefault(g,{}):raise RuntimeError("UF duplicada no anexo")
        groups[g][r["uf"]]=r["cents"]
    if any(set(g)!=set(UFS) for g in groups.values()):raise RuntimeError("Apresentacao sem as 27 UFs")
    vectors=Counter(tuple(g[u] for u in UFS) for g in groups.values())
    if vectors!=Counter(text_vectors(raw_text)):
        raise RuntimeError("Quantidade ou valores das linhas do PDF divergem entre grade e texto")
    if len({key(r) for r in rows})!=len(rows):raise RuntimeError("Chave item/unidade/indicacao/UF duplicada no anexo")
    if number==12613:
        if len(groups)!=41:raise RuntimeError("Anexo 12613 incompleto: esperado 41 apresentacoes")
        for strength,cents in [(10,17),(20,17),(40,28)]:
            found=[r for r in rows if norm(r["item"])==f"sinvastatina{strength}mg"]
            if len(found)!=27 or next(r["cents"] for r in found if r["uf"]=="SP")!=cents:
                raise RuntimeError("Sinvastatina divergente do anexo oficial")
    return rows

def extract(blob,number):
    if not blob.startswith(b"%PDF-"):raise RuntimeError("Resposta nao e PDF")
    with pdfplumber.open(io.BytesIO(blob)) as pdf:
        if not 1<=len(pdf.pages)<=20:raise RuntimeError("Formato PDF nao homologado")
        raw_text="\n".join(p.extract_text() or "" for p in pdf.pages)
        text=re.sub(r"\s+"," ",raw_text)
        tables=[t for p in pdf.pages for t in p.extract_tables()]
    matches=list(re.finditer(r"PORTARIA\s+GM/MS\s+N[º°o.]*\s*(\d[\d.]*)",text,re.I))
    header=next((m for m in matches if int(m.group(1).replace(".",""))==number),None)
    if not header:raise RuntimeError("Numero da portaria divergente")
    body=text[header.end():header.end()+4000]
    if not re.search(r"Farm[aá]cia Popular",body,re.I) or not re.search(r"ANEXO\s+1",body,re.I):
        raise RuntimeError("Escopo do anexo FP nao confirmado")
    m=re.search(r"a partir de\s+(\d{1,2})[ºo°]?\s+de\s+([a-zç]+)\s+de\s+(\d{4})",body,re.I)
    if not m:raise RuntimeError("Vigencia explicita nao reconhecida")
    effective=date(int(m.group(3)),MONTHS.index(m.group(2).lower())+1,int(m.group(1)))
    if effective>date.today():raise RuntimeError("Portaria ainda nao produz efeitos")
    rows=complete_annex(tables,raw_text,number)
    dapa=[r for r in rows if norm(r["item"])=="dapagliflozina10mg"]
    if number==12613 and (effective.isoformat()!="2026-12-01" or len(dapa)!=27 or any(r["cents"]!=205 for r in dapa)):
        raise RuntimeError("Portaria 12613 divergente da referencia oficial conferida")
    return effective.isoformat(),rows
class ConfigError(RuntimeError):pass
DB_NAME="central-pbm-db"
def credentials():
    acc=os.getenv("CLOUDFLARE_ACCOUNT_ID","").strip()
    db=os.getenv("CLOUDFLARE_D1_DATABASE_ID","").strip()
    token=os.getenv("CLOUDFLARE_FP_D1_TOKEN","").strip()
    missing=[k for k,v in (("CLOUDFLARE_ACCOUNT_ID",acc),("CLOUDFLARE_FP_D1_TOKEN",token)) if not v]
    if missing:raise ConfigError("Configurar no GitHub Actions: "+", ".join(missing))
    if not re.fullmatch(r"[a-fA-F0-9]{32}",acc):raise ConfigError("CLOUDFLARE_ACCOUNT_ID invalido")
    if db and not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}",db):raise ConfigError("CLOUDFLARE_D1_DATABASE_ID invalido")
    return acc,db,token
class D1:
    def __init__(self):
        acc,database,token=credentials()
        base="https://api.cloudflare.com/client/v4/accounts/"+acc+"/d1/database"
        self.headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"}
        # Find only the existing, explicitly named database. Never create a new one.
        response=requests.get(base+("/"+database if database else ""),params=None if database else {"name":DB_NAME,"per_page":10},headers=self.headers,timeout=(8,20),allow_redirects=False)
        if response.status_code!=200:raise ConfigError("Cloudflare D1: acesso negado ou configuracao invalida (HTTP "+str(response.status_code)+")")
        obj=response.json()
        if obj.get("success") is not True:raise ConfigError("Cloudflare nao confirmou acesso ao banco")
        result=obj.get("result")
        rows=[result] if isinstance(result,dict) else result if isinstance(result,list) else []
        found=[r for r in rows if r.get("name")==DB_NAME]
        if len(found)!=1:raise ConfigError("Banco central-pbm-db nao localizado de forma unica na conta")
        database=found[0].get("uuid","")
        if not re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}",database):raise ConfigError("Cloudflare retornou identificador de banco invalido")
        self.url=base+"/"+database+"/query"
    def query(self,sql=None,params=None,batch=None):
        data={"batch":batch} if batch is not None else {"sql":sql,"params":[str(x) for x in (params or [])]}
        r=requests.post(self.url,headers=self.headers,json=data,timeout=(8,35))
        if r.status_code!=200:raise RuntimeError("D1 HTTP "+str(r.status_code))
        j=r.json();v=j.get("result") or []
        if not j.get("success") or not v or any(x.get("success") is not True for x in v):raise RuntimeError("D1 rejeitou a consulta")
        return v
    def rows(self,sql):
        r=self.query(sql)
        return r[0].get("results",[]) if r else []

def plan(source,current,effective):
    by_key={}; by_id={}
    for r in current:
        if key(r) in by_key: raise RuntimeError("Chave duplicada no D1")
        by_key[key(r)]=r
        by_id.setdefault(identity(r),[]).append(r)
    counts=Counter(identity(r) for r in source)
    matched=[]; missing=[]; newer=[]
    for r in source:
        d=by_key.get(key(r))
        if d is None and counts[identity(r)]==1 and len(by_id.get(identity(r),[]))==1:
            d=by_id[identity(r)][0]
        if d is None:
            missing.append(dict(r));continue
        dt=str(d.get("dataset_date") or "")
        # Only the exact legacy sample label observed in production is accepted.
        # Preserve original text for the compare-and-swap SQL guard.
        comparison_date=dt
        if dt=="AMOSTRA - 13 itens do Anexo II da Portaria 12.091/2026":
            comparison_date="2026-08-11"
        elif dt:
            try:date.fromisoformat(dt)
            except ValueError:raise RuntimeError("Data de referencia D1 fora do padrao ISO")
        if comparison_date>effective:
            newer.append({"item":d["item"],"uf":d["uf"]});continue
        matched.append({"item":d["item"],"unit":d["unit"],"indication":d["indication"],"new_indication":r["indication"],"uf":d["uf"],"old":int(d["cents"]),"new":r["cents"],"old_date":dt,"old_url":d.get("source_url") or ""})
    if len({key(r) for r in matched})!=len(matched):raise RuntimeError("Mapeamento duplicado")
    return matched,missing,newer
def coverage_digest(rows):
    values=sorted([list(key(r))+[int(r["cents"]),str(r.get("dataset_date") or ""),str(r.get("source_url") or "")] for r in rows])
    return hashlib.sha256(json.dumps(values,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def coverage_by_uf(rows):
    return {uf:{"count":len(part),"sha256":coverage_digest(part)} for uf in UFS for part in [[r for r in rows if r["uf"]==uf]]}

def pk_columns(db):
    cols=db.rows("PRAGMA table_info(fp_reference_values)")
    return tuple(x["name"] for x in sorted((c for c in cols if c["pk"]),key=lambda x:x["pk"]))

def migration_ops(db):
    old=("item","unit","uf")
    new=("item","unit","uf","indication")
    pk=pk_columns(db)
    if pk==new:return []
    if pk!=old:raise RuntimeError("Estrutura da chave de referencia nao homologada")
    # The Worker uses SELECT with the same eight columns; preserve its contract.
    # Refuse unexpected dependencies, triggers, indexes or an existing backup.
    dependencies=db.rows("SELECT name FROM sqlite_master WHERE name<>'fp_reference_values' AND sql IS NOT NULL AND lower(sql) LIKE '%fp_reference_values%'")
    if dependencies:raise RuntimeError("Dependencias da tabela FP exigem revisao antes da migracao")
    if db.rows("SELECT name FROM sqlite_master WHERE name='fp_reference_values_backup_v1'"):
        raise RuntimeError("Backup da migracao ja existente com chave antiga")
    if db.rows("PRAGMA foreign_key_list(fp_reference_values)"):
        raise RuntimeError("Chave estrangeira exige revisao")
    if db.rows("SELECT item FROM fp_reference_values WHERE indication IS NULL LIMIT 1"):
        raise RuntimeError("Indicacao nula exige revisao")
    indexes=db.rows("PRAGMA index_list(fp_reference_values)")
    if any(x.get("origin")!="pk" for x in indexes):raise RuntimeError("Indices adicionais exigem revisao")
    cols="item,indication,unit,uf,cents,source_url,dataset_date,loaded_at"
    return [
      {"sql":"ALTER TABLE fp_reference_values RENAME TO fp_reference_values_backup_v1","params":[]},
      {"sql":"CREATE TABLE fp_reference_values(item TEXT NOT NULL,indication TEXT NOT NULL DEFAULT '',unit TEXT NOT NULL,uf TEXT NOT NULL,cents INTEGER NOT NULL,source_url TEXT NOT NULL,dataset_date TEXT DEFAULT '',loaded_at TEXT DEFAULT '',PRIMARY KEY(item,unit,uf,indication))","params":[]},
      {"sql":"INSERT INTO fp_reference_values("+cols+") SELECT "+cols+" FROM fp_reference_values_backup_v1","params":[]},
      {"sql":"INSERT OR REPLACE INTO fp_sync_guard(id,ok) SELECT 1,CASE WHEN (SELECT COUNT(*) FROM fp_reference_values)=(SELECT COUNT(*) FROM fp_reference_values_backup_v1) THEN 1 ELSE 0 END","params":[]}
    ]

def repair_allowed(db,prev):
    # One recovery of the explicitly audited pre-write failure with the legacy
    # key. No bypass of the normal 30-minute limiter after migration.
    if prev.get("result")!="falha" or prev.get("revision")!="pendente" or pk_columns(db)!=("item","unit","uf"):return False
    try:
        latest=json.loads(Path("docs/data/status-atualizacao.json").read_text(encoding="utf-8"))["latest"]
        failed=latest["fp"]
        return (latest.get("run_id")=="48793261421" and failed.get("state")=="falha" and failed.get("message")=="Chave item/unidade/UF duplicada no anexo" and datetime.fromisoformat(failed["checked_at"])>=datetime.fromisoformat(prev["checked_at"]) and (datetime.fromisoformat(failed["checked_at"])-datetime.fromisoformat(prev["checked_at"])).total_seconds()<120 and db.rows("SELECT COUNT(*) n FROM fp_reference_values")[0]["n"]==351)
    except (KeyError,ValueError,OSError,TypeError):return False

def execute():
    db=D1()
    db.query("CREATE TABLE IF NOT EXISTS fp_sync_checks(id INTEGER PRIMARY KEY AUTOINCREMENT,checked_at TEXT NOT NULL,revision TEXT NOT NULL,result TEXT NOT NULL,details TEXT DEFAULT '')")
    prev=db.rows("SELECT checked_at,result,revision FROM fp_sync_checks ORDER BY id DESC LIMIT 1")
    if prev:
        last=datetime.fromisoformat(prev[0]["checked_at"].replace("Z","+00:00"))
        if (datetime.now(timezone.utc)-last).total_seconds()<1800 and not repair_allowed(db,prev[0]):
            report("limitado",message="Intervalo minimo de 30 minutos; sem chamadas a fonte oficial");return
    start=utc()
    db.query("INSERT INTO fp_sync_checks(checked_at,revision,result,details) VALUES (?,?,?,?)",[start,"pendente","em_execucao","Coleta integral iniciada"])
    try:
        number,title,url=discover(download(INDEX,2000000))
        blob=download(url,6000000)
        effective,source=extract(blob,number)
        rev=str(number)+"-"+hashlib.sha256(blob).hexdigest()[:24]
        select="SELECT item,unit,indication,uf,cents,dataset_date,source_url FROM fp_reference_values"
        current=db.rows(select)
        matched,missing,newer=plan(source,current,effective)
        # Refuse ambiguous or removed rows; never delete or downgrade an existing revision.
        if newer or len(current)!=len(matched):
            raise RuntimeError("Base possui registros mais recentes ou sem correspondencia no anexo integral; nenhuma gravacao")
        if len(matched)+len(missing)!=len(source):raise RuntimeError("Mapeamento integral nao comprovado")
        changes=[r for r in matched if r["old"]!=r["new"]]
        writes=[r for r in matched if r["old"]!=r["new"] or r["old_date"]!=effective or r["old_url"]!=url or r["indication"]!=r["new_indication"]]
        db.query("CREATE TABLE IF NOT EXISTS fp_sync_history_v2(revision TEXT NOT NULL,item TEXT NOT NULL,unit TEXT NOT NULL,indication TEXT NOT NULL,uf TEXT NOT NULL,old_cents INTEGER NOT NULL,new_cents INTEGER NOT NULL,source_url TEXT NOT NULL,changed_at TEXT NOT NULL,PRIMARY KEY(revision,item,unit,indication,uf))")
        db.query("CREATE TABLE IF NOT EXISTS fp_sync_insert_history_v2(revision TEXT NOT NULL,item TEXT NOT NULL,unit TEXT NOT NULL,indication TEXT NOT NULL,uf TEXT NOT NULL,cents INTEGER NOT NULL,source_url TEXT NOT NULL,inserted_at TEXT NOT NULL,PRIMARY KEY(revision,item,unit,uf,indication))")
        db.query("CREATE TABLE IF NOT EXISTS fp_sync_guard(id INTEGER PRIMARY KEY CHECK(id=1),ok INTEGER NOT NULL CHECK(ok=1))")
        def js(x):return json.dumps(x,ensure_ascii=False,separators=(",",":"))
        migration=migration_ops(db)
        if writes or missing or migration:
            join="d.item=json_extract(j.value,'$.item') AND d.unit=json_extract(j.value,'$.unit') AND d.indication IS json_extract(j.value,'$.indication') AND d.uf=json_extract(j.value,'$.uf') AND d.cents=json_extract(j.value,'$.old') AND coalesce(d.dataset_date,'')=json_extract(j.value,'$.old_date') AND coalesce(d.source_url,'')=json_extract(j.value,'$.old_url')"
            missing_join="d.item=json_extract(j.value,'$.item') AND d.unit=json_extract(j.value,'$.unit') AND d.uf=json_extract(j.value,'$.uf') AND d.indication IS json_extract(j.value,'$.indication')"
            payload=js(writes); additions=js(missing)
            ops=[
              {"sql":"INSERT OR REPLACE INTO fp_sync_guard(id,ok) SELECT 1,CASE WHEN (SELECT COUNT(*) FROM fp_reference_values)=CAST(? AS INTEGER) AND (SELECT COUNT(*) FROM fp_reference_values d JOIN json_each(?) j ON "+join+")=CAST(? AS INTEGER) AND NOT EXISTS(SELECT 1 FROM fp_reference_values d JOIN json_each(?) j ON "+missing_join+") THEN 1 ELSE 0 END","params":[str(len(current)),js(matched),str(len(matched)),additions]},
              *migration,
              {"sql":"INSERT OR IGNORE INTO fp_sync_history_v2(revision,item,unit,indication,uf,old_cents,new_cents,source_url,changed_at) SELECT ?,d.item,d.unit,d.indication,d.uf,d.cents,json_extract(j.value,'$.new'),?,? FROM fp_reference_values d JOIN json_each(?) j ON "+join+" WHERE d.cents<>json_extract(j.value,'$.new')","params":[rev,url,start,payload]},
              {"sql":"UPDATE fp_reference_values AS d SET cents=json_extract(j.value,'$.new'),indication=json_extract(j.value,'$.new_indication'),dataset_date=?,source_url=?,loaded_at=? FROM json_each(?) j WHERE "+join,"params":[effective,url,start,payload]},
              {"sql":"INSERT INTO fp_reference_values(item,unit,indication,uf,cents,source_url,dataset_date,loaded_at) SELECT json_extract(value,'$.item'),json_extract(value,'$.unit'),json_extract(value,'$.indication'),json_extract(value,'$.uf'),json_extract(value,'$.cents'),?,?,? FROM json_each(?)","params":[url,effective,start,additions]},
              {"sql":"INSERT OR IGNORE INTO fp_sync_insert_history_v2(revision,item,unit,indication,uf,cents,source_url,inserted_at) SELECT ?,json_extract(value,'$.item'),json_extract(value,'$.unit'),json_extract(value,'$.indication'),json_extract(value,'$.uf'),json_extract(value,'$.cents'),?,? FROM json_each(?)","params":[rev,url,start,additions]}
            ]
            db.query(batch=ops)
        actual=db.rows(select)
        official={key(r):r for r in source}
        if len(actual)!=len(source) or len({key(r) for r in actual})!=len(source):
            raise RuntimeError("Contagem integral posterior no D1 divergente")
        for r in actual:
            expected=official.get(key(r))
            if not expected or int(r["cents"])!=expected["cents"] or norm(r["indication"])!=norm(expected["indication"]) or r["dataset_date"]!=effective or r["source_url"]!=url:
                raise RuntimeError("Valor, indicacao ou origem divergente apos gravacao")
        state="importado" if writes or missing or migration else "sem_mudanca"
        by_uf=coverage_by_uf(actual)
        db.query("UPDATE fp_sync_checks SET revision=?,result=?,details=? WHERE checked_at=? AND result='em_execucao'",[rev,state,f"{len(missing)} inseridos; {len(changes)} valores alterados; {len(actual)} verificados",start])
        report(state,revision=rev,document=title,source_url=url,effective=effective,source_records=len(source),source_items=len(source)//27,verified=len(actual),inserted=len(missing),updated=len(writes),changed=len(changes),unmatched=0,newer=0,coverage_complete=True,coverage_by_uf=by_uf,schema_migrated=bool(migration),previous_records=len(current),changes=changes[:150],dapagliflozina_sp=next((r["cents"] for r in actual if norm(r["item"])=="dapagliflozina10mg" and r["uf"]=="SP"),None),sinvastatina_sp=[{"item":r["item"],"cents":r["cents"]} for r in actual if norm(r["item"]).startswith("sinvastatina") and r["uf"]=="SP"])
    except Exception:
        try:db.query("UPDATE fp_sync_checks SET result='falha',details='Coleta ou validacao nao concluida; conferir logs' WHERE checked_at=? AND result='em_execucao'",[start])
        except Exception:pass
        raise
if __name__=="__main__":
    try:execute()
    except ConfigError as e:
        report("configuracao_pendente",message=str(e))
        raise SystemExit(1)
    except Exception as e:
        # Avoid printing credentials or HTTP bodies.
        report("falha",message=str(e)[:250] if isinstance(e,RuntimeError) else type(e).__name__)
        raise SystemExit(1)
