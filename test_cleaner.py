import csv,io,json,tempfile,unittest
from pathlib import Path
from cleaner import audit,make_html,parse_schema,Invalid,write_results
S=json.loads((Path(__file__).parent/'schema.json').read_text())
HEADER='record_id,category,date,amount,note,private_contact\n'
class TestCleaner(unittest.TestCase):
    def input(self,d,body):
        p=Path(d)/'x.csv';p.write_text(HEADER+body);return p
    def test_decimal_duplicate_reject(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.input(d,'X,Tools,2026-01-01,0.1,ok,private@example.invalid\nY,Tools,2026-01-02,0.2,ok,secret\nX,Tools,2026-01-01,0.1,dup,secret\nZ,Tools,2026-02-30,bad,bad,hidden\n')
            n,r,e,s=audit(p,S);self.assertEqual(s['accepted'],2);self.assertEqual(s['rejected'],2);self.assertEqual(s['total'],'0.3');self.assertEqual(s['ignored_input_columns'],1)
            self.assertNotIn('private',str((n,r,e,s)));self.assertNotIn('hidden',str(e));self.assertEqual(len(e),3)
    def test_formula_and_html(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.input(d,'X,<script>alert(1)</script>,2026-01-01,-1.25,  =1+2,secret\n')
            n,r,e,s=audit(p,S);self.assertEqual(r[0][-1],"'=1+2");self.assertEqual(r[0][3],'-1.25')
            h=make_html(s);self.assertNotIn('<script>alert',h);self.assertIn('&lt;script&gt;',h)
    def test_formula_markers(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.input(d,'X,Tools,2026-01-01,1,+A,secret\nY,Tools,2026-01-01,1,-A,secret\nZ,Tools,2026-01-01,1,@A,secret\n')
            n,r,e,s=audit(p,S);self.assertEqual(s['neutralized_formula_text_cells'],3)
    def test_header_and_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x.csv';p.write_text('record_id,record_id\nX,Y\n')
            with self.assertRaises(Invalid):audit(p,S)
            p.write_text(HEADER+'X,Tools,2026-01-01,1,"unfinished')
            with self.assertRaises(Invalid):audit(p,S)
    def test_wrong_width(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.input(d,'X,Tools,2026-01-01,1\n');n,r,e,s=audit(p,S);self.assertEqual(s['rejected'],1);self.assertEqual(e[0][-1],'wrong_column_count')
    def test_date_and_decimal(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.input(d,'X,Tools,2026-1-01,1e3,n,secret\nY,Tools,2026-01-01,NaN,n,secret\n')
            n,r,e,s=audit(p,S);self.assertEqual(s['rejected'],2);self.assertEqual(s['issues_by_code']['invalid_decimal'],2)
    def test_control_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.input(d,'X,Tools,2026-01-01,1,\t=secret,x\n')
            _,r,e,s=audit(p,S);self.assertEqual(s['accepted'],0);self.assertEqual(e[0][-1],'control_character')
    def test_write_no_overwrite_and_determinism(self):
        with tempfile.TemporaryDirectory() as d:
            p=self.input(d,'X,Tools,2026-01-01,1,ok,secret\n')
            r=audit(p,S);a=Path(d)/'a';b=Path(d)/'b';write_results(a,*r);write_results(b,*audit(p,S))
            for f in a.iterdir():self.assertEqual(f.read_bytes(),(b/f.name).read_bytes())
            with self.assertRaises(FileExistsError):write_results(a,*r)
    def test_invalid_schema(self):
        bad=json.loads(json.dumps(S));bad['columns'][0]['name']='=bad'
        with self.assertRaises(Invalid):parse_schema(bad)
