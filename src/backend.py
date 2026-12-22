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
