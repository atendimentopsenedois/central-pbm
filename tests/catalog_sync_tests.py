import unittest,io
from openpyxl import Workbook
from catalog_sync import cmed_link,parse_cmed,diffu_offers,gtins,catalog_key,prior_repair_snapshot,MODULES

class CatalogTests(unittest.TestCase):
    def test_official_link(self):
        dt,url=cmed_link(b'<a href="/anvisa/pt-br/assuntos/medicamentos/cmed/precos/arquivos/lista_pmc_20261109_111901662.xlsx/@@download/file">PMC - xls</a>')
        self.assertEqual(dt,"2026-11-09");self.assertTrue(url.endswith("/@@download/file"))
    def test_bad_link(self):
        with self.assertRaises(RuntimeError):cmed_link(b'<a href="https://example.com/lista_pmc_20261109_111901662.xlsx">PMC - xls</a>')
    def test_cmed_full(self):
        wb=Workbook();w=wb.active
        w.append(["SUBSTÂNCIA","LABORATÓRIO","CÓDIGO GGREM","REGISTRO","EAN 1","EAN 2","EAN 3","PRODUTO","APRESENTAÇÃO"])
        for i in range(1000):w.append(["A","LAB",str(100000+i),"123456789","7891234567890","","","MED"+str(i),"10 MG 20 COMP"])
        b=io.BytesIO();wb.save(b)
        r=parse_cmed(b.getvalue(),"2026-11-09","https://www.gov.br/anvisa")
        self.assertEqual(len(r),1000);self.assertEqual(r["100000:7891234567890"]["manufacturer"],"LAB")
    def test_diffu_offer(self):
        x='<html>Programa DIFFUCARE Autorizador epharma Detalhe: 6mg c/30 caps EAN: 7898096577697 CONDIÇÃO PACIENTE: 30% DE DESCONTO NA COMPRA DE UMA CAIXA</html>'.encode()
        self.assertEqual(diffu_offers(x)["7898096577697"]["discount"],"30% para 1 caixa")
    def test_incomplete_offer(self):
        with self.assertRaises(RuntimeError):diffu_offers(b"Programa DIFFUCARE Autorizador epharma")
    def test_catalog_key_matches_worker(self):
        class Fake:
            def query(self,sql,params=None):return [{"results":[]}]
        self.assertEqual(catalog_key(Fake()),"cmed")
    def test_repair_guard(self):
        p={"id":"7-1","state":"pendencias"}
        modules={m:{"state":"parcial"} for m in MODULES}
        modules["geral"]={"state":"falha","note":"API /api/general nao reconheceu a fonte CMED: cmed_anvisa","api":{"total":0}}
        audit={"run_id":"7","attempt":"1","modules":modules}
        self.assertEqual(prior_repair_snapshot(p,audit),modules)
        self.assertIsNone(prior_repair_snapshot({"id":"8-1","state":"pendencias"},audit))
        modules["geral"]["api"]["total"]=1
        self.assertIsNone(prior_repair_snapshot(p,audit))
    def test_gtin(self):
        self.assertEqual(gtins("7898096577697"),["7898096577697"])
if __name__=="__main__":unittest.main()
