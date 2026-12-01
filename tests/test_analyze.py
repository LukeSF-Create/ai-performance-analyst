import importlib.util, pathlib, tempfile, unittest, csv
p=pathlib.Path(__file__).resolve().parents[1]/"scripts"/"analyze.py"
spec=importlib.util.spec_from_file_location("analyze",p);a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
class Test(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=pathlib.Path(self.temp.name)/"test.csv"
    def tearDown(self):self.temp.cleanup()
    def write(self, rows, header=a.REQUIRED):
        with self.path.open("w",newline="") as f:
            w=csv.writer(f);w.writerow(header);w.writerows(rows)
    def test_weighted(self):
        self.write([["2026-01-01","a",100,10,20,1],["2026-01-02","a",1000,20,40,4]])
        rs,w=a.read_csv(self.path); m=a.aggr(rs)
        self.assertAlmostEqual(m["ctr"],30/1100); self.assertEqual(m["cpa"],12);self.assertIsNone(m["roas"])
    def test_zero(self):
        self.write([["2026-01-01","a",0,0,100,0]])
        rs,w=a.read_csv(self.path);d=a.analyze(rs,w,40)
        self.assertIsNone(d["account"]["all"]["ctr"]);self.assertIsNone(d["account"]["all"]["cpa"]); self.assertTrue(any(f["code"]=="zero_conversions" for f in d["flags"]))
    def test_bad(self):
        for bad in ("NaN","inf","-1",""):
            self.write([["2026-01-01","a",100,2,bad,1]])
            with self.assertRaises(ValueError): a.read_csv(self.path)
    def test_duplicate(self):
        self.write([["2026-01-01","a",100,2,1,1]]*2)
        with self.assertRaises(ValueError):a.read_csv(self.path)
    def test_partial(self):
        self.write([["2026-01-01","a",100,2,1,1,1],["2026-01-02","a",100,2,1,1,""]],a.REQUIRED+("qualified_conversions",))
        rs,w=a.read_csv(self.path);self.assertIsNone(a.aggr(rs)["qualified_conversions"])
    def test_missing_days(self):
        self.write([["2026-01-01","a",100,2,2,1],["2026-01-04","a",100,2,2,1],["2026-01-06","a",100,2,2,1]])
        rs,w=a.read_csv(self.path);d=a.analyze(rs,w)
        self.assertFalse(d["account"]["comparison_complete"]); self.assertTrue(any("Missing account dates" in w for w in d["warnings"]))
    def test_scope(self):
        self.write([["2026-01-01","a",1,1,1,1],["2026-02-01","a",1,1,1,1]])
        rs,w=a.read_csv(self.path)
        with self.assertRaises(ValueError): a.analyze(rs,w)
    def test_demo(self):
        rs,w=a.read_csv(p.parents[1]/"examples"/"synthetic.csv")
        d=a.analyze(rs,w,40,2)
        self.assertEqual(d["scope"]["rows"],42)
        self.assertTrue(d["account"]["comparison_complete"])
        self.assertTrue(any(f["code"]=="zero_conversions" and f["group"]=="Campaign C" for f in d["flags"]))
        self.assertAlmostEqual(d["account"]["current"]["cpa"],297/7)
if __name__=="__main__":unittest.main()
