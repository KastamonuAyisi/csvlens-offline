import unittest,tempfile,subprocess,sys,json,csv,hashlib
from pathlib import Path
P=Path(__file__).resolve().parent
def cli(*args):
    return subprocess.run([sys.executable,"-B",str(P/"csvlens.py"),*map(str,args)],capture_output=True,text=True)
class CLITest(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=Path(self.t.name);self.src=self.root/"data.csv";self.out=self.root/"out"
        self.src.write_text("record_id,category,date,amount,note,private_name\nA,Alpha,2027-01-01,10.25,=1+1,SECRET_X\nA,Alpha,2027-01-01,99,duplicate,SECRET_Y\nB,Beta,2027-01-03,-2.5,@SUM(A1),SECRET_Z\nC,<script>,2027-01-02,3.25,hello,SECRET_W\nD,Beta,invalid,100,bad,SECRET_V\n",encoding="utf-8")
        self.schema=P/"schema.json"
    def tearDown(self):self.t.cleanup()
    def test_inspect_private(self):
        r=cli("inspect",self.src);self.assertEqual(r.returncode,0);d=json.loads(r.stdout)
        self.assertEqual(d["records"],5);self.assertNotIn("headers",d);self.assertNotIn("private_name",r.stdout)
        r=cli("inspect",self.src,"--show-headers");self.assertIn("private_name",json.loads(r.stdout)["headers"])
    def test_schema(self):
        r=cli("schema","--column","category:text:required","--column","amount:decimal:required","--group","category","--amount","amount")
        self.assertEqual(r.returncode,0);self.assertEqual(json.loads(r.stdout)["amount"],"amount")
        self.assertEqual(cli("schema","--column","category:text:required","--column","amount:text:required","--group","category","--amount","amount").returncode,2)
    def test_audit_readonly(self):
        h=hashlib.sha256(self.src.read_bytes()).hexdigest()
        r=cli("audit",self.src,"--schema",self.schema);d=json.loads(r.stdout)
        self.assertEqual(r.returncode,0);self.assertEqual((d["accepted"],d["rejected"],d["total"]),(3,2,"11.00"))
        self.assertNotIn("groups",d);self.assertNotIn("Alpha",r.stdout);self.assertNotIn("SECRET_",r.stdout)
        self.assertEqual(set(x.name for x in self.root.iterdir()),{"data.csv"});self.assertEqual(hashlib.sha256(self.src.read_bytes()).hexdigest(),h)
    def test_export_privacy(self):
        r=cli("audit",self.src,"--schema",self.schema,"--export",self.out);self.assertEqual(r.returncode,2);self.assertFalse(self.out.exists())
        r=cli("audit",self.src,"--schema",self.schema,"--allow-group-labels","--export",self.out);self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(set(x.name for x in self.out.iterdir()),{"cleaned.csv","issues.csv","summary.json","report.html","COMPLETE.json"})
        with (self.out/"cleaned.csv").open(newline="") as f: rows=list(csv.DictReader(f))
        self.assertEqual(rows[0]["note"],"'=1+1");self.assertEqual(rows[1]["note"],"'@SUM(A1)");self.assertEqual(rows[1]["amount"],"-2.5")
        for f in self.out.iterdir():
            self.assertNotIn("SECRET_",f.read_text());self.assertNotIn("private_name",f.read_text())
        html=(self.out/"report.html").read_text();self.assertIn("&lt;script&gt;",html);self.assertNotIn("<script>",html);self.assertIn("Content-Security-Policy",html)
        self.assertEqual(cli("audit",self.src,"--schema",self.schema,"--allow-group-labels","--export",self.out).returncode,2)
    def test_fail_on_rejected(self):
        r=cli("audit",self.src,"--schema",self.schema,"--allow-group-labels","--export",self.out,"--fail-on-rejected")
        self.assertEqual(r.returncode,3);self.assertFalse(self.out.exists())
    def test_invalid_csv(self):
        self.src.write_text('category,amount\n"bad,1')
        r=cli("audit",self.src,"--schema",self.schema,"--allow-group-labels","--export",self.out)
        self.assertEqual(r.returncode,2);self.assertFalse(self.out.exists())
    def test_symlink(self):
        l=self.root/"link.csv";l.symlink_to(self.src)
        self.assertEqual(cli("inspect",l).returncode,2)
    def test_duplicate_schema_keys_both_cli_paths(self):
        schema=self.root/"ambiguous.json"
        valid='{"columns":[{"name":"category","kind":"text","required":true},{"name":"amount","kind":"decimal","required":true}],"group_by":"category","amount":"amount","dedupe_by":[]}'
        self.src.write_text("category,amount\nAlpha,1\n",encoding="utf-8")
        cases=(
            valid.replace('"group_by":"category"','"group_by":"PRIVATE_MARKER","group_by":"category"'),
            valid.replace('"required":true','"required":false,"required":true',1),
            valid.replace('"required":true','"PRIVATE_MARKER":false,"PRIVATE_MARKER":true,"required":true',1),
        )
        for raw in cases:
            with self.subTest(raw=raw):
                schema.write_text(raw,encoding="utf-8")
                r=cli("audit",self.src,"--schema",schema,"--allow-group-labels","--export",self.out)
                self.assertEqual(r.returncode,2);self.assertIn("duplicate schema key",r.stderr)
                self.assertNotIn("PRIVATE_MARKER",r.stderr+r.stdout);self.assertFalse(self.out.exists())
                r=subprocess.run([sys.executable,"-B",str(P/"cleaner.py"),str(self.src),str(schema),str(self.out)],capture_output=True,text=True)
                self.assertEqual(r.returncode,2);self.assertIn("duplicate schema key",r.stderr)
                self.assertNotIn("PRIVATE_MARKER",r.stderr+r.stdout);self.assertFalse(self.out.exists())
        schema.write_text(valid,encoding="utf-8")
        self.assertEqual(cli("audit",self.src,"--schema",schema).returncode,0)
        r=subprocess.run([sys.executable,"-B",str(P/"cleaner.py"),str(self.src),str(schema),str(self.out)],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stderr);self.assertTrue((self.out/"summary.json").is_file())
    def test_deep_schema_rejected_without_traceback_both_cli_paths(self):
        schema=self.root/"deep.json"
        raw='['*10000+'"PRIVATE_MARKER"'+']'*10000
        self.assertLess(len(raw.encode("utf-8")),65536)
        schema.write_text(raw,encoding="utf-8")
        self.src.write_text("category,amount\nAlpha,1\n",encoding="utf-8")
        commands=(
            (sys.executable,"-B",str(P/"csvlens.py"),"audit",str(self.src),"--schema",str(schema),"--allow-group-labels","--export",str(self.out)),
            (sys.executable,"-B",str(P/"cleaner.py"),str(self.src),str(schema),str(self.out)),
        )
        for cmd in commands:
            with self.subTest(entry_point=Path(cmd[2]).name):
                r=subprocess.run(cmd,capture_output=True,text=True)
                self.assertEqual(r.returncode,2)
                self.assertEqual(r.stdout,"")
                self.assertTrue(r.stderr.startswith("ERROR: "))
                self.assertEqual(len(r.stderr.splitlines()),1)
                self.assertNotIn("Traceback",r.stderr)
                self.assertNotIn("PRIVATE_MARKER",r.stderr)
                self.assertNotIn(str(P),r.stderr)
                self.assertFalse(self.out.exists())
    def test_escaped_identity_collision_blocks_export(self):
        sc=self.root/'collision_schema.json'
        sc.write_text(json.dumps({'columns':[{'name':'id','kind':'text','required':True},{'name':'category','kind':'text','required':True},{'name':'amount','kind':'decimal','required':True}], 'group_by':'category','amount':'amount','dedupe_by':['id']}))
        for entries in ((('=1+1','Alpha'),("'=1+1",'Beta')),(('A','=1+1'),('B',"'=1+1"))):
            with self.subTest(entries=entries):
                with self.src.open('w',encoding='utf-8',newline='') as f:
                    w=csv.writer(f);w.writerow(['id','category','amount']);w.writerows([(*entries[0],'1.25'),(*entries[1],'-0.25')])
                digest=hashlib.sha256(self.src.read_bytes()).hexdigest()
                r=cli('audit',self.src,'--schema',sc);d=json.loads(r.stdout)
                self.assertEqual(r.returncode,0);self.assertTrue(d['export_identity_collision']);self.assertEqual((d['accepted'],d['total']),(2,'1.00'));self.assertNotIn('groups',d)
                for cmd in ((sys.executable,'-B',str(P/'csvlens.py'),'audit',str(self.src),'--schema',str(sc),'--allow-group-labels','--export',str(self.out)),(sys.executable,'-B',str(P/'cleaner.py'),str(self.src),str(sc),str(self.out))):
                    r=subprocess.run(cmd,capture_output=True,text=True);self.assertEqual(r.returncode,2);self.assertIn('export blocked',r.stderr);self.assertFalse(self.out.exists());self.assertEqual(digest,hashlib.sha256(self.src.read_bytes()).hexdigest())
    def test_semicolon(self):
        self.src.write_text("category;amount\nAlpha;1.5\n",encoding="utf-8")
        sc=self.root/"small.json";sc.write_text(json.dumps({"columns":[{"name":"category","kind":"text","required":True},{"name":"amount","kind":"decimal","required":True}],"group_by":"category","amount":"amount","dedupe_by":[]}))
        r=cli("audit",self.src,"--schema",sc,"--delimiter","semicolon");self.assertEqual(json.loads(r.stdout)["total"],"1.5")
if __name__=="__main__":unittest.main()
