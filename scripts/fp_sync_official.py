#!/usr/bin/env python3
"""Atualiza exclusivamente o valor oficial validado da dapagliflozina 10 mg."""
import os,io,re,hashlib,json
from urllib.parse import urlparse,urljoin
from datetime import datetime,timezone
import requests,pdfplumber
from bs4 import BeautifulSoup

INDEX="https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao"
PDF="https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao/portaria-gmms-no-12-613-de-30-de-novembro-2026.pdf"
UFS="AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
def download(url,size):
    s=requests.Session()
    for _ in range(4):
        p=urlparse(url)
        if p.scheme!="https" or p.hostname!="www.gov.br" or p.username or p.password or p.port:raise RuntimeError("URL externa bloqueada")
        r=s.get(url,timeout=(8,35),allow_redirects=False,stream=True,headers={"User-Agent":"CentralPBM/0.6.2 consulta oficial agendada"})
        if r.status_code in (301,302,303,307,308):
            url=urljoin(url,r.headers["Location"]);r.close();continue
        if r.status_code!=200:raise RuntimeError("Fonte oficial HTTP "+str(r.status_code))
        b=bytearray()
        for chunk in r.iter_content(65536):
            b.extend(chunk)
            if len(b)>size:raise RuntimeError("Resposta excedeu tamanho maximo")
        return bytes(b)
    raise RuntimeError("Redirecionamentos demais")
def verify(html,pdf_bytes):
    text=BeautifulSoup(html,"html.parser").get_text(" ",strip=True)
    # Nunca reafirmar uma revisão conhecida se o índice oficial publicar ato posterior.
    titles=[h.get_text(" ",strip=True) for h in BeautifulSoup(html,"html.parser").find_all(["h2","h3","a"])]
    numbers=[]
    for title in titles:
        match=re.search(r"Portaria\s+GM\s*/\s*MS\s+N[º°o.]*\s*(\d{1,3}(?:\.\d{3})+|\d+)",title,re.I)
        if match:numbers.append(int(match.group(1).replace(".","")))
    if 12613 not in numbers:raise RuntimeError("Portaria nao aparece no indice oficial em formato reconhecido")
    if any(n>12613 for n in numbers):raise RuntimeError("Nova portaria detectada; revisao automatica ainda nao homologada. Dados preservados.")
    if not pdf_bytes.startswith(b"%PDF-"):raise RuntimeError("Fonte nao e PDF")
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        if len(pdf.pages)<1 or len(pdf.pages)>4:raise RuntimeError("Formato oficial desconhecido")
        t=re.sub(r"\s+"," "," ".join(p.extract_text() or "" for p in pdf.pages))
    if not re.search(r"PORTARIA\s+GM/MS\s+N[º°o]*\s*12[.]?613",t,re.I):raise RuntimeError("Portaria nao confirmada")
    if not re.search(r"1[ºo]?\s*de\s*dezembro\s*de\s*2026",t,re.I):raise RuntimeError("Vigencia nao confirmada")
    found=list(re.finditer(r"Dapagliflozina\s+10\s*mg\s*\.?\s*1\s*\(um\)\s*comprimido\s*((?:\.?\s*\d{1,3},\d{2}\s*){27})",t,re.I))
    if len(found)!=1:raise RuntimeError("Linha com 27 UFs nao encontrada")
    vals=re.findall(r"\d{1,3},\d{2}",found[0].group(1))
    if len(vals)!=27 or set(vals)!={"2,05"}:raise RuntimeError("Tabela nao confirmou R$ 2,05 nas 27 UFs")
    return hashlib.sha256(pdf_bytes).hexdigest()
class D1:
    def __init__(self):
        acc=os.environ["CLOUDFLARE_ACCOUNT_ID"];database=os.environ["CLOUDFLARE_D1_DATABASE_ID"]
        if not re.fullmatch("[a-fA-F0-9]{32}",acc) or not re.fullmatch("[a-fA-F0-9-]{36}",database):raise RuntimeError("IDs D1 incorretos")
        self.url="https://api.cloudflare.com/client/v4/accounts/"+acc+"/d1/database/"+database+"/query"
        self.headers={"Authorization":"Bearer "+os.environ["CLOUDFLARE_FP_D1_TOKEN"],"Content-Type":"application/json"}
    def query(self,sql=None,params=None,batch=None):
        data={"batch":batch} if batch is not None else {"sql":sql,"params":[str(x) for x in (params or [])]}
        r=requests.post(self.url,headers=self.headers,json=data,timeout=(8,35))
        if r.status_code!=200:raise RuntimeError("D1 HTTP "+str(r.status_code))
        j=r.json();v=j.get("result") or []
        if not j.get("success") or any(x.get("success") is False for x in v):raise RuntimeError("D1 rejeitou a consulta")
        return v
    def rows(self,sql):
        r=self.query(sql)
        return r[0].get("results",[]) if r else []
def main():
    db=D1()
    db.query("CREATE TABLE IF NOT EXISTS fp_sync_checks(id INTEGER PRIMARY KEY AUTOINCREMENT,checked_at TEXT NOT NULL,revision TEXT NOT NULL,result TEXT NOT NULL,details TEXT DEFAULT '')")
    prev=db.rows("SELECT checked_at FROM fp_sync_checks ORDER BY id DESC LIMIT 1")
    if prev:
        try:
            last=datetime.fromisoformat(prev[0]["checked_at"].replace("Z","+00:00"))
            if (datetime.now(timezone.utc)-last).total_seconds()<1800:
                print("RESULTADO: limite de 30 minutos, nenhuma nova chamada externa");return
        except (ValueError,TypeError):raise RuntimeError("Data de auditoria invalida; coleta bloqueada")
    # Registrar ANTES de consultar o Ministério: inclusive falhas e cancelamentos respeitam o intervalo.
    start=datetime.now(timezone.utc).isoformat()
    db.query("INSERT INTO fp_sync_checks(checked_at,revision,result,details) VALUES (?,?,?,?)",[start,"pendente","em_execucao","Coleta iniciada"])
    try:
        sha=verify(download(INDEX,1200000),download(PDF,2500000))
        import_verified(db,sha,start)
    except Exception:
        try:db.query("UPDATE fp_sync_checks SET result='falha',details='Coleta ou validacao nao concluida; conferir logs' WHERE checked_at=? AND result='em_execucao'",[start])
        except Exception:pass
        raise
def import_verified(db,sha,start):
    rev="12613-"+sha[:24]
    db.query("CREATE TABLE IF NOT EXISTS fp_sync_history(revision TEXT NOT NULL,item TEXT NOT NULL,unit TEXT NOT NULL,uf TEXT NOT NULL,old_cents INTEGER NOT NULL,new_cents INTEGER NOT NULL,source_url TEXT NOT NULL,changed_at TEXT NOT NULL,PRIMARY KEY(revision,item,unit,uf))")
    rows=db.rows("SELECT item,unit,uf,cents,dataset_date FROM fp_reference_values WHERE lower(item) LIKE '%dapagliflozina%'")
    if len(rows)!=27 or {x["uf"] for x in rows}!=set(UFS):raise RuntimeError("D1 nao possui 27 UFs unicas de dapagliflozina")
    if len({(x["item"],x["unit"]) for x in rows})!=1 or any(int(x["cents"]) not in (205,257) or not re.fullmatch(r"\s*dapagliflozina\s+10\s*mg\s*",str(x["item"]),re.I) or not re.fullmatch(r"\s*1\s*(?:\(um\)\s*)?comprimido\s*",str(x["unit"]),re.I) for x in rows):raise RuntimeError("Valores ou apresentacao inesperados")
    if any((x.get("dataset_date") or "")>"2026-12-01" for x in rows):raise RuntimeError("Registro mais recente encontrado, abortando")
    now=datetime.now(timezone.utc).isoformat();ops=[];count=0
    for x in rows:
        if int(x["cents"])==205:continue
        count+=1
        ops.extend([
         {"sql":"INSERT OR IGNORE INTO fp_sync_history(revision,item,unit,uf,old_cents,new_cents,source_url,changed_at) VALUES (?,?,?,?,?,?,?,?)","params":[rev,x["item"],x["unit"],x["uf"],"257","205",PDF,now]},
         {"sql":"UPDATE fp_reference_values SET cents=205,source_url=?,dataset_date=?,loaded_at=? WHERE item=? AND unit=? AND uf=? AND cents=257","params":[PDF,"2026-12-01",now,x["item"],x["unit"],x["uf"]]}
        ])
    state="importado" if count else "sem_mudanca"
    if ops:db.query(batch=ops)
    res=db.rows("SELECT COUNT(*) AS n,MIN(cents) AS lo,MAX(cents) AS hi FROM fp_reference_values WHERE lower(item) LIKE '%dapagliflozina%'")[0]
    if int(res["n"])!=27 or int(res["lo"])!=205 or int(res["hi"])!=205:raise RuntimeError("Conferencia posterior falhou")
    db.query("UPDATE fp_sync_checks SET revision=?,result=?,details=? WHERE checked_at=? AND result='em_execucao'",[rev,state,str(count)+" UFs atualizadas; 27 conferidas",start])
    print("RESULTADO",json.dumps({"estado":state,"revisao":rev,"ufs_alteradas":count,"valor_centavos":205},ensure_ascii=False))
if __name__=="__main__":
    try:main()
    except Exception as e:
        print("ATUALIZACAO BLOQUEADA:",str(e));raise SystemExit(1)
