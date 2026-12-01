"""V1.5 read-only daily history, pseudonymisation and retrospective validation."""
import argparse
import csv
import datetime as dt
import hashlib
import hmac
import html
import json
import math
import os
import re
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

FIELDS=("impressions","clicks","spend","conversions","qualified_conversions","revenue","daily_budget")
REQUIRED=("date","account","campaign_id",*FIELDS[:4])
OP_REQUIRED=("date","account","campaign_id","operation_time","field","before","after")
ALLOWED_NUMERIC={"budget","daily_budget","bid","tcpa","target_cpa"}
ALLOWED_CATEGORY={"status":{"enabled","paused","active","inactive","archived","deleted"},
                  "bid_strategy":{"manual","max_cv","max_conversions","target_cpa","target_roas","smart_bid"}}

class Pseudonymizer:
    """HMAC aliases; keys are local and never written to outputs."""
    def __init__(self, key, namespace, pre_pseudonymized=False):
        if len(key)<32 or not namespace: raise ValueError("Use a local random key of at least 32 bytes and a nonempty namespace")
        self.key,self.namespace,self.pre_pseudonymized=key,namespace,pre_pseudonymized
    def alias(self, domain, *parts):
        # Length unambiguity supplied by JSON array encoding.
        message=json.dumps([self.namespace,domain,*parts],ensure_ascii=False,separators=(",",":")).encode()
        return domain+"_"+hmac.new(self.key,message,hashlib.sha256).hexdigest()[:24]
    def ids(self,account,campaign):
        if not account or not campaign:raise ValueError("Empty required identifier")
        if self.pre_pseudonymized:
            if not re.fullmatch(r"acct_[0-9a-f]{24}",account) or not re.fullmatch(r"camp_[0-9a-f]{24}",campaign):raise ValueError("Expected generated anonymous identifiers")
            return account,campaign
        return (self.alias("acct",account),self.alias("camp",account,campaign))

def date(s):return dt.date.fromisoformat(s)
def stamp(s):
    d=dt.datetime.fromisoformat(s.replace("Z","+00:00"))
    if d.utcoffset() is None:raise ValueError("Timezone-aware timestamp required")
    return d
def number(s,required=False):
    if s is None or not s.strip():
        if required:raise ValueError("Missing mandatory numeric value")
        return None
    n=float(s)
    if not math.isfinite(n) or n<0:raise ValueError("Invalid numeric value")
    return n
def days(a,b):
    return [a+dt.timedelta(days=i) for i in range(max(0,(b-a).days+1))]
def ratio(a,b):return a/b if a is not None and b else None
def shift(a,b):return (b-a)/a if a is not None and b is not None and a else None

def load(path,req):
    with open(path,encoding="utf-8-sig",newline="") as f:
        reader=csv.DictReader(f)
        if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or not set(req).issubset(reader.fieldnames):
            raise ValueError("Missing or duplicate required headers")
        for i,row in enumerate(reader,2):
            if None in row or any(row.get(k) is None for k in req):raise ValueError(f"Malformed CSV row {i}")
            yield i,row

def read_daily(path,pseudo,zone,verified_daily_budgets=False):
    series=defaultdict(lambda:defaultdict(list))
    seen={}
    availability_modes=set()
    for n,r in load(path,REQUIRED):
        try:
            d=date(r["date"]); ids=pseudo.ids(r["account"].strip(),r["campaign_id"].strip())
            values={k:number(r.get(k),k in FIELDS[:4]) if k!="daily_budget" or verified_daily_budgets else None for k in FIELDS}
            if any(values[k]!=int(values[k]) for k in ("impressions","clicks")):raise ValueError("Integer required")
            available=stamp(r["available_at"]) if r.get("available_at","").strip() else None
            availability_modes.add(available is not None)
            if available and available.astimezone(zone).date()<=d:raise ValueError("Snapshot must follow closed reporting day")
            key=(*ids,d,available)
            if key in seen:
                if seen[key]==values:continue
                raise ValueError("Conflicting duplicate snapshot; preserve separate verified available_at values or resolve authoritative row")
            seen[key]=values
            series[ids][d].append((available,values))
        except (ValueError,TypeError,OverflowError):
            raise ValueError(f"Invalid daily data at row {n} (values withheld)") from None
    if not series:raise ValueError("No daily data")
    if len(availability_modes)>1:raise ValueError("Do not mix timestamped and unstamped snapshots")
    strict=True in availability_modes
    if strict:
        for group in series.values():
            for records in group.values(): records.sort(key=lambda x:x[0])
    return series,strict

def read_ops(path,pseudo,zone):
    ops=[];seen=set()
    if path is None:return ops
    for n,r in load(path,OP_REQUIRED):
        try:
            d=date(r["date"]); t=stamp(r["operation_time"])
            if t.astimezone(zone).date()!=d:raise ValueError("Operation date not in configured timezone")
            observed=stamp(r["available_at"]) if r.get("available_at","").strip() else t
            if observed<t:raise ValueError("Availability precedes event")
            ids=pseudo.ids(r["account"].strip(),r["campaign_id"].strip())
            field=r["field"].strip().lower()
            before,after=None,None
            if field in ALLOWED_NUMERIC:before,after=number(r["before"]),number(r["after"])
            elif field in ALLOWED_CATEGORY:
                before,after=(v.strip().lower() if v.strip().lower() in ALLOWED_CATEGORY[field] else None for v in (r["before"],r["after"]))
            elif field not in {"site_bid_boost","subsidy"}:field="other_redacted"
            key=(*ids,t,field,before,after)
            if key in seen:raise ValueError("Duplicate operation")
            seen.add(key)
            ops.append({"ids":ids,"date":d,"timestamp":t,"available":observed,"field":field,"before":before,"after":after})
        except (ValueError,TypeError,OverflowError):
            raise ValueError(f"Invalid operation data at row {n} (values withheld)") from None
    return sorted(ops,key=lambda o:o["timestamp"])

def asof_rows(group,start,end,cutoff,zone,lag):
    result=[]
    for day in days(start,end):
        # cutoff is actual end-of-day timestamp; date+lag must precede cutoff day for complete maturity.
        if (cutoff.astimezone(zone).date()-day).days<=lag:return None
        eligible=[(t,v) for t,v in group.get(day,[]) if t is None or t<=cutoff]
        if not eligible:return None
        result.append(eligible[-1][1])
    return result if result else None

def has_delivery(row):
    return any(row[k]>0 for k in ("spend","impressions","clicks","conversions"))

def summary(rows):
    if not rows:return None
    m={k:sum(r[k] for r in rows) if all(r[k] is not None for r in rows) else None for k in FIELDS}
    m.update(observed_record_days=len(rows),nonzero_delivery_days=sum(has_delivery(r) for r in rows),zero_delivery_records=sum(not has_delivery(r) for r in rows))
    m.update(ctr=ratio(m["clicks"],m["impressions"]),cpc=ratio(m["spend"],m["clicks"]),cpm=1000*ratio(m["spend"],m["impressions"]) if m["impressions"] else None,cvr=ratio(m["conversions"],m["clicks"]),cpa=ratio(m["spend"],m["conversions"]),cpql=ratio(m["spend"],m["qualified_conversions"]),roas=ratio(m["revenue"],m["spend"]))
    return m

def supported(m,minimum):
    return m is not None and m["zero_delivery_records"]==0 and m["conversions"]>=minimum and m["spend"]>0 and m["clicks"]>0 and m["clicks"]<=m["impressions"] and (m["qualified_conversions"] is None or m["qualified_conversions"]<=m["conversions"])

def end_at_midnight(day,zone):return dt.datetime.combine(day,dt.time.min,tzinfo=zone)
EVENT_METRICS=("spend","conversions","cpa","ctr","cvr","cpc","cpql","roas","clicks")
def compare(a,b):
    if not a or not b:return None
    result={}
    for k in EVENT_METRICS:
        x,y=a[k],b[k]
        # Totals across unequal windows compare per-record-day averages, never 14d total vs 7d total.
        if k in ("spend","clicks","conversions"):
            x=ratio(x,a["observed_record_days"]);y=ratio(y,b["observed_record_days"])
        result[k]=shift(x,y)
    return result

def weekday_profile(start,end):
    result=[0]*7
    for d in days(start,end):result[d.weekday()]+=1
    return result

def weekday_matched(a,b):
    # Compare proportions (14 vs 7 days is balanced).
    return all(x*sum(b)==y*sum(a) for x,y in zip(a,b))
def walk_forward(group,ids,ops,asof,zone,train,horizon,lag,minimum,strict):
    output=[]
    first,last=min(group),max(group)
    # Decision at local midnight. Outcome begins that same date, after decision.
    first_cut=first+dt.timedelta(days=train+lag)
    for cut in days(first_cut,last-dt.timedelta(days=horizon-1)):
        cutoff=end_at_midnight(cut,zone)
        if cutoff>asof:break
        end=cut-dt.timedelta(days=lag+1);start=end-dt.timedelta(days=train-1)
        end_out=cut+dt.timedelta(days=horizon-1)
        baseline=summary(asof_rows(group,start,end,cutoff,zone,lag))
        observed=summary(asof_rows(group,cut,end_out,asof,zone,lag))
        status="missing or immature" if baseline is None or observed is None else "zero-delivery records; active history unverified" if baseline["zero_delivery_records"] or observed["zero_delivery_records"] else "low sample" if not supported(baseline,minimum) or not supported(observed,minimum) else "complete"
        forecast=baseline["cpa"] if supported(baseline,minimum) and strict else None
        actual=observed["cpa"] if supported(observed,minimum) else None
        evaluation=abs(forecast-actual) if None not in (forecast,actual) else None
        # Known operations at decision time, not operations first recorded in the future.
        known=sum(o["ids"]==ids and o["timestamp"]<cutoff and o["available"]<cutoff for o in ops)
        output.append(dict(ids=ids,decision_at=cutoff.isoformat(),training=[str(start),str(end)],outcome=[str(cut),str(end_out)],status=status,known_operations=known,baseline=baseline,outcome_metrics=observed,relative_changes=compare(baseline,observed),naive_cpa_forecast=forecast,observed_cpa=actual,absolute_cpa_error=evaluation,quality="point-in-time" if strict else "retrospective; historic availability unverified",weekday_match=weekday_matched(weekday_profile(start,end),weekday_profile(cut,end_out))))
    return output

def event_studies(series,ops,asof,zone,width,lag,minimum):
    results=[]
    for o in ops:
        if o["timestamp"]>asof or o["available"]>asof:continue
        d=o["date"];a=d-dt.timedelta(days=width);b=d+dt.timedelta(days=width)
        group=series.get(o["ids"])
        # Event day is excluded; pre interval [d-width,d-1], post [d+1,d+width].
        adjacent=[p for p in ops if p is not o and p["timestamp"]<=asof and p["available"]<=asof and p["ids"]==o["ids"] and abs((p["date"]-d).days)<=2*width]
        same_account=[p for p in ops if p is not o and p["timestamp"]<=asof and p["available"]<=asof and p["ids"][0]==o["ids"][0] and p["ids"]!=o["ids"] and a<=p["date"]<=b]
        pre=summary(asof_rows(group,a,d-dt.timedelta(days=1),asof,zone,lag)) if group else None
        post=summary(asof_rows(group,d+dt.timedelta(days=1),b,asof,zone,lag)) if group else None
        status="overlapping operations" if adjacent else "missing or immature coverage" if pre is None or post is None else "zero-delivery records; active history unverified" if pre["zero_delivery_records"] or post["zero_delivery_records"] else "low sample" if not supported(pre,minimum) or not supported(post,minimum) else "weekday composition mismatch" if not weekday_matched(weekday_profile(a,d-dt.timedelta(days=1)),weekday_profile(d+dt.timedelta(days=1),b)) else "observational comparison"
        results.append(dict(ids=o["ids"],operation_at=o["timestamp"].isoformat(),field=o["field"],before=o["before"],after=o["after"],status=status,pre_window=[str(a),str(d-dt.timedelta(days=1))],post_window=[str(d+dt.timedelta(days=1)),str(b)],pre=pre,post=post,relative_changes=compare(pre,post) if status=="observational comparison" else None,weekday_match=weekday_matched(weekday_profile(a,d-dt.timedelta(days=1)),weekday_profile(d+dt.timedelta(days=1),b)),confounders={"same_campaign_overlap":len(adjacent),"concurrent_other_account_campaigns":len(same_account),"other_untested":["weekday effects","seasonality","traffic composition","attribution delay","unrecorded changes"]},causal_claim=False))
    return results

def trends(series,asof,zone,lag):
    out=[]
    for ids,group in sorted(series.items()):
        day_metrics={day:summary(asof_rows(group,day,day,asof,zone,lag)) for day in sorted(group)}
        delivery=[d for d,s in day_metrics.items() if s and s["nonzero_delivery_days"]]
        for day,s in day_metrics.items():
            if end_at_midnight(day,zone)>asof:continue
            rolling=summary(asof_rows(group,day-dt.timedelta(days=6),day,asof,zone,lag))
            previous=summary(asof_rows(group,day-dt.timedelta(days=13),day-dt.timedelta(days=7),asof,zone,lag))
            state="unavailable or immature" if s is None else "observed nonzero delivery" if s["nonzero_delivery_days"] else "zero outside observed delivery range; unknown state" if not delivery or day<min(delivery) or day>max(delivery) else "recorded zero within observed delivery range; unknown state"
            out.append({"ids":ids,"date":str(day),"status":state,"metrics":s,"rolling_7d":rolling,"previous_7d":previous,"rolling_change":compare(previous,rolling)})
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv",type=Path);p.add_argument("--operations",type=Path)
    p.add_argument("--namespace",required=True);p.add_argument("--key-file",required=True,type=Path)
    p.add_argument("--timezone",required=True);p.add_argument("--as-of",required=True)
    p.add_argument("--out",required=True,type=Path);p.add_argument("--train-days",type=int,default=14)
    p.add_argument("--horizon-days",type=int,default=7);p.add_argument("--lag-days",type=int,required=True)
    p.add_argument("--event-window",type=int,default=7);p.add_argument("--min-conversions",type=float,default=10)
    p.add_argument("--currency",required=True)
    p.add_argument("--pre-pseudonymized",action="store_true",help="Input contains pre-pseudonymized IDs; operation IDs must match")
    p.add_argument("--detail",action="store_true",help="Also write optional full history_detail.json; default history.json is a compact summary")
    p.add_argument("--verified-daily-budgets",action="store_true",help="Only enable if budget values verifiably represent historical day-effective settings, not export-time snapshots")
    args=p.parse_args()
    try:
        if min(args.train_days,args.horizon_days,args.event_window)<1 or args.train_days<3 or args.lag_days<0 or not math.isfinite(args.min_conversions) or args.min_conversions<1:raise ValueError("Invalid timing/sample settings")
        if max(args.train_days,args.horizon_days,args.event_window,args.lag_days)>365:raise ValueError("Window exceeds supported 365-day scope")
        if len(args.currency)!=3 or not args.currency.isalpha() or not args.currency.isascii():raise ValueError("Currency must be three ASCII letters")
        zone=ZoneInfo(args.timezone);asof=stamp(args.as_of)
        pseudo=Pseudonymizer(args.key_file.read_bytes(),args.namespace,args.pre_pseudonymized)
        series,strict=read_daily(args.csv,pseudo,zone,args.verified_daily_budgets);ops=read_ops(args.operations,pseudo,zone)
        if any((max(g)-min(g)).days>1095 for g in series.values()):raise ValueError("Maximum history span is three years")
        from history_summary import build_compact, render_summary
        result,details=build_compact(series,ops,asof,zone,args,strict)
        args.out.mkdir(parents=True,exist_ok=True)
        (args.out/"history.json").write_text(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
        (args.out/"history.html").write_text(render_summary(result),encoding="utf-8")
        if args.detail:
            (args.out/"history_detail.json").write_text(json.dumps(details,ensure_ascii=False,allow_nan=False,separators=(",",":"))+"\n",encoding="utf-8")
        print(f"Generated compact history.json and HTML: {result['windows']['total']} chronological folds, {result['backtest']['scored_folds']} scored, {result['events']['total']} recorded operations." + (" Full detail saved." if args.detail else ""))
    except (ValueError,OSError,KeyError,OverflowError) as e:
        # Avoid exposing user paths or raw IDs from underlying exceptions.
        p.exit(2,"History analysis failed: check input schema, complete-day coverage, key file and configuration.\n")
if __name__=="__main__":main()
