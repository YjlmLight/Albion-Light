import json, time
from datetime import datetime, timezone, timedelta
import requests

AODP = "https://west.albion-online-data.com/api/v2/stats"
LOCS = "Bridgewatch,Caerleon,Fort Sterling,Lymhurst,Martlock,Thetford,Brecilien,Black Market"
ITEMS_URL = "https://raw.githubusercontent.com/broderickhyman/ao-bin-dumps/master/formatted/items.json"

RES_KEYS = ("_ORE", "_HIDE", "_WOOD", "_FIBER", "_ROCK", "_METALBAR", "_LEATHER", "_PLANKS", "_CLOTH", "_STONEBLOCK")
BAD_KEYS = (
    "SKIN", "TEST", "DEBUG", "VANITY", "TUTORIAL", "AVATAR", "PORTRAIT",
    "BORDER", "EMOTE", "KILL_TROPHY", "FURNITURE", "FESTIVAL", "FIREWORK", "TRASH"
)
SCAN_ENCH_KEYS = ("_BAG", "_CAPE", "_HEAD_", "_ARMOR_", "_SHOES_", "_MAIN_", "_2H_", "_OFF_", "_POTION_", "_MEAL_", "_LEATHER", "_METALBAR", "_PLANKS", "_CLOTH")

def parse_dt(s):
    if not s or s.startswith("0001"):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "")).replace(tzinfo=timezone.utc)
    except Exception:
        return None

def fetch_json(url, params=None):
    for _ in range(3):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                time.sleep(6)
                continue
        except Exception:
            time.sleep(2)
    return []

def make_batches(ids, max_chars=2600):
    batches, cur, cur_len = [], [], 0
    for uid in ids:
        if cur and cur_len + len(uid) + 1 > max_chars:
            batches.append(",".join(cur))
            cur, cur_len = [uid], len(uid)
        else:
            cur.append(uid)
            cur_len += len(uid) + 1
    if cur:
        batches.append(",".join(cur))
    return batches

print("Descargando catalogo completo de Albion...")
raw_items = fetch_json(ITEMS_URL)

names_es = {}
catalog = []
scan_ids = []

for it in raw_items:
    uid = it.get("UniqueName", "")
    if not uid or any(b in uid for b in BAD_KEYS):
        continue
    if uid.startswith("QUESTITEM_") and "TOKEN_ROYAL" not in uid:
        continue
    loc = it.get("LocalizedNames")
    if not loc:
        continue
    es = loc.get("ES-ES") or loc.get("EN-US") or uid

    # 1) Catalogo completo base para buscador (sin duplicados @1..@4)
    if "@" not in uid and "_LEVEL" not in uid:
        is_valid_base = (
            uid.startswith(("T1_", "T2_", "T3_", "T4_", "T5_", "T6_", "T7_", "T8_", "UNIQUE_"))
            or "TOKEN_ROYAL" in uid or "FACTION_" in uid or "ARTEFACT" in uid
        )
        if is_valid_base:
            entry = {"id": uid, "n": es}
            if any(uid.endswith(k) for k in RES_KEYS):
                entry["r"] = 1
            catalog.append(entry)

    # 2) Lista ampliada para escaner de mercado (T3-T8, .0/.1/.2/.3, monturas, herramientas, artefactos)
    ench_num = 0
    if "@" in uid:
        try:
            ench_num = int(uid.split("@")[-1])
        except ValueError:
            continue
        if ench_num > 3:
            continue

    es_label = f"{es} .{ench_num}" if ench_num > 0 and not es.endswith(f".{ench_num}") else es
    names_es[uid] = es_label

    if ench_num == 0 and (uid.startswith(("T3_", "T4_", "T5_", "T6_", "T7_", "T8_", "UNIQUE_MOUNT_")) or "TOKEN_ROYAL" in uid):
        scan_ids.append(uid)
    elif ench_num in (1, 2, 3) and uid.startswith(("T4_", "T5_", "T6_", "T7_", "T8_")) and any(k in uid for k in SCAN_ENCH_KEYS):
        scan_ids.append(uid)

scan_ids = sorted(set(scan_ids))
batches = make_batches(scan_ids)
print(f"Catalogo buscador: {len(catalog)} items | Escaneo mercado: {len(scan_ids)} items en {len(batches)} lotes")

now = datetime.now(timezone.utc)
today_str = now.strftime("%Y-%m-%d")
yest_str = (now - timedelta(days=1)).strftime("%Y-%m-%d")

history_stats = {}
for chunk in batches:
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
    time.sleep(0.55)

top_pool = []
for uid, st in history_stats.items():
    v24 = max(st["today"], st["yest"])
    v30 = st["v30"]
    if v30 <= 0:
        continue
    avg30 = round(st["val30"] / v30)
    st["v24"] = v24
    st["avg30"] = avg30
    top_pool.append({
        "id": uid, "n": names_es.get(uid, uid),
        "v24": v24, "v7": st["v7"], "v30": v30, "avg": avg30,
        "s24": v24 * avg30, "s7": st["v7"] * avg30, "s30": v30 * avg30
    })

top_24 = sorted(top_pool, key=lambda x: x["v24"], reverse=True)[:80]
top_7 = sorted(top_pool, key=lambda x: x["v7"], reverse=True)[:80]
top_30 = sorted(top_pool, key=lambda x: x["v30"], reverse=True)[:80]
top_silver = sorted(top_pool, key=lambda x: x["s30"], reverse=True)[:80]

prices_by_item = {}
for chunk in batches:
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
        prices_by_item.setdefault(uid, {})[city] = {
            "sp": sp, "sp_age": round((now - sp_dt).total_seconds() / 60) if sp_dt else 99999,
            "bp": bp, "bp_age": round((now - bp_dt).total_seconds() / 60) if bp_dt else 99999
        }
    time.sleep(0.55)

MAX_AGE_MIN = 720
transport_list, buy_dips, buy_flips = [], [], []

for uid, cities in prices_by_item.items():
    st = history_stats.get(uid)
    if not st or st.get("v30", 0) < 15 or st.get("avg30", 0) <= 0:
        continue
    avg30 = st["avg30"]
    name = names_es.get(uid, uid)

    for c_orig, p_orig in cities.items():
        if c_orig == "Black Market":
            continue
        buy_p = p_orig["sp"]
        if buy_p < 1500 or p_orig["sp_age"] > MAX_AGE_MIN:
            continue
        for c_dest, p_dest in cities.items():
            if c_dest == c_orig or st["cities7"].get(c_dest, 0) < 5:
                continue
            dest_vol7 = st["cities7"][c_dest]
            if p_dest["bp"] > buy_p * 1.12 and p_dest["bp_age"] <= MAX_AGE_MIN and p_dest["bp"] <= avg30 * 3.5:
                if (p_dest["bp"] - buy_p) / buy_p <= 4.0:
                    transport_list.append({
                        "id": uid, "n": name, "from": c_orig, "to": c_dest, "mode": "direct",
                        "buy": buy_p, "b_age": p_orig["sp_age"], "sell": p_dest["bp"], "s_age": p_dest["bp_age"],
                        "vol7": dest_vol7, "raw_gain": p_dest["bp"] - buy_p
                    })
            if c_dest != "Black Market" and p_dest["sp"] > buy_p * 1.15 and p_dest["sp_age"] <= MAX_AGE_MIN and p_dest["sp"] <= avg30 * 3.0:
                if (p_dest["sp"] - buy_p) / buy_p <= 4.0:
                    transport_list.append({
                        "id": uid, "n": name, "from": c_orig, "to": c_dest, "mode": "order",
                        "buy": buy_p, "b_age": p_orig["sp_age"], "sell": p_dest["sp"], "s_age": p_dest["sp_age"],
                        "vol7": dest_vol7, "raw_gain": p_dest["sp"] - buy_p
                    })

    for city, p in cities.items():
        if city == "Black Market" or st["cities7"].get(city, 0) < 10:
            continue
        c_vol7 = st["cities7"][city]
        if p["sp"] >= 3000 and p["sp_age"] <= MAX_AGE_MIN:
            disc = (avg30 - p["sp"]) / avg30
            if 0.18 <= disc <= 0.85:
                buy_dips.append({
                    "id": uid, "n": name, "city": city, "type": "dip",
                    "price": p["sp"], "ref": avg30, "age": p["sp_age"],
                    "vol7": c_vol7, "pct": round(disc * 100, 1), "raw_gain": avg30 - p["sp"]
                })
        if p["bp"] >= 2500 and p["sp"] > p["bp"] * 1.20 and p["sp_age"] <= MAX_AGE_MIN and p["bp_age"] <= MAX_AGE_MIN:
            if p["sp"] <= avg30 * 2.0:
                spread = (p["sp"] - p["bp"]) / p["bp"]
                buy_flips.append({
                    "id": uid, "n": name, "city": city, "type": "flip",
                    "price": p["bp"], "ref": p["sp"], "age": max(p["sp_age"], p["bp_age"]),
                    "vol7": c_vol7, "pct": round(spread * 100, 1), "raw_gain": p["sp"] - p["bp"]
                })

transport_list.sort(key=lambda x: x["raw_gain"], reverse=True)
buy_dips.sort(key=lambda x: x["raw_gain"], reverse=True)
buy_flips.sort(key=lambda x: x["raw_gain"], reverse=True)

out = {
    "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    "scanned_items": len(scan_ids),
    "top_24": top_24, "top_7": top_7, "top_30": top_30, "top_silver": top_silver,
    "transport": transport_list[:200], "dips": buy_dips[:100], "flips": buy_flips[:100],
    "catalog": catalog
}

with open("/tmp/market-data.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
print("Escaneo completo finalizado.")
