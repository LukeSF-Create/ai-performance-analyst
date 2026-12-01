"use strict";
const $ = id => document.getElementById(id);
const session = document.querySelector('meta[name="local-session"]').content;
let preview = null, last = null;
const MAX = 5*1024*1024;
const num = v => v === null || v === undefined || !Number.isFinite(Number(v)) ? "N/A" : Intl.NumberFormat(undefined,{maximumFractionDigits:2}).format(v);
const pct = v => v === null || v === undefined || !Number.isFinite(Number(v)) ? "N/A" : `${(v*100).toFixed(1)}%`;
const signed = v => v === null || v === undefined ? "N/A" : `${v>0?"+":""}${pct(v)}`;
const el = (tag,text,cls) => {const n=document.createElement(tag);if(text!==undefined)n.textContent=String(text);if(cls)n.className=cls;return n;};
function status(id,text,error=false){const node=$(id);node.textContent=text;node.classList.toggle("error",error);}
async function api(path,payload){
  const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-Local-Session":session},body:JSON.stringify(payload),cache:"no-store",credentials:"same-origin"});
  const result=await r.json();
  if(!r.ok)throw new Error(result.error||"Request failed");
  return result;
}
function field(id){return $(id).value.trim();}
async function readFile(input,required=true){
  const f=input.files[0];if(!f){if(required)throw new Error("Choose a CSV file first, or use the fictional demo.");return "";}
  if(f.size>MAX)throw new Error("CSV exceeds the 5 MiB limit.");
  return f.text();
}
function resetPreview(){preview=null;$("previewPanel").hidden=true;$("apiToken").value="";$("consent").checked=false;$("sendReview").disabled=true;$("payload").value="";$("endpointPreview").textContent="";$("aiResult").hidden=true;$("aiResult").textContent="";status("aiStatus","");}
function toggleKind(){
  const history=field("kind")==="history";$("quickSettings").hidden=history;$("historySettings").hidden=!history;
  $("schema").textContent=history?"Required: date, account, campaign_id, impressions, clicks, spend, conversions. Optional available_at for verified snapshots.":"Required: date, campaign, impressions, clicks, spend, conversions.";
}
$("kind").addEventListener("change",toggleKind);
$("csv").addEventListener("change",()=>{$("fileName").textContent=$("csv").files[0]?.name||"No file selected";});
$("asOf").value=new Date().toISOString();
toggleKind();
function table(headers,rows){
 const wrap=el("div",undefined,"table-scroll"),t=el("table"),head=el("thead"),tr=el("tr");
 for(const h of headers)tr.append(el("th",h));head.append(tr);t.append(head);
 const body=el("tbody");
 for(const row of rows){const r=el("tr");for(const v of row)r.append(el("td",v??"N/A"));body.append(r);}
 t.append(body);wrap.append(t);return wrap;
}
function heading(parent,text){parent.append(el("h3",text));}
function cards(items){
 const box=$("cards");box.replaceChildren();for(const [label,value,note] of items){const c=el("div",undefined,"kpi-card");c.append(el("small",label),el("strong",value),el("span",note));box.append(c);}
}
function addDownload(name){
 const b=el("button",name,"secondary");b.addEventListener("click",async()=>{
 try{const d=await api("/api/download",{name});const mime=name.endsWith(".json")?"application/json":name.endsWith(".html")?"text/html":"text/plain";const u=URL.createObjectURL(new Blob([d.text],{type:mime}));const a=el("a");a.href=u;a.download=d.name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}catch(e){status("runStatus",e.message,true);}
 });$("downloads").append(b);
}
function quickView(d){
 const c=d.account.current||{},p=d.account.previous||{};
 cards([["Current spend",num(c.spend),d.currency],["Conversions",num(c.conversions),"Primary event"],["CPA",num(c.cpa),d.currency],["Flags",num(d.flags.length),"Human review"]]);
 const box=$("summary");
 const keys=["spend","impressions","clicks","conversions","ctr","cpc","cpm","cvr","cpa","qualified_conversions","cpql","roas"];
 const show=(k,v)=>["ctr","cvr"].includes(k)?pct(v):num(v);
 heading(box,"Weighted performance");
 box.append(table(["Metric","Previous","Current","Change"],keys.map(k=>[k.toUpperCase(),show(k,p[k]),show(k,c[k]),signed(d.account.relative_change[k])])));
 heading(box,"Campaign snapshot");
 box.append(table(["Anonymous campaign","Spend","Conversions","CPA","CPA change"],Object.entries(d.campaigns).sort((a,b)=>(b[1].current?.spend||0)-(a[1].current?.spend||0)).slice(0,30).map(([name,g])=>[name,num(g.current?.spend),num(g.current?.conversions),num(g.current?.cpa),g.comparison_complete?signed(g.relative_change.cpa):"N/A"])));
 heading(box,"Prioritized observations");
 if(!d.flags.length)box.append(el("p","No rule triggered. Review the coverage and business context before drawing conclusions."));
 for(const f of d.flags.slice(0,24)){const item=el("article",undefined,"flag");item.append(el("b",`${f.priority.toUpperCase()} · ${f.group} · ${f.code.replaceAll("_"," ")}`),el("p",f.evidence),el("p","Next check: "+f.next_check));box.append(item);}
 heading(box,"Limitations and data quality");const ul=el("ul");for(const w of d.warnings.slice(0,30))ul.append(el("li",w));box.append(ul);
}
function historyView(d){
 const c=d.coverage,w=d.windows,e=d.events;
 cards([["Accounts / campaigns",`${c.accounts} / ${c.campaigns}`,"Anonymized"],["Nonzero campaign-days",num(c.mature_nonzero_delivery_days),"Mature observed"],["Eligible windows",`${w.valid} / ${w.total}`,"Descriptive unless scored"],["Scored folds",num(d.backtest.scored_folds),"Verified snapshots only"]]);
 const box=$("summary");heading(box,"History coverage");
 box.append(table(["Coverage measure","Value"],Object.entries(c).map(([k,v])=>[k.replaceAll("_"," "),v])));
 heading(box,"Chronological windows");
 box.append(table(["Status","Windows"],[["Valid",w.valid],["Excluded",w.excluded],["Matched weekdays",w.weekday_matched_valid],...Object.entries(w.excluded_reasons)]));
 heading(box,"Operation event comparison");
 box.append(el("p",`${e.valid} eligible of ${e.total} events. These are observations, not causal attribution.`));
 box.append(table(["Metric","Median relative change","Up","Down","Same","N/A"],Object.entries(e.deltas).map(([k,v])=>[k.toUpperCase(),signed(v.median_relative_change),v.positive,v.negative,v.unchanged,v.unavailable])));
 heading(box,"Account seasonality");
 box.append(table(["Account alias","Weekday spend/day","Weekend spend/day","WE / WD","Prior weekday n"],d.account_seasonality.map(a=>[a.account,num(a.weekday_daily_observed_spend),num(a.weekend_daily_observed_spend),pct(a.weekend_to_weekday_spend_ratio),a.latest_same_weekday_reference.sample_days])));
 heading(box,"Latest account-weeks");
 const recent=[...d.weekly_observed].sort((a,b)=>a.week_start.localeCompare(b.week_start)).slice(-20);
 box.append(table(["Account","Week","Spend","CV","CPA","CTR","CPC"],recent.map(r=>[r.account,r.week_start,num(r.weighted_metrics.spend),num(r.weighted_metrics.conversions),num(r.weighted_metrics.cpa),pct(r.weighted_metrics.ctr),num(r.weighted_metrics.cpc)])));
 heading(box,"Limits");const ul=el("ul");for(const t of d.limitations)ul.append(el("li",t));box.append(ul);
}
function render(result){
 last=result;$("resultEmpty").hidden=true;$("resultBody").hidden=false;$("summary").replaceChildren();$("downloads").replaceChildren();
 $("resultSubtitle").textContent=result.demo?"Fictional demonstration only. No client results.":result.kind==="quick"?"Anonymous local report. Review evidence before making decisions.":result.data.history_mode;
 if(result.kind==="quick")quickView(result.data);else historyView(result.data);
 for(const name of result.files)addDownload(name);
 $("makePreview").disabled=false;
}
async function run(demo){
 resetPreview();last=null;$("resultBody").hidden=true;$("resultEmpty").hidden=false;$("downloads").replaceChildren();$("summary").replaceChildren();$("run").disabled=true;$("demo").disabled=true;$("makePreview").disabled=true;
 status("runStatus",demo?"Running fictional offline demo…":"Analyzing locally…");
 try{
  const kind=field("kind"),req={kind,demo,currency:field("currency")};
  if(!/^[A-Za-z]{3}$/.test(req.currency))throw new Error("Enter a three-letter currency code, e.g. USD.");
  if(!demo)req.csv=await readFile($("csv"));
  if(kind==="quick")Object.assign(req,{mode:field("mode"),window:field("window"),target_cpa:field("targetCPA"),target_roas:field("targetROAS")});
  else Object.assign(req,{timezone:field("timezone"),as_of:demo?"2025-03-01T00:00:00+00:00":field("asOf"),lag_days:demo?3:field("lag"),train_days:field("train"),horizon_days:field("horizon"),event_window:field("eventWindow"),min_conversions:field("minCV"),operations:demo?"":await readFile($("operations"),false)});
  if(demo&&kind==="history"){req.timezone="UTC";}
  if(kind==="history"&&!demo&&String(req.lag_days).trim()==="")throw new Error("Enter the actual conversion maturity lag in days (zero only if verified).");
  const result=await api("/api/analyze",req);render(result);status("runStatus","Local analysis complete. No external request made.");
  $("csv").value="";$("operations").value="";$("fileName").textContent="No file selected";
 }catch(e){status("runStatus",e.message,true);if(last)$("makePreview").disabled=false;}
 finally{$("run").disabled=false;$("demo").disabled=false;}
}
$("run").addEventListener("click",()=>run(false));$("demo").addEventListener("click",()=>run(true));
$("clear").addEventListener("click",async()=>{try{await api("/api/clear",{});last=null;resetPreview();$("makePreview").disabled=true;$("resultBody").hidden=true;$("resultEmpty").hidden=false;$("downloads").replaceChildren();$("summary").replaceChildren();$("cards").replaceChildren();$("resultSubtitle").textContent="Run a local analysis to view the report.";$("csv").value="";$("operations").value="";$("fileName").textContent="No file selected";status("runStatus","Session cleared.");}catch(e){status("runStatus",e.message,true);}});
for(const id of ["provider","endpoint","model"]){$(id).addEventListener("input",resetPreview);$(id).addEventListener("change",resetPreview);}
$("makePreview").addEventListener("click",async()=>{
 resetPreview();status("aiStatus","Preparing exact request locally…");
 try{preview=await api("/api/preview",{provider:field("provider"),endpoint:field("endpoint"),model:field("model")});$("payload").value=preview.body;$("endpointPreview").textContent="POST "+preview.endpoint+" | "+Object.entries(preview.headers).map(([k,v])=>k+": "+v).join(" | ");$("previewPanel").hidden=false;status("aiStatus","Preview ready. Nothing transmitted.");}
 catch(e){status("aiStatus",e.message,true);}
});
$("consent").addEventListener("change",()=>{$("sendReview").disabled=!($("consent").checked&&preview);});
$("sendReview").addEventListener("click",async()=>{
 if(!preview||!$("consent").checked)return;
 const token=$("apiToken").value;
 if(!token){status("aiStatus","Enter your API token first.",true);return;}
 const id=preview.id;preview=null;$("apiToken").value="";$("consent").checked=false;$("sendReview").disabled=true;status("aiStatus","Sending one approved HTTPS request…");
 try{const result=await api("/api/review",{id,consent:true,token});$("aiResult").textContent=result.review;$("aiResult").hidden=false;status("aiStatus","Received one AI interpretation. Treat it as an unverified draft.");}
 catch(e){status("aiStatus",e.message+" Generate a new preview if you want to try again.",true);}
});
