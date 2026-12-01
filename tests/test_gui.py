import io, json, pathlib, re, sys, threading, unittest
from http.client import HTTPConnection
from unittest.mock import patch,Mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import app as gui

CSV="date,campaign,impressions,clicks,spend,conversions\n2025-01-01,SECRET-ID,100,10,20,1\n2025-01-02,SECRET-ID,100,10,22,1\n"

class Unit(unittest.TestCase):
    def test_minimal_private_payload(self):
        with patch("app.PublicHTTPSConnection",side_effect=AssertionError("offline path must not touch network")):
            a=gui.analyze_request({"csv":CSV,"currency":"USD","kind":"quick"})
            self.assertNotIn("SECRET-ID",json.dumps(a))
            p=gui.prepare_review(a["ai_summary"],"openai_compatible","https://api.example.com/v1/chat/completions","demo-model")
        body=json.loads(p["body"])
        content=json.loads(body["messages"][1]["content"])
        self.assertEqual(content["account"]["current"]["spend"],22)
        self.assertNotIn("Campaign 001",p["body"]);self.assertNotIn("SECRET-ID",p["body"])
        self.assertNotIn("2025-01-01",p["body"])
    def test_history_demo_is_offline(self):
        with patch("app.PublicHTTPSConnection",side_effect=AssertionError("offline path must not touch network")):
            a=gui.analyze_request({"kind":"history","demo":True,"timezone":"UTC","as_of":"2025-03-01T00:00:00Z","lag_days":3})
            self.assertIn("retrospective",a["data"]["history_mode"])
            self.assertGreater(a["data"]["windows"]["total"],0)
            p=gui.prepare_review(a["ai_summary"],"anthropic","https://api.example.com/v1/messages","demo-model")
            self.assertNotIn("acct_",p["body"]);self.assertNotIn("camp_",p["body"]);self.assertNotIn("example-",p["body"])
    def test_https_validation(self):
        bad=["http://example.com/v1","https://user:token@example.com/v1","https://example.com/v1?token=x","https://example.com/v1#x","https://localhost/v1","https://127.0.0.1/v1","https://[::1]/v1","https://10.0.0.1/v1","https://192.168.1.1/v1","https://some.local/v1"]
        for u in bad:
            with self.subTest(url=u),self.assertRaises(ValueError):gui.validate_endpoint(u)
        self.assertEqual(gui.validate_endpoint("https://api.example.com/v1/messages"),"https://api.example.com/v1/messages")
        with patch("app.socket.getaddrinfo",return_value=[(None,None,None,None,("127.0.0.1",443))]):
            with self.assertRaises(ValueError):gui.public_addresses("example.com",443)
    def test_exact_body_no_redirect(self):
        p=gui.prepare_review({"summary":"synthetic only"},"openai_compatible","https://example.com/v1/chat/completions","fake")
        with patch("app.PublicHTTPSConnection") as C:
            c=C.return_value;response=Mock(status=302);c.getresponse.return_value=response
            with self.assertRaises(ValueError):gui.perform_review(p,"FAKE_TOKEN")
            c.request.assert_called_once()
            args,kwargs=c.request.call_args
            self.assertEqual(args,("POST","/v1/chat/completions"));self.assertEqual(kwargs["body"],p["body"].encode())
            self.assertEqual(kwargs["headers"]["Authorization"],"Bearer FAKE_TOKEN")
            response.read.assert_not_called();c.close.assert_called_once()
    def test_response_redaction_anthropic(self):
        p=gui.prepare_review({"summary":"synthetic"},"anthropic","https://example.com/v1/messages","fake")
        with patch("app.PublicHTTPSConnection") as C:
            c=C.return_value;r=Mock(status=200);r.read.return_value=b'{"content":[{"type":"text","text":"FAKE_TOKEN <script>"}]}';c.getresponse.return_value=r
            self.assertEqual(gui.perform_review(p,"FAKE_TOKEN"),"[redacted] <script>")
            self.assertEqual(c.request.call_args.kwargs["headers"]["x-api-key"],"FAKE_TOKEN")
    def test_upload_cap(self):
        with self.assertRaises(ValueError):gui.analyze_request({"csv":"x"*(gui.MAX_CSV+1)})

class LocalHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=gui.make_server(0);cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.port=cls.server.server_port;cls.origin=f"http://127.0.0.1:{cls.port}"
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join()
    def req(self,method,path,data=None,headers=None):
        c=HTTPConnection("127.0.0.1",self.port,timeout=10)
        try:
            c.request(method,path,body=json.dumps(data) if data is not None else None,headers=headers or {})
            r=c.getresponse();return r.status,r.headers,r.read()
        finally:c.close()
    def post(self,path,data,extra=None):
        headers={"Origin":self.origin,"X-Local-Session":self.server.state.token,"Content-Type":"application/json","Sec-Fetch-Site":"same-origin"}
        headers.update(extra or {})
        status,_,raw=self.req("POST",path,data,headers);return status,json.loads(raw)
    def test_page_and_local_demo(self):
        with patch("app.PublicHTTPSConnection",side_effect=AssertionError("unexpected network")):
            status,h,b=self.req("GET","/")
            self.assertEqual(status,200);self.assertIn(b"local-session",b);self.assertIn(self.server.state.token.encode(),b)
            self.assertIn("default-src 'none'",h["Content-Security-Policy"]);self.assertEqual(h["Cache-Control"],"no-store")
            self.assertNotIn(b'https://cdn',b)
            for asset in ("/app.js","/style.css"):self.assertEqual(self.req("GET",asset)[0],200)
            status,d=self.post("/api/analyze",{"kind":"quick","demo":True})
            self.assertEqual(status,200);self.assertTrue(d["demo"])
            self.assertEqual(self.post("/api/download",{"name":"report.html"})[0],200)
    def test_rebinding_origin_session_and_options(self):
        self.assertEqual(self.req("GET","/",headers={"Host":"evil.test"})[0],403)
        self.assertEqual(self.req("GET","/",headers={"Sec-Fetch-Site":"cross-site","Sec-Fetch-Mode":"navigate","Sec-Fetch-Dest":"document"})[0],200)
        self.assertEqual(self.req("GET","/app.js",headers={"Sec-Fetch-Site":"cross-site"})[0],403)
        self.assertEqual(self.post("/api/analyze",{"demo":True},{"Origin":"https://evil.test"})[0],403)
        self.assertEqual(self.post("/api/analyze",{"demo":True},{"X-Local-Session":"wrong"})[0],403)
        self.assertEqual(self.post("/api/analyze",{"demo":True},{"Sec-Fetch-Site":"cross-site"})[0],403)
        self.assertEqual(self.req("OPTIONS","/api/analyze")[0],403)
    def test_consent_preview_and_one_shot(self):
        with patch("app.perform_review",return_value="AI SYNTHETIC") as review:
            self.post("/api/clear",{})
            self.assertEqual(self.post("/api/review",{"consent":True,"id":"no","token":"FAKE"})[0],400);review.assert_not_called()
            self.assertEqual(self.post("/api/analyze",{"csv":CSV,"kind":"quick"})[0],200)
            status,p=self.post("/api/preview",{"provider":"openai_compatible","endpoint":"https://example.com/v1/chat/completions","model":"fake"})
            self.assertEqual(status,200);self.assertNotIn("SECRET-ID",p["body"]);review.assert_not_called()
            self.assertEqual(self.post("/api/review",{"consent":False,"id":p["id"],"token":"FAKE"})[0],400);review.assert_not_called()
            self.assertEqual(self.post("/api/review",{"consent":True,"id":p["id"],"token":"FAKE"})[1]["review"],"AI SYNTHETIC")
            review.assert_called_once()
            self.assertEqual(review.call_args.args[0]["body"],p["body"])
            self.assertEqual(self.post("/api/review",{"consent":True,"id":p["id"],"token":"FAKE"})[0],400)
            self.assertEqual(review.call_count,1);self.assertIsNone(self.server.state.preview)
            self.assertNotIn("FAKE",repr(self.server.state.__dict__))
    def test_preview_invalidated_by_new_analysis_and_clear(self):
        self.post("/api/analyze",{"demo":True})
        status,p=self.post("/api/preview",{"provider":"openai_compatible","endpoint":"https://example.com/v1/chat/completions","model":"fake"})
        self.assertEqual(status,200)
        self.post("/api/analyze",{"demo":True})
        self.assertEqual(self.post("/api/review",{"consent":True,"id":p["id"],"token":"FAKE"})[0],400)
        self.post("/api/clear",{});self.assertEqual(self.post("/api/download",{"name":"report.html"})[0],400)
if __name__=="__main__":unittest.main()
