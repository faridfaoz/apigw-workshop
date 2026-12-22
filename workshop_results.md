# Workshop results — reference output

Reference outputs from the live run of this workshop (Huawei Cloud region `la-north-2`, 22–23 December 2026), re-verified end-to-end by the clean v1.2 reproduction of 23 December 2026 (fresh gateway, private connectivity only). Compare your own run against these outputs. IDs, hostnames and timestamps are runtime-specific; status codes, error codes and business values must match.

## Lab 1 — Backend deployment and direct acceptance test

Health check after starting the systemd service:

```json
{"status":"ok","service":"shop"}
```

Direct catalog read (before any purchase):

```json
{"stage":"release","currency":"MXN","items":[
 {"sku":"HD-300","name":"USB-C headset","price_cents":80000},
 {"sku":"KB-100","name":"Mechanical keyboard","price_cents":120000},
 {"sku":"MS-200","name":"Wireless mouse","price_cents":45000}
]}
```

Isolated acceptance run (`BASE_URL=http://127.0.0.1:18080 python3 check.py --direct`) — identical output was later produced against the real gateway:

```text
PASS GET release /products: 200 {"stage": "release", "currency": "MXN", "items": [{"sku": "HD-300", "name": "USB-C headset", "price_cents": 80000}, {"sku": "KB-100", "name": "Mechanical keyboard", "price_cents": 120000}, {"sku": "MS-200", "name": "Wireless mouse", "price_cents": 45000}]}
PASS GET release /inventory/KB-100: 200 {"stage": "release", "sku": "KB-100", "stock": 12}
PASS GET release /inventory/NO-SKU: 404 {"error": "SKU_NOT_FOUND"}
PASS POST release /orders: 201 {"stage": "release", "order_id": "LAB-001", "sku": "KB-100", "quantity": 2, "total_cents": 240000, "status": "CONFIRMED"}
PASS GET release /orders/LAB-001: 200 {"stage": "release", "order_id": "LAB-001", "sku": "KB-100", "quantity": 2, "total_cents": 240000, "status": "CONFIRMED"}
PASS POST release /orders: 200 {"stage": "release", "order_id": "LAB-001", "sku": "KB-100", "quantity": 2, "total_cents": 240000, "status": "CONFIRMED"}
PASS GET release /inventory/KB-100: 200 {"stage": "release", "sku": "KB-100", "stock": 10}
PASS POST release /orders: 409 {"error": "ORDER_ID_CONFLICT"}
PASS POST release /orders: 409 {"error": "INSUFFICIENT_STOCK"}
PASS POST release /orders: 400 {"error": "INVALID_ORDER"}
PASS GET dev /inventory/KB-100: 200 {"stage": "dev", "sku": "KB-100", "stock": 112}
ALL CHECKS PASSED
```

## Lab 2 — Gateway and first client requests

| Test | Expected (observed) |
|---|---|
| `GET /v1/status` | 200, configured mock JSON |
| `GET /v1/products` | 200, 3 products sorted HD-300, KB-100, MS-200 |
| `GET /v1/inventory/KB-100` | 200, `{"stage":"release","sku":"KB-100","stock":12}` |
| `GET /v1/inventory/NO-SKU` | 404, `{"error":"SKU_NOT_FOUND"}` (backend business error) |

## Lab 3 — Authentication negative tests (before any purchase)

| Test | Expected (observed) |
|---|---|
| Missing AppCode | **401 APIG.0303** "Incorrect app authentication information: Authorization header is missing" |
| Invalid AppCode | **401 APIG.0303** "app not found with specified appCode" |
| viewer_app POST order | **403 APIG.0304** "The app is not authorized to access the API" (403, not 401) |
| buyer_app GET LAB-001 | 401/404 — authorized at gateway, backend returns `ORDER_NOT_FOUND` (order not yet created) |

No order exists and inventory remains 12 afterwards. A newly generated AppCode can take roughly half a minute to become effective on the data plane.

## Lab 4 — End-to-end transaction and data reconciliation

Acceptance run through the gateway (`python3 check.py`): 10 PASS lines (no DEV check) ending in `ALL CHECKS PASSED`. Order creation response:

```json
{"stage":"release","order_id":"LAB-001","sku":"KB-100","quantity":2,"total_cents":240000,"status":"CONFIRMED"}
```

Database reconciliation on ECS:

```text
order_id  sku     quantity  total_cents  status
LAB-001   KB-100  2         240000       CONFIRMED

sku     stock
HD-300  8
KB-100  10
MS-200  30
```

Replay of the exact same POST returns 200 with the original order and does not decrement stock (idempotency by order ID, not an APIG feature).

## Lab 5 — Publish to DEV and RELEASE

Same API definition, two environments via the `stage` variable:

```json
{"stage":"release","sku":"KB-100","stock":10}
{"stage":"dev","sku":"KB-100","stock":112}
```

Calling an API in an environment where it is not published: **404 APIG.0101** "The API does not exist or has not been published in the environment". If the optional storefront purchase was made, RELEASE stock is 9 instead of 10; DEV stays 112.

## Lab 6 — API policies

Throttling burst (catalog_limit, 3 requests/minute): first three calls 200, every further call inside the window **429** with body:

```json
{"error_msg":"The throttling threshold has been reached: policy api over ratelimit,limit:3,time:1 minute","error_code":"APIG.0308"}
```

After one full period, catalog returns 200 again.

IP blacklist (inventory_deny_test bound to get_inventory in RELEASE): calls from the blacklisted source return **403 APIG.0402**:

```json
{"error_msg":"The IP address is not authorized to access the API"}
```

DEV is not affected; unbinding the policy restores 200. Live-run note: when the client is an ECS in the same VPC, the gateway may see the client's private IP (e.g. `192.168.0.96`), not the EIP — confirm the source from the access log before writing IP policies.

## Lab 7 — Monitoring, failure and recovery

Backend access log line (correlates with the LTS access log via the gateway request ID):

```json
{"method": "GET", "path": "/internal/release/products", "status": 200, "gateway_request_id": "34d93e77ee96d6398cf2e21f6d0b559c"}
```

Failure injection (`sudo systemctl stop nova-shop`): mock stays 200; catalog returns **502 APIG.0202** `{"error_msg":"Backend unavailable"}`. The 502 appears in the LTS access log and Cloud Eye statistics as a 5xx count, with no corresponding backend request. After restart, catalog returns 200 and inventory remains 10 (or 9 after the storefront purchase) because SQLite persists.

## Acceptance checklist

From the live run and the clean v1.2 reproduction:

| ID | Evidence | Acceptance | Result |
|---|---|---|---|
| A01 | Backend health and direct script | 11 checks pass locally | PASS — 11/11, ALL CHECKS PASSED |
| A02 | Group / API list | 5 published REST APIs | PASS — 5 APIs; get_inventory in RELEASE+DEV, others RELEASE |
| A03 | Mock and catalog calls | 200, exact catalog seed | PASS — mock JSON 200; catalog 200, 3 items sorted |
| A04 | Path parameter | Known SKU 200; unknown SKU 404 | PASS — KB-100 stock 12; NO-SKU 404 SKU_NOT_FOUND |
| A05 | Auth negative | Anonymous/invalid denied, viewer POST denied | PASS — 401 APIG.0303, 403 APIG.0304 |
| A06 | Gateway check.py output | 10 checks pass, order created, stock 10 | PASS — 10/10 through gateway, ALL CHECKS PASSED |
| A07 | Database query | LAB-001 confirmed, total_cents 240000 | PASS — exact row CONFIRMED 240000 |
| A08 | Environments | RELEASE 10 (or 9); DEV 112 | PASS — RELEASE 10, DEV 112 via X-Stage |
| A09 | Throttling burst | At least one 429; later 200 | PASS — 3×200 then 429 APIG.0308; 200 after window |
| A10 | IP restriction | RELEASE denied; DEV not affected; unbind restores | PASS — 403 APIG.0402; DEV 200; unbind → 200 |
| A11 | LTS metrics/logs | Calls, errors and relevant fields observed | PASS — access log lines with client IP, request ID, upstream; statistics 2xx/4xx/5xx |
| A12 | Fault and recovery | Mock stays up; backend fails and recovers | PASS — mock 200, products 502 APIG.0202, recovery 200, stock persisted |
| A13 | Optional storefront | Browser creates WEB-001 through gateway | PASS — WEB-001 201 total 120000 via loopback proxy; stock 10→9; state reset afterwards |
| A14 | Optional channel | Healthy member, same catalog | NOT EXECUTED — optional; requires second backend to be meaningful |
| A15 | Cleanup | No unintended billable resources remain | PASS — unused pre-created EIP deleted; policies unbound; temp files removed; gateway intentionally left configured and running |
