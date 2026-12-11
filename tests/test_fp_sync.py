import unittest
import sqlite3
from unittest.mock import patch
from scripts.fp_sync_official import discover,parse_table_rows,plan,UFS,credentials,ConfigError,complete_annex,coverage_digest,text_vectors,migration_ops,pk_columns

def fixture():
    rows=[["DIABETES","",*UFS]]
    rows += [[f"Medicamento {i}","1 (um) comprimido",*["0,20"]*27] for i in range(29)]
    rows += [["Dapagliflozina 10 mg","1 (um) comprimido",*["2,05"]*27]]
    return [rows]

class FPTests(unittest.TestCase):
    def test_discovery(self):
        n,_,u=discover(b'<h2><a href="portaria.pdf/view">Portaria GM/MS N 12.613</a></h2>')
        self.assertEqual(n,12613);self.assertTrue(u.endswith("portaria.pdf/@@download/file"))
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
    def test_legacy_date(self):
        rows=parse_table_rows(fixture())
        current=[{**r,"dataset_date":"AMOSTRA - 13 itens do Anexo II da Portaria 12.091/2026"} for r in rows]
        matched,missing,newer=plan(rows,current,"2026-12-01")
        self.assertEqual(len(matched),810)
        self.assertFalse(missing or newer)
        self.assertTrue(matched[0]["old_date"].startswith("AMOSTRA"))
    def test_insert_missing(self):
        source=parse_table_rows(fixture())
        found,missing,newer=plan(source,source[:27],"2026-12-01")
        self.assertEqual(len(found),27)
        self.assertEqual(len(missing),783)
        self.assertTrue(all("cents" in x and "indication" in x for x in missing))
        self.assertFalse(newer)
    def test_independent_vectors(self):
        vals=["0,20"]*27
        line=".Atenolol 25 mg .1 (um) comprimido "+" ".join("."+x for x in vals)
        self.assertEqual(text_vectors(line),[(20,)*27])
    def test_incomplete_vector(self):
        tables=fixture()
        raw="\n".join(".1 (um) comprimido "+" ".join("."+v for v in r[2:]) for r in tables[0][1:])
        self.assertEqual(len(complete_annex(tables,raw,12614)),810)
        with self.assertRaises(RuntimeError):complete_annex(tables,raw+"\n.1 (um) comprimido "+" .0,30"*27,12614)
    def test_digest_detects_value(self):
        row={"item":"Sinvastatina 10 mg","unit":"1 (um) comprimido","indication":"Dislipidemia","uf":"SP","cents":17,"dataset_date":"2026-12-01","source_url":"https://www.gov.br"}
        self.assertNotEqual(coverage_digest([row]),coverage_digest([{**row,"cents":18}]))
    def test_same_item_distinct_indications(self):
        source=[{"item":"Dipropionato de beclometasona 50 mcg","unit":"1 (uma) dose","indication":ind,"uf":uf,"cents":c} for ind,c in [("Asma",16),("Rinite",17)] for uf in UFS]
        found,missing,newer=plan(source,[], "2026-12-01")
        self.assertEqual(len(missing),54)
        self.assertFalse(found or newer)
        found,missing,newer=plan(source,source,"2026-12-01")
        self.assertEqual(len(found),54)
        self.assertFalse(missing or newer)
    def test_migration_preserves_old_and_accepts_distinct_indications(self):
        conn=sqlite3.connect(":memory:")
        conn.row_factory=sqlite3.Row
        class Local:
            def rows(self,sql):return [dict(r) for r in conn.execute(sql).fetchall()]
        db=Local()
        conn.execute("CREATE TABLE fp_reference_values(item TEXT NOT NULL,indication TEXT DEFAULT '',unit TEXT NOT NULL,uf TEXT NOT NULL,cents INTEGER NOT NULL,source_url TEXT NOT NULL,dataset_date TEXT DEFAULT '',loaded_at TEXT DEFAULT '',PRIMARY KEY(item,unit,uf))")
        conn.execute("CREATE TABLE fp_sync_guard(id INTEGER PRIMARY KEY CHECK(id=1),ok INTEGER NOT NULL CHECK(ok=1))")
        conn.execute("INSERT INTO fp_reference_values VALUES('med','Asma','dose','SP',16,'official','2026-12-01','now')")
        ops=migration_ops(db)
        with conn:
            for op in ops:conn.execute(op["sql"],op["params"])
        self.assertEqual(pk_columns(db),("item","unit","uf","indication"))
        self.assertEqual(db.rows("SELECT * FROM fp_reference_values"),db.rows("SELECT * FROM fp_reference_values_backup_v1"))
        conn.execute("INSERT INTO fp_reference_values VALUES('med','Rinite','dose','SP',17,'official','2026-12-01','now')")
        self.assertEqual(len(db.rows("SELECT * FROM fp_reference_values")),2)
        self.assertEqual(migration_ops(db),[])
    def test_missing_config(self):
        with patch.dict("os.environ",{},clear=True):
            with self.assertRaisesRegex(ConfigError,"CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_FP_D1_TOKEN"):
                credentials()
    def test_optional_database(self):
        with patch.dict("os.environ",{"CLOUDFLARE_ACCOUNT_ID":"a"*32,"CLOUDFLARE_FP_D1_TOKEN":"example-test-value"},clear=True):
            self.assertEqual(credentials()[1],"")
if __name__=="__main__":unittest.main()
