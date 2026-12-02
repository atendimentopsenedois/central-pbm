#!/usr/bin/env python3
"""Conector conservador PFPB: valida publicação oficial e atualiza dapagliflozina 10mg no D1.
A versão inicial não importa outras apresentações automaticamente.
"""
import os, re, sys, time, json, hashlib
from datetime import datetime, timezone
from io import BytesIO
from urllib.parse import urlparse
import requests
import pdfplumber

OFFICIAL = "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao/portaria-gmms-no-12-613-de-30-de-novembro-2026.pdf/view"
PDF = OFFICIAL.replace("/view","/@@download/file")
UFS = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
UA = "CentralPBM-FarmaciaPopular/0.6.1 (validacao documental; 2x dia)"
def fetch_official():
    s=requests.Session()
    url=PDF
    for _ in range(4):
        u=urlparse(url)
        if (u.scheme != "https" or u.hostname not in {"www.gov.br","gov.br"} or u.username or u.password):
            raise RuntimeError("Redirecionamento para domínio não oficial bloqueado")
        r=s.get(url,timeout=(8,30),headers={"User-Agent":UA},allow_redirects=False,stream=True)
        if r.status_code in (301,302,303,307,308):
            from urllib.parse import urljoin
            url=urljoin(url,r.headers["Location"]);r.close();continue
        if r.status_code!=200:raise RuntimeError(f"Documento oficial HTTP {r.status_code}")
        chunks=[];length=0
        for x in r.iter_content(65536):
            if not x:continue
            length+=len(x)
            if length>5_000_000:raise RuntimeError("Documento excedeu 5MB")
            chunks.append(x)
        b=b"".join(chunks)
        if not b.startswith(b"%PDF-"):raise RuntimeError("Resposta oficial não é PDF")
        return b
    raise RuntimeError("Redirecionamentos em excesso")
def validate_pdf(blob):
    with pdfplumber.open(BytesIO(blob)) as pdf:
        if not 1<=len(pdf.pages)<=40:raise RuntimeError("PDF inesperado")
        text="\n".join((p.extract_text() or "") for p in pdf.pages)
    ascii_text=text.lower().translate(str.maketrans("áàâãéêíóôõúç","aaaaeeiooouc"))
    flat=re.sub(r"\s+"," ",ascii_text)
    if not all(z in flat for z in ("12.613","dapagliflozina","anexo","2026")):
        raise RuntimeError("Marcadores da portaria não identificados no PDF")
    if "2,05" not in flat or "dezembro" not in flat:
        raise RuntimeError("Preço e vigência ainda não verificáveis")
    # Esta rotina é restrita ao caso oficialmente conferido da dapagliflozina 10 mg.
    # Não extrair outros valores por aproximação; uma tabela futura exigirá adaptador validado.
    matching=[re.sub(r"\s+"," ",s.strip()) for s in text.splitlines() if "dapagliflozina" in s.lower()]
    if not matching:raise RuntimeError("Linha da dapagliflozina ausente")
    if not any("2,05" in x and re.search(r"10\s*mg",x,re.I) for x in matching):
        # PDF pode separar a linha em células; sem estrutura segura não atualizar.
        raise RuntimeError("Valor R$ 2,05 não pôde ser associado diretamente à dapagliflozina 10 mg")
    return hashlib.sha256(blob).hexdigest()
def d1(sql, params=None):
    token=os.environ.get("CLOUDFLARE_FP_D1_TOKEN","")
    account=os.environ.get("CLOUDFLARE_ACCOUNT_ID","")
    database=os.environ.get("CLOUDFLARE_D1_DATABASE_ID","")
    if not token or not re.fullmatch(r"[0-9a-fA-F]{32}",account) or not re.fullmatch(r"[0-9a-fA-F-]{36}",database):
        raise RuntimeError("Secrets/variables D1 ausentes ou inválidos")
    url=f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query"
    r=requests.post(url,headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"},
      json={"sql":sql,"params":[str(v) for v in (params or [])]},timeout=(8,30))
    if r.status_code!=200:raise RuntimeError(f"D1 HTTP {r.status_code}: {r.text[:200]}")
    v=r.json()
    if not v.get("success") or not v.get("result") or any(not x.get("success") for x in v["result"]):
        raise RuntimeError("Falha ao executar operação no D1")
    return v["result"][0].get("results",[])
def execute():
    # Conservador: uma publicação oficial fixa. Não atualizar portarias futuras automaticamente sem validação.
    sha=validate_pdf(fetch_official())
    print("Documento oficial validado; SHA256:",sha)
    now=datetime.now(timezone.utc).isoformat()
    d1("CREATE TABLE IF NOT EXISTS fp_auto_checks (id INTEGER PRIMARY KEY AUTOINCREMENT, checked_at TEXT NOT NULL, revision TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')")
    d1("CREATE TABLE IF NOT EXISTS fp_auto_history (id INTEGER PRIMARY KEY AUTOINCREMENT, revision TEXT NOT NULL, item TEXT NOT NULL, unit TEXT NOT NULL, uf TEXT NOT NULL, old_cents INTEGER, new_cents INTEGER NOT NULL, source_url TEXT NOT NULL, changed_at TEXT NOT NULL, UNIQUE(revision,item,unit,uf))")
    rows=d1("SELECT item,unit,uf,cents,dataset_date FROM fp_reference_values WHERE lower(item) LIKE '%dapagliflozina%'")
    if len(rows)!=27 or set(x["uf"] for x in rows)!=set(UFS):
        raise RuntimeError("D1 sem exatamente 27 UFs para dapagliflozina: edição bloqueada")
    if any("10 mg" not in x["item"].lower() for x in rows):
        raise RuntimeError("Apresentação diverge da portaria: atualização bloqueada")
    if any(x["cents"] not in (257,205) for x in rows):
        raise RuntimeError("Valor inesperado: atualização bloqueada")
    if any(str(x.get("dataset_date") or "") > "2026-12-01" and str(x.get("dataset_date"))[:4].isdigit() for x in rows):
        raise RuntimeError("Registro mais recente no banco: atualização bloqueada")
    if all(x["cents"]==205 for x in rows):
        d1("INSERT INTO fp_auto_checks(checked_at,revision,status,note) VALUES (?,?,?,?)",
           [now,"12613-2026","sem_alteracao","27 UFs já possuem 205 centavos"])
        print("RESULTADO sem_alteracao: 27 UFs a R$ 2,05");return
    if any(x["cents"]==205 for x in rows):
        raise RuntimeError("Base parcialmente atualizada; requer auditoria antes da atualização")
    # Guarda valores anteriores e aplica em lote atômico com uma query parametrizada.
    # A API D1 aceita múltiplas instruções na mesma requisição, com parâmetros individuais?
    # Para preservar transacionalidade usamos uma única instrução UPDATE ... RETURNING.
    updated=d1("""UPDATE fp_reference_values SET cents=?,dataset_date=?,source_url=?,loaded_at=?
        WHERE lower(item) LIKE '%dapagliflozina%' AND cents=? AND uf IN ("""+",".join("'"+uf+"'" for uf in UFS)+""")
        RETURNING item,unit,uf,cents""",[205,"2026-12-01",OFFICIAL,now,257])
    if len(updated)!=27:raise RuntimeError("Contagem inesperada após UPDATE: reavaliar dados imediatamente")
    # Auditoria pós-update é best effort. Não expor token nos logs.
    for row in rows:
        d1("""INSERT OR IGNORE INTO fp_auto_history(revision,item,unit,uf,old_cents,new_cents,source_url,changed_at)
            VALUES (?,?,?,?,?,?,?,?)""",["12613-2026",row["item"],row["unit"],row["uf"],257,205,OFFICIAL,now])
    d1("INSERT INTO fp_auto_checks(checked_at,revision,status,note) VALUES (?,?,?,?)",
       [now,"12613-2026","importado","27 valores alterados de 257 para 205"])
    print("RESULTADO importado: 27 UFs a R$ 2,05; portaria 12.613/2026")
if __name__=="__main__":
    try: execute()
    except Exception as e: print("ATUALIZACAO NAO CONCLUIDA:",str(e),file=sys.stderr);sys.exit(1)
