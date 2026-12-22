# Huawei Cloud API Gateway (APIG) — Hands-on workshop

**Nova Shop | API management for an e-commerce platform**  
Audience: solution architects, developers, platform engineers and API operators  
Duration: approximately 3.5–4 hours (prepare APIG/ECS in advance to avoid provisioning delays)  
Version: 1.2 | Documentation reviewed: 23 December 2026

## 1. Objectives and scope

Nova Shop is a fictional online retailer. Its shopping website and partner systems need access to a product catalog, stock availability and order functions. Today these functions are exposed inconsistently; the retailer wants a common, governed HTTPS entry point without directly exposing backends.

By the end, participants will configure a dedicated Huawei Cloud APIG gateway, expose HTTP services on an ECS as REST APIs, publish and authorize consumers, set traffic and IP policies, deploy an API to separate environments, demonstrate a mock response, and inspect metrics and access logs. They will complete an end-to-end purchase and reconcile the inventory and order state in SQLite.

**Test status:** Fully executed on 22–23 December 2026 against a real tenant in region LA-Mexico City2 (la-north-2): dedicated BASIC gateway (ELB mode), ECS backend, all five APIs, AppCode authentication, environments and variables, throttling and access-control policies, LTS access logs, monitoring statistics, failure injection and the optional storefront. Actual observed status codes and APIG error codes are quoted in each lab. The whole lab was additionally reproduced end-to-end through the APIG OpenAPI (see Appendix C), which is how an agent or CI pipeline can repeat it without the console; a second clean end-to-end reproduction (fresh gateway, v1.2) was completed on 23 December 2026 using private connectivity only (no gateway public EIP), confirming public inbound is optional when the client is inside the VPC. The optional load balance channel (Lab 7 §10.4) was not executed; it requires a second backend to be meaningful.

### Agenda

| Lab | Exercise | Minutes | Deliverable |
|---|---|---:|---|
| 0 | Architecture, roles, network and cost | 20 | Resource plan |
| 1 | Deploy reproducible ECS backend | 30 | Local health and data tests |
| 2 | Gateway, group, mock, routing and publishing | 45 | Five published APIs |
| 3 | App authentication, credentials and negative tests | 25 | Authorization matrix |
| 4 | E-commerce transaction and optional browser | 30 | Order/inventory evidence |
| 5 | Environments and release lifecycle | 25 | RELEASE vs DEV |
| 6 | Access control and throttling | 25 | 403 / 429 evidence |
| 7 | Monitoring, failure and recovery | 25 | Logs and metrics |
| 8 | Cleanup and production discussion | 15 | Removal checklist |

### APIG at a glance

| Capability | Meaning | Workshop coverage |
|---|---|---|
| Dedicated gateway | Isolated gateway resource with its own API configuration | Core |
| API group | Logical collection of APIs associated with a calling domain | Core |
| REST API | Method, URI, authentication and backend forwarding definition | Core |
| Backend routing | Map external URI and parameters to private HTTP/HTTPS service; optionally use a load balance channel | Core; channel optional |
| Mock backend | Return a configured response without contacting ECS | Core |
| App authentication | Credential authorization with request signing or, when enabled, AppCode over HTTPS | AppCode core; signing discussion |
| IAM and custom authentication | Cloud identity or custom authorizer for other consumer use cases | Discussion |
| API publishing | An API must be published into an environment to become callable | Core |
| Environment variables | Reuse an API with different backend configuration by environment | Core |
| Policies | Limit traffic and restrict API access; other plug-ins depend on gateway support | Core throttling and IP restrictions |
| Domain and TLS | Debug domain for testing; bind own domain and certificate for production | Core debug domain; production discussion |
| Monitoring | Cloud Eye metrics, LTS access logs and CTS management audit | Core metrics/logs; audit discussion |
| API lifecycle | API creation, debugging, publishing, version changes, offline and deletion | Core |

APIG is a gateway, not the catalog database, business transaction engine or storefront. API visibility (KooGallery eligibility) is not an access control. Credential authorization is not a replacement for end-user authentication or order ownership checks. APIG and ECS must be independently secured.

## 2. Architecture and data flow

This workshop deliberately uses text diagrams and Mermaid so this single Markdown file is portable. Mermaid-compatible viewers render the diagrams; otherwise the endpoint tables and text remain sufficient.

```mermaid
flowchart LR
    C["API consumer<br/>curl / Python client"] -->|"HTTPS"| G
    B["Browser via SSH tunnel<br/>127.0.0.1:8501"] --> U["Loopback storefront<br/>server-side AppCode"]
    U -->|"HTTPS"| G
    subgraph V["Huawei Cloud VPC — workshop"]
        G["Dedicated APIG<br/>group: nova_shop"] -->|"Mock response"| M["Gateway status"]
        G -->|"Private HTTP :8080"| E["ECS: Python service"]
        E --> R[("release.sqlite3")]
        E --> D[("dev.sqlite3")]
    end
    G -. "metrics" .-> CE["Cloud Eye"]
    G -. "access logs" .-> LTS["LTS"]
```

Logical paths: consumer → HTTPS APIG → path rewrite → ECS private IP:8080 → SQLite; the Mock API never calls ECS. The optional browser runs through a local server-side proxy and never receives an AppCode in JavaScript.

```mermaid
sequenceDiagram
    participant U as Buyer client
    participant G as APIG
    participant S as ECS backend
    participant D as SQLite
    U->>G: GET /v1/inventory/KB-100
    G->>S: GET /internal/release/inventory/KB-100
    S->>D: Query stock (12)
    S-->>U: Via APIG: 200, stock 12
    U->>G: POST /v1/orders + AppCode
    G->>G: Validate credential and authorization
    G->>S: POST /internal/release/orders
    S->>D: Begin transaction, check stock, create order, decrement
    D-->>S: Commit, stock 10
    S-->>G: 201 CONFIRMED, 240000 cents
    G-->>U: 201 CONFIRMED
    U->>G: GET /v1/inventory/KB-100
    G->>S: GET /internal/release/inventory/KB-100
    S-->>U: Via APIG: 200, stock 10
```

### Data schema

```mermaid
erDiagram
    PRODUCTS ||--o{ ORDERS : "purchased as"
    PRODUCTS {
        text sku PK
        text name
        integer price_cents
        integer stock
    }
    ORDERS {
        text order_id PK
        text sku FK
        integer quantity
        integer total_cents
        text status
    }
```

Each stage has an independent database initialized with the same catalog and different inventory. Amounts use integer cents (MXN); no real customer information, payment data or actual transactions are involved.

| SKU | Product | Unit price (MXN) | RELEASE initial stock | DEV initial stock |
|---|---|---:|---:|---:|
| KB-100 | Mechanical keyboard | 1,200.00 | 12 | 112 |
| MS-200 | Wireless mouse | 450.00 | 30 | 130 |
| HD-300 | USB-C headset | 800.00 | 8 | 108 |

### Endpoint contract (all frontend URLs HTTPS)

| API name | Frontend | Backend path / type | Auth | Success |
|---|---|---|---|---|
| shop_status | GET /v1/status | Mock, status 200 | None | 200 |
| list_products | GET /v1/products | /internal/release/products | None | 200 |
| get_inventory | GET /v1/inventory/{sku} | /internal/release/inventory/{sku} initially; later /internal/#stage#/inventory/{sku} | None | 200 |
| create_order | POST /v1/orders | /internal/release/orders | App + simple | 201; replay 200 |
| get_order | GET /v1/orders/{order_id} | /internal/release/orders/{order_id} | App + simple | 200 |

GET /health on ECS is backend-only. RPC, SOAP-to-REST, streaming and FunctionGraph are outside this workshop's implementation. The status endpoint checks APIG reachability, **not** the health of the ECS.

## 3. Lab 0 — Prerequisites and cloud resources

### 3.1 Resource sizing

| Resource | Suggested name / configuration |
|---|---|
| Region | Choose a region where dedicated APIG, ECS, LTS and Cloud Eye are available. Validated in LA-Mexico City2 (la-north-2); LA-Mexico City1 also works if available to your account |
| VPC | nova-vpc, 10.20.0.0/16 (example, nonoverlapping with existing networks) |
| Subnet for gateway | nova-apig-subnet, 10.20.1.0/24 |
| ECS subnet | nova-app-subnet, 10.20.2.0/24 |
| Dedicated gateway | nova-apig, standard type, smallest suitable edition (Basic if available), pay-per-use |
| ECS | nova-ecs, Ubuntu 22.04/24.04 LTS, 2 vCPU, 4 GiB RAM, 40 GiB system disk or available equivalent |
| ECS EIP | Optional for SSH if no bastion/VPN; limit SSH by instructor IP |
| APIG public inbound | Enable for HTTPS tests using allocated public access; optional when private client connectivity is available |
| Security groups | nova-apig-sg and nova-ecs-sg |
| LTS | nova-apig-lab group, access stream, short retention |
| Client | Bash, curl, jq optional, Python 3.10+ (Linux, WSL or macOS) |

Ensure the instructor has permission for APIG gateway management (see [Creating a Gateway][1]), ECS, VPC/security groups, EIP, monitoring and log configuration; use a restricted workshop project, not production. APIG, ECS, disks, EIPs/bandwidth and LTS can incur charges. Verify regional prices and quotas in console before purchase. Reserve enough gateway-subnet free IPs for the chosen edition. For group workshops, give each team distinct gateway/group and backend resources (or preallocate independent isolated test instances); do not share one mutable database or throttling policy across teams.

### 3.2 Security configuration

1. In VPC console create the VPC and both subnets above, or select isolated preapproved existing equivalents.
2. Create security groups. Use a named SG for each resource. Provide inbound SSH TCP 22 on ECS only from the approved administrator source CIDR or bastion. Never expose TCP 8080 or 8501 to the internet.
3. On ECS SG allow TCP 8080 only from the actual gateway backend traffic source: gateway subnet CIDR (example 10.20.1.0/24) or APIG-specific private source ranges required by the selected gateway. Check the gateway network details and regional documentation if connectivity fails; do not replace the source with 0.0.0.0/0. For APIG SG where enforced, allow outbound TCP 8080 to the ECS private IP/subnet; configure inbound HTTPS 443 for authorized client sources and required gateway management port TCP 1026 from its VPC CIDR. If public inbound creation requires HTTP 80 according to the console, restrict to approved client sources; the lab APIs use HTTPS only.
4. APIG gateway SG enforcement is documented for LA-Mexico City1 and CN North-Beijing1; in other regions do not assume it applies. Restrict public gateway access with an APIG gateway-level whitelist (see [Viewing Gateway Information][2]), using observed client public egress IPs (including ECS egress if the storefront runs there). Keep instructor access, and avoid changing gateway-wide policy on shared instances. Complete initial gateway setup and restrict ingress before publishing unauthenticated APIs. Configure the ECS SG regardless.
5. Purchase ECS with SSH key access. A temporary public EIP is acceptable only with restricted SSH; prefer private access via a bastion/VPN. Add outbound access needed for package installation and, for the optional UI, HTTPS to the APIG endpoint. Use existing corporate routes/DNS as applicable.

> Lab simplification: internal HTTP carries only synthetic data within the VPC. In production use TLS to backends, least-privilege network segmentation, multiple compute instances and a shared transactional data store; enforce authorization in the application and verify all headers against a trusted gateway. The backend intentionally lacks user-level authorization, so direct access to its port must be limited to APIG.

### 3.3 Fill-in worksheet

Values recorded by the live run (la-north-2) are shown as a completed example; a fresh run records its own values.

| Variable | Your value | Live-run value (v1.2 reproduction, 23 Dec 2026) |
|---|---|---|
| Region / project | | la-north-2 / 9274144662c54baa8ee31b0c8219122d |
| ECS private IPv4 | | 192.168.0.96 (subnet 192.168.0.0/24, VPC fee1d12c-020a-43e4-b762-03a40fc688a0) |
| ECS SSH address / username | | 110.238.81.83 / root (workshop VM) |
| APIG gateway ID | | 62ee789f0f2d43419fed6dff24f1c321 (nova-apig, BASIC, ELB mode, ingress_ip 192.168.1.235, no public EIP) |
| API group ID | | a7444e3d12314f6ab76c34049e55dc7b (nova_shop) |
| Actual HTTPS base URL (debug domain) | | https://a7444e3d12314f6ab76c34049e55dc7b.apic.la-north-2.huaweicloudapis.com |
| Client egress IP used for testing | | Gateway saw 192.168.0.96 (ECS private IP; EIP 110.238.81.83) |
| Log group / stream | | nova-apig-lab / access (LTS; reused from previous run — see §13 step 5) |

Do not write AppCodes to the worksheet or store them in screenshots, shell history or shared documents.

## 4. Lab 1 — Deploy the backend on ECS

Connect using the username/key appropriate to the chosen ECS image (example):

```bash
ssh -i ~/.ssh/nova-lab.pem ubuntu@YOUR_ECS_SSH_ADDRESS
```

Run all blocks in this section on ECS. Install dependencies:

```bash
sudo apt-get update
sudo apt-get install -y python3 curl jq sqlite3
mkdir -p ~/nova-shop
cd ~/nova-shop
```

The following block contains the complete backend and SQL schema. Python uses only its standard library; no pip packages or external APIs are required. Copy the whole block as-is.

```bash
cat > backend.py <<'PY'
#!/usr/bin/env python3
import json, os, re, sqlite3, time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

DATA = Path(os.environ.get("SHOP_DATA", "./data"))
DATA.mkdir(parents=True, exist_ok=True)
SEED = [("KB-100", "Mechanical keyboard", 1200_00, 12),
        ("MS-200", "Wireless mouse", 450_00, 30),
        ("HD-300", "USB-C headset", 800_00, 8)]
SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
 sku TEXT PRIMARY KEY, name TEXT NOT NULL,
 price_cents INTEGER NOT NULL CHECK(price_cents > 0),
 stock INTEGER NOT NULL CHECK(stock >= 0)
);
CREATE TABLE IF NOT EXISTS orders (
 order_id TEXT PRIMARY KEY, sku TEXT NOT NULL REFERENCES products(sku),
 quantity INTEGER NOT NULL CHECK(quantity > 0),
 total_cents INTEGER NOT NULL, status TEXT NOT NULL
);
"""
def connect(stage):
    db = sqlite3.connect(DATA / (stage + ".sqlite3"), timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

def seed():
    for stage in ("release", "dev"):
        with closing(connect(stage)) as db, db:
            db.executescript(SCHEMA)
            # Insert only missing SKU records; do not replenish purchased stock.
            rows = SEED if stage == "release" else [
                (sku, name, price, stock + 100) for sku, name, price, stock in SEED]
            db.executemany("INSERT OR IGNORE INTO products VALUES (?,?,?,?)", rows)

class API(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # Do not log request headers, credentials or bodies.

    def reply(self, status, payload):
        raw = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)
        print(json.dumps({"method": self.command, "path": urlsplit(self.path).path,
                          "status": status,
                          "gateway_request_id": self.headers.get("X-Lab-Request-Id", "")}),
              flush=True)

    def do_GET(self):
        self.dispatch()
    def do_POST(self):
        self.dispatch()

    def dispatch(self):
        path = urlsplit(self.path).path
        if self.command == "GET" and path == "/health":
            return self.reply(200, {"status":"ok","service":"shop"})
        match = re.fullmatch(r"/internal/(release|dev)/(products|inventory|orders)(?:/([A-Za-z0-9_-]+))?", path)
        if not match:
            return self.reply(404, {"error":"ROUTE_NOT_FOUND"})
        stage, resource, key = match.groups()
        try:
            with closing(connect(stage)) as db:
                if self.command == "GET" and resource == "products" and not key:
                    items = [dict(r) for r in db.execute(
                        "SELECT sku,name,price_cents FROM products ORDER BY sku")]
                    return self.reply(200, {"stage":stage,"currency":"MXN","items":items})
                if self.command == "GET" and resource == "inventory" and key:
                    row = db.execute("SELECT sku,stock FROM products WHERE sku=?", (key,)).fetchone()
                    return self.reply(200, {"stage":stage, **dict(row)}) if row else self.reply(404, {"error":"SKU_NOT_FOUND"})
                if self.command == "GET" and resource == "orders" and key:
                    row = db.execute("SELECT * FROM orders WHERE order_id=?", (key,)).fetchone()
                    return self.reply(200, {"stage":stage, **dict(row)}) if row else self.reply(404, {"error":"ORDER_NOT_FOUND"})
                if self.command == "POST" and resource == "orders" and not key:
                    return self.create_order(db, stage)
                return self.reply(405, {"error":"METHOD_NOT_ALLOWED"})
        except sqlite3.Error:
            return self.reply(503, {"error":"DATABASE_UNAVAILABLE"})

    def create_order(self, db, stage):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                return self.reply(400, {"error":"INVALID_BODY_LENGTH"})
            data = json.loads(self.rfile.read(length))
            assert isinstance(data, dict)
            oid, sku, qty = data["order_id"], data["sku"], data["quantity"]
            assert isinstance(oid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", oid)
            assert isinstance(sku, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", sku)
            assert type(qty) is int and 1 <= qty <= 100
        except (ValueError, KeyError, AssertionError, TypeError):
            return self.reply(400, {"error":"INVALID_ORDER"})
        with db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM orders WHERE order_id=?", (oid,)).fetchone()
            if existing:
                if existing["sku"] != sku or existing["quantity"] != qty:
                    return self.reply(409, {"error":"ORDER_ID_CONFLICT"})
                return self.reply(200, {"stage":stage, **dict(existing)})
            product = db.execute("SELECT * FROM products WHERE sku=?", (sku,)).fetchone()
            if not product:
                return self.reply(404, {"error":"SKU_NOT_FOUND"})
            if product["stock"] < qty:
                return self.reply(409, {"error":"INSUFFICIENT_STOCK"})
            total = product["price_cents"] * qty
            db.execute("UPDATE products SET stock=stock-? WHERE sku=?", (qty, sku))
            db.execute("INSERT INTO orders VALUES (?,?,?,?,?)", (oid, sku, qty, total, "CONFIRMED"))
        return self.reply(201, {"stage":stage,"order_id":oid,"sku":sku,
                                "quantity":qty,"total_cents":total,"status":"CONFIRMED"})

if __name__ == "__main__":
    seed()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("SHOP_PORT", "8080"))), API)
    print("Shop backend ready", flush=True)
    server.serve_forever()
PY
```

### 4.1 Start the API as a systemd service

Use a dedicated unprivileged service account and directory. These commands are for a fresh lab ECS; do not overwrite an existing service.

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin nova-shop
sudo install -d -o nova-shop -g nova-shop /opt/nova-shop/data
sudo install -m 0644 backend.py /opt/nova-shop/backend.py
sudo tee /etc/systemd/system/nova-shop.service >/dev/null <<'EOF'
[Unit]
Description=Nova Shop workshop API
After=network.target

[Service]
Type=simple
User=nova-shop
Group=nova-shop
WorkingDirectory=/opt/nova-shop
Environment=SHOP_DATA=/opt/nova-shop/data
Environment=SHOP_PORT=8080
ExecStart=/usr/bin/python3 /opt/nova-shop/backend.py
Restart=on-failure
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/opt/nova-shop/data

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now nova-shop
sudo systemctl status nova-shop --no-pager
sudo ss -ltnp | grep ':8080'
curl -sS http://127.0.0.1:8080/health | jq
```

Expected health output (the process and socket lines contain runtime-specific IDs):

```json
{"status":"ok","service":"shop"}
```

### 4.2 Verify data directly, before gateway

```bash
curl -sS http://127.0.0.1:8080/internal/release/products | jq
curl -sS http://127.0.0.1:8080/internal/release/inventory/KB-100 | jq
curl -sS http://127.0.0.1:8080/internal/dev/inventory/KB-100 | jq
sudo sqlite3 -header -column /opt/nova-shop/data/release.sqlite3 'SELECT * FROM products ORDER BY sku;'
```

Expected catalog:

```json
{"stage":"release","currency":"MXN","items":[
 {"sku":"HD-300","name":"USB-C headset","price_cents":80000},
 {"sku":"KB-100","name":"Mechanical keyboard","price_cents":120000},
 {"sku":"MS-200","name":"Wireless mouse","price_cents":45000}
]}
```

Expected RELEASE stock 12; DEV stock 112. The seed operation preserves stock on process restart. The following reusable acceptance script works both against the backend and the gateway; create it now.

```bash
cat > check.py <<'PY'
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
PY
```

### 4.3 Run direct acceptance tests without consuming workshop seed data

Run an isolated temporary second instance on ECS (port 18080 is not in the SG ingress rules).

```bash
cd ~/nova-shop
(
  tmpdir=$(mktemp -d)
  SHOP_DATA="$tmpdir" SHOP_PORT=18080 python3 backend.py > "$tmpdir/server.log" 2>&1 &
  pid=$!
  trap 'kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; rm -rf "$tmpdir"' EXIT
  sleep 2
  BASE_URL=http://127.0.0.1:18080 python3 check.py --direct
)
```

Expected: 11 PASS lines, ending in ALL CHECKS PASSED. See the exact local test evidence in Appendix A. Main service data stays untouched.

If installing on a different ECS OS, adapt package manager and systemd layout only. On failure, inspect `sudo journalctl -u nova-shop -n 50 --no-pager`, disk permissions, Python version, port conflict and OS firewall.

## 5. Lab 2 — Create APIG gateway and publish APIs

### 5.1 Create the gateway

1. Select the chosen region. Open **API Gateway** → **Gateways** → **Buy Gateway**.
2. Set standard dedicated gateway, name nova-apig, pay-per-use, suitable edition and AZs, nova-vpc and nova-apig-subnet, nova-apig-sg. Turn on public inbound access if following the public debug-domain exercises; choose the smallest adequate bandwidth. Public outbound is not needed for the private backend.
3. Review fees, create, and wait for Running/available status (observed: roughly 5–10 minutes; ~5 min in the v1.2 reproduction). Record gateway ID and inbound information. In gateway settings, apply the approved client whitelist as described in Lab 0.
   - Observed in la-north-2: the gateway is an ELB-backed instance (`loadbalancer_provider = elb`). For such instances the public ingress EIP is a separate resource created when public access is enabled; if you enable it after creation, use the gateway's **Enable public access / inbound EIP** action (console) or the `add-ingress-eip` OpenAPI. Inbound bandwidth in this region supports bandwidth charging only (error APIC.7259 if traffic charging is requested). The instance detail shows the private `ingress_ip` (for example 192.168.1.235); the public EIP appears in the VPC/EIP console bound to the gateway's load balancer.
   - v1.2 reproduction finding (public inbound optional): the `add-ingress-eip` job can be accepted (HTTP 202) yet never complete — `eip_address` stays empty for 15+ minutes and retrying returns 409 APIC.7711 "Public inbound access is enabled for the instance". `remove-ingress-eip` still succeeds (202) and resets the stuck state, after which add can be retried. If public access is not required, skip it entirely: all labs work from a client inside the VPC, where the debug domain resolves to the gateway `ingress_ip`.
4. Select the newly created gateway. Under **API Management → API Groups**, create group **nova_shop** (description: Nova Shop workshop REST APIs).
5. Open the group and note the generated debugging domain. Use the hostname displayed by the console, not the ECS/EIP IP. Domain is used to select the API group; using bare IP can cause routing or TLS problems. Observed format in la-north-2: `{32-hex-group-id}.apic.la-north-2.huaweicloudapis.com` (note `apic` and the `huaweicloudapis.com` suffix).
6. For production use an owned domain, configure DNS according to console-provided target, bind the domain to the group and bind a trusted TLS certificate; see the [API opening process][3]. Do not use the shared/generated development domain for production. Its documented call limit is 1,000 per day; the exercises intentionally use a small number of calls. Domain availability and actual TLS behavior must be checked in the selected region.

### 5.2 Create the mock API

In the group, choose **Create API → REST API** (labels can vary by gateway generation). Enter:

| Field | Value |
|---|---|
| API name | shop_status |
| Method / Protocol | GET / HTTPS |
| Frontend path | /v1/status |
| Matching mode | Exact |
| Authentication | None |
| Visibility | Private (not published to marketplace) |
| CORS | Off |
| Backend type | Mock |
| Status code | 200 |
| Response | {"service":"nova-shop","gateway":"available"} |

Save. Select Debug; choose HTTPS and the debugging domain and click Debug. Expect HTTP 200 and the configured JSON (Content-Type may depend on mock settings). Publish Latest Version → RELEASE → confirm. Record published state in the API list.

### 5.3 Create the actual HTTP APIs

For each row of the endpoint contract in Section 2 (except mock), create one REST API with the following common fields:

| Wizard field | Value |
|---|---|
| Name, method, frontend URI | Endpoint contract row |
| Protocol | HTTPS |
| Match | Exact |
| Visibility | Private |
| Authentication | None for products/inventory; App for orders |
| Simple Authentication | Enable for both App APIs; HTTPS required |
| Two-factor/custom auth | Off |
| CORS | Off |
| Request body format (where shown) | application/json for POST |
| Backend type | HTTP/HTTPS |
| Backend method | Same as frontend |
| Backend protocol | HTTP (synthetic internal lab only) |
| Load Balance Channel | Off initially |
| Backend Address | YOUR_ECS_PRIVATE_IP:8080 — no scheme |
| Backend path | Contract row; use literal release for now |
| Backend timeout | 5000 ms (or 5 s according to UI unit) |
| Backend authentication | Off for this lab |
| Other mapping | Default, except path parameters below |

For inventory and get_order, verify the frontend PATH parameter automatically detected from the braces; add if missing:

| API | Name | Location | Data type | Required | Backend mapping |
|---|---|---|---|---|---|
| get_inventory | sku | PATH | STRING | Yes | PATH sku → sku |
| get_order | order_id | PATH | STRING | Yes | PATH order_id → order_id |

In Backend Parameters choose Import Request Parameter if available, or manually add the one-to-one mapping. The braces in the backend path must exactly match the backend parameter name; do not enter a specific SKU in the API definition.

Optional correlation enrichment (do this for each HTTP API if the System Parameters area is available): add system parameter type Default gateway parameter, name requestId, backend parameter X-Lab-Request-Id, location HEADER. The Python service logs that request ID, providing a link from APIG access logs to ECS. If unavailable, skip and use time/path/status for correlation.

Debug the GET catalog/inventory with `sku=KB-100`, expecting 200, then Save/Finish. Avoid debugging POST orders with a real purchase payload, because gateway debugging might invoke the actual backend and alter state. The instructor can debug POST with quantity 0 to expect 400 without mutation. Console debug is not proof of production authentication or policy enforcement, which is validated against published endpoints. Publish all four latest versions to RELEASE.

Reference: [Creating a REST API][4].

### 5.4 First client requests

For public APIG use a terminal on the authorized client. To keep all scripts in one place, use the ECS shell if its outbound connectivity to the public APIG hostname is available; otherwise use a laptop with Python and copy `check.py` from the earlier block to it. Whitelist the source of the actual caller.

```bash
export BASE_URL='https://REPLACE_WITH_APIG_DEBUG_HOSTNAME'
curl -i --max-time 15 "$BASE_URL/v1/status"
curl -i --max-time 15 "$BASE_URL/v1/products"
curl -i --max-time 15 "$BASE_URL/v1/inventory/KB-100"
curl -i --max-time 15 "$BASE_URL/v1/inventory/NO-SKU"
```

| Test | Expected |
|---|---|
| status | 200, configured mock JSON |
| products | 200, 3 products sorted HD-300, KB-100, MS-200 |
| known SKU | 200, {"stage":"release","sku":"KB-100","stock":12} |
| unknown SKU | 404, {"error":"SKU_NOT_FOUND"} (backend business error) |

Use the HTTPS domain issued for the group; do not bypass TLS validation with curl -k. If DNS resolves but requests time out, check public inbound, gateway whitelist, approved source, domain and port. Mock works but HTTP API fails: investigate backend address/SG and backend health first.

## 6. Lab 3 — App authentication and credential authorization

### 6.1 Define consumers

| Consumer | Public catalog/inventory/status | POST orders | GET orders |
|---|---|---|---|
| Anonymous | Yes, restricted network scope | No | No |
| buyer_app | Yes | Yes | Yes |
| viewer_app | Yes | No | Yes |
| blocked_app (optional) | Yes | No | No |

This demonstrates API-level authorization only. For example, viewer_app can read all known orders because the synthetic backend has no row-level identity/ownership check. Do not use this design to expose real personal or transaction data.

1. Under **API Management → Credentials**, Create Credential named buyer_app. In its operation menu select **Bind to APIs** and select RELEASE, nova_shop, create_order and get_order. Confirm.
2. Create viewer_app and bind only get_order in RELEASE.
3. Optional: create blocked_app with no binding.
4. Open each credential's detail page, **AppCodes → Add AppCode → Automatically generated**. Copy each only to the current terminal using hidden read. If app authentication is enabled but simple authentication is not enabled, AppCode will not work; enable it and republish both order APIs. Signing with AppKey/AppSecret is another supported invocation mode; use the official SDK/signing guide for production.
5. Run the following only in Bash with command tracing disabled:

```bash
set +x
read -rsp 'Buyer AppCode: ' BUYER_CODE; echo
export BUYER_CODE
read -rsp 'Viewer AppCode: ' VIEWER_CODE; echo
export VIEWER_CODE
```

This stores credentials in process environment for convenience during the lab; use secure secret storage for production and avoid sharing the host/process with untrusted users.

### 6.2 Negative tests, before any purchase

```bash
curl -i "$BASE_URL/v1/orders/LAB-001"
curl -i -H 'X-Apig-AppCode: INVALID-LAB-CODE' "$BASE_URL/v1/orders/LAB-001"
curl -i -H "X-Apig-AppCode: $VIEWER_CODE" \
  -H 'Content-Type: application/json' \
  -d '{"order_id":"DENIED-001","sku":"KB-100","quantity":1}' "$BASE_URL/v1/orders"
curl -i -H "X-Apig-AppCode: $BUYER_CODE" "$BASE_URL/v1/orders/LAB-001"
```

Expected (observed in la-north-2): missing AppCode rejected with **401 APIG.0303** "Incorrect app authentication information: Authorization header is missing"; invalid AppCode rejected with **401 APIG.0303** "app not found with specified appCode"; viewer POST rejected with **403 APIG.0304** "The app is not authorized to access the API" (403, not 401 — confirmed in both live runs); buyer GET authorized but backend returns 404 ORDER_NOT_FOUND because LAB-001 is not yet created. No order should exist and inventory remains 12. If viewer POST unexpectedly succeeds, stop, correct APIG authorization and reset lab data before continuing. Never test using actual secret values in notes.

Two operational notes from the live run: a newly generated AppCode can take roughly half a minute to become effective on the data plane — an immediate first call may still return 401 APIG.0303; retry after a short wait. And credential authorization is evaluated per environment: calling an API through an environment where the credential has no binding returns 403 APIG.0304 even if the API itself is published there.

Official reference: [Quickly Opening and Calling APIs][5].

## 7. Lab 4 — End-to-end transaction and data reconciliation

### 7.1 Run the acceptance test once against a fresh release database

Run from the authorized terminal containing check.py and environment variables from Section 6:

```bash
python3 check.py
```

Expected: 10 PASS lines followed by ALL CHECKS PASSED. The script makes a successful purchase LAB-001, checks replay and error behavior. This is intentionally a fresh-seed test; if you ran it before, see reset instructions below. Do not run the following optional browser purchase before the acceptance script.

| Test | HTTP | Expected output/state |
|---|---:|---|
| GET products | 200 | 3 products, stage release |
| GET inventory KB-100 | 200 | stock 12 |
| GET inventory NO-SKU | 404 | SKU_NOT_FOUND |
| POST LAB-001 quantity 2 | 201 | CONFIRMED; total_cents 240000 |
| GET LAB-001 | 200 | quantity 2, total_cents 240000 |
| Replay exact POST | 200 | same order, no decrement |
| GET inventory KB-100 | 200 | stock 10 |
| Same order ID, different quantity | 409 | ORDER_ID_CONFLICT |
| LAB-002 quantity 100 | 409 | INSUFFICIENT_STOCK |
| Zero quantity | 400 | INVALID_ORDER |

Expected create response:

```json
{"stage":"release","order_id":"LAB-001","sku":"KB-100","quantity":2,"total_cents":240000,"status":"CONFIRMED"}
```

### 7.2 Manual read-only and replay validation

These commands are safe **after** the script.

```bash
curl -i -H "X-Apig-AppCode: $BUYER_CODE" "$BASE_URL/v1/orders/LAB-001"
curl -i -H "X-Apig-AppCode: $VIEWER_CODE" "$BASE_URL/v1/orders/LAB-001"
curl -i "$BASE_URL/v1/inventory/KB-100"
curl -i -H "X-Apig-AppCode: $BUYER_CODE" \
  -H 'Content-Type: application/json' \
  -d '{"order_id":"LAB-001","sku":"KB-100","quantity":2}' "$BASE_URL/v1/orders"
```

All four return HTTP 200. Buyer and viewer order reads return same order JSON. Replay returns same order JSON; stock stays 10. This illustrates idempotent application behavior implemented using the supplied order ID, not an APIG built-in feature.

On ECS, validate the database:

```bash
sudo sqlite3 -header -column /opt/nova-shop/data/release.sqlite3 \
 'SELECT order_id,sku,quantity,total_cents,status FROM orders ORDER BY order_id;'
sudo sqlite3 -header -column /opt/nova-shop/data/release.sqlite3 \
 'SELECT sku,stock FROM products ORDER BY sku;'
```

Expected:

```text
order_id  sku     quantity  total_cents  status
LAB-001   KB-100  2         240000       CONFIRMED

sku     stock
HD-300  8
KB-100  10
MS-200  30
```

### 7.3 Optional storefront page

The next code block creates a small web UI. It calls the published APIG APIs through a fixed server-side proxy. It does not send the AppCode to the browser. CORS does not need to be enabled because the browser calls the local origin only. Run on ECS or an authorized local Python client.

```bash
cat > storefront.py <<'PY'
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
PY
```

Start the storefront from the terminal where BASE_URL and BUYER_CODE are configured:

```bash
python3 storefront.py
```

If running on ECS, leave this process running and execute the following on your laptop in a separate terminal:

```bash
ssh -N -L 8501:127.0.0.1:8501 -i ~/.ssh/nova-lab.pem ubuntu@YOUR_ECS_SSH_ADDRESS
```

Open http://127.0.0.1:8501 in the laptop browser (or directly if running storefront locally). Do not open 8501 in the ECS security group. Keep only one storefront process on the specified port. If your gateway whitelist is set, include the caller's actual egress IP: the storefront Python process, not the browser, calls APIG.

Expected browser layout (schematic, not a live screenshot):

```text
+---------------------------------------------------------+
| Nova Shop            API Gateway workshop               |
| Catalog and inventory                                   |
| [Load catalog]  SKU [KB-100 v]  [Check stock]            |
| Orders                                                  |
| Order ID [WEB-001] Quantity [1] [Place order] [Get order]|
| Gateway response                                        |
| POST /v1/orders                                         |
| HTTP 201                                                |
| {"order_id":"WEB-001", "total_cents":120000, ...}          |
+---------------------------------------------------------+
```

1. Click Load catalog → HTTP 200 and three products.
2. Select KB-100 and Check stock → HTTP 200, stock 10 if Section 7.1 passed and no other purchases occurred.
3. Enter WEB-001, quantity 1, click Place order → 201, total_cents 120000.
4. Click Get order → 200, CONFIRMED. Click Check stock → stock 9.
5. Click Place order again unchanged → 200 with the original order; stock remains 9.

This optional purchase changes the RELEASE expected stock from 10 to 9; subsequent sections identify both expected values. Stop with Ctrl+C to close the UI and SSH tunnel.

### 7.4 Reset and rerun (only isolated lab)

To repeat the 201 creation test, reset only the workshop databases. This erases all synthetic orders and restores seed stock. Stop UI, stop callers, and on ECS:

```bash
sudo systemctl stop nova-shop
sudo rm -f /opt/nova-shop/data/{release,dev}.sqlite3{,-wal,-shm,-journal}
sudo systemctl start nova-shop
curl -sS http://127.0.0.1:8080/internal/release/inventory/KB-100 | jq
```

Expected 12. Repeat Section 7.1. Never use this command on a shared or production instance.

## 8. Lab 5 — Publish to DEV and RELEASE

Business requirement: test inventory changes without touching live stock. We will reuse one API definition and route it to separate backend paths and SQLite databases.

1. In gateway **API Management → API Policies → Environments**, create environment **DEV**. RELEASE already exists.
2. Open **API Management → API Groups → nova_shop → Group Information → Environment Variables**. For RELEASE add variable `stage` with value `release`; for DEV add variable `stage` with value `dev`. Case matters. Do not put secrets in variables.
3. Edit get_inventory. Replace backend path with `/internal/#stage#/inventory/{sku}`. Keep frontend path, method, parameter mapping and all other fields unchanged.
4. Save, then **Publish Latest Version → RELEASE**, and again → DEV. This uses the same latest API definition for both environments. Use published calls for this test; APIG console debugging does not support API URLs with variables.
5. Make calls:

```bash
curl -i "$BASE_URL/v1/inventory/KB-100"
curl -i -H 'X-Stage: DEV' "$BASE_URL/v1/inventory/KB-100"
```

Expected:

```json
{"stage":"release","sku":"KB-100","stock":10}
{"stage":"dev","sku":"KB-100","stock":112}
```

If optional browser purchase was performed, RELEASE stock is 9 instead of 10; DEV stays 112. Calling without X-Stage chooses RELEASE. Inspect published environments and compare outputs. Only inventory was published to DEV; other APIs remain in RELEASE only. Observed when calling an API in an environment where it is not published: **404 APIG.0101** "The API does not exist or has not been published in the environment"; if the API is published there but the credential is bound in a different environment: **403 APIG.0304**. Do not accidentally publish order APIs to DEV without separate backend paths and credential bindings. Console publishing is per selected API; when using the OpenAPI batch publish, pass either the API list or the group ID — passing both publishes the entire group (a live-run mistake that had to be rolled back by taking the four other APIs offline in DEV).

> v1.2 reproduction finding (policy binding after multi-environment publishing): once the same API version is published to more than one environment, the publish-record list is ambiguous (pipe-separated, environment order not identified), and a script that picks "the last" publish record binds policies to the wrong environment — observed as the IP blacklist denying DEV while RELEASE stayed open. When automating Lab 6 after Lab 5, record the per-environment `publish_id` returned by the batch-publish response and bind policies with that exact value (see Appendix C.3).

### Release controls

In the API details, inspect publication history for get_inventory. Note earlier and latest version, time and environment. To roll back in this exercise, edit the backend path back to the literal RELEASE path and republish to RELEASE **only**; verify release stock stays unchanged. This is a new publication of the restored configuration, not claiming that a native rollback button exists. Keep the variable version in DEV, or restore the variable path and republish to RELEASE before subsequent labs. Bring an API offline only in the intended environment, and publish again if needed. For production, prefer controlled pipeline, exported API definitions and versioned configuration review.

Reference: [Configuring environments and variables][6].

## 9. Lab 6 — API policies

Policy tests use the published endpoint, because online Debug does not enforce bound policies. Perform on dedicated lab APIs, not a production or shared gateway.

### 9.1 Throttle product catalog traffic

1. **API Management → API Policies → Policies → Create Policy**.
2. Choose **Request Throttling** under Traditional Policy.
3. Enter:

| Field | Value |
|---|---|
| Name | catalog_limit |
| Type | API-specific (API-based) |
| Period | 1 minute |
| Max. API Requests | 3 |
| User / Credential / IP limits | Leave unset if optional; otherwise set equal to API limit where allowed |
| Description | Lab product catalog burst |

4. Create, open policy, select RELEASE → Select APIs, choose nova_shop / list_products and bind. If console minimum exceeds 3, choose the smallest allowed request limit and adapt the number of calls carefully (stay under debug-domain quota). Limit applies in that published environment; a policy object alone does nothing.
5. Wait for previous calls to age out (roughly one full policy period). Execute a small test burst:

```bash
for i in $(seq 1 10); do
  printf 'call %02d: ' "$i"
  curl --max-time 10 -sS -o "/tmp/nova-throttle-$i.json" -w '%{http_code}\n' \
    "$BASE_URL/v1/products"
done
grep -l 'APIG.0308' /tmp/nova-throttle-*.json || true
```

Expected pattern (observed exactly as designed): 200, 200, 200, then 429 for every further call inside the window, with body `{"error_msg":"The throttling threshold has been reached: policy api over ratelimit,limit:3,time:1 minute","error_code":"APIG.0308"}`. Exact split depends on window boundaries and existing calls. Check that the debug-domain quota has not been exhausted. No change in inventory or orders.

Wait at least one full period; call catalog again and expect 200 (observed). Unbind catalog_limit from RELEASE before continuing, or keep it enabled for the monitoring demo then remove. No new publication is needed for policy binding/unbinding. [Traditional throttling configuration][7].

### 9.2 Restrict inventory access by IP

Determine the exact client source IP from approved network settings or APIG access logs; do not use a fabricated X-Forwarded-For header. Choose a source you control for a temporary denial.

> Live-run finding (important): when the calling client is an ECS in the same VPC as the gateway, the gateway may see the client's **private** IP, not the ECS EIP. In this workshop the ECS EIP was 110.238.81.83, but the APIG access log showed source 192.168.0.96 (the ECS private IP) because the traffic hairpins inside the VPC. A blacklist containing only the EIP did not match; the policy only started denying after the private IP was added. Always confirm the source IP from the access log (Lab 7) before writing an IP policy.

1. **API Management → API Policies → Policies → Create Policy → Access Control** (Traditional Policy).
2. Name inventory_deny_test, Type IP address, choose Blacklist, enter your test client's actual IPv4 address as seen by the gateway (see note above), optionally /32 if CIDR form is required. Bind only **get_inventory**, RELEASE.
3. Call the following from that source:

```bash
curl -i "$BASE_URL/v1/inventory/KB-100"
curl -i -H 'X-Stage: DEV' "$BASE_URL/v1/inventory/KB-100"
```

Expected RELEASE denial (observed): **403 APIG.0402** `{"error_msg":"The IP address is not authorized to access the API"}`; DEV 200 with 112, assuming no separate policy on DEV and gateway-level whitelist already allows the source. Unbind the inventory policy from RELEASE and call again, expecting 200 (observed). This is API-level restriction; gateway-level access control differs in scope. Never blacklist a shared admin IP at whole-gateway level. [Access control configuration][8].

### 9.3 Additional policies and security design (discussion)

AppCode is a convenient secret for a demo, not distributed end-user identity. Consider signed requests, IAM for eligible cloud callers, custom authorization with OAuth/OIDC-backed identity, credential rotation, backend authentication, CORS for actual cross-origin browser clients, rate and quota limits per credential, WAF, and mTLS based on use case and regional support. Plug-in availability varies. For a real storefront use end-user authorization and object-level checks (order owner), not just a credential shared by all buyers. Review [APIG security best practices][9].

## 10. Lab 7 — Monitoring, failure and recovery

### 10.1 Log integration

Configure before generating evidence (logs may not be retrospective).

1. In **Log Tank Service (LTS)**, create log group nova-apig-lab and log stream access; set short retention per organizational policy.
2. In APIG select nova-apig → **Monitoring & Analysis → Log Analysis → Configure Logs and Tracing**.
3. Enable Collect Logs, select log group/stream and confirm. No APM setup required. Optional: configure LTS APIG structured ingestion template/index for field search where available.
4. Call product, get_order with buyer AppCode, invalid auth, known/unknown inventory and (if still bound) throttled catalog. Record UTC times and response status. Ensure IP-block policy removed first.
5. Review log analysis or LTS real-time logs. Search by known API name, URI, time and status. Observed log format in la-north-2 is a single access-log line per call (not structured JSON), containing in order: client source IP, gateway request ID, API ID, user/app, timestamp, total latency, method, full scheme+host URL, path, protocol, status, response size, request size, user agent, backend address (for example 192.168.0.96:8080), backend path, upstream status and upstream/backend latencies. The gateway request ID equals the `X-Lab-Request-Id` value forwarded to the backend, so APIG logs and ECS logs correlate directly:

```bash
sudo journalctl -u nova-shop --since '15 minutes ago' --no-pager
```

Backend log example (actual live-run line; the same ID appears in the LTS access log):

```json
{"method": "GET", "path": "/internal/release/products", "status": 200, "gateway_request_id": "34d93e77ee96d6398cf2e21f6d0b559c"}
```

Logs arrive within roughly a minute (up to a few minutes for the first lines after enabling collection; traffic generated immediately after enabling may not be captured — generate evidence traffic again after ~1 minute). Gateway-rejected calls (401/403/429) appear in the access log with the rejection status but have no corresponding backend business request; inspect logs for this distinction. Do not log secrets or actual sensitive payloads. [Viewing API call logs][10].

### 10.2 Cloud Eye metrics

In APIG **Monitoring & Analysis → API Monitoring**, select nova_shop and view last hour. Open individual API details for API-level monitoring. In Cloud Eye, locate APIG metrics (namespace SYS.APIC) and optionally create an alarm for 5xx or throttled calls on a supported dimension. Example alarm: 5xx count >= 1 during a 1-minute sampling window, repeat as desired for this lab. Actual metrics, period and alarm options depend on gateway version. Notification via SMN is optional and may cost extra.

| Metric | Demonstration |
|---|---|
| API calls | Increase after curl burst |
| 2xx responses | Successful catalog, order and inventory |
| 4xx responses | Invalid data, missing app authorization, rate and IP limits |
| 5xx responses | Backend fault test below |
| Latency | Compare end-to-end and upstream latency; no performance SLA inferred |
| Throttled calls | Increase when catalog_limit rejects calls |

The console last-hour view may refresh every two minutes. Wait several minutes and record actual counters; do not expect exact totals if other participants are calling. Live-run verification used the APIG statistics API (`list-lately-api-statistics`, duration 1h) which returns per-minute req_count, 2xx/4xx/5xx/error counts, average and maximum total/inner/backend latency and throughput — the same data the console charts render. [Viewing metrics][11], [metric definitions][12].

### 10.3 Failure injection (isolated instance only)

Keep the APIG mock active and all policy restrictions removed. In the ECS SSH terminal:

```bash
sudo systemctl stop nova-shop
```

From the authorized client:

```bash
curl -i --max-time 15 "$BASE_URL/v1/status"
curl -i --max-time 15 "$BASE_URL/v1/products"
```

Expected (observed): mock 200; catalog **502 APIG.0202** `{"error_msg":"Backend unavailable"}` due to unreachable backend. This establishes that a gateway can be healthy while backends are down. Check LTS and Cloud Eye: the 502 call appears in the access log with status 502 and in the statistics as a 5xx count, while no backend request was made. Restart on ECS:

```bash
sudo systemctl start nova-shop
curl -sS http://127.0.0.1:8080/health
```

Call product again via APIG → 200. Inventory remains 10 (or 9 after UI) because SQLite persists. Record recovery time measured during this exercise only; this is not a platform SLA.

### 10.4 Optional: demonstrate a load balance channel

This is not required for the core workshop. Verify channel availability in your gateway. APIG can route to members of a channel rather than a fixed address; use it only for read-only catalog here to avoid independent mutable SQLite state.

- In **API Management → API Policies → Load Balance Channels**, create channel catalog_channel, backend port 8080, select weighted round robin (WRR), add ECS as a server/IP member based on console type. Configure HTTP GET health check, path /health, port 8080, code 200, interval 10 s, healthy threshold 2, unhealthy threshold 5, timeout 5 s. Ensure the ECS security group allows documented channel/health-check source traffic for your gateway (select supported member type).
- Wait for member healthy. Edit list_products and turn on Load Balance Channel, select catalog_channel, retain backend GET and path /internal/release/products. Save/publish RELEASE; expect same catalog. Stop/start service to observe health transition and recovery. A single member demonstrates health checking, **not** high availability. Add a second ECS running the same immutable catalog if desired (same backend code; configure SG and register second member). Genuine HA for mutable orders needs shared database and stateless backends.
- Restore direct backend and republish RELEASE before deleting channel.

[Load balance channel guide][13].

## 11. Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| DNS/TLS failure | Wrong group domain, private endpoint unreachable, trust issue | Copy group hostname and HTTPS URL; confirm public/private connectivity and certificate validity |
| Mock fails and all APIs fail | Gateway unpublished, wrong domain/path, ACL, gateway not active | Confirm gateway/group/RELEASE, client source and method |
| Mock works but backend 5xx | Incorrect ECS private address, TCP port/SG, service down | Check ECS health, systemd, subnet, source-specific SG, protocol and APIG backend timeout |
| 404 no matching API | Method/path/environment mismatch | Check exact path, braces, published version, X-Stage |
| JSON SKU_NOT_FOUND or ORDER_NOT_FOUND | Backend application error | Inspect seed/state; correct SKU/order ID |
| 401 | AppCode missing/wrong, HTTPS/simple auth not enabled | Check credential, API frontend auth and release publication |
| 401 immediately after generating an AppCode | AppCode not yet effective on the data plane | Wait 30–60 seconds and retry |
| 403 | Credential not bound, IP restriction | Inspect actual APIG code and environment-specific binding |
| 403 APIG.0304 with X-Stage | Credential has no binding in the called environment | Bind the credential to the API in that environment |
| 404 APIGW.0101 with X-Stage | API not published in the called environment | Publish the API to that environment or call without X-Stage |
| IP blacklist does not block | Gateway sees a different source IP (for example the client private IP when client is in the same VPC) | Read the actual source IP from APIG access logs and update the policy value |
| 409 | Stock shortage or conflicting duplicate | Inspect business error JSON and order/stock |
| 429 | Request throttling or debug-domain daily cap | Check bound policy period, wait and retest; use owned domain for higher test traffic |
| Script fails expected 201, got 200 | LAB-001 already exists | Reset fresh lab data and rerun |
| DEV shows release | Missing X-Stage or variable mapping | Confirm DEV published, case of stage and variable values |
| Log not visible | Collection disabled/retention/latency | Check log group, stream, collection toggle, time range |
| Browser UI returns 502 | ECS proxy cannot call APIG domain | Check BASE_URL, DNS, TLS, egress, whitelist, timeout |

## 12. Acceptance checklist and evidence

Capture sanitized screenshots or command results (mask IDs and credentials as appropriate), and store a small results report. Results below are from the live run of 22–23 December 2026 (region la-north-2), re-verified end-to-end by the clean v1.2 reproduction of 23 December 2026 (fresh gateway, private connectivity only).

| ID | Evidence | Acceptance | Result |
|---|---|---|---|
| A01 | Backend health and direct script | 11 checks pass locally | PASS — 11/11, ALL CHECKS PASSED |
| A02 | Group / API list | 5 published REST APIs | PASS — 5 APIs; get_inventory in RELEASE+DEV, others RELEASE |
| A03 | Mock and catalog calls | 200, exact catalog seed | PASS — mock JSON 200; catalog 200, 3 items sorted |
| A04 | Path parameter | Known SKU 200; unknown SKU 404 | PASS — KB-100 stock 12; NO-SKU 404 SKU_NOT_FOUND |
| A05 | Auth negative | Anonymous/invalid denied, viewer POST denied | PASS — 401 APIG.0303 (missing/invalid), 403 APIG.0304 (viewer POST) |
| A06 | Gateway check.py output | 10 checks pass, order created, stock 10 | PASS — 10/10 through gateway, ALL CHECKS PASSED |
| A07 | Database query | LAB-001 confirmed, total_cents 240000 | PASS — exact row CONFIRMED 240000 |
| A08 | Environments | RELEASE 10 (or 9); DEV 112 | PASS — RELEASE 10, DEV 112 via X-Stage |
| A09 | Throttling burst | At least one 429; later 200 | PASS — 3×200 then 429 APIG.0308; 200 after window |
| A10 | IP restriction | RELEASE denied; DEV not affected; unbind restores | PASS — 403 APIG.0402; DEV 200; unbind → 200 |
| A11 | LTS metrics/logs | Calls, errors and relevant fields observed | PASS — access log lines with client IP, request ID, upstream; statistics 2xx/4xx/5xx |
| A12 | Fault and recovery | Mock stays up; backend fails and recovers | PASS — mock 200, products 502 APIG.0202, recovery 200, stock persisted |
| A13 | Optional storefront | Browser creates WEB-001 through gateway | PASS — WEB-001 201 total 120000 via loopback proxy; stock 10→9; state reset afterwards |
| A14 | Optional channel | Healthy member, same catalog | NOT EXECUTED — optional; requires second backend to be meaningful |
| A15 | Cleanup | No unintended billable resources remain | PASS — unused pre-created EIP deleted; policies unbound (objects kept for demonstration); temp files removed; gateway intentionally left configured and running |

## 13. Cleanup

Clean up only resources created specifically for your workshop; do not delete shared or persistent resources.

1. Stop the storefront and SSH tunnel. On client, `unset BUYER_CODE VIEWER_CODE BASE_URL`; remove temporary throttle response files (`rm -f /tmp/nova-throttle-{1..10}.json`).
2. Revoke/delete AppCodes, unbind credentials from APIs, delete workshop credentials.
3. Unbind API policies from every environment; delete catalog_limit and inventory_deny_test. Remove any gateway-level whitelist only if specifically created for this gateway and you are about to remove gateway/public inbound (do not expose an active shared gateway).
4. Take all APIs offline in each environment, delete workshop API definitions, environment variables, DEV environment and group. Remove optional channel and any independent domains/certificates created specifically for lab. RELEASE is default and cannot be deleted.
5. Remove log collection configuration; delete lab-only alarms, LTS group/stream if evidence retention is not required. Caveat observed in la-north-2: an LTS group used by APIG log collection cannot be deleted afterwards — LTS rejects with LTS.0110 "The log group is associated by cloud service agency" even after the gateway is deleted, and listing IAM agencies may be denied for restricted users. Plan to **reuse** the group/stream for future runs instead of recreating it each time. Deleting the gateway removes the collection configuration itself; disabling the `lts` feature through the OpenAPI is not supported (enable/update only).
6. Delete dedicated APIG gateway if created for this exercise; verify any EIP, bandwidth and billable associated components are released; if using an existing gateway, keep it.
7. On ECS if keeping it:

```bash
sudo systemctl disable --now nova-shop
sudo rm -f /etc/systemd/system/nova-shop.service
sudo systemctl daemon-reload
sudo rm -rf /opt/nova-shop
sudo userdel nova-shop
# Optional: remove the code you created in your personal home directory.
rm -rf ~/nova-shop
```

8. If ECS is dedicated and no evidence/data needed, delete ECS and associated lab disks/EIP. Remove workshop SGs, subnets, VPC in dependency order only if not used by other resources. Check resource and billing consoles for remaining APIG, ECS, bandwidth, disks and LTS charges.

## 14. Production architecture recommendations

| Workshop choice | Production pattern |
|---|---|
| Single ECS and SQLite | Stateless multi-AZ application services (ECS/CCE), resilient transactional database, recovery plan |
| Debugging subdomain | Owned DNS name, trusted TLS certificates, approved domain management |
| HTTP on private subnet | TLS to backend, validate certificates, mTLS where appropriate |
| Public read API with whitelist | Network controls matched to clients, WAF, DDoS protection and limits |
| AppCode in terminal / UI proxy | Secure secret management, rotation; signed or identity-based auth where appropriate |
| API-level credential access | End-user auth, tenant and object-level authorization and auditing |
| Manual console release | Source-controlled API contract, policy as code where supported, promotion, smoke tests and rollback |
| Single rate rule | Capacity-based API/credential quotas, retry with jitter, controlled load testing |
| Minimal HTTP/SQLite lab service | Hardened application runtime, validation, observability, dependency management |
| LTS and Cloud Eye | Centralized logs with restricted access, retention and alerting, SLO dashboards |

## Appendix A — Actual local verification transcript

Backend and acceptance script executed in an isolated Python 3.12 environment, and later against the real gateway in la-north-2 (identical output). The optional storefront was executed against the live gateway.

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

## Appendix B — Official Huawei Cloud documentation

These links support the console workflows and feature behavior in the runbook. The synthetic data, source code, diagrams and test scenarios were authored for this workshop.

1. [Creating a Gateway][1]
2. [Viewing or Modifying Gateway Information][2]
3. [Opening APIs — Process Flow][3]
4. [Creating a REST API][4]
5. [Quickly Opening and Calling APIs][5]
6. [Configuring Environments and Environment Variables][6]
7. [Configuring API Request Throttling][7]
8. [Configuring API Access Control][8]
9. [APIG Security Best Practices][9]
10. [Viewing API Call Logs][10]
11. [Viewing Metrics][11]
12. [Monitoring Metrics][12]
13. [Creating a Load Balance Channel][13]
14. [Request Throttling 2.0][14]

[1]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0037.html
[2]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0038.html
[3]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0127.html
[4]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0010.html
[5]: https://support.huaweicloud.com/intl/en-us/qs-apig/apig-ug-180307002.html
[6]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0007.html
[7]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0025.html
[8]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0027.html
[9]: https://support.huaweicloud.com/intl/en-us/bestpractice-apig/apig-bp-0062.html
[10]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0042.html
[11]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0034.html
[12]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0032.html
[13]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0040.html
[14]: https://support.huaweicloud.com/intl/en-us/usermanual-apig/apig_03_0054.html

## Appendix C — Reproducing the lab through the APIG OpenAPI (agent/CI mode)

The live run of this runbook (v1.1) was executed end-to-end without the console, entirely through Huawei Cloud OpenAPIs signed with the AK/SK of a dedicated workshop user. This appendix records the approach so an agent or pipeline can repeat the lab, and captures OpenAPI behaviors that console users never see but automators will.

### C.1 Tooling and access

- Official Python SDK 3.1: PyPI packages `huaweicloudsdkcore`, `huaweicloudsdkapig`, `huaweicloudsdkvpc`, `huaweicloudsdkecs`, `huaweicloudsdkeip`, `huaweicloudsdklts` (note: package names contain no dashes).
- Credentials: AK/SK plus project ID. On an ECS the project ID is available from the instance metadata service (`http://169.254.169.254/openstack/latest/meta_data.json`).
- Signing scheme `SDK-HMAC-SHA256` differs from AWS SigV4 in two ways that break hand-written signers: the string-to-sign contains **no credential scope** (just algorithm, X-Sdk-Date and hash of the canonical request) and the Authorization header uses `Access=AK` instead of `Credential=`. The canonical URI always receives a trailing slash. The SDK's built-in signer handles all of this; a minimal standalone signer is only needed for the few v1 VPC/EIP endpoints not covered by the SDK.

### C.2 Provisioning scripts used by the live run (kept on the workshop ECS, `~/hws`)

| Script | Runbook mapping | Purpose |
|---|---|---|
| `env.sh` | Lab 0 | loads AK/SK, project ID, region from the workshop credentials file |
| `hws_api.py` | Lab 0 | minimal signed-request CLI for endpoints without SDK coverage (VPC v1 subnet/EIP) |
| `provision_network.py` | Lab 0 §3.2 | gateway subnet, nova-apig-sg, ECS SG rule (TCP 8080 from gateway subnet); no EIP (ELB-mode gateways never use a pre-created EIP — see C.3) |
| `provision_gateway.py` | Lab 2 §5.1 | dedicated BASIC gateway in the ECS VPC, single AZ |
| `enable_public.py` | Lab 2 §5.1 | enable public inbound (ELB ingress EIP, bandwidth charging) |
| `fix_public.py` | Lab 2 §5.1 | remove + re-add public ingress EIP (recovers a stuck add-ingress-eip job) |
| `provision_apis.py` | Lab 2 §5.2–5.4 | group nova_shop, 5 REST APIs, `$context.requestId` system parameter mapping, publish to RELEASE |
| `provision_apps.py` | Lab 3 | buyer_app/viewer_app, per-environment API bindings, auto-generated AppCodes |
| `provision_env.py` | Lab 5 | DEV environment, `stage` variables, `#stage#` backend path, publish to RELEASE and DEV; records per-environment publish IDs |
| `provision_policies.py` | Lab 6 | catalog_limit throttle + inventory_deny_test ACL, bind and unbind modes; ACL value defaults to the client private IP as seen by the gateway (override with `HWS_CLIENT_IP`) |
| `provision_lts.py` | Lab 7 §10.1 | enable APIG access-log collection into the LTS group/stream (reuses existing group) |
| `teardown.py` | §13 | idempotent full teardown of workshop resources (policies, apps, APIs, env vars, group, DEV env, gateway, SG, subnet) |
| `state_*.json`, `appcodes.json` | — | resource IDs and secrets produced by the scripts (AppCodes stored root-only, mode 600) |

### C.3 OpenAPI behaviors worth knowing (all observed during the live run)

- `req_params.required` and `req_params.pass_through` are integers (1/0); sending JSON booleans returns APIG.2000 serialization errors.
- Policy binding uses the **publish record ID** of the API in the target environment; publish records are per (API, environment) pair. The version-detail API returns multiple records pipe-separated when an API was published several times — and the record order is **not** identified by environment. After publishing one version to RELEASE and DEV, picking "the last" record bound the ACL to DEV (RELEASE stayed open, DEV denied with APIG.0402). Record the per-environment `publish_id` from the batch-publish response instead (each success record carries `env_id` and `publish_id`).
- Batch publish accepts either an API list or a group ID; passing **both** publishes the entire group — the mistake that briefly published all five APIs to DEV and had to be rolled back by taking four APIs offline.
- Enabling LTS log collection through the instance feature API requires a config containing both `group_id`/`topic_id` and `log_group`/`log_stream` key pairs; either alone is rejected (APIG.2000). The config must be a JSON **string**, not an object. Disabling the feature afterwards is not possible through this API (enable=false fails with APIG.9999/parameter errors); deleting the gateway removes the configuration.
- The `eip_id` field of the create-instance API is ignored for ELB-backed instances; enable public access after creation with the add-ingress-eip API. In la-north-2 inbound bandwidth charging is the only supported mode (APIC.7259 rejects traffic charging). The add-ingress-eip job can be accepted but never complete (retry returns 409 APIC.7711); remove-ingress-eip succeeds and resets the state. Public inbound is optional when the client is inside the VPC — the debug domain resolves to the gateway `ingress_ip` privately.
- API monitoring statistics are available programmatically (`list-lately-api-statistics`, durations like `1h`/`1m` — note the format is `1h`, not `_3600` or seconds) and expose the same counters the console charts render; the response key is `list` with fields `req_count2xx`/`req_count4xx`/`req_count5xx`/`req_count_error`.
- LTS log search: the structured-query API returns nothing for the APIG access stream (unstructured single-line records, no index). Use the raw search API (`list-logs` with `QueryLtsLogParams`, keywords/time-range/limit) — it returns the full access-log lines and a count.
- Teardown field notes: list responses return app/API/environment IDs under `id` (not `instance_id`/`api_id`), AppCodes under `AppCodeBaseInfo.id`, environment variables under `EnvVariableInfo.id`; delete apps **after** deleting APIs (APIG.3481 "app has been bound to APIs" otherwise). Take APIs offline in each environment before deleting them.
