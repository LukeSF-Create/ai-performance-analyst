#!/usr/bin/env python3
"""Offline, read-only analysis of one anonymous campaign export."""
import argparse, csv, datetime as dt, html, json, math, statistics
from pathlib import Path

REQUIRED = ("date","campaign","impressions","clicks","spend","conversions")
NUM = ("impressions","clicks","spend","conversions","qualified_conversions","revenue")

def read_csv(path):
    rows, seen, warnings = [], set(), []
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not set(REQUIRED).issubset(reader.fieldnames):
            raise ValueError("Required unique headers: " + ",".join(REQUIRED))
        for n, raw in enumerate(reader, 2):
            try:
                if None in raw or any(raw.get(k) is None for k in REQUIRED):
                    raise ValueError("wrong number of fields")
                date = dt.date.fromisoformat(raw["date"].strip())
                if date.isoformat() != raw["date"].strip():
                    raise ValueError("date must be YYYY-MM-DD")
                campaign = raw["campaign"].strip()
                if not campaign or len(campaign)>120 or any(ord(c)<32 for c in campaign):
                    raise ValueError("invalid campaign")
                key = (date,campaign)
                if key in seen: raise ValueError("duplicate date/campaign")
                seen.add(key)
                row = {"date":date,"campaign":campaign}
                for k in NUM:
                    val = raw.get(k)
                    if not val or not val.strip():
                        if k in REQUIRED: raise ValueError(f"missing {k}")
                        row[k] = None
                        continue
                    x=float(val)
                    if not math.isfinite(x) or x<0: raise ValueError(f"{k} must be finite and nonnegative")
                    if k in ("impressions","clicks") and x!=int(x): raise ValueError(f"{k} must be an integer")
                    row[k]=x
                if row["clicks"]>row["impressions"]: warnings.append(f"Line {n}: clicks exceed impressions; verify measurement.")
                elif row["clicks"]>0 and row["impressions"]==0: warnings.append(f"Line {n}: clicks with no impressions.")
                if row["qualified_conversions"] is not None and row["qualified_conversions"]>row["conversions"]:
                    warnings.append(f"Line {n}: qualified outcomes exceed primary conversions; verify definitions.")
                rows.append(row)
            except (ValueError, AttributeError) as e: raise ValueError(f"Line {n}: {e}") from e
    if not rows: raise ValueError("CSV is empty")
    return rows,warnings

def div(a,b): return None if a is None or b is None or b==0 else a/b
def aggr(rows):
    t={}
    for k in NUM:
        vals=[r[k] for r in rows]
        t[k]=sum(vals) if vals and all(v is not None for v in vals) else None
    for k in NUM[:4]:
        if not rows: t[k]=0
    t.update(ctr=div(t["clicks"],t["impressions"]), cpc=div(t["spend"],t["clicks"]), cpm=1000*div(t["spend"],t["impressions"]) if t["impressions"] else None, cvr=div(t["conversions"],t["clicks"]),cpa=div(t["spend"],t["conversions"]),cpql=div(t["spend"],t["qualified_conversions"]),qualified_rate=div(t["qualified_conversions"],t["conversions"]),roas=div(t["revenue"],t["spend"]))
    return t

def change(old,new): return None if old is None or new is None or old==0 else (new-old)/old

def analyze(rows,warnings,target_cpa=None,target_roas=None,currency="USD",window=7):
    start,end=min(r["date"] for r in rows),max(r["date"] for r in rows)
    span=(end-start).days+1
    if span>30: raise ValueError("Pilot scope: max 30 calendar days per account")
    length=min(window,span//2)
    cur_start=end-dt.timedelta(days=length-1) if length else start
    prev_end=cur_start-dt.timedelta(days=1)
    prev_start=prev_end-dt.timedelta(days=length-1) if length else start
    observed=set(r["date"] for r in rows)
    missing=[(start+dt.timedelta(days=i)).isoformat() for i in range(span) if start+dt.timedelta(days=i) not in observed]
    if missing: warnings.append("Missing account dates: "+", ".join(missing)+". Omitted dates may not be zero.")
    campaigns=sorted(set(r["campaign"] for r in rows))
    optional={k:sum(r[k] is not None for r in rows) for k in NUM[4:]}
    for k,n in optional.items():
        if n==0: warnings.append(k+" unavailable; derived metrics are N/A.")
        elif n<len(rows): warnings.append(k+" partially supplied; metrics require complete data within each group.")
    flags=[]
    def add(group,priority,code,evidence,next_check):
        flags.append(dict(group=group,priority=priority,code=code,evidence=evidence,next_check=next_check))
    def subset(rs):
        a=[r for r in rs if cur_start<=r["date"]<=end]
        b=[r for r in rs if length and prev_start<=r["date"]<=prev_end]
        return a,b
    def group(name,rs):
        a,b=subset(rs); am,bm=aggr(a),aggr(b)
        if not a or not b: 
            if length: warnings.append(f"{name}: one comparison window has no rows; do not infer zero activity.")
        complete=len(set(r["date"] for r in a))==length and len(set(r["date"] for r in b))==length and length>0
        sparse=length<3 or not complete
        if length and not complete: warnings.append(f"{name}: incomplete date coverage in the comparison; validate omitted activity before trend decisions.")
        d={k:change(bm[k],am[k]) if b and a else None for k in am}
        if a and am["spend"]>0 and am["conversions"]==0 and target_cpa and am["spend"]>=target_cpa*2:
            add(name,"high","zero_conversions",f"{currency} {am['spend']:.2f} spend, zero primary conversions; ≥2× target CPA.","Check conversion recording, attribution delay and landing-page status; hold scaling until verified.")
        if a and am["conversions"]>=10 and target_cpa and am["cpa"]>1.25*target_cpa:
            add(name,"medium","cpa_target",f"CPA {currency} {am['cpa']:.2f} vs target {currency} {target_cpa:.2f}; {am['conversions']:.1f} conversions.","Segment by placement, creative and device if available; check traffic mix, attribution and qualified outcomes before any proposed changes.")
        if a and am["conversions"]>=10 and target_roas and am["roas"] is not None and am["roas"]<target_roas*0.8:
            add(name,"medium","roas_target",f"ROAS {am['roas']:.2f}× vs target {target_roas:.2f}×.","Verify revenue attribution and product mix; investigate margin before scaling decisions.")
        if a and b and not sparse:
            if am["conversions"]>=10 and bm["conversions"]>=10 and d["cpa"] is not None and d["cpa"]>=0.25:
                add(name,"medium","cpa_increase",f"CPA increased {d['cpa']:.1%} ({currency} {bm['cpa']:.2f} → {am['cpa']:.2f}); {bm['conversions']:.1f} → {am['conversions']:.1f} conversions.","Review CPC versus conversion rate; verify tracking and any recent campaign changes.")
            if am["clicks"]>=100 and bm["clicks"]>=100 and d["cvr"] is not None and d["cvr"]<=-0.25:
                add(name,"medium","cvr_drop",f"Click-to-conversion rate fell {abs(d['cvr']):.1%} ({bm['cvr']:.2%} → {am['cvr']:.2%}); at least 100 clicks per period.","Inspect landing-page operations, tracking consistency, audience and traffic mix.")
            if am["conversions"]>=10 and bm["conversions"]>=10 and d["qualified_rate"] is not None and d["qualified_rate"]<=-.25:
                add(name,"medium","qualified_rate_drop",f"Qualified share fell {abs(d['qualified_rate']):.1%} ({bm['qualified_rate']:.2%} → {am['qualified_rate']:.2%}).","Validate CRM matching and qualification lag; compare source mix before diagnosing lead quality.")
        return {"all":aggr(rs),"current":am if a else None,"previous":bm if b else None,"relative_change":d,"comparison_complete":complete}
    account=group("Account total",rows)
    groups={c:group(c,[r for r in rows if r["campaign"]==c]) for c in campaigns}
    flags.sort(key=lambda f:(f["priority"]!="high",f["group"],f["code"]))
    warnings.append("Attribution delay, currency, objective and conversion definitions must be confirmed by the client; aggregate correlations are not causal proof or fraud detection.")
    if length<3: warnings.append("Fewer than three days per comparison; trend flags suppressed.")
    return dict(currency=currency,targets={"cpa":target_cpa,"roas":target_roas},scope={"first":start.isoformat(),"last":end.isoformat(),"calendar_days":span,"rows":len(rows),"current_start":cur_start.isoformat(),"current_end":end.isoformat(),"previous_start":prev_start.isoformat() if length else None,"previous_end":prev_end.isoformat() if length else None,"days_per_window":length},account=account,campaigns=groups,flags=flags,warnings=warnings)

def fmt(k,v):
    if v is None:return "N/A"
    if k in ("ctr","cvr","qualified_rate"):return f"{v:.2%}"
    if k in ("impressions","clicks"):return f"{v:,.0f}"
    if k in ("conversions","qualified_conversions"):return f"{v:,.1f}"
    if k=="roas":return f"{v:.2f}×"
    return f"{v:,.2f}"

MODE_PRIORITIES = {
    "Aggressive Growth": "Prioritize restoring proven supply and testing validated reach. Consider budget only after confirming a binding limit.",
    "Balanced": "Address the largest evidenced loss of qualified outcomes first, stabilize delivery, then test an improvement.",
    "Cost Control": "Prioritize preventable waste, repair the funnel, then assess reallocation to mature, efficient segments.",
}

def report(data,output,demo):
    s=data["scope"]; cur=data["account"]["current"]; prev=data["account"]["previous"]
    esc=html.escape
    scope=f"{s['first']} to {s['last']} | {s['rows']} rows | {data['currency']}"
    comp=f"{s['previous_start']} to {s['previous_end']} versus {s['current_start']} to {s['current_end']}" if s["days_per_window"] else "Only one day; no comparison."
    ks=("spend","impressions","clicks","ctr","cpc","cpm","conversions","cvr","cpa","qualified_conversions","qualified_rate","cpql","roas")
    md=["# AI Performance Analyst | Account Review","> Fictional synthetic demonstration, not a client result." if demo else "> Confidential draft, subject to human review.",scope,comp,"","## Account metrics","| Metric | Previous | Current | Full period |","|---|---:|---:|---:|"]
    mode = data.get("operating_mode", "Balanced")
    md[2:2] = [f"Operating mode: {mode}", MODE_PRIORITIES[mode]]
    htmlrows=[]
    for k in ks:
        values=[fmt(k,(g or {}).get(k)) for g in (prev,cur,data["account"]["all"])]
        md.append("| "+k.upper()+" | "+" | ".join(values)+" |")
        htmlrows.append("<tr><th>"+esc(k.upper())+"</th>"+"".join("<td>"+esc(v)+"</td>" for v in values)+"</tr>")
    md.extend(["","## Campaign snapshot","| Campaign | Current spend | Conversions | CPA | CPA change |","|---|---:|---:|---:|---:|"])
    campaignrows=[]
    for c,g in data["campaigns"].items():
        m=g["current"] or {}; delta=g["relative_change"]["cpa"]
        vs=[fmt(k,m.get(k)) for k in ("spend","conversions","cpa")]+[f"{delta:+.1%}" if delta is not None and g["comparison_complete"] else "N/A"]
        md.append("| "+c.replace("|","\\|")+" | "+" | ".join(vs)+" |")
        campaignrows.append("<tr><th>"+esc(c)+"</th>"+"".join("<td>"+esc(v)+"</td>" for v in vs)+"</tr>")
    md.extend(["","## Prioritized observations and next checks"])
    flaghtml=[]
    for f in data["flags"]:
        md+=["",f"**{f['priority'].upper()} | {f['group']} | {f['code'].replace('_',' ')}**",f"Observation: {f['evidence']}",f"Next check: {f['next_check']}"]
        flaghtml.append(f"<article><small>{esc(f['priority'].upper())} · {esc(f['group'])}</small><h3>{esc(f['code'].replace('_',' ').title())}</h3><p>{esc(f['evidence'])}</p><p><b>Next:</b> {esc(f['next_check'])}</p></article>")
    if not flaghtml: md.append("No rule triggered. Review context; absence of a trigger is not proof of good performance.")
    md+=["","## Data quality and limitations"]+["- "+w for w in data["warnings"]]
    md+=["","## Decision gate","Confirm measurement and investigate flagged drivers. Agree any test with the account owner, including a decision criterion, then review results. No campaign or budget was modified."]
    output.mkdir(parents=True,exist_ok=True)
    (output/"report.md").write_text("\n".join(md)+"\n",encoding="utf-8")
    (output/"metrics.json").write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf-8")
    (output/"report.html").write_text(f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>AI Performance Analyst | Account Review</title><style>
    *{{box-sizing:border-box}}body{{font:16px/1.5 system-ui,sans-serif;color:#10253f;background:#f3f6fa;margin:0}}main{{max-width:960px;margin:32px auto;padding:40px;background:white}}header{{border-bottom:4px solid #127b88;padding:0 0 20px}}h1{{font-size:35px;line-height:1.15;margin:6px 0 14px}}h2{{margin:35px 0 14px}}h3{{margin:4px 0 6px}}small{{font-weight:700;color:#0b6975;text-transform:uppercase;letter-spacing:.06em}}table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}td,th{{padding:9px;border-bottom:1px solid #d5dfe8;text-align:right}}th:first-child{{text-align:left}}thead th{{background:#10253f;color:white}}article{{border-left:4px solid #d79b37;padding:10px 18px;margin:15px 0;background:#f7f9fb}}p{{margin:8px 0}}footer{{border-top:2px solid #127b88;margin-top:28px;padding-top:12px;color:#536779}}@media(max-width:640px){{main{{margin:0;padding:18px}}td,th{{font-size:13px;padding:5px}}h1{{font-size:28px}}}}@media print{{body{{background:white}}main{{margin:0;padding:0}}article, tr{{break-inside:avoid}}}}</style></head><body><main><header><small>Independent paid media analysis · Read-only</small><h1>AI Performance Analyst<br>Account review</h1><p><b>{'SYNTHETIC DEMONSTRATION — NOT A CLIENT RESULT' if demo else 'CONFIDENTIAL DRAFT — HUMAN REVIEW REQUIRED'}</b></p><p>Operating mode: {esc(mode)}. {esc(MODE_PRIORITIES[mode])}</p><p>{esc(scope)}</p><p>{esc(comp)}</p></header><h2>Account metrics</h2><table><thead><tr><th>Metric</th><th>Previous</th><th>Current</th><th>Full period</th></tr></thead><tbody>{''.join(htmlrows)}</tbody></table><h2>Campaign snapshot</h2><table><thead><tr><th>Campaign</th><th>Spend</th><th>Conversions</th><th>CPA</th><th>CPA change</th></tr></thead><tbody>{''.join(campaignrows)}</tbody></table><h2>Prioritized observations &amp; next checks</h2>{''.join(flaghtml) or '<p>No rule triggered. Review the context.</p>'}<h2>Data quality and limitations</h2><ul>{''.join('<li>'+esc(w)+'</li>' for w in data['warnings'])}</ul><h2>Decision gate</h2><p>Confirm measurement, investigate drivers and agree any test with the account owner. No campaign or budget was modified.</p><footer>Prepared by Independent performance analysis · Deterministic metrics and rules, ready for AI-assisted human review.</footer></main></body></html>""",encoding="utf-8")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv",type=Path);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--currency",default="USD")
    p.add_argument("--target-cpa",type=float);p.add_argument("--target-roas",type=float)
    p.add_argument("--window",type=int,default=7);p.add_argument("--demo",action="store_true")
    p.add_argument("--mode", choices=tuple(MODE_PRIORITIES), default="Balanced")
    import fixed_windows
    fixed_windows.configure(p)
    args=p.parse_args()
    try:
        if len(args.currency)!=3 or not args.currency.isascii() or not args.currency.isalpha(): raise ValueError("Currency must be a three-letter code")
        for v in (args.target_cpa,args.target_roas):
            if v is not None and (not math.isfinite(v) or v<=0):raise ValueError("Targets must be finite and positive")
        if not 1<=args.window<=15:raise ValueError("Window must be 1 to 15 days")
        bounds=(args.baseline_start,args.baseline_end,args.current_start,args.current_end)
        if any(bounds):
            if not all(bounds): raise ValueError("All four date bounds are required")
            fixed_windows.render(fixed_windows.build(args),args.out)
            return
        if any((args.timezone,args.as_of,args.maturity_days is not None,args.change_log,args.test_step_pct is not None,args.verified_ready,args.verified_budget_limit,args.min_denominator!=1)):
            raise ValueError("v1.4 options require explicit comparison windows")
        rows,warnings=read_csv(args.csv)
        d=analyze(rows,warnings,args.target_cpa,args.target_roas,args.currency.upper(),args.window)
        d["operating_mode"] = args.mode
        report(d,args.out,args.demo)
        print(f"Wrote metrics.json, report.md, report.html to {args.out}; {len(d['flags'])} flags, {len(d['warnings'])} warnings.")
    except (ValueError,OSError) as e: p.exit(2,f"Error: {e}\n")
if __name__=="__main__":main()
