#!/usr/bin/env python3
"""Local GUI for the public AI Performance Analyst. Python 3.9+ standard library."""
import argparse
from collections import Counter
import csv
import datetime as dt
import html
import http.client
import ipaddress
import json
import math
from pathlib import Path
import re
import secrets
import socket
import ssl
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.parse
import webbrowser

ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"scripts"))
import analyze
import history
import history_summary

MAX_CSV=5*1024*1024
MAX_JSON=12*1024*1024
MAX_RESPONSE=512*1024
MAX_ROWS=90000
MAX_CAMPAIGNS=1000
MAX_HISTORY_CELLS=200000
ASSETS={"app.js":("application/javascript; charset=utf-8",ROOT/"app"/"app.js"),
        "style.css":("text/css; charset=utf-8",ROOT/"app"/"style.css")}
SYSTEM="You are a read-only paid-media analyst. Work only from the supplied anonymized aggregate summary. Separate observations from hypotheses. Suggest prioritized checks and human-reviewed next steps. Do not claim causal uplift, fraud, guarantee performance, invent missing data, or authorize campaign changes. Mention limitations and uncertainty. Return plain text with concise headings."
METRICS=("spend","impressions","clicks","conversions","qualified_conversions","revenue","ctr","cpc","cpm","cvr","cpa","cpql","roas")

def positive_number(value, name, required=False):
    if value is None or value=="":
        if required:raise ValueError(name+" is required")
        return None
    if isinstance(value,bool):raise ValueError("Invalid "+name)
    number=float(value)
    if not math.isfinite(number) or number<=0:raise ValueError("Invalid "+name)
    return number

def small_int(value,name,low,high):
    if isinstance(value,bool):raise ValueError("Invalid "+name)
    number=int(value)
    if isinstance(value,float) and value!=number:raise ValueError("Invalid "+name)
    if not low<=number<=high:raise ValueError("Invalid "+name)
    return number

def allow_metrics(obj):
    if not isinstance(obj,dict):return None
    return {k:obj.get(k) for k in METRICS}

def minimized_summary(kind,data):
    """Allowlist only aggregate numeric metrics and fixed labels. No IDs/names/text."""
    if kind=="quick":
        flags=Counter(f["code"] for f in data["flags"] if f["code"] in {"zero_conversions","cpa_target","roas_target","cpa_increase","cvr_drop","qualified_rate_drop"})
        return {"kind":"quick review","currency":data["currency"],"mode":data["operating_mode"],"targets":data["targets"],
                "coverage":{"calendar_days":data["scope"]["calendar_days"],"rows":data["scope"]["rows"],
                             "days_per_window":data["scope"]["days_per_window"],"campaigns":len(data["campaigns"]),
                             "comparison_complete":data["account"]["comparison_complete"],"warning_count":len(data["warnings"])},
                "account":{"previous":allow_metrics(data["account"]["previous"]),"current":allow_metrics(data["account"]["current"]),
                           "all":allow_metrics(data["account"]["all"])},"rule_counts":dict(flags),
                "limitations":["No campaign IDs or raw rows included.","Attribution and data coverage require human verification."]}
    cov=data["coverage"]; win=data["windows"]; events=data["events"]; backtest=data["backtest"]
    return {"kind":"historical review","currency":data["currency"],"history_mode":data["history_mode"],
            "window_days":data["configuration"],
            "coverage":{k:cov.get(k) for k in ("accounts","campaigns","distinct_observed_dates","calendar_record_days","missing_calendar_days","mature_nonzero_delivery_days","mature_zero_record_days","unavailable_or_immature_record_days")},
            "windows":{k:win.get(k) for k in ("total","valid","excluded","weekday_matched_valid")},
            "backtest":{"scored_folds":backtest["scored_folds"],"mae_cpa":backtest["mae_cpa"]},
            "events":{"total":events["total"],"valid":events["valid"],"excluded":events["excluded"],"deltas":{k:events["deltas"][k] for k in ("spend","conversions","cpa","ctr","cvr","cpc")}},
            "limitations":["No account or campaign IDs, weekly dates, raw rows, logs or notes included.","Zero records do not prove paused campaigns; observational patterns are non-causal."]}

def demo_text(kind):
    if kind=="quick":return (ROOT/"examples"/"synthetic.csv").read_text(encoding="utf-8")
    import io
    stream=io.StringIO(newline="");w=csv.writer(stream)
    w.writerow(["date","account","campaign_id","impressions","clicks","spend","conversions","qualified_conversions"])
    for i in range(42):
        day=dt.date(2025,1,1)+dt.timedelta(days=i)
        for c in range(2):
            spend=60 if day.weekday()>=5 else 100
            w.writerow([day.isoformat(),"demo",f"example-{c+1}",1000,100,spend,5+c,2+c])
    return stream.getvalue()

def analyze_request(req):
    kind=req.get("kind","quick")
    if kind not in ("quick","history"):raise ValueError("Choose quick or historical analysis")
    demo=req.get("demo") is True
    raw=demo_text(kind) if demo else req.get("csv")
    if not isinstance(raw,str) or not raw.strip() or len(raw.encode("utf-8"))>MAX_CSV:raise ValueError("Choose a non-empty CSV up to 5 MiB")
    if raw.count("\n")>MAX_ROWS:raise ValueError("CSV exceeds the row limit")
    currency=req.get("currency","USD")
    if not isinstance(currency,str) or not re.fullmatch(r"[A-Za-z]{3}",currency):raise ValueError("Currency must be a three-letter code")
    currency=currency.upper()
    # Private temporary directory. Raw input is never retained by the server after this request.
    with tempfile.TemporaryDirectory(prefix="performance-local-") as tmp:
        folder=Path(tmp);path=folder/"input.csv";path.write_text(raw,encoding="utf-8")
        out=folder/"report"
        if kind=="quick":
            target_cpa=positive_number(req.get("target_cpa"),"target CPA")
            target_roas=positive_number(req.get("target_roas"),"target ROAS")
            mode=req.get("mode","Balanced")
            if mode not in analyze.MODE_PRIORITIES:raise ValueError("Invalid operating mode")
            window=small_int(req.get("window",7),"window",1,15)
            rows,warnings=analyze.read_csv(path)
            names=sorted({row["campaign"] for row in rows})
            if len(rows)>MAX_ROWS or len(names)>MAX_CAMPAIGNS:raise ValueError("GUI size limit; use the direct CLI for larger exports")
            aliases={v:f"Campaign {i+1:03d}" for i,v in enumerate(names)}
            for row in rows:row["campaign"]=aliases[row["campaign"]]
            data=analyze.analyze(rows,warnings,target_cpa,target_roas,currency,window)
            data["operating_mode"]=mode
            analyze.report(data,out,demo)
            files={"report.html":(out/"report.html").read_text(encoding="utf-8"),
                   "metrics.json":(out/"metrics.json").read_text(encoding="utf-8"),"report.md":(out/"report.md").read_text(encoding="utf-8")}
        else:
            from zoneinfo import ZoneInfo
            zone=ZoneInfo(req.get("timezone","UTC"))
            asof=history.stamp(req.get("as_of",""))
            lag=small_int(req.get("lag_days"),"maturity lag",0,365)
            train=small_int(req.get("train_days",14),"training window",3,365)
            horizon=small_int(req.get("horizon_days",7),"outcome window",1,365)
            event_window=small_int(req.get("event_window",7),"operation window",1,365)
            min_cv=positive_number(req.get("min_conversions",10),"minimum conversions",True)
            if min_cv<1:raise ValueError("Minimum conversions must be at least one")
            pseudo=history.Pseudonymizer(secrets.token_bytes(32),"local-session")
            series,strict=history.read_daily(path,pseudo,zone)
            if any((max(g)-min(g)).days>1095 for g in series.values()):raise ValueError("History span exceeds three years")
            if len(series)>MAX_CAMPAIGNS or sum((max(g)-min(g)).days+1 for g in series.values())>MAX_HISTORY_CELLS:raise ValueError("GUI history size limit; use the direct CLI for larger exports")
            # Optional operations are local-only. Their detail is excluded from AI payload.
            operation_text=req.get("operations","")
            if operation_text:
                if not isinstance(operation_text,str) or len(operation_text.encode("utf-8"))>MAX_CSV or operation_text.count("\n")>MAX_ROWS:raise ValueError("Operation CSV exceeds 5 MiB / row limit")
                opfile=folder/"operations.csv";opfile.write_text(operation_text,encoding="utf-8")
                ops=history.read_ops(opfile,pseudo,zone)
            else:ops=[]
            args=argparse.Namespace(train_days=train,horizon_days=horizon,lag_days=lag,event_window=event_window,
                                     min_conversions=min_cv,currency=currency,timezone=req.get("timezone","UTC"),verified_daily_budgets=False,detail=False)
            data,_=history_summary.build_compact(series,ops,asof,zone,args,strict)
            files={"report.html":history_summary.render_summary(data),"metrics.json":json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)}
        # Keep only anonymous output, not CSV or alias lookup.
        preview=minimized_summary(kind,data)
        return {"kind":kind,"demo":demo,"data":data,"files":files,"ai_summary":preview}

def validate_endpoint(url):
    if not isinstance(url,str) or len(url)>500 or any(ord(c)<33 for c in url):raise ValueError("Invalid endpoint")
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.fragment or u.query or not u.path or u.path=="/":
        raise ValueError("Use an explicit HTTPS API URL without credentials, query or fragment")
    try:port=u.port
    except ValueError:raise ValueError("Invalid HTTPS endpoint port") from None
    if port is not None and not 1<=port<=65535:raise ValueError("Invalid HTTPS endpoint port")
    host=u.hostname.lower().rstrip(".")
    if host=="localhost" or host.endswith((".localhost",".local",".internal")):raise ValueError("Private/local API endpoints are not allowed")
    try:
        if not ipaddress.ip_address(host).is_global:raise ValueError("Private/local API endpoints are not allowed")
    except ValueError as ex:
        # Reject parsed non-global IP; allow DNS hostnames only after resolution at send time.
        try:ipaddress.ip_address(host)
        except ValueError:pass
        else:raise ex
    return url

def public_addresses(host,port):
    addresses=socket.getaddrinfo(host,port,type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):
        raise ValueError("API hostname must resolve to public addresses")
    return addresses

class PublicHTTPSConnection(http.client.HTTPSConnection):
    """Connect only to the validated addresses; TLS authenticates original host."""
    def connect(self):
        addresses=public_addresses(self.host,self.port)
        last_error=None
        for family,kind,proto,_,sockaddr in addresses:
            sock=socket.socket(family,kind,proto)
            try:
                sock.settimeout(self.timeout);sock.connect(sockaddr)
                self.sock=self._context.wrap_socket(sock,server_hostname=self.host)
                return
            except OSError as exc:
                last_error=exc;sock.close()
        raise OSError("Could not establish public HTTPS connection") from last_error

def prepare_review(summary,provider,endpoint,model):
    endpoint=validate_endpoint(endpoint)
    if provider not in ("openai_compatible","anthropic"):raise ValueError("Choose a supported API protocol")
    if not isinstance(model,str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}",model):raise ValueError("Provide a valid model identifier")
    content=json.dumps(summary,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    if provider=="openai_compatible":
        body={"model":model,"messages":[{"role":"system","content":SYSTEM},{"role":"user","content":content}],"max_tokens":1000}
        headers={"Content-Type":"application/json","Accept":"application/json","User-Agent":"AI-Performance-Analyst/1.5.2","Authorization":"Bearer [your token]"}
    else:
        body={"model":model,"system":SYSTEM,"messages":[{"role":"user","content":content}],"max_tokens":1000}
        headers={"Content-Type":"application/json","Accept":"application/json","User-Agent":"AI-Performance-Analyst/1.5.2","x-api-key":"[your token]","anthropic-version":"2023-06-01"}
    exact=json.dumps(body,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    if len(exact.encode())>32768:raise ValueError("Aggregate payload exceeds bounded preview")
    return {"provider":provider,"endpoint":endpoint,"headers":headers,"body":exact}

def perform_review(preview,token):
    if not isinstance(token,str) or not token or len(token)>2048 or any(ord(c)<33 or ord(c)>126 for c in token):
        raise ValueError("Provide a valid API token without whitespace")
    u=urllib.parse.urlsplit(validate_endpoint(preview["endpoint"]))
    headers={"Content-Type":"application/json","Accept":"application/json","User-Agent":"AI-Performance-Analyst/1.5.2"}
    if preview["provider"]=="openai_compatible":headers["Authorization"]="Bearer "+token
    else:headers.update({"x-api-key":token,"anthropic-version":"2023-06-01"})
    # Direct certificate-verified TLS with original hostname and validated public sockets.
    # No HTTP proxy, automatic redirect, cookie jar, retry, or token in URL.
    conn=PublicHTTPSConnection(u.hostname,u.port or 443,timeout=30,context=ssl.create_default_context())
    try:
        conn.request("POST",u.path,body=preview["body"].encode("utf-8"),headers=headers)
        response=conn.getresponse()
        if not 200<=response.status<300:raise ValueError("Provider returned a non-success response; redirects are refused")
        raw=response.read(MAX_RESPONSE+1)
        if len(raw)>MAX_RESPONSE:raise ValueError("Provider response exceeded the size limit")
        result=json.loads(raw.decode("utf-8"))
        if preview["provider"]=="openai_compatible":value=result["choices"][0]["message"]["content"]
        else:value="\n".join(x["text"] for x in result["content"] if x.get("type")=="text")
        if not isinstance(value,str):raise ValueError("Unsupported provider response")
        return value.replace(token,"[redacted]")[:24000]
    except (OSError,TimeoutError,KeyError,IndexError,TypeError,UnicodeError,json.JSONDecodeError,http.client.HTTPException):
        raise ValueError("Provider request failed. Check endpoint, model, token, quota and HTTPS settings. No error body was retained.") from None
    finally:conn.close()

class State:
    def __init__(self):
        self.token=secrets.token_urlsafe(32);self.lock=threading.Lock();self.analysis=None;self.preview=None
    def get_analysis(self,req):
        with self.lock:
            self.analysis=None;self.preview=None
            result=analyze_request(req)
            self.analysis=result
            return {"kind":result["kind"],"demo":result["demo"],"data":result["data"],"files":list(result["files"])}
    def new_preview(self,req):
        with self.lock:
            self.preview=None
            if self.analysis is None:raise ValueError("Run a local analysis first")
            preview=prepare_review(self.analysis["ai_summary"],req.get("provider"),req.get("endpoint"),req.get("model"))
            preview_id=secrets.token_urlsafe(24)
            self.preview={"id":preview_id,"value":preview}
            return {"id":preview_id,**preview}
    def consume_review(self,req):
        if req.get("consent") is not True:raise ValueError("Explicit permission is required")
        with self.lock:
            pending=self.preview
            if pending is None or not isinstance(req.get("id"),str) or not secrets.compare_digest(req["id"],pending["id"]):
                raise ValueError("Preview expired; request a fresh preview")
            self.preview=None
        return {"review":perform_review(pending["value"],req.get("token"))}
    def download(self,req):
        name=req.get("name")
        with self.lock:
            if not self.analysis or name not in self.analysis["files"]:raise ValueError("No report available")
            return {"name":name,"text":self.analysis["files"][name]}
    def clear(self):
        with self.lock:self.analysis=None;self.preview=None
        return {"cleared":True}

class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    def log_message(self,*args):pass
    def setup(self):
        super().setup();self.connection.settimeout(20)
    @property
    def state(self):return self.server.state
    def valid_host(self):
        return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}"
    def send_bytes(self,status,body,ctype):
        self.send_response(status);self.send_header("Content-Type",ctype);self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store");self.send_header("Pragma","no-cache")
        self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","no-referrer");self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-src blob:; img-src 'self' blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header("Cross-Origin-Resource-Policy","same-origin");self.send_header("Permissions-Policy","camera=(), microphone=(), geolocation=()")
        self.end_headers();self.wfile.write(body)
    def send_json(self,status,obj):
        self.send_bytes(status,json.dumps(obj,ensure_ascii=False,allow_nan=False).encode("utf-8"),"application/json; charset=utf-8")
    def do_GET(self):
        if not self.valid_host():return self.send_json(403,{"error":"Invalid local host"})
        # Top-level navigation from a browser extension or link is safe under SOP;
        # cross-origin subresources and all unauthorized POSTs remain blocked.
        site=self.headers.get("Sec-Fetch-Site")
        navigation=self.path=="/" and self.headers.get("Sec-Fetch-Mode")=="navigate" and self.headers.get("Sec-Fetch-Dest")=="document"
        if site not in (None,"none","same-origin") and not navigation:return self.send_json(403,{"error":"Cross-origin access denied"})
        if self.path=="/":
            doc=(ROOT/"app"/"index.html").read_text(encoding="utf-8").replace("__SESSION_TOKEN__",html.escape(self.state.token,quote=True))
            return self.send_bytes(200,doc.encode(),"text/html; charset=utf-8")
        key=self.path.lstrip("/")
        if key in ASSETS:
            ctype,p=ASSETS[key];return self.send_bytes(200,p.read_bytes(),ctype)
        return self.send_json(404,{"error":"Not found"})
    def do_POST(self):
        expected=f"http://127.0.0.1:{self.server.server_port}"
        token=self.headers.get("X-Local-Session","")
        if (not self.valid_host() or self.headers.get("Origin")!=expected or not secrets.compare_digest(token,self.state.token)
                or self.headers.get("Sec-Fetch-Site") not in (None,"same-origin")):
            return self.send_json(403,{"error":"Local session or origin check failed"})
        if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Type","").split(";")[0]!="application/json":
            return self.send_json(415,{"error":"Expected bounded JSON"})
        try:
            n=int(self.headers.get("Content-Length",""))
            if n<0 or n>MAX_JSON:return self.send_json(413,{"error":"Upload exceeds request limit"})
            raw=self.rfile.read(n)
            if len(raw)!=n:raise ValueError("Incomplete request")
            req=json.loads(raw.decode("utf-8"))
            if not isinstance(req,dict):raise ValueError("Expected object")
        except (TypeError,ValueError,UnicodeError,TimeoutError):return self.send_json(400,{"error":"Malformed JSON request"})
        methods={"/api/analyze":self.state.get_analysis,"/api/preview":self.state.new_preview,"/api/review":self.state.consume_review,"/api/download":self.state.download,"/api/clear":lambda _:self.state.clear()}
        if self.path not in methods:return self.send_json(404,{"error":"Not found"})
        try:
            response=methods[self.path](req)
            return self.send_json(200,response)
        except Exception:
            # Do not echo raw values, paths, provider response bodies, tokens or stack traces.
            return self.send_json(400,{"error":"Request failed. Check the documented CSV schema, fields, local session, or API settings. No raw error details were logged."})
    def do_OPTIONS(self):return self.send_json(403,{"error":"Cross-origin access denied"})

class LocalServer(ThreadingHTTPServer):
    def handle_error(self,request,client_address):
        # Do not write request bodies, exception contexts or credentials to console.
        pass

def make_server(port=8765):
    server=LocalServer(("127.0.0.1",port),Handler);server.state=State()
    server.daemon_threads=True
    return server

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--port",type=int,default=8765);p.add_argument("--no-browser",action="store_true")
    a=p.parse_args()
    try:
        server=make_server(a.port)
    except OSError:
        p.exit(2,"Unable to bind local port; choose a different --port.\n")
    url=f"http://127.0.0.1:{server.server_port}/"
    print(f"AI Performance Analyst local session: {url}\nCtrl+C to stop. No network review runs without explicit permission.",flush=True)
    if not a.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=="__main__":main()
