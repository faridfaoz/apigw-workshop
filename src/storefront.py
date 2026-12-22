#!/usr/bin/env python3
"""Loopback-only demo console. APIG credential stays in this process."""
import json, os, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

BASE = os.environ["BASE_URL"].rstrip("/")
CODE = os.environ["BUYER_CODE"]
if not BASE.startswith("https://"):
    raise SystemExit("Use an HTTPS APIG endpoint")
HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Nova Shop API Lab</title>
<style>body{font:16px system-ui;max-width:850px;margin:50px auto;padding:0 20px;background:#f4f6fa;color:#172334}
section{background:white;border:1px solid #dce3ec;padding:20px;border-radius:12px;margin:16px 0}
button,input,select{font:inherit;padding:9px;border-radius:6px;border:1px solid #bac5d3;margin:4px}
button{background:#174b8c;color:white;cursor:pointer}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#18253a;color:#cde6ff;padding:16px;border-radius:8px}
label{display:inline-block;margin:6px}h1{margin-bottom:4px}</style></head><body>
<h1>Nova Shop</h1><p>API Gateway workshop • synthetic MXN transactions</p>
<section><h2>Catalog and inventory</h2><button onclick="call('GET','/v1/products')">Load catalog</button>
<label>SKU <select id="sku"><option>KB-100</option><option>MS-200</option><option>HD-300</option></select></label>
<button onclick="call('GET','/v1/inventory/'+sku.value)">Check stock</button></section>
<section><h2>Orders</h2><label>Order ID <input id="oid" value="WEB-001" maxlength="48"></label>
<label>Quantity <input id="qty" type="number" min="1" max="100" value="1"></label>
<button onclick="call('POST','/v1/orders',{order_id:oid.value,sku:sku.value,quantity:Number(qty.value)})">Place order</button>
<button onclick="call('GET','/v1/orders/'+encodeURIComponent(oid.value))">Get order</button></section>
<section><h2>Gateway response</h2><pre id="out">Select an action.</pre></section>
<script>
async function call(method,path,data){
 const out=document.getElementById('out');out.textContent='Calling '+method+' '+path+'...';
 try{
 const r=await fetch(path,{method,headers:{'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined});
 const body=await r.text();let pretty=body;try{pretty=JSON.stringify(JSON.parse(body),null,2)}catch(e){}
 out.textContent=method+' '+path+'\\nHTTP '+r.status+'\\n'+pretty;
 }catch(e){out.textContent=String(e);}
}
</script></body></html>"""
class UI(BaseHTTPRequestHandler):
    def do_GET(self): self.route()
    def do_POST(self): self.route()
    def send(self,status,body,content_type):
        self.send_response(status);self.send_header("Content-Type",content_type)
        self.send_header("Cache-Control","no-store");self.send_header("Content-Length",str(len(body)))
        self.end_headers();self.wfile.write(body)
    def route(self):
        # Prevent cross-origin actions against the local proxy.
        if self.headers.get("Host") not in ("127.0.0.1:8501","localhost:8501") or (
            self.headers.get("Origin") not in (None,"http://127.0.0.1:8501","http://localhost:8501")):
            return self.send(403,b'{"error":"FORBIDDEN"}',"application/json")
        path=urlsplit(self.path).path
        if self.command=="GET" and path=="/":
            return self.send(200,HTML.encode(),"text/html; charset=utf-8")
        allowed=(self.command=="GET" and re.fullmatch(r"/v1/(products|inventory/[A-Za-z0-9_-]+|orders/[A-Za-z0-9_-]+)",path)
                 or self.command=="POST" and path=="/v1/orders")
        if not allowed:
            return self.send(404,b'{"error":"NOT_FOUND"}',"application/json")
        data=None
        if self.command=="POST":
            try: size=int(self.headers.get("Content-Length","0"))
            except ValueError: size=0
            if not 0<size<=8192 or self.headers.get("Content-Type")!="application/json":
                return self.send(400,b'{"error":"INVALID_BODY"}',"application/json")
            data=self.rfile.read(size)
        headers={"Content-Type":"application/json"}
        if path.startswith("/v1/orders"): headers["X-Apig-AppCode"]=CODE
        try:
            with urlopen(Request(BASE+path,data=data,headers=headers,method=self.command),timeout=12) as r:
                self.send(r.status,r.read(),"application/json")
        except HTTPError as e:
            self.send(e.code,e.read(),"application/json")
        except (URLError,TimeoutError):
            self.send(502,b'{"error":"GATEWAY_UNREACHABLE"}',"application/json")

ThreadingHTTPServer(("127.0.0.1",8501),UI).serve_forever()
