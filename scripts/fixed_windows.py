"""Offline v1.4 fixed-window comparisons. Rates use fractions internally."""
import csv
import html
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DIMS = ("client", "account", "region", "campaign_id")
FIELDS = ("impressions", "clicks", "spend", "conversions", "qualified_conversions", "revenue", "daily_budget")
RATES = {"ctr": ("clicks","impressions"), "cpc": ("spend","clicks"), "cvr": ("conversions","clicks"),
         "cpa": ("spend","conversions"), "cpql": ("spend","qualified_conversions"),
         "roas": ("revenue","spend"), "utilization": ("spend","daily_budget")}
FORMULA = ("Rates = sums of numerators / sums of denominators. CPC uses click weights; CPA uses conversion weights. "
           "Mix = Σ(w1−w0)(r1+r0)/2; within = Σ(r1−r0)(w1+w0)/2. "
           "Mix + within = aggregate rate change. Shares and rates are fractions; share delta ×100 is percentage points. "
           "Missing cells, incomplete coverage or unsupported denominators suppress affected comparisons.")

def number(value):
    if value is None or not value.strip():
        return None
    n = float(value)
    if not math.isfinite(n) or n < 0:
        raise ValueError("Expected finite nonnegative number")
    return n

def ratio(a,b):
    return a/b if a is not None and b else None

def change(a,b):
    return b-a if None not in (a,b) else None

def read(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []
        if len(headers)!=len(set(headers)) or not {"date",*FIELDS[:4]} <= set(headers) or not {"campaign","campaign_id"}.intersection(headers):
            raise ValueError("Invalid input headers")
        groups = defaultdict(dict)
        for r in reader:
            key = tuple((r.get(k) or "").strip() for k in DIMS[:-1]) + ((r.get("campaign_id") or r.get("campaign") or "").strip(),)
            day = date.fromisoformat(r["date"])
            if not key[-1] or day in groups[key] or None in r:
                raise ValueError("Invalid or duplicate dimension/date row")
            values = {k:number(r.get(k)) for k in FIELDS}
            if any(values[k] is not None and not values[k].is_integer() for k in ("clicks","impressions")):
                raise ValueError("Clicks and impressions require integers")
            groups[key][day] = values
    if not groups:
        raise ValueError("Empty input")
    return groups

def calendar(start,end):
    a,b = date.fromisoformat(start),date.fromisoformat(end)
    if b<a: raise ValueError("Reversed interval")
    return [a+timedelta(days=i) for i in range((b-a).days+1)]

def measure(group,days):
    cells = [series.get(day) for series in group for day in days]
    total = {}
    for k in FIELDS:
        total[k] = sum(row[k] for row in cells) if all(row is not None and row[k] is not None for row in cells) else None
    total.update({k:ratio(total[a],total[b]) for k,(a,b) in RATES.items()})
    return total

def effects(pairs,denom,minimum):
    components = []
    for a,b in pairs:
        if None in (a[denom],b[denom],a["spend"],b["spend"]): return {"status":"incomplete"}
        if a[denom]==b[denom]==a["spend"]==b["spend"]==0: continue
        if min(a[denom],b[denom]) < minimum: return {"status":"low or zero denominator / entry or exit"}
        components.append((a,b))
    if not components: return {"status":"no support"}
    totals = [sum(pair[t][denom] for pair in components) for t in (0,1)]
    mix = within = 0
    for a,b in components:
        w,v = a[denom]/totals[0], b[denom]/totals[1]
        r,s = a["spend"]/a[denom], b["spend"]/b[denom]
        mix += (v-w)*(s+r)/2
        within += (s-r)*(v+w)/2
    return {"status":"ok","mix":mix,"within":within,"sum":mix+within}

def configure(p):
    for name in ("baseline-start","baseline-end","current-start","current-end","timezone","as-of"):
        p.add_argument("--"+name)
    p.add_argument("--maturity-days",type=int)
    p.add_argument("--min-denominator",type=float,default=1)
    from pathlib import Path
    p.add_argument("--change-log",type=Path)
    p.add_argument("--test-step-pct",type=float,help="Explicitly permitted single budget test percentage")
    p.add_argument("--verified-budget-limit",action="append",default=[],metavar="CAMPAIGN_ID")
    p.add_argument("--verified-ready",action="append",default=[],metavar="CAMPAIGN_ID",help="Quality, tracking, compliance and learning checks confirmed")

def timestamp(s):
    t=datetime.fromisoformat(s.replace("Z","+00:00"))
    if t.utcoffset() is None: raise ValueError("Timestamp needs explicit UTC offset")
    return t

def build(args):
    windows=[calendar(args.baseline_start,args.baseline_end),calendar(args.current_start,args.current_end)]
    old,new=windows
    if len(old)!=len(new) or old[-1]>=new[0]: raise ValueError("Require ordered, disjoint equal-length windows")
    if not math.isfinite(args.min_denominator) or args.min_denominator<=0: raise ValueError("Minimum denominator must be positive")
    if args.test_step_pct is not None and not 0<args.test_step_pct<=100: raise ValueError("Invalid test percentage")
    if args.maturity_days is not None and args.maturity_days<0: raise ValueError("Negative maturity lag")
    try: zone=ZoneInfo(args.timezone) if args.timezone else None
    except ZoneInfoNotFoundError as e: raise ValueError("Unknown IANA timezone") from e
    cutoff=timestamp(args.as_of) if args.as_of else None
    age=(cutoff.astimezone(zone).date()-new[-1]).days-1 if cutoff and zone else None
    mature=age>=args.maturity_days if None not in (age,args.maturity_days) else None
    groups=read(args.csv)
    # Only units observed within at least one selected window form the cohort.
    selected=set(old+new)
    groups={k:v for k,v in groups.items() if selected.intersection(v)}
    if not groups: raise ValueError("No records in selected windows")
    ids=[k[-1] for k in groups]
    levels={"global":{("ALL",):list(groups.values())}}
    for i,dim in enumerate(DIMS):
        if not any(k[i] for k in groups): continue
        bucket=defaultdict(list)
        for key,series in groups.items():
            label=key if dim=="campaign_id" else key[:2] if dim=="account" else (key[i],)
            bucket[label].append(series)
        levels[dim]=bucket
    base,cur=[measure(groups.values(),w) for w in windows]
    rows=[]; daily=[]
    for level,buckets in levels.items():
        for label,series in buckets.items():
            a,b=[measure(series,w) for w in windows]
            unit=list(label)
            snapshots=[]
            for day0,day1 in zip(old,new):
                ds=[]
                for day in (day0,day1):
                    present=sum(day in v for v in series)
                    m=measure(series,[day])
                    state="missing day" if present==0 else "partial coverage" if present<len(series) else "missing value" if None in [m[k] for k in FIELDS[:4]] else "no delivery" if all(m[k]==0 for k in FIELDS[:4]) else "observed"
                    ds.append({"date":str(day),"coverage":f"{present}/{len(series)}","state":state,"metrics":m})
                snapshots.append(ds)
                daily.append({"level":level,"unit":unit,"baseline":ds[0],"current":ds[1]})
            delta={k:change(a[k],b[k]) for k in a}
            shares=[ratio(a["clicks"],base["clicks"]),ratio(b["clicks"],cur["clicks"])]
            signal="unknown" if None in (a["spend"],b["spend"]) else "spend stopped" if a["spend"] and b["spend"]==0 else "spend restored" if b["spend"] and a["spend"]==0 else "—"
            pairs=[tuple(measure([v],w) for w in windows) for v in series]
            row=dict(level=level,unit=unit,baseline=a,current=b,absolute=delta,relative={k:ratio(delta[k],a[k]) for k in a},
                     click_shares=shares,click_share_change_pp=None if None in shares else 100*(shares[1]-shares[0]),signal=signal,
                     effects={k:effects(pairs,den,args.min_denominator) for k,den in [('cpc','clicks'),('cpa','conversions')]})
            rows.append(row)
    logs=[]
    if args.change_log:
        with args.change_log.open(encoding="utf-8-sig",newline="") as f:
            reader=csv.DictReader(f)
            if not {'date','campaign_id','operation_time'}<=set(reader.fieldnames or []): raise ValueError("Invalid change log")
            for event in reader:
                day=date.fromisoformat(event['date']); t=timestamp(event['operation_time'])
                if day in selected and (not cutoff or t<=cutoff):
                    logs.append({k:event.get(k) for k in ('date','campaign_id','operation_time','budget','bid','status','site')})
    for row in rows:
        row["thin_denominators"] = [f"{period}.{rate}" for period in ("baseline","current")
            for rate,(_,den) in RATES.items() if row[period][den] is not None and row[period][den]<args.min_denominator]
    for item in daily:
        if item["level"]=="campaign_id":
            cid=item["unit"][-1]
            for phase in ("baseline","current"):
                snapshot=item[phase]
                snapshot["event_indices"]=[i for i,event in enumerate(logs) if event["campaign_id"]==cid and event["date"]==snapshot["date"] and ids.count(cid)==1]
    candidates=[]
    for row in rows:
        if row['level']!='campaign_id':continue
        a,b=row['baseline'],row['current']; cid=row['unit'][-1]
        qualified=b['cpql'] is not None and a['cpql'] is not None and b['cpql']<=a['cpql'] and b['qualified_conversions']>=a['qualified_conversions']
        enough=all(m[k] is not None and m[k]>=args.min_denominator for m in (a,b) for k in ('clicks','conversions','qualified_conversions','impressions'))
        ready=mature is True and qualified and enough and all(m["qualified_conversions"]<=m["conversions"] and m["clicks"]<=m["impressions"] for m in (a,b)) and cid in args.verified_ready and ids.count(cid)==1
        cost_ok=args.target_cpa is not None and b['cpa'] is not None and b['cpa']<=args.target_cpa
        return_ok=args.target_roas is None or b['roas'] is not None and b['roas']>=args.target_roas
        scale=ready and cost_ok and return_ok and cid in args.verified_budget_limit and b['utilization'] is not None
        mode=args.mode
        if scale and mode!="Cost Control":
            action="Scale candidate"; step=args.test_step_pct
            check="Verify incremental spend authorization and platform step before a single budget test."
        elif ready and cost_ok and return_ok:
            action="Hold";step=None;check="Monitor marginal qualified cost; consider existing-budget reallocation only after source review."
        else:
            action="Investigate";step=None;check="Reconcile missing dates, attribution lag, quality, target and effective budget before changes."
        if action=="Investigate" and mode=="Cost Control":
            check="Prioritize avoidable spend. Check qualified cost, effective controls and tracking before restricting any segment."
        elif action=="Investigate" and mode=="Aggressive Growth":
            check="Check eligibility and coverage to recover proven supply. Defer budget expansion until quality and limits are verified."
        candidates.append(dict(unit=row['unit'],action=action,suggested_pct=step,confidence="conditional" if ready else "limited",
                               evidence={k:b[k] for k in ('cpc','cvr','cpa','cpql','utilization')},precheck=check,
                               review="After conversion lag and platform learning; withdraw on business-limit or quality breach."))
    def priority(item):
        order={'Aggressive Growth':['Scale candidate','Investigate','Hold'],'Balanced':['Investigate','Scale candidate','Hold'],'Cost Control':['Investigate','Hold','Scale candidate']}
        return order[args.mode].index(item['action'])
    return dict(version="1.4",mode=args.mode,windows=[[str(w[0]),str(w[-1])] for w in windows],timezone=args.timezone,as_of=args.as_of,
                maturity_days=args.maturity_days,complete_days_since_end=age,mature=mature,recent_window_warning=mature is not True,
                currency=args.currency,target_cpa=args.target_cpa,target_roas=args.target_roas,min_denominator=args.min_denominator,
                formula=FORMULA,groups=rows,daily=daily,top_contributors=sorted([{"unit":r['unit'],"spend_change":r['absolute']['spend']} for r in rows if r['level']=='campaign_id' and r['absolute']['spend'] is not None],key=lambda r:-abs(r['spend_change'])),
                log_status="provided; unmatched operations unknown" if args.change_log else "unknown; no log supplied",
                recorded_events=logs,hypothesis="Temporal overlap is a lead to investigate; causal impact is unverified.",
                recommendations=sorted(candidates,key=priority))

def render(data,out):
    out.mkdir(parents=True,exist_ok=True)
    dump=lambda obj:json.dumps(obj,ensure_ascii=False,allow_nan=False)
    (out/'metrics.json').write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    summary=[f"v1.4 · {data['mode']} · {data['currency']}",f"Baseline / current: {data['windows']}",
             f"Timezone {data['timezone']} · as of {data['as_of']} · mature {data['mature']}",
             "Recent or unknown maturity: provisional review." if data['recent_window_warning'] else "Configured maturity interval elapsed.",FORMULA,data['log_status'],data['hypothesis']]
    sections=[('Recommendations',data['recommendations']),('Top spend contributors',data['top_contributors']),('Weighted comparisons and effects',data['groups']),('Daily coverage and paired metrics',data['daily']),('Recorded changes',data['recorded_events'])]
    md=list(summary); body=['<p>'+html.escape(s)+'</p>' for s in summary]
    for title,items in sections:
        md.append('## '+title);body.append('<details open><summary>'+html.escape(title)+'</summary>')
        if items:
            keys=list(items[0]);body.append('<table><tr>'+''.join('<th>'+html.escape(k)+'</th>' for k in keys)+'</tr>')
            for item in items:
                md.append(dump(item));body.append('<tr>'+''.join('<td>'+html.escape(dump(item[k]))+'</td>' for k in keys)+'</tr>')
            body.append('</table>')
        body.append('</details>')
    (out/'report.md').write_text('\n\n'.join(md),encoding='utf-8')
    (out/'report.html').write_text('<!doctype html><meta charset=utf-8><title>Performance Analyst v1.4</title><style>body{font:15px system-ui;margin:2rem;color:#173247}details{overflow:auto;margin:1rem 0}summary{font-weight:bold;cursor:pointer}td,th{padding:.5rem;border:1px solid #ccc;vertical-align:top}table{border-collapse:collapse}</style><h1>Fixed-window decision review</h1>'+''.join(body),encoding='utf-8')
