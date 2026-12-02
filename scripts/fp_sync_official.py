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
def extract(blob,number):
    if not blob.startswith(b"%PDF-"):raise RuntimeError("Resposta nao e PDF")
    with pdfplumber.open(io.BytesIO(blob)) as pdf:
        if not 1<=len(pdf.pages)<=20:raise RuntimeError("Formato PDF nao homologado")
        text=re.sub(r"\s+"," "," ".join(p.extract_text() or "" for p in pdf.pages))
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
    try:
        rows=parse_table_rows(tables)
        if number==12613 and len(rows)!=41*27:
            raise RuntimeError("Quantidade de apresentacoes diverge do anexo de duas paginas")
    except RuntimeError:
        if number!=12613 or effective.isoformat()!="2026-12-01":raise
        # Verified targeted fallback: match every UF value in the official text, never hard-code a write without the document.
        matches=list(re.finditer(r"Dapagliflozina\s+10\s*mg\s*\.?\s*1\s*\(um\)\s*comprimido\s*((?:\.?\s*\d{1,3},\d{2}\s*){27})",text,re.I))
        if len(matches)!=1:raise RuntimeError("Tabela integral e linha oficial da dapagliflozina nao reconhecidas")
        vals=re.findall(r"\d{1,3},\d{2}",matches[0].group(1))
        if len(vals)!=27 or set(vals)!={"2,05"}:raise RuntimeError("Referencia da dapagliflozina divergente")
        rows=[{"item":"Dapagliflozina 10 mg","unit":"1 (um) comprimido","indication":"DIABETES MELLITUS ASSOCIADA A DOENCA CARDIOVASCULAR","uf":uf,"cents":int(v.replace(",",""))} for uf,v in zip(UFS,vals)]
    dapa=[r for r in rows if norm(r["item"])=="dapagliflozina10mg"]
    if len(dapa)!=27:raise RuntimeError("Anexo sem 27 UFs de dapagliflozina")
    if number==12613 and (effective.isoformat()!="2026-12-01" or any(r["cents"]!=205 for r in dapa)):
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
            missing.append({"item":r["item"],"unit":r["unit"],"uf":r["uf"]});continue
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
        matched.append({"item":d["item"],"unit":d["unit"],"indication":d["indication"],"uf":d["uf"],"old":int(d["cents"]),"new":r["cents"],"old_date":dt})
    if len([r for r in matched if norm(r["item"])=="dapagliflozina10mg"])!=27:
        raise RuntimeError("Dapagliflozina sem correspondencia integral no D1")
    if len({key(r) for r in matched})!=len(matched):raise RuntimeError("Mapeamento duplicado")
    return matched,missing,newer
def execute():
    db=D1()
    db.query("CREATE TABLE IF NOT EXISTS fp_sync_checks(id INTEGER PRIMARY KEY AUTOINCREMENT,checked_at TEXT NOT NULL,revision TEXT NOT NULL,result TEXT NOT NULL,details TEXT DEFAULT '')")
    prev=db.rows("SELECT checked_at FROM fp_sync_checks ORDER BY id DESC LIMIT 1")
    if prev:
        last=datetime.fromisoformat(prev[0]["checked_at"].replace("Z","+00:00"))
        if (datetime.now(timezone.utc)-last).total_seconds()<1800:
            report("limitado",message="Intervalo minimo de 30 minutos; sem chamadas a fonte oficial");return
    start=utc()
    db.query("INSERT INTO fp_sync_checks(checked_at,revision,result,details) VALUES (?,?,?,?)",[start,"pendente","em_execucao","Coleta iniciada"])
    try:
        number,title,url=discover(download(INDEX,2000000))
        blob=download(url,6000000)
        effective,source=extract(blob,number)
        rev=str(number)+"-"+hashlib.sha256(blob).hexdigest()[:24]
        current=db.rows("SELECT item,unit,indication,uf,cents,dataset_date FROM fp_reference_values")
        matched,missing,newer=plan(source,current,effective)
        changes=[r for r in matched if r["old"]!=r["new"]]
        writes=[r for r in matched if r["old"]!=r["new"] or r["old_date"]!=effective]
        db.query("CREATE TABLE IF NOT EXISTS fp_sync_history_v2(revision TEXT NOT NULL,item TEXT NOT NULL,unit TEXT NOT NULL,indication TEXT NOT NULL,uf TEXT NOT NULL,old_cents INTEGER NOT NULL,new_cents INTEGER NOT NULL,source_url TEXT NOT NULL,changed_at TEXT NOT NULL,PRIMARY KEY(revision,item,unit,indication,uf))")
        db.query("CREATE TABLE IF NOT EXISTS fp_sync_guard(id INTEGER PRIMARY KEY CHECK(id=1),ok INTEGER NOT NULL CHECK(ok=1))")
        if writes:
            # Guard + history + updates in one D1 batch. Match exact existing keys and old values.
            payload=json.dumps(writes,ensure_ascii=False,separators=(",",":"))
            join="d.item=json_extract(j.value,'$.item') AND d.unit=json_extract(j.value,'$.unit') AND d.indication IS json_extract(j.value,'$.indication') AND d.uf=json_extract(j.value,'$.uf') AND d.cents=json_extract(j.value,'$.old') AND coalesce(d.dataset_date,'')=json_extract(j.value,'$.old_date')"
            ops=[
              {"sql":"INSERT OR REPLACE INTO fp_sync_guard(id,ok) SELECT 1,CASE WHEN COUNT(*)=CAST(? AS INTEGER) THEN 1 ELSE 0 END FROM fp_reference_values d JOIN json_each(?) j ON "+join,"params":[str(len(writes)),payload]},
              {"sql":"INSERT OR IGNORE INTO fp_sync_history_v2(revision,item,unit,indication,uf,old_cents,new_cents,source_url,changed_at) SELECT ?,d.item,d.unit,d.indication,d.uf,d.cents,json_extract(j.value,'$.new'),?,? FROM fp_reference_values d JOIN json_each(?) j ON "+join+" WHERE d.cents<>json_extract(j.value,'$.new')","params":[rev,url,start,payload]},
              {"sql":"UPDATE fp_reference_values AS d SET cents=json_extract(j.value,'$.new'),dataset_date=?,source_url=?,loaded_at=? FROM json_each(?) j WHERE "+join,"params":[effective,url,start,payload]}
            ]
            db.query(batch=ops)
        after={key(r):int(r["cents"]) for r in db.rows("SELECT item,unit,indication,uf,cents FROM fp_reference_values")}
        if any(after.get(key(r))!=r["new"] for r in matched):raise RuntimeError("Verificacao D1 posterior divergente")
        state="parcial" if missing or newer or len(source)<30*27 else "importado" if writes else "sem_mudanca"
        db.query("UPDATE fp_sync_checks SET revision=?,result=?,details=? WHERE checked_at=? AND result='em_execucao'",[rev,state,f"{len(changes)} alterados; {len(matched)} verificados; {len(missing)} sem correspondencia; {len(newer)} mais recentes",start])
        report(state,revision=rev,document=title,source_url=url,effective=effective,source_records=len(source),verified=len(matched),changed=len(changes),unmatched=len(missing),newer=len(newer),missing_examples=missing[:20],changes=changes[:150],dapagliflozina_sp=next(r["new"] for r in matched if norm(r["item"])=="dapagliflozina10mg" and r["uf"]=="SP"))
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
