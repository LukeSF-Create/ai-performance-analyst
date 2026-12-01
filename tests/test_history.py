import csv, datetime as dt, json, pathlib, subprocess, sys, tempfile, unittest
from zoneinfo import ZoneInfo
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import history as h

class HistoricalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name);self.path=self.root/"metrics.csv";self.ops=self.root/"ops.csv"
        self.key=self.root/"key";self.key.write_bytes(b"x"*32)
        self.zone=ZoneInfo("UTC");self.p=h.Pseudonymizer(b"x"*32,"demo")
        self.start=dt.date(2025,1,1);self.asof=h.stamp("2025-03-01T00:00:00Z")
    def write(self,snapshot=True,revision=False,gap=None):
        fields=list(h.REQUIRED)+["qualified_conversions","revenue"]+(["available_at"] if snapshot else [])
        with self.path.open("w") as f:
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
            for i in range(35):
                if i==gap:continue
                day=self.start+dt.timedelta(days=i)
                row=dict(date=str(day),account="RAW_ACCOUNT",campaign_id="RAW_CAMPAIGN",impressions=1000,clicks=100,spend=100,conversions=5,qualified_conversions=2,revenue=200)
                if snapshot:row["available_at"]=str(day+dt.timedelta(days=1))+"T00:00:00Z"
                w.writerow(row)
                if revision and i==0:
                    row.update(conversions=25,available_at="2025-02-01T00:00:00Z");w.writerow(row)
    def test_alias(self):
        self.assertEqual(self.p.ids("raw","a"),h.Pseudonymizer(b"x"*32,"demo").ids("raw","a"))
        self.assertNotEqual(self.p.ids("raw","a")[1],self.p.ids("other","a")[1])
        self.assertNotEqual(self.p.ids("raw","a"),h.Pseudonymizer(b"x"*32,"another").ids("raw","a"))
    def test_leakage_revision(self):
        self.write(revision=True)
        g,strict=h.read_daily(self.path,self.p,self.zone);ids,group=next(iter(g.items()))
        folds=h.walk_forward(group,ids,[],self.asof,self.zone,7,3,1,10,strict)
        first=folds[0]
        self.assertEqual(first["baseline"]["conversions"],35)
        self.assertEqual(first["naive_cpa_forecast"],20)
        self.assertTrue(strict)
        self.assertLess(first["training"][1],first["outcome"][0])
    def test_lag_and_gap(self):
        self.write(gap=2);g,strict=h.read_daily(self.path,self.p,self.zone)
        ids,group=next(iter(g.items()));fold=h.walk_forward(group,ids,[],self.asof,self.zone,7,3,1,10,strict)[0]
        self.assertIsNone(fold["baseline"])
        self.assertIsNone(fold["absolute_cpa_error"])
        asof=h.stamp("2025-01-11T00:00:00Z")
        f=h.walk_forward(group,ids,[],asof,self.zone,7,3,1,10,strict)[0]
        self.assertIsNone(f["outcome_metrics"])
    def test_retrospective_not_scored(self):
        self.write(snapshot=False);g,strict=h.read_daily(self.path,self.p,self.zone)
        ids,group=next(iter(g.items()));f=h.walk_forward(group,ids,[],self.asof,self.zone,7,3,1,10,strict)[0]
        self.assertFalse(strict);self.assertIsNone(f["absolute_cpa_error"]);self.assertIsNotNone(f["outcome_metrics"])
    def test_operations_overlap_and_redaction(self):
        self.write()
        self.ops.write_text("date,account,campaign_id,operation_time,field,before,after\n2025-01-15,RAW_ACCOUNT,RAW_CAMPAIGN,2025-01-15T12:00:00Z,budget,100,120\n2025-01-16,RAW_ACCOUNT,RAW_CAMPAIGN,2025-01-16T12:00:00Z,arbitrary_SECRET,NAME_SECRET,OTHER_SECRET\n")
        g,_=h.read_daily(self.path,self.p,self.zone);ops=h.read_ops(self.ops,self.p,self.zone)
        events=h.event_studies(g,ops,self.asof,self.zone,3,1,10)
        self.assertEqual(len(events),2)
        self.assertTrue(all(e["status"]=="overlapping operations" and e["relative_changes"] is None and not e["causal_claim"] for e in events))
        self.assertNotIn("SECRET",json.dumps(events));self.assertNotIn("RAW_",json.dumps(events))
    def test_offset_rejected(self):
        self.ops.write_text("date,account,campaign_id,operation_time,field,before,after\n2025-01-15,a,c,2025-01-15T12:00:00,budget,100,120\n")
        with self.assertRaises(ValueError):h.read_ops(self.ops,self.p,self.zone)
    def test_padded_zero_days_not_active_history(self):
        self.write()
        with self.path.open() as f:reader=csv.DictReader(f);fields=reader.fieldnames;rows=list(reader)
        for i in (0,1,5,34):
            for field in ("impressions","clicks","spend","conversions","qualified_conversions","revenue"):rows[i][field]="0"
        with self.path.open("w") as f:writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
        series,strict=h.read_daily(self.path,self.p,self.zone);ids,group=next(iter(series.items()))
        folds=h.walk_forward(group,ids,[],self.asof,self.zone,7,3,1,10,strict)
        self.assertIn("zero-delivery",folds[0]["status"]); self.assertIsNone(folds[0]["absolute_cpa_error"])
        self.assertEqual(folds[0]["baseline"]["zero_delivery_records"],3)
        trend=h.trends(series,self.asof,self.zone,1)
        self.assertIn("outside observed delivery",trend[0]["status"]);self.assertIn("within observed delivery",trend[5]["status"]);self.assertIn("unknown state",trend[-1]["status"])
    def test_cli_and_no_raw_data(self):
        self.write()
        out=self.root/"out"
        subprocess.run([sys.executable,str(ROOT/"scripts/history.py"),str(self.path),"--key-file",str(self.key),"--namespace","demo","--timezone","UTC","--as-of","2025-03-01T00:00:00Z","--lag-days","1","--currency","USD","--train-days","7","--horizon-days","3","--out",str(out),"--detail"],check=True)
        d=json.loads((out/"history.json").read_text())
        self.assertGreater(d["backtest"]["scored_folds"],0);self.assertEqual(d["backtest"]["mae_cpa"],0)
        self.assertNotIn("RAW_",(out/"history.json").read_text());self.assertNotIn("RAW_",(out/"history.html").read_text())
if __name__=="__main__":unittest.main()
