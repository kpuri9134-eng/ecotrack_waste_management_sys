"""EcoTrack AI: run `python app.py [port]`. Standard library only."""
import csv, io, json, os, random, sqlite3, sys, threading
from datetime import date, timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import ai

ROOT = Path(__file__).parent
TYPES = ["Organic", "Plastic", "Paper", "Metal", "Glass", "E-waste", "General", "Hazardous"]
LOCK = threading.RLock()
DB = sqlite3.connect(ROOT / "waste.db", check_same_thread=False)
DB.row_factory = sqlite3.Row
DB.executescript("""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS bins(id INTEGER PRIMARY KEY,name TEXT,area TEXT,waste_type TEXT,capacity_kg REAL CHECK(capacity_kg>0),fill_pct REAL CHECK(fill_pct BETWEEN 0 AND 100),x REAL,y REAL);
CREATE TABLE IF NOT EXISTS readings(bin_id INTEGER REFERENCES bins(id) ON DELETE CASCADE,day TEXT,pct REAL);
CREATE TABLE IF NOT EXISTS vehicles(id INTEGER PRIMARY KEY,name TEXT,plate TEXT UNIQUE,driver TEXT,status TEXT DEFAULT 'Available');
CREATE TABLE IF NOT EXISTS requests(id INTEGER PRIMARY KEY,name TEXT,phone TEXT,address TEXT,area TEXT,waste_type TEXT,est_kg REAL,pref_date TEXT,status TEXT DEFAULT 'Pending',vehicle_id INTEGER REFERENCES vehicles(id) ON DELETE SET NULL);
CREATE TABLE IF NOT EXISTS collections(id INTEGER PRIMARY KEY,day TEXT,area TEXT,waste_type TEXT,kg REAL CHECK(kg>0),source TEXT);
""")

def rows(q, *a): return [dict(r) for r in DB.execute(q, a)]
def run(q, *a): return DB.execute(q, a)
def today(): return date.today().isoformat()

def need(table, i):
    found = rows(f"SELECT * FROM {table} WHERE id=?", i)
    if not found: raise ValueError("Record not found.")
    return found[0]

def text(d, k):
    v = str(d.get(k, "")).strip()
    if not v: raise ValueError(f"{k.replace('_', ' ').capitalize()} is required.")
    return v[:120]

def num(d, k, lo, hi):
    try: v = float(d.get(k))
    except (TypeError, ValueError): raise ValueError(f"{k} must be a number.")
    if not lo <= v <= hi: raise ValueError(f"{k} must be between {lo} and {hi}.")
    return v

def kind(d):
    if d.get("waste_type") not in TYPES: raise ValueError("Choose a valid waste type.")
    return d["waste_type"]

def log(area, wt, kg, source):
    run("INSERT INTO collections(day,area,waste_type,kg,source) VALUES(?,?,?,?,?)", today(), area, wt, kg, source)

def act(name, d):
    i = d.get("id")
    if name == "add_bin":
        pct = num(d, "fill_pct", 0, 100)
        c = run("INSERT INTO bins(name,area,waste_type,capacity_kg,fill_pct,x,y) VALUES(?,?,?,?,?,?,?)",
                text(d, "name"), text(d, "area"), kind(d), num(d, "capacity_kg", 1, 10000), pct,
                num(d, "x", -100, 100), num(d, "y", -100, 100))
        run("INSERT INTO readings VALUES(?,?,?)", c.lastrowid, today(), pct)
    elif name == "set_fill":
        need("bins", i); pct = num(d, "fill_pct", 0, 100)
        run("UPDATE bins SET fill_pct=? WHERE id=?", pct, i)
        run("INSERT INTO readings VALUES(?,?,?)", i, today(), pct)
    elif name == "empty_bin":
        b = need("bins", i)
        if not b["fill_pct"]: raise ValueError("This bin is already empty.")
        log(b["area"], b["waste_type"], b["capacity_kg"] * b["fill_pct"] / 100, "Bin")
        act("set_fill", {"id": i, "fill_pct": 0})
    elif name == "add_request":
        try: when = date.fromisoformat(text(d, "pref_date")).isoformat()
        except ValueError: raise ValueError("Enter a date as YYYY-MM-DD.")
        run("INSERT INTO requests(name,phone,address,area,waste_type,est_kg,pref_date) VALUES(?,?,?,?,?,?,?)",
            text(d, "name"), str(d.get("phone", ""))[:20], text(d, "address"), text(d, "area"), kind(d), num(d, "est_kg", 0.1, 10000), when)
    elif name == "schedule":
        r, v = need("requests", i), need("vehicles", d.get("vehicle_id"))
        if r["status"] != "Pending" or v["status"] != "Available": raise ValueError("Needs a pending request and an available vehicle.")
        run("UPDATE requests SET status='Scheduled',vehicle_id=? WHERE id=?", v["id"], i)
        run("UPDATE vehicles SET status='On route' WHERE id=?", v["id"])
    elif name in ("collect", "cancel"):
        r = need("requests", i)
        if r["status"] not in (["Scheduled"] if name == "collect" else ["Pending", "Scheduled"]):
            raise ValueError("That step is not allowed for this request.")
        if name == "collect":
            log(r["area"], r["waste_type"], num({"kg": d.get("kg") or r["est_kg"]}, "kg", 0.1, 10000), "Pickup")
        run("UPDATE requests SET status=? WHERE id=?", "Collected" if name == "collect" else "Cancelled", i)
        run("UPDATE vehicles SET status='Available' WHERE id=?", r["vehicle_id"])
    elif name == "add_vehicle":
        run("INSERT INTO vehicles(name,plate,driver) VALUES(?,?,?)", text(d, "name"), text(d, "plate").upper(), text(d, "driver"))
    elif name in ("toggle_vehicle", "delete_vehicle"):
        v = need("vehicles", i)
        if v["status"] == "On route": raise ValueError("This vehicle is on route.")
        if name == "delete_vehicle": run("DELETE FROM vehicles WHERE id=?", i)
        else: run("UPDATE vehicles SET status=? WHERE id=?", "Maintenance" if v["status"] == "Available" else "Available", i)
    elif name == "add_collection":
        log(text(d, "area"), kind(d), num(d, "kg", 0.1, 10000), "Manual")
    elif name in ("delete_bin", "delete_collection"):
        run(f"DELETE FROM {name[7:]}{'s'} WHERE id=?", i)
    else: raise ValueError("Unknown action.")

def state():
    data = {t: rows(f"SELECT * FROM {t} ORDER BY id DESC") for t in ("bins", "vehicles", "requests", "collections")}
    data.update(ai.insights(data, rows("SELECT * FROM readings ORDER BY rowid")), types=TYPES, llm=bool(ai.KEY))
    return data

def seed():
    if rows("SELECT 1 FROM bins LIMIT 1"): return
    random.seed(7)
    for n, (area, wt) in enumerate([("Pimpri", "Organic"), ("Chinchwad", "Plastic"), ("Nigdi", "Paper"), ("Akurdi", "Glass"), ("Bhosari", "General"), ("Wakad", "Metal")], 1):
        rate, pct = random.randint(6, 16), random.randint(5, 25)
        run("INSERT INTO bins VALUES(?,?,?,?,?,?,?,?)", n, f"BIN-{n:02}", area, wt, 200, 0, random.uniform(-6, 6), random.uniform(-6, 6))
        for ago in range(5, -1, -1):
            level = min(100, pct + rate * (5 - ago))
            run("INSERT INTO readings VALUES(?,?,?)", n, (date.today() - timedelta(ago)).isoformat(), level)
        run("UPDATE bins SET fill_pct=? WHERE id=?", level, n)
        for ago in range(1, 29):
            run("INSERT INTO collections(day,area,waste_type,kg,source) VALUES(?,?,?,?,'Sample')", (date.today() - timedelta(ago)).isoformat(), area, wt, random.randint(8, 40))
    for n in (1, 2, 3):
        act("add_vehicle", {"name": f"Truck {n}", "plate": f"MH14AB100{n}", "driver": ["Ravi", "Sunita", "Imran"][n - 1]})
    act("add_request", {"name": "Asha", "address": "12 Station Road", "area": "Pimpri", "waste_type": "E-waste", "est_kg": 18, "pref_date": today()})

class Handler(BaseHTTPRequestHandler):
    def send(self, body, ctype="application/json", code=200):
        if not isinstance(body, (str, bytes)): body = json.dumps(body)
        body = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path == "/": return self.send((ROOT / "static/index.html").read_bytes(), "text/html; charset=utf-8")
        with LOCK:
            if self.path == "/api/state": return self.send(state())
            if self.path == "/api/export":
                out = io.StringIO(); w = csv.writer(out)
                w.writerow(["id", "date", "area", "type", "kg", "source"])
                for r in rows("SELECT * FROM collections"):
                    w.writerow([("'" + v) if isinstance(v, str) and v[:1] in "=+-@" else v for v in r.values()])
                return self.send(out.getvalue(), "text/csv")
        self.send({"error": "Not found"}, code=404)

    def do_POST(self):
        try:
            if self.headers.get_content_type() != "application/json": raise ValueError("Send JSON.")
            size = int(self.headers.get("Content-Length", 0))
            if size > 6_000_000: raise ValueError("Upload is too large (4 MB image limit).")
            d, name = json.loads(self.rfile.read(size)), self.path.removeprefix("/api/")
            if name in ("chat", "classify"):
                with LOCK: snapshot = state()
                return self.send({"reply": ai.chat(d, snapshot) if name == "chat" else ai.classify(d)})
            with LOCK, DB: act(name, d)
            self.send({"ok": True})
        except sqlite3.IntegrityError: self.send({"error": "Duplicate or invalid record."}, code=409)
        except ValueError as e: self.send({"error": str(e)}, code=400)
        except Exception as e:
            print("Error:", e); self.send({"error": "Something went wrong. Check the terminal."}, code=500)

if __name__ == "__main__":
    with DB: seed()
    port = int(sys.argv[1] if len(sys.argv) > 1 else os.getenv("PORT", 8000))
    print(f"EcoTrack is running at http://localhost:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
