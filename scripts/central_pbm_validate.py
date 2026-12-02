#!/usr/bin/env python3
"""One bounded run validates public catalog reads and optionally imports reviewed PBM data."""
import os, re, json
from datetime import datetime,timezone
from pathlib import Path
import requests

DEFAULT="https://central-pbm-api.brunoteixeiraps9773.workers.dev"
def main():
    results={}
    base=(os.getenv("PBM_API_URL") or DEFAULT).rstrip("/")
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+\.workers\.dev",base):raise RuntimeError("URL da API invalida")
    def call(path,method="GET",token=None):
        headers={"Accept":"application/json","User-Agent":"CentralPBM/0.7.0 auditoria"}
        if token:headers["X-PBM-Sync-Token"]=token
        try:
            with requests.request(method,base+path,headers=headers,timeout=(5,15),allow_redirects=False,stream=True) as r:
                if r.status_code!=200:return {"state":"falha","http":r.status_code},None
                chunks=bytearray()
                for chunk in r.iter_content(65536):
                    chunks.extend(chunk)
                    if len(chunks)>2000000:return {"state":"falha","reason":"resposta excedeu limite"},None
                data=json.loads(chunks)
                if not isinstance(data,dict):return {"state":"falha","reason":"formato inesperado"},None
                return {"state":"disponivel","http":200},data
        except Exception as e:return {"state":"falha","reason":type(e).__name__},None
    try: fp=json.loads(Path("fp-report.json").read_text())
    except Exception:fp={"state":"nao_executado","message":"Verificar configuracao e testes"}
    reviewed=json.loads(Path("dados/pbm_aprovados.json").read_text())
    if not reviewed.get("items") and not reviewed.get("programs"):
        results["pbm_import"]={"state":"sem_dados_aprovados","message":"Nenhum cadastro revisado para importar; nao comprova atualizacao comercial"}
    elif os.getenv("RUN_EVENT")!="workflow_dispatch":
        results["pbm_import"]={"state":"somente_manual","message":"Importacao PBM aprovada exige acionamento autenticado"}
    elif not os.getenv("PBM_SYNC_TOKEN"):
        results["pbm_import"]={"state":"bloqueado","message":"Token de sincronizacao PBM ausente"}
    else:
        s,data=call("/api/admin/sync-approved","POST",os.environ["PBM_SYNC_TOKEN"])
        results["pbm_import"]={**s,"state":"importado" if data and data.get("ok") is True else "falha"}
    results["health"],health=call("/api/health")
    if health is not None and not (health.get("db")=="vinculado" and health.get("schema")=="ok"):
        results["health"]["state"]="falha"
    for name,path in [("programas","/api/programs?size=1"),("medicamentos_pbm","/api/medicines?size=1"),("cadastros","/api/registrations?size=1"),("catalogo_geral","/api/general?size=1"),("fp_ean","/api/fp?size=1"),("monitor","/api/monitor")]:
        s,data=call(path)
        if data is not None:
            if not isinstance(data.get("items"),list):s["state"]="falha"
            else:s["total"]=data.get("total",len(data["items"]))
        results[name]=s
    s,data=call("/api/fp-values?q=dapagliflozina&uf=SP&page=1&size=10")
    row=next((x for x in (data or {}).get("items",[]) if x.get("uf")=="SP" and "dapagliflozina" in str(x.get("item","")).lower()),None)
    if row:
        s["cents"]=row.get("cents");s["dataset_date"]=row.get("dataset_date")
        expected=fp.get("dapagliflozina_sp")
        s["state"]="confirmado" if expected is not None and row.get("cents")==expected else "nao_confirmado"
    elif s["state"]=="disponivel":s["state"]="nao_confirmado"
    results["fp_api"]=s
    complete=os.getenv("TEST_RESULT")=="success" and fp.get("state") in ("importado","sem_mudanca") and all(x.get("state") in ("disponivel","confirmado","importado","sem_dados_aprovados","somente_manual") for x in results.values())
    result={"run_id":os.getenv("GITHUB_RUN_ID","local"),"checked_at":datetime.now(timezone.utc).isoformat(),"state":"validado_escopo" if complete else "pendencias","tests":os.getenv("TEST_RESULT"),"fp":fp,"checks":results}
    Path("central-pbm-report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({**result,"fp":{k:v for k,v in fp.items() if k!="changes"}},ensure_ascii=False,indent=2))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
            f.write("# Auditoria Central PBM\n\n**Resultado:** "+result["state"]+"\n\nFP: "+str(fp.get("state"))+"\n\n| Etapa | Resultado |\n|---|---|\n")
            for k,v in results.items():f.write("| "+k+" | "+str(v.get("state"))+" |\n")
    return 0 if complete else 1
if __name__=="__main__":raise SystemExit(main())
