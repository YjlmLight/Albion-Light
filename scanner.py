import json, time
from datetime import datetime, timezone, timedelta
import requests

AODP = "https://west.albion-online-data.com/api/v2/stats"
LOCS = "Bridgewatch,Caerleon,Fort Sterling,Lymhurst,Martlock,Thetford,Brecilien,Black Market"
ITEMS_URL = "https://raw.githubusercontent.com/broderickhyman/ao-bin-dumps/master/formatted/items.json"

VALID_TIERS = ("T4_", "T5_", "T6_", "T7_", "T8_")
VALID_KEYS = (
    "_BAG", "_CAPE", "_HEAD_", "_ARMOR_", "_SHOES_", "_MAIN_", "_2H_", "_OFF_",
    "_MOUNT_", "_POTION_", "_MEAL_", "_ORE", "_HIDE", "_WOOD", "_FIBER", "_ROCK",
    "_METALBAR", "_LEATHER", "_PLANKS", "_CLOTH", "_STONEBLOCK", "_RUNE", "_SOUL", "_RELIC"
)
BAD_KEYS = ("SKIN", "TEST", "DEBUG", "QUEST", "VANITY", "FURNITURE", "JOURNAL", "TROPHY", "TUTORIAL", "UNIQUE_")

def parse_dt(s):
    if not s or s.startswith("0001"):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "")).replace(tzinfo=timezone.utc)
    except Exception:
        return None

def fetch_json(url, params=None):
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                time.sleep(5)
                continue
        except Exception:
            time.sleep(2)
    return []

print("Descargando catalogo oficial de Albion...")
raw_items = fetch_json(ITEMS_URL)
names_es = {}
item_ids = []

for it in raw_items:
    uid = it.get("UniqueName", "")
    if not uid.startswith(VALID_TIERS):
        continue
    if any(b in uid for b in BAD_KEYS):
        continue
    if not any(k in uid for k in VALID_KEYS):
        continue
    # Solo flat (.0) y encantado (.1) para escaneo rapido y liquido
    if "@" in uid and not uid.endswith("@1"):
        continue
    loc = it.get("LocalizedNames") or {}
    es = loc.get("ES-ES") or loc.get("EN-US") or uid
    if uid.endswith("@1") and not es.endswith(".1"):
        es = f"{es} .1"
    names_es[uid] = es
    item_ids.append(uid)

item_ids = sorted(set(item_ids))
print(f"Items filtrados a escanear: {len(item_ids)}")

now = datetime.now(timezone.utc)
today_str = now.strftime("%Y-%m-%d")
yest_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")

# 1) Consultar historial (24h, 7d, 30d)
history_stats = {}  # uid -> {v24, v7, v30, avg30, cities: {city: v7}}
BATCH = 70

for i in range(0, len(item_ids), BATCH):
    chunk = ",".join(item_ids[i:i+BATCH])
    data = fetch_json(f"{AODP}/history/{chunk}.json", {"locations": LOCS, "qualities": "1", "time-scale": "24"})
    for entry in data:
        uid = entry.get("item_id")
        city = entry.get("location")
        rows = entry.get("data") or []
        if not uid or not rows:
            continue
        st = history_stats.setdefault(uid, {"today": 0, "yest": 0, "v7": 0, "v30": 0, "val30": 0, "cities7": {}})
        c7 = 0
        for row in rows:
            cnt = row.get("item_count", 0) or 0
            avg = row.get("avg_price", 0) or 0
            ts = parse_dt(row.get("timestamp", ""))
            if not ts or cnt <= 0:
                continue
            dstr = ts.strftime("%Y-%m-%d")
            age_days = (now - ts).total_seconds() / 86400.0
            if dstr == today_str:
                st["today"] += cnt
            elif dstr == yest_str:
                st["yest"] += cnt
            if age_days <= 7.5:
                st["v7"] += cnt
                c7 += cnt
            if age_days <= 30.5:
                st["v30"] += cnt
                st["val30"] += cnt * avg
        if c7 > 0:
            st["cities7"][city] = st["cities7"].get(city, 0) + c7
    time.sleep(0.35)

# Calcular promedios y ranking Top Ventas
top_items_pool = []
for uid, st in history_stats.items():
    v24 = max(st["today"], st["yest"])
    v30 = st["v30"]
    if v30 <= 0:
        continue
    avg30 = round(st["val30"] / v30)
    st["v24"] = v24
    st["avg30"] = avg30
    top_items_pool.append({
        "id": uid,
        "n": names_es.get(uid, uid),
        "v24": v24,
        "v7": st["v7"],
        "v30": v30,
        "avg": avg30,
        "s24": v24 * avg30,
        "s7": st["v7"] * avg30,
        "s30": v30 * avg30
    })

top_24 = sorted(top_items_pool, key=lambda x: x["v24"], reverse=True)[:70]
top_7 = sorted(top_items_pool, key=lambda x: x["v7"], reverse=True)[:70]
top_30 = sorted(top_items_pool, key=lambda x: x["v30"], reverse=True)[:70]
top_silver = sorted(top_items_pool, key=lambda x: x["s30"], reverse=True)[:70]

# 2) Consultar precios actuales y cruzar oportunidades
prices_by_item = {}
for i in range(0, len(item_ids), BATCH):
    chunk = ",".join(item_ids[i:i+BATCH])
    data = fetch_json(f"{AODP}/prices/{chunk}.json", {"locations": LOCS, "qualities": "1"})
    for row in data:
        uid = row.get("item_id")
        city = row.get("city")
        if not uid or not city:
            continue
        sp = row.get("sell_price_min", 0) or 0
        bp = row.get("buy_price_max", 0) or 0
        sp_dt = parse_dt(row.get("sell_price_min_date"))
        bp_dt = parse_dt(row.get("buy_price_max_date"))
        sp_age = round((now - sp_dt).total_seconds() / 60) if sp_dt else 99999
        bp_age = round((now - bp_dt).total_seconds() / 60) if bp_dt else 99999
        prices_by_item.setdefault(uid, {})[city] = {
            "sp": sp, "sp_age": sp_age,
            "bp": bp, "bp_age": bp_age
        }
    time.sleep(0.35)

MAX_AGE_MIN = 720  # Solo precios vistos hace menos de 12 horas
transport_list = []
buy_dips = []
buy_flips = []

for uid, cities in prices_by_item.items():
    st = history_stats.get(uid)
    if not st:
        continue
    avg30 = st.get("avg30", 0)
    v30 = st.get("v30", 0)
    if v30 < 20 or avg30 <= 0:
        continue
    name = names_es.get(uid, uid)

    # Rutas de transporte
    for c_orig, p_orig in cities.items():
        if c_orig == "Black Market":
            continue
        buy_p = p_orig["sp"]
        if buy_p < 2000 or p_orig["sp_age"] > MAX_AGE_MIN:
            continue
        # Evitar precios manipulados (si cuesta mas del triple del promedio no sirve)
        for c_dest, p_dest in cities.items():
            if c_dest == c_orig:
                continue
            dest_vol7 = st["cities7"].get(c_dest, 0)
            if dest_vol7 < 7:  # Al menos 1 venta diaria promedio en destino
                continue
            # Modo A: Venta Directa (incluye Black Market)
            if p_dest["bp"] > buy_p * 1.12 and p_dest["bp_age"] <= MAX_AGE_MIN and p_dest["bp"] <= avg30 * 3.5:
                gross_roi = (p_dest["bp"] - buy_p) / buy_p
                if gross_roi <= 4.0:
                    transport_list.append({
                        "id": uid, "n": name, "from": c_orig, "to": c_dest, "mode": "direct",
                        "buy": buy_p, "b_age": p_orig["sp_age"],
                        "sell": p_dest["bp"], "s_age": p_dest["bp_age"],
                        "vol7": dest_vol7, "raw_gain": p_dest["bp"] - buy_p
                    })
            # Modo B: Orden de Venta en ciudad destino
            if c_dest != "Black Market" and p_dest["sp"] > buy_p * 1.15 and p_dest["sp_age"] <= MAX_AGE_MIN and p_dest["sp"] <= avg30 * 3.0:
                gross_roi = (p_dest["sp"] - buy_p) / buy_p
                if gross_roi <= 4.0:
                    transport_list.append({
                        "id": uid, "n": name, "from": c_orig, "to": c_dest, "mode": "order",
                        "buy": buy_p, "b_age": p_orig["sp_age"],
                        "sell": p_dest["sp"], "s_age": p_dest["sp_age"],
                        "vol7": dest_vol7, "raw_gain": p_dest["sp"] - buy_p
                    })

    # Sugerencias de compra (Gangas y Flips)
    for city, p in cities.items():
        if city == "Black Market":
            continue
        c_vol7 = st["cities7"].get(city, 0)
        if c_vol7 < 14:  # Liquidez minima: ~2 al dia en esa ciudad
            continue
        # Tipo 1: Ganga muy por debajo del promedio 30d
        if p["sp"] >= 4000 and p["sp_age"] <= MAX_AGE_MIN:
            disc = (avg30 - p["sp"]) / avg30
            if 0.18 <= disc <= 0.85:
                buy_dips.append({
                    "id": uid, "n": name, "city": city, "type": "dip",
                    "price": p["sp"], "ref": avg30, "age": p["sp_age"],
                    "vol7": c_vol7, "pct": round(disc * 100, 1),
                    "raw_gain": avg30 - p["sp"]
                })
        # Tipo 2: Margen amplio para Orden de Compra (Flipping)
        if p["bp"] >= 3000 and p["sp"] > p["bp"] * 1.22 and p["sp_age"] <= MAX_AGE_MIN and p["bp_age"] <= MAX_AGE_MIN:
            if p["sp"] <= avg30 * 2.0:
                spread = (p["sp"] - p["bp"]) / p["bp"]
                buy_flips.append({
                    "id": uid, "n": name, "city": city, "type": "flip",
                    "price": p["bp"], "ref": p["sp"], "age": max(p["sp_age"], p["bp_age"]),
                    "vol7": c_vol7, "pct": round(spread * 100, 1),
                    "raw_gain": p["sp"] - p["bp"]
                })

transport_list.sort(key=lambda x: x["raw_gain"], reverse=True)
buy_dips.sort(key=lambda x: x["raw_gain"], reverse=True)
buy_flips.sort(key=lambda x: x["raw_gain"], reverse=True)

# Catalogo ligero para el buscador en español
catalog = [{"id": uid, "n": names_es[uid]} for uid in item_ids if uid in history_stats]

out = {
    "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    "scanned_items": len(item_ids),
    "top_24": top_24,
    "top_7": top_7,
    "top_30": top_30,
    "top_silver": top_silver,
    "transport": transport_list[:180],
    "dips": buy_dips[:90],
    "flips": buy_flips[:90],
    "catalog": catalog
}

with open("/tmp/market-data.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

print("Listo! Escaneo completado.")
