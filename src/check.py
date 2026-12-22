#!/usr/bin/env python3
"""Fresh seed required. Tests against direct backend or published APIG."""
import json, os, sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError

direct = "--direct" in sys.argv
base = os.environ.get("BASE_URL", "http://127.0.0.1:8080").rstrip("/")
code = os.environ.get("BUYER_CODE", "")
if not direct and (not base.startswith("https://") or not code):
    sys.exit("Set HTTPS BASE_URL and BUYER_CODE.")
def call(method, path, expected, data=None, protected=False, stage="release", predicate=lambda x: True):
    prefix = "/internal/" + stage if direct else "/v1"
    headers = {"Content-Type":"application/json"}
    if not direct and protected:
        headers["X-Apig-AppCode"] = code
    if not direct and stage == "dev":
        headers["X-Stage"] = "DEV"
    req = Request(base + prefix + path, data=None if data is None else json.dumps(data).encode(),
                  headers=headers, method=method)
    try:
        with urlopen(req, timeout=12) as resp:
            status, body = resp.status, resp.read()
    except HTTPError as e:
        status, body = e.code, e.read()
    parsed = json.loads(body)
    if status != expected or not predicate(parsed):
        raise AssertionError(f"{method} {path}: expected {expected}; got {status} {parsed}")
    print(f"PASS {method} {stage} {path}: {status} {json.dumps(parsed)}")
    return parsed

call("GET","/products",200,predicate=lambda x: len(x["items"])==3 and x["stage"]=="release")
call("GET","/inventory/KB-100",200,predicate=lambda x:x["stock"]==12)
call("GET","/inventory/NO-SKU",404,predicate=lambda x:x["error"]=="SKU_NOT_FOUND")
order = {"order_id":"LAB-001","sku":"KB-100","quantity":2}
call("POST","/orders",201,order,True,predicate=lambda x:x["total_cents"]==240000 and x["status"]=="CONFIRMED")
call("GET","/orders/LAB-001",200,protected=True,predicate=lambda x:x["quantity"]==2)
call("POST","/orders",200,order,True,predicate=lambda x:x["order_id"]=="LAB-001")
call("GET","/inventory/KB-100",200,predicate=lambda x:x["stock"]==10)
call("POST","/orders",409,{**order,"quantity":3},True,predicate=lambda x:x["error"]=="ORDER_ID_CONFLICT")
call("POST","/orders",409,{"order_id":"LAB-002","sku":"KB-100","quantity":100},True,predicate=lambda x:x["error"]=="INSUFFICIENT_STOCK")
call("POST","/orders",400,{**order,"quantity":0},True,predicate=lambda x:x["error"]=="INVALID_ORDER")
if direct or "--dev" in sys.argv:
    call("GET","/inventory/KB-100",200,stage="dev",predicate=lambda x:x["stock"]==112 and x["stage"]=="dev")
print("ALL CHECKS PASSED")
