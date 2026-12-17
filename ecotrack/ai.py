"""Local forecasting and routing, plus optional Claude features."""
import json, math, os, statistics, urllib.request
from datetime import date, timedelta

KEY = os.getenv("ANTHROPIC_API_KEY")
RECOVERED = {"Organic", "Plastic", "Paper", "Metal", "Glass", "E-waste"}

def fill_rate(history):
    """Average rise per day, ignoring drops caused by emptying."""
    daily = {r["day"]: r["pct"] for r in history}
    days = sorted(daily)
    steps = [(daily[b] - daily[a]) / (date.fromisoformat(b) - date.fromisoformat(a)).days
             for a, b in zip(days, days[1:]) if daily[b] > daily[a]]
    return statistics.mean(steps[-7:]) if steps else 0

def route(stops):
    """Nearest-neighbour route from the depot at (0, 0)."""
    left, path, here, km = list(stops), [], (0, 0), 0
    while left:
        nxt = min(left, key=lambda b: math.dist(here, (b["x"], b["y"])))
        km += math.dist(here, (nxt["x"], nxt["y"])); here = (nxt["x"], nxt["y"])
        path.append(nxt["name"]); left.remove(nxt)
    return {"stops": path, "km": round(km + math.dist(here, (0, 0)), 1)}

def insights(data, readings):
    for b in data["bins"]:
        rate = fill_rate([r for r in readings if r["bin_id"] == b["id"]])
        b["days_left"] = max(0, math.ceil((90 - b["fill_pct"]) / rate)) if rate else (0 if b["fill_pct"] >= 90 else None)
    urgent = [b for b in data["bins"] if b["fill_pct"] >= 70 or (b["days_left"] is not None and b["days_left"] <= 2)]
    col, now = data["collections"], date.today()
    total = sum(c["kg"] for c in col)
    daily = lambda d: sum(c["kg"] for c in col if c["day"] == d.isoformat())
    # Forecast: average of the same weekday over the past four weeks
    forecast = [{"day": (now + timedelta(i)).isoformat(),
                 "kg": round(statistics.mean(daily(now + timedelta(i - 7 * w)) for w in range(1, 5)), 1)} for i in range(1, 8)]
    odd = []
    for wt in {c["waste_type"] for c in col}:
        group = [c for c in col if c["waste_type"] == wt]
        if len(group) > 7:
            mean, sd = statistics.mean(c["kg"] for c in group), statistics.pstdev(c["kg"] for c in group)
            odd += [f"{c['day']}: {c['kg']:g} kg of {wt} in {c['area']} is unusually high" for c in group if sd and c["kg"] > mean + 2.5 * sd]
    return {"total": round(total), "rate": round(100 * sum(c["kg"] for c in col if c["waste_type"] in RECOVERED) / total, 1) if total else 0,
            "route": route(urgent), "forecast": forecast, "anomalies": odd[:4]}

def ask(content, system):
    req = urllib.request.Request("https://api.anthropic.com/v1/messages",
        json.dumps({"model": os.getenv("ECOTRACK_MODEL", "claude-sonnet-5-5"), "max_tokens": 1500, "system": system,
                    "messages": [{"role": "user", "content": content}]}).encode(),
        {"x-api-key": KEY, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return "".join(p.get("text", "") for p in json.load(r)["content"])
    except OSError as e:
        raise ValueError(f"AI service unavailable: {e}")

def chat(d, s):
    q = str(d.get("question", ""))[:500]
    if KEY:
        facts = {k: s[k] for k in ("bins", "vehicles", "total", "rate", "route", "forecast", "anomalies")}
        return ask(q, "You are EcoTrack's operations assistant. Answer briefly in plain text, using only this data: " + json.dumps(facts))
    low = q.lower()
    if "route" in low or "bin" in low: return f"Visit in this order: {', '.join(s['route']['stops']) or 'no bins need a visit'} ({s['route']['km']} km)."
    if "forecast" in low or "week" in low: return f"Expected over the next 7 days: {sum(f['kg'] for f in s['forecast']):.0f} kg."
    if "recover" in low or "recycl" in low: return f"Recovery rate is {s['rate']}% of {s['total']} kg."
    return "Offline mode: ask about bins, routes, the weekly forecast or recycling."

def classify(d):
    item, image = str(d.get("item", ""))[:200], d.get("image")
    system = "Classify this waste as Organic, Plastic, Paper, Metal, Glass, E-waste, General or Hazardous. Give the type and one disposal tip in plain text."
    if KEY:
        content = [{"type": "text", "text": item or "Classify the item in the photo."}]
        if image:
            content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": d.get("media_type"), "data": image}})
        return ask(content, system)
    if image: raise ValueError("Photo recognition needs ANTHROPIC_API_KEY. Type the item name instead.")
    words = {"Hazardous": "battery paint chemical medicine syringe", "E-waste": "phone laptop charger cable", "Organic": "food peel vegetable leaves",
             "Plastic": "plastic bottle wrapper", "Paper": "paper cardboard newspaper", "Glass": "glass jar", "Metal": "can tin foil metal"}
    for wt, keys in words.items():
        if any(k in item.lower() for k in keys.split()): return f"{wt}. Keep it separate and clean for collection."
    return "Not recognised. Treat as General, or ask your operator if it could be hazardous."
