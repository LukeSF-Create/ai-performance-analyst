import argparse
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import fixed_windows as fw

class FixedWindows(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.csv=ROOT/'examples/fixed-windows.csv'
        self.args=argparse.Namespace(csv=self.csv,baseline_start='2025-09-01',baseline_end='2025-09-02',current_start='2025-09-15',current_end='2025-09-16',timezone='Asia/Shanghai',as_of='2025-09-19T16:00:00+00:00',maturity_days=3,min_denominator=1,mode='Balanced',test_step_pct=None,target_cpa=15,target_roas=None,verified_ready=['A'],verified_budget_limit=['A'],change_log=None,currency='USD')

    def edit(self,fn):
        with self.csv.open() as f:
            r=csv.DictReader(f); fields=r.fieldnames; rows=list(r)
        self.args.csv=Path(self.tmp.name)/'modified.csv'
        with self.args.csv.open('w') as f:
            w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(fn(rows))

    def test_mixed_effects_and_funnel(self):
        g=fw.build(self.args)['groups'][0]
        for k in ['cvr','cpc','cpa']:self.assertGreater(g['absolute'][k],0)
        for k,e in g['effects'].items():
            self.assertNotEqual(e['mix'],0); self.assertNotEqual(e['within'],0)
            self.assertAlmostEqual(e['sum'],g['absolute'][k])

    def test_missing_day(self):
        self.edit(lambda rows:rows[:-1])
        d=fw.build(self.args)
        self.assertIsNone(d['groups'][0]['current']['spend'])
        self.assertTrue(any(r['level']=='account' and r['current']['date']=='2025-09-16' and r['current']['state']=='missing day' for r in d['daily']))

    def test_zero_and_blank(self):
        def modify(rows):
            for key in fw.FIELDS[:5]:rows[-1][key]='0'
            rows[-2]['spend']=''
            return rows
        self.edit(modify)
        daily=fw.build(self.args)['daily']
        states={r['current']['state'] for r in daily}
        self.assertTrue({'missing value','no delivery'}<=states)
        zeros=next(r['current']['metrics'] for r in daily if r['current']['state']=='no delivery')
        self.assertIsNone(zeros['cpc']);self.assertIsNone(zeros['cpa'])

    def test_logs(self):
        self.assertIn('unknown',fw.build(self.args)['log_status'])
        self.args.change_log=ROOT/'examples/changes.csv'
        d=fw.build(self.args);self.assertEqual(len(d['recorded_events']),1)
        self.assertTrue(any(x['current'].get('event_indices')==[0] for x in d['daily']))

    def test_timezone_and_maturity(self):
        self.assertTrue(fw.build(self.args)['mature'])
        self.args.as_of='2025-09-19T15:59:59+00:00'
        d=fw.build(self.args);self.assertFalse(d['mature'])
        self.assertTrue(all(x['action']=='Investigate' for x in d['recommendations']))

    def test_guard(self):
        self.args.min_denominator=100
        d=fw.build(self.args);self.assertNotEqual(d['groups'][0]['effects']['cpa']['status'],'ok')
        self.assertTrue(all(x['suggested_pct'] is None for x in d['recommendations']))

    def test_cli_three_modes(self):
        groups=None
        for mode in ('Balanced','Aggressive Growth','Cost Control'):
            out=Path(self.tmp.name)/mode
            subprocess.run([sys.executable,str(ROOT/'scripts/analyze.py'),str(self.csv),'--mode',mode,'--out',str(out),'--baseline-start','2025-09-01','--baseline-end','2025-09-02','--current-start','2025-09-15','--current-end','2025-09-16','--timezone','Asia/Shanghai','--as-of',self.args.as_of,'--maturity-days','3','--target-cpa','15','--verified-ready','A','--verified-budget-limit','A'],check=True)
            data=json.loads((out/'metrics.json').read_text())
            self.assertEqual(data['windows'],[['2025-09-01','2025-09-02'],['2025-09-15','2025-09-16']])
            self.assertIn(mode,(out/'report.html').read_text());self.assertIn(mode,(out/'report.md').read_text())
            if groups:self.assertEqual(data['groups'],groups)
            groups=data['groups']
            recs=data['recommendations']
            first={"Balanced":"B","Aggressive Growth":"A","Cost Control":"B"}
            self.assertEqual(recs[0]['unit'][-1],first[mode])
            candidate=next(r for r in recs if r['unit'][-1]=='A')
            self.assertEqual(candidate['action'],'Hold' if mode=='Cost Control' else 'Scale candidate')
            self.assertIsNone(candidate['suggested_pct'])
