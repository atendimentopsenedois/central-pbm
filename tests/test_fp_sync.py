import unittest
from scripts.fp_sync_official import discover,parse_table_rows,plan,UFS

def fixture():
    rows=[["DIABETES","",*UFS]]
    rows += [[f"Medicamento {i}","1 (um) comprimido",*["0,20"]*27] for i in range(29)]
    rows += [["Dapagliflozina 10 mg","1 (um) comprimido",*["2,05"]*27]]
    return [rows]

class FPTests(unittest.TestCase):
    def test_discovery(self):
        n,_,u=discover(b'<h2><a href="portaria.pdf/view">Portaria GM/MS N 12.613</a></h2>')
        self.assertEqual(n,12613);self.assertTrue(u.endswith("portaria.pdf"))
    def test_table(self):
        rows=parse_table_rows(fixture());self.assertEqual(len(rows),810)
        self.assertEqual(rows[-1]["uf"],"TO");self.assertEqual(rows[-1]["cents"],205)
    def test_incomplete(self):
        tables=fixture();tables[0][-1][-1]=""
        with self.assertRaises(RuntimeError):parse_table_rows(tables)
    def test_plan(self):
        rows=parse_table_rows(fixture())
        current=[{**r,"dataset_date":"2025-01-01","cents":257 if r["item"].startswith("Dapagliflozina") else r["cents"]} for r in rows]
        found,missing,newer=plan(rows,current,"2026-12-01")
        self.assertEqual(len(found),810);self.assertFalse(missing);self.assertFalse(newer)
        self.assertEqual(sum(r["old"]!=r["new"] for r in found),27)
    def test_preserve_newer(self):
        rows=parse_table_rows(fixture());current=[{**r,"dataset_date":"2025-01-01"} for r in rows]
        current[0]["dataset_date"]="2026-12-03"
        _,_,newer=plan(rows,current,"2026-12-01");self.assertEqual(len(newer),1)
if __name__=="__main__":unittest.main()
