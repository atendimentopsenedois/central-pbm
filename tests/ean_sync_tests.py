import unittest
from ean_sync import valid_gtin,official_fp_links,oral_signature,unique_identity,cmed_match,enrich,blank_item,lab,desc,fp_rows

class EANTests(unittest.TestCase):
    def test_gtin_preserves_zero(self):
        self.assertTrue(valid_gtin("0070341646151"))
        self.assertFalse(valid_gtin("7898096577698"))
    def test_latest_fp_link(self):
        h=b'<a href="/saude/pt-br/composicao/sectics/farmacia-popular/codigos-de-barras/2026/lista-de-medicamentos-ean-junho-2026.pdf/view">Junho</a><a href="/saude/pt-br/composicao/sectics/farmacia-popular/codigos-de-barras/2026/lista-de-medicamentos-ean-outubro-2026.pdf/view">Outubro</a>'
        a=official_fp_links(h,2026)["medicamentos"];self.assertEqual(a[0],(2026,10));self.assertTrue(a[1].endswith(".pdf/@@download/file"))
    def test_oral(self):
        self.assertEqual(oral_signature("160 MG 28 CP"),oral_signature("160 MG COM REV CT BL AL PLAS INC X 28",True))
        self.assertNotEqual(oral_signature("2,5 MG 30 CP"),oral_signature("25 MG COM CT BL X 30",True))
        self.assertIsNone(oral_signature("5 MG COM SUBL CT FR X 30",True))
    def test_ambiguous_no_ean(self):
        c=blank_item("a",name="DIOVAN",presentation="160 MG COM REV CT BL X 28",manufacturer="NOVARTIS BIOCIENCIAS S.A.",ean="7898096577697",registration="1",ggrem="1")
        r=blank_item("x",name="DIOVAN 160 MG 28 CP",manufacturer="Novartis")
        self.assertEqual(cmed_match(r,{lab(c["manufacturer"]):[c]})["ean"],c["ean"])
        self.assertIsNone(cmed_match(r,{lab(c["manufacturer"]):[c,{**c,"ean":"7898096577024"}]}))
        self.assertIsNone(cmed_match({**r,"name":"DIOVAN 160 MG 60 CP"},{lab(c["manufacturer"]):[c]}))
    def test_fp_keeps_invalid_published(self):
        items,stats=fp_rows({"medicamentos":([("MED","IND","7898096577698")],"2026-10-16","https://www.gov.br")},{})
        self.assertEqual(items[0]["ean"],"7898096577698");self.assertEqual(stats["medicamentos"]["invalid_gtin"],1)
if __name__=="__main__":unittest.main()
