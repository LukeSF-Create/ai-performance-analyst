import argparse,csv,datetime as dt,json,pathlib,sys,tempfile,unittest,subprocess
from zoneinfo import ZoneInfo
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import history as h
import history_summary as hs
class TestSummary(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.dir=pathlib.Path(self.tmp.name);self.csv=self.dir/"data.csv";self.key=self.dir/"key";self.key.write_bytes(b"x"*32);self.ops=self.dir/"ops.csv"
        self.zone=ZoneInfo("UTC");self.p=h.Pseudonymizer(b"x"*32,"demo")
        self.start=dt.date(2025,1,1);self.asof=h.stamp("2025-03-01T00:00:00Z")
        with self.csv.open("w") as f:
            w=csv.writer(f);w.writerow(list(h.REQUIRED)+["available_at"])
            for i in range(42):
                d=self.start+dt.timedelta(days=i)
                for account in ("demo-A","demo-B"):
                    spend=(50 if d.weekday()>=5 else 100) if account=="demo-A" else 100
                    w.writerow([str(d),account,"demo-C",1000,100,spend,10,str(d+dt.timedelta(days=1))+"T00:00:00Z"])
        self.ops.write_text("date,account,campaign_id,operation_time,field,before,after\n2025-01-20,demo-A,demo-C,2025-01-20T12:00:00Z,site_bid_boost,PRIVATE_BEFORE,PRIVATE_AFTER\n2025-01-20,demo-B,demo-C,2025-01-20T12:00:00Z,subsidy,PRIVATE_TEXT,OTHER_PRIVATE\n")
    def data(self,detail=False,width=7):
        series,strict=h.read_daily(self.csv,self.p,self.zone);ops=h.read_ops(self.ops,self.p,self.zone)
        args=argparse.Namespace(train_days=14,horizon_days=7,lag_days=3,event_window=width,min_conversions=10,currency="USD",timezone="UTC",verified_daily_budgets=False,detail=detail)
        return hs.build_compact(series,ops,self.asof,self.zone,args,strict)
    def test_median_direction_and_redacted_ops(self):
        result,detail=self.data(True)
        ev=result["events"]
        self.assertEqual(ev["valid"],2);self.assertEqual(ev["weekday_matched_valid"],2)
        self.assertEqual(ev["deltas"]["spend"]["unchanged"],2)
        for key in ("spend","conversions","cpa","ctr","cvr","cpc"):self.assertEqual(ev["deltas"][key]["n"],2)
        self.assertEqual({e["field"] for e in detail["event_studies"]},{"site_bid_boost","subsidy"})
        self.assertTrue(all(e["before"] is None and e["after"] is None for e in detail["event_studies"]))
        self.assertNotIn("PRIVATE",json.dumps(detail))
        self.assertEqual(result["events"]["total"],result["events"]["valid"]+result["events"]["excluded"])
    def test_weekend_same_weekday_baseline(self):
        result,_=self.data()
        ratios=sorted(a["weekend_to_weekday_spend_ratio"] for a in result["account_seasonality"])
        self.assertEqual(ratios,[0.5,1.0])
        for a in result["account_seasonality"]:
            self.assertEqual(a["latest_same_weekday_reference"]["sample_days"],4)
            self.assertEqual(a["latest_same_weekday_reference"]["relative_spend_vs_prior_median"],0)
        self.assertEqual(result["windows"]["valid"],result["windows"]["weekday_matched_valid"])
    def test_daily_normalization(self):
        data,details=self.data(True)
        # Train has twice as many days as outcome; steady CV/day must report unchanged.
        self.assertAlmostEqual(details["chronological_folds"][0]["relative_changes"]["conversions"],0)
        self.assertEqual(data["windows"]["total"],data["windows"]["valid"]+data["windows"]["excluded"])
    def test_custom_weekday_mismatch(self):
        result,_=self.data(width=3);self.assertEqual(result["events"]["valid"],0);self.assertEqual(result["events"]["excluded_reasons"]["weekday composition mismatch"],2)
    def test_cli_compact_default(self):
        out=self.dir/"out"
        subprocess.run([sys.executable,str(ROOT/"scripts/history.py"),str(self.csv),"--operations",str(self.ops),"--namespace","demo","--key-file",str(self.key),"--timezone","UTC","--as-of","2025-03-01T00:00:00Z","--lag-days","3","--currency","USD","--out",str(out)],check=True)
        result=json.loads((out/"history.json").read_text());self.assertFalse((out/"history_detail.json").exists());self.assertNotIn("chronological_folds",result)
        html=(out/"history.html").read_text();self.assertIn("Account seasonality",html);self.assertNotIn("PRIVATE",html);self.assertLess(len(html),40000)
if __name__=="__main__":unittest.main()
