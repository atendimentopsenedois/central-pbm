#!/usr/bin/env python3
"""One bounded run validates public catalog reads and optionally imports reviewed PBM data."""
import os, re, json
from datetime import datetime,timezone
from pathlib import Path
import requests
from fp_sync_official import UFS,coverage_digest,norm
from concurrent.futures import ThreadPoolExecutor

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
    # Validate every published row, not just one sample product.
    expected=fp.get("coverage_by_uf") or {}
    def verify_uf(uf):
        meta=expected.get(uf) or {}
        n=meta.get("count")
        if not isinstance(n,int) or not 1<=n<=200:return uf,False,[],0
        values=[]
        for page in range(1,(n+99)//100+1):
            status,data=call(f"/api/fp-values?uf={uf}&page={page}&size=100")
            if status.get("state")!="disponivel" or not data or data.get("total")!=n or not isinstance(data.get("items"),list):return uf,False,[],0
            values.extend(data["items"])
        try:ok=len(values)==n and all(x.get("uf")==uf for x in values) and coverage_digest(values)==meta.get("sha256")
        except (KeyError,ValueError,TypeError):ok=False
        return uf,ok,values,len(values)
    verified=[]
    if fp.get("coverage_complete") is True and set(expected)==set(UFS):
        with ThreadPoolExecutor(max_workers=3) as pool:verified=list(pool.map(verify_uf,UFS))
    valid_ufs=[uf for uf,ok,_,_ in verified if ok]
    sp=next((rows for uf,ok,rows,_ in verified if uf=="SP" and ok),[])
    dapa=next((x for x in sp if norm(x.get("item"))=="dapagliflozina10mg"),{})
    search_status,search=call("/api/fp-values?q=sinvastatina&uf=SP&page=1&size=100")
    expected_sin={norm(x["item"]):x["cents"] for x in fp.get("sinvastatina_sp",[])}
    actual_sin={norm(x.get("item")):x.get("cents") for x in (search or {}).get("items",[])}
    sin_ok=search_status.get("state")=="disponivel" and bool(expected_sin) and actual_sin==expected_sin and (search or {}).get("total")==len(expected_sin)
    full=len(valid_ufs)==27 and sum(n for _,ok,_,n in verified if ok)==fp.get("source_records") and sin_ok
    results["fp_api"]={"state":"confirmado" if full else "nao_confirmado","coverage_verified":full,"verified_ufs":len(valid_ufs),"verified_records":sum(n for _,ok,_,n in verified if ok),"expected_records":fp.get("source_records"),"missing_ufs":[x for x in UFS if x not in valid_ufs],"cents":dapa.get("cents"),"dataset_date":dapa.get("dataset_date"),"sinvastatina_search":sin_ok,"sinvastatina_sp":actual_sin}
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
