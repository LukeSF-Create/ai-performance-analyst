"""Compact local historical summary and accessible HTML; no raw campaign names."""
import datetime as dt
import html, math, statistics
from collections import Counter, defaultdict
import json

EVENT_KEYS=("spend","conversions","cpa","ctr","cvr","cpc","cpql","roas","clicks")

def event_stats(events):
    statuses=Counter(e["status"] for e in events)
    valid=[e for e in events if e["status"]=="observational comparison"]
    def delta_stats(items):
        out={}
        for k in EVENT_KEYS:
            changes=[e["relative_changes"].get(k) for e in items]
            nums=[v for v in changes if v is not None and math.isfinite(v)]
            out[k]={"median_relative_change":statistics.median(nums) if nums else None,
                    "positive":sum(v>1e-12 for v in nums),"negative":sum(v< -1e-12 for v in nums),
                    "unchanged":sum(abs(v)<=1e-12 for v in nums),"unavailable":len(changes)-len(nums),"n":len(nums)}
        return out
    groups=defaultdict(list)
    for e in valid:
        before,after=e["before"],e["after"]
        direction=("increase" if after>before else "decrease" if after<before else "unchanged") if isinstance(before,(int,float)) and isinstance(after,(int,float)) else "categorical or unknown"
        groups[(e["field"],direction)].append(e)
    return {"total":len(events),"valid":len(valid),"excluded":len(events)-len(valid),
            "excluded_reasons":{k:v for k,v in statuses.items() if k!="observational comparison"},
            "weekday_matched_valid":sum(e["weekday_match"] for e in valid),
            "concurrent_sibling_campaigns_valid":sum(e["confounders"]["concurrent_other_account_campaigns"]>0 for e in valid),
            "deltas":delta_stats(valid),
            "by_field_direction":[{"field":f,"operation_direction":d,"events":len(items),"deltas":delta_stats(items)} for (f,d),items in sorted(groups.items())],
            "interpretation":"Medians are unweighted across eligible events; directions are metric movement, not good/bad impact. No causal claims."}

def build_compact(series,ops,asof,zone,args,strict):
    from history import asof_rows,summary,has_delivery,walk_forward,event_studies,trends,compare,days,supported
    folds_all=[];trend_all=[];statuses=Counter();errors=[];window_matched=0;campaigns=[]
    total_coverage=Counter();week_buckets=defaultdict(list);dow_buckets=defaultdict(list);day_buckets=defaultdict(list);dates=set();delivery_dates=set()
    ops_by_ids=defaultdict(list)
    for op in ops:ops_by_ids[op["ids"]].append(op)
    for ids,g in sorted(series.items()):
        # Include only calendar days through the actual as-of date, no future row evidence.
        last=min(max(g),asof.astimezone(zone).date())
        first=min(g)
        if first>last:continue
        covered=[d for d in g if d<=last];expected=(last-first).days+1
        nonzero=zero=unknown=0;delivery=[];actual_rows=[]
        for day in sorted(covered):
            rows=asof_rows(g,day,day,asof,zone,args.lag_days)
            dates.add(day)
            if rows is None:unknown+=1;continue
            row=rows[0];actual_rows.append(row)
            is_delivery=has_delivery(row)
            if is_delivery:nonzero+=1;delivery.append(day);delivery_dates.add(day)
            else:zero+=1
            week_start=day-dt.timedelta(days=day.weekday())
            week_buckets[(ids[0],week_start)].append((day,row))
            day_buckets[(ids[0],day)].append(row)
            dow_buckets[(ids[0],"weekend" if day.weekday()>=5 else "weekday")].append((day,row))
        counts={"calendar_record_days":len(covered),"expected_days_within_observed_range":expected,"missing_calendar_days":expected-len(covered),"mature_nonzero_delivery_days":nonzero,"mature_zero_record_days":zero,"unavailable_or_immature_record_days":unknown}
        total_coverage.update(counts)
        fs=walk_forward(g,ids,ops_by_ids[ids],asof,zone,args.train_days,args.horizon_days,args.lag_days,args.min_conversions,strict)
        cs=Counter(f["status"] for f in fs);statuses.update(cs)
        errors.extend(f["absolute_cpa_error"] for f in fs if f["absolute_cpa_error"] is not None)
        window_matched+=sum(f["weekday_match"] for f in fs if f["status"]=="complete")
        newest=delivery[-1] if delivery else None
        r7=summary(asof_rows(g,newest-dt.timedelta(days=6),newest,asof,zone,args.lag_days)) if newest else None
        p7=summary(asof_rows(g,newest-dt.timedelta(days=13),newest-dt.timedelta(days=7),asof,zone,args.lag_days)) if newest else None
        campaigns.append({"ids":ids,"first_record":str(first),"last_record":str(last),"first_observed_nonzero":str(delivery[0]) if delivery else None,"last_observed_nonzero":str(newest) if newest else None,
                          **counts,"folds_total":len(fs),"folds_valid":cs["complete"],"observed_totals":summary(actual_rows),"latest_7d_end":str(newest) if newest else None,"latest_7d":r7,"previous_7d":p7,"rolling_comparison":compare(p7,r7)})
        if args.detail:
            folds_all.extend(fs);trend_all.extend(trends({ids:g},asof,zone,args.lag_days))
    events=event_studies(series,ops,asof,zone,args.event_window,args.lag_days,args.min_conversions)
    def bucket_rows(items):
        rows=[r for _,r in items];active=[r for r in rows if has_delivery(r)]
        return {"distinct_calendar_dates":len({d for d,_ in items}),"mature_campaign_day_records":len(rows),
                "mature_nonzero_campaign_days":len(active),"mature_zero_campaign_days":len(rows)-len(active),
                "weighted_metrics":summary(rows),"per_calendar_day_observed_spend":sum(r["spend"] for r in rows)/len({d for d,_ in items}),
                "per_calendar_day_observed_conversions":sum(r["conversions"] for r in rows)/len({d for d,_ in items})}
    weekly=[{"account":a,"week_start":str(w),**bucket_rows(items)} for (a,w),items in sorted(week_buckets.items())]
    dow=[{"account":a,"part_of_week":d,**bucket_rows(items)} for (a,d),items in sorted(dow_buckets.items())]
    # Account-local same-weekday reference from up to four preceding same weekdays.
    account_days=defaultdict(dict)
    for (account,day),rows in day_buckets.items():account_days[account][day]=summary(rows)
    seasonality=[]
    for account,records in sorted(account_days.items()):
        weekdays=[m for d,m in records.items() if d.weekday()<5];weekends=[m for d,m in records.items() if d.weekday()>=5]
        mean=lambda items:sum(m["spend"] for m in items)/len(items) if items else None
        wd,we=mean(weekdays),mean(weekends)
        latest=max(records);cur=records[latest]
        prior=[latest-dt.timedelta(days=7*i) for i in range(1,5)]
        observed=[records[d] for d in prior if d in records]
        median=statistics.median(m["spend"] for m in observed) if observed else None
        per_weekday=[]
        for idx,label in enumerate(("Mon","Tue","Wed","Thu","Fri","Sat","Sun")):
            samples=[m for d,m in records.items() if d.weekday()==idx]
            per_weekday.append({"weekday":label,"observed_days":len(samples),"median_observed_daily_spend":statistics.median(m["spend"] for m in samples) if samples else None})
        seasonality.append({"account":account,"weekday_days":len(weekdays),"weekend_days":len(weekends),"weekday_daily_observed_spend":wd,"weekend_daily_observed_spend":we,"weekend_to_weekday_spend_ratio":we/wd if we is not None and wd else None,
                            "latest_same_weekday_reference":{"date":str(latest),"observed_spend":cur["spend"],"prior_same_weekday_dates":[str(d) for d in prior if d in records],"missing_prior_dates":[str(d) for d in prior if d not in records],"sample_days":len(observed),"prior_median_observed_spend":median,"relative_spend_vs_prior_median":(cur["spend"]-median)/median if median else None},
                            "by_weekday":per_weekday,"warning":"Observed mature account sums; a missing campaign can change totals and traffic mix. No causal interpretation or pause inference."})
    total=sum(statuses.values());valid=statuses["complete"]
    result={"version":"1.5.2","currency":args.currency.upper(),"as_of":asof.isoformat(),"timezone":args.timezone,"lag_days":args.lag_days,"budget_semantics":"verified historical daily value" if args.verified_daily_budgets else "unknown/export snapshot: omitted",
            "history_mode":"point-in-time snapshots" if strict else "retrospective only; historic availability unverified; forecasts disabled",
            "configuration":{"train_days":args.train_days,"horizon_days":args.horizon_days,"event_window_days":args.event_window,"lag_days":args.lag_days,"min_conversions":args.min_conversions},
            "coverage":{"accounts":len({c["ids"][0] for c in campaigns}),"campaigns":len(campaigns),"first_observed_date":str(min(dates)) if dates else None,"last_observed_date":str(max(dates)) if dates else None,"distinct_observed_dates":len(dates),"distinct_nonzero_delivery_dates":len(delivery_dates),**dict(total_coverage)},
            "windows":{"total":total,"valid":valid,"excluded":total-valid,"excluded_reasons":{k:v for k,v in statuses.items() if k!="complete"},"weekday_matched_valid":window_matched,
                       "interpretation":"Valid means mature complete nonzero delivery and sample support in both windows; retrospective valid windows are descriptive, never scored."},
            "backtest":{"scored_folds":len(errors),"mae_cpa":sum(errors)/len(errors) if errors else None,"method":"Naive trailing CPA baseline; overlapping folds descriptive, not independent; never causal uplift."},
            "events":event_stats(events),"campaigns":campaigns,"weekly_observed":weekly,"week_part_observed":dow,"account_seasonality":seasonality,
            "details_included":bool(args.detail),
            "limitations":["Historical availability timestamps are required for strict point-in-time scoring.","Pseudonyms do not make granular business metrics public; keep outputs local.","Export-time budget/status/tCPA are not historical operation evidence.","Zero rows do not establish pause, launch or archive. All nonzero delivery required in valid windows.","Spend, clicks and conversions changes are daily averages; rates are weighted from numerators/denominators.","14/7 and 7/7 windows match weekday composition. Weekend/weekday and weekly summaries only total observed mature rows; missing coverage and traffic mix can confound these comparisons.","Event pre/post comparisons and historical patterns are observational, not causal or evidence of optimal actions."]}
    details={**{k:result[k] for k in ("version","currency","as_of","timezone","history_mode","configuration","limitations")},"trend":trend_all,"chronological_folds":folds_all,"event_studies":events} if args.detail else None
    return result,details

def render_summary(data):
    e=html.escape
    def cell(v):
        if v is None:return "N/A"
        if isinstance(v,float):return f"{v:,.2f}"
        return str(v)
    def tbl(headers,rows):
        return "<div class=scroll><table><thead><tr>"+"".join("<th>"+e(str(h))+"</th>" for h in headers)+"</tr></thead><tbody>"+"".join("<tr>"+"".join("<td>"+e(cell(x))+"</td>" for x in row)+"</tr>" for row in rows)+"</tbody></table></div>"
    cov=data["coverage"];w=data["windows"];ev=data["events"];bt=data["backtest"];conf=data["configuration"]
    cards=[("Accounts / campaigns",f"{cov['accounts']} / {cov['campaigns']}"),("Mature nonzero campaign-days",cov.get("mature_nonzero_delivery_days",0)),("Eligible windows",f"{w['valid']} / {w['total']}"),("Eligible events",f"{ev['valid']} / {ev['total']}")]
    body="<h1>Historical performance | v1.5.2</h1><p><b>"+e(data["history_mode"])+"</b></p><p>"+e(data["as_of"])+" · "+e(data["currency"])+" · "+str(conf["train_days"])+"/"+str(conf["horizon_days"])+" walk-forward · "+str(conf["event_window_days"])+"d pre/post · "+str(conf["lag_days"])+"d lag</p><div class=cards>"+"".join("<article><small>"+e(str(k))+"</small><strong>"+e(str(v))+"</strong></article>" for k,v in cards)+"</div>"
    body+="<h2>Calendar coverage</h2>"+tbl(["Measure","Count / date"],cov.items())
    body+="<h2>Chronological windows</h2>"+tbl(["Category","Count"],[("Total",w["total"]),("Valid / sample-supported",w["valid"]),("Excluded",w["excluded"]),("Weekday-matched valid",w["weekday_matched_valid"]),("Scored (strict only)",bt["scored_folds"]),("CPA MAE",bt["mae_cpa"]),*w["excluded_reasons"].items()])+"<p>"+e(w["interpretation"])+"</p>"
    body+="<h2>Recorded operation comparisons</h2>"+tbl(["Category","Count"],[("Recorded",ev["total"]),("Valid",ev["valid"]),("Excluded",ev["excluded"]),("Weekday-matched valid",ev["weekday_matched_valid"]),("Valid with sibling campaign changes",ev["concurrent_sibling_campaigns_valid"]),*ev["excluded_reasons"].items()])
    body+=tbl(["Metric","Median relative change","Up","Down","Unchanged","N/A"],[(k, f"{v['median_relative_change']:+.1%}" if v["median_relative_change"] is not None else None,v["positive"],v["negative"],v["unchanged"],v["unavailable"]) for k,v in ev["deltas"].items()])+"<p>"+e(ev["interpretation"])+"</p>"
    body+="<h2>Weekday and weekend observed metrics</h2>"+tbl(["Account alias","Days","Part","Campaign-days","Nonzero","Daily spend","Daily CV","CPA","CTR","CVR","CPC"],[(r["account"],r["distinct_calendar_dates"],r["part_of_week"],r["mature_campaign_day_records"],r["mature_nonzero_campaign_days"],r["per_calendar_day_observed_spend"],r["per_calendar_day_observed_conversions"],r["weighted_metrics"]["cpa"],f"{r['weighted_metrics']['ctr']:.2%}" if r["weighted_metrics"]["ctr"] is not None else None,f"{r['weighted_metrics']['cvr']:.2%}" if r["weighted_metrics"]["cvr"] is not None else None,r["weighted_metrics"]["cpc"]) for r in data["week_part_observed"]])
    body+="<h2>Account seasonality and same-weekday reference</h2><p>Most recent mature day vs up to four prior same-weekday dates; observed rows only. Missing campaigns and traffic mix may affect totals.</p>"+tbl(["Account alias","Weekday days","Weekend days","WD daily spend","WE daily spend","WE / WD","Latest date","Prior same-day n","Latest spend","Prior median","Change"],[(r["account"],r["weekday_days"],r["weekend_days"],r["weekday_daily_observed_spend"],r["weekend_daily_observed_spend"],f"{r['weekend_to_weekday_spend_ratio']:.1%}" if r["weekend_to_weekday_spend_ratio"] is not None else None,r["latest_same_weekday_reference"]["date"],r["latest_same_weekday_reference"]["sample_days"],r["latest_same_weekday_reference"]["observed_spend"],r["latest_same_weekday_reference"]["prior_median_observed_spend"],f"{r['latest_same_weekday_reference']['relative_spend_vs_prior_median']:+.1%}" if r["latest_same_weekday_reference"]["relative_spend_vs_prior_median"] is not None else None) for r in data["account_seasonality"]])
    weekly=data["weekly_observed"]
    body+="<h2>Recent weekly trend</h2><p>Most recent 24 account-weeks; full compact weekly series in history.json. Weekly totals only include mature observed rows.</p>"+tbl(["Account alias","Week beginning","Record days","Nonzero days","Spend","CV","CPA","CTR","CVR","CPC"],[(r["account"],r["week_start"],r["mature_campaign_day_records"],r["mature_nonzero_campaign_days"],r["weighted_metrics"]["spend"],r["weighted_metrics"]["conversions"],r["weighted_metrics"]["cpa"],f"{r['weighted_metrics']['ctr']:.2%}" if r["weighted_metrics"]["ctr"] is not None else None,f"{r['weighted_metrics']['cvr']:.2%}" if r["weighted_metrics"]["cvr"] is not None else None,r["weighted_metrics"]["cpc"]) for r in sorted(weekly,key=lambda r:(r["week_start"],r["account"]))[-24:]])
    body+="<h2>Campaign coverage</h2><p>Up to 30 campaigns by nonzero days (all in history.json). A first/last nonzero date is not a launch/stop date.</p>"+tbl(["Campaign alias","First nonzero","Last nonzero","Nonzero days","Zero rows","Missing","Valid windows"],[(r["ids"][1],r["first_observed_nonzero"],r["last_observed_nonzero"],r["mature_nonzero_delivery_days"],r["mature_zero_record_days"],r["missing_calendar_days"],r["folds_valid"]) for r in sorted(data["campaigns"],key=lambda r:-r["mature_nonzero_delivery_days"])[:30]])
    body+="<h2>Limits and interpretation</h2><ul>"+"".join("<li>"+e(w)+"</li>" for w in data["limitations"])+"</ul>"
    return "<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Historical performance summary</title><style>body{font:15px/1.5 system-ui,sans-serif;background:#f3f7f9;color:#173247;margin:0}main{max-width:1100px;margin:auto;background:white;padding:28px}h1{font-size:30px}h2{margin-top:28px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}article{background:#e8f4f5;border-radius:8px;padding:12px}small,strong{display:block}strong{font-size:24px}.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:8px;border-bottom:1px solid #dbe5ea}th{background:#173247;color:white}tbody tr:nth-child(even){background:#f3f7f9}@media print{main{padding:0}table{font-size:10px}}</style><main>"+body+"</main></html>"
