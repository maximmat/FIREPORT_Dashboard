import json
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

CHMI_META_URL = "https://opendata.chmi.cz/hydrology/now/metadata/meta1.json"
CHMI_META3_URL = "https://opendata.chmi.cz/hydrology/now/metadata/meta3.json"
CHMI_HYDRO_DATA_BASE = "https://opendata.chmi.cz/hydrology/now/data/"
CHMI_ALERTS_INDEX_URL = "https://opendata.chmi.cz/meteorology/weather/alerts/cap/"
CHMI_ALERTS_WEB_URL = "https://vystrahy-cr.chmi.cz/"
CHMI_HYDRO_WEB_FALLBACK = "https://hydro.chmi.cz/"

USER_AGENT = "FireportDashboard/1.0 (+https://opendata.chmi.cz)"
HTTP_TIMEOUT = 15

META_TTL = 12 * 3600      # 12 hodin
HYDRO_TTL = 5 * 60        # 5 minut
ALERTS_TTL = 5 * 60       # 5 minut

CAP_NS = {"cap": "urn:oasis:names:tc:emergency:cap:1.2"}

# Vybrané nejčastější ORP (včetně celého Libereckého kraje); uživatel může zadat libovolný CISORP kód
COMMON_ORPS = [
    ("5105", "Liberec (vč. Hrádek nad Nisou, Chrastava)"),
    ("5102", "Frýdlant"),
    ("5103", "Jablonec nad Nisou"),
    ("5104", "Jilemnice"),
    ("5101", "Česká Lípa"),
    ("5106", "Nový Bor"),
    ("5107", "Semily"),
    ("5108", "Tanvald"),
    ("5109", "Turnov"),
    ("5110", "Železný Brod"),
    ("4202", "Děčín"),
    ("4211", "Rumburk"),
    ("4215", "Varnsdorf"),
    ("4214", "Ústí nad Labem"),
    ("5205", "Hradec Králové"),
    ("5213", "Trutnov"),
    ("5214", "Vrchlabí"),
    ("1100", "Praha"),
    ("2115", "Mladá Boleslav"),
    ("6403", "Brno"),
    ("8118", "Ostrava"),
    ("3209", "Plzeň"),
    ("3103", "České Budějovice"),
    ("7107", "Olomouc"),
    ("5309", "Pardubice"),
    ("6304", "Jihlava"),
    ("4102", "Karlovy Vary"),
    ("7213", "Zlín"),
]

_lock = threading.Lock()
_meta_cache = {"ts": 0.0, "by_dbc": {}, "list": []}
_hydro_cache = {}   # dbc -> {"ts": float, "data": dict}
_alerts_cache = {}  # orp_code -> {"ts": float, "data": dict}
_refreshing = set()


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        return resp.read()


def _parse_iso_dt(value: str):
    if not value:
        return None
    try:
        v = value.strip()
        if v.endswith("Z"):
            v = v[:-1] + "+00:00"
        return datetime.fromisoformat(v)
    except Exception:
        return None


def _to_local(dt: datetime) -> datetime:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def _load_meta_sync():
    raw = _http_get(CHMI_META_URL)
    payload = json.loads(raw.decode("utf-8"))
    inner = payload.get("data", {}).get("data", {})
    header = [h.strip() for h in inner.get("header", "").split(",") if h.strip()]
    values = inner.get("values", [])

    by_dbc = {}
    stations_list = []

    # Načíst rozšířená metadata meta3.json kvůli přímým odkazům WWW_CHMI
    www_by_obj = {}
    try:
        raw3 = _http_get(CHMI_META3_URL)
        p3 = json.loads(raw3.decode("utf-8"))
        in3 = p3.get("data", {}).get("data", {})
        hdr3 = [h.strip() for h in in3.get("header", "").split(",") if h.strip()]
        for r3 in in3.get("values", []):
            if len(r3) == len(hdr3):
                d3 = dict(zip(hdr3, r3))
                oid = str(d3.get("objID", "")).strip()
                url = str(d3.get("WWW_CHMI", "") or "").strip()
                if oid and url.startswith("http"):
                    www_by_obj[oid] = url
    except Exception:
        pass

    for row in values:
        if len(row) != len(header):
            continue
        item = dict(zip(header, row))
        dbc = str(item.get("DBC", "")).strip()
        obj_id = str(item.get("objID", "")).strip()
        if not dbc or not obj_id:
            continue
        item["WWW_CHMI"] = www_by_obj.get(obj_id, CHMI_HYDRO_WEB_FALLBACK)
        by_dbc[dbc] = item
        stations_list.append({
            "dbc": dbc,
            "obj_id": obj_id,
            "station_name": item.get("STATION_NAME") or "",
            "stream_name": item.get("STREAM_NAME") or "",
            "is_forecast": bool(item.get("ISFORECAST")),
            "label": f"{item.get('STREAM_NAME') or '?'} – {item.get('STATION_NAME') or '?'} ({dbc})"
        })

    stations_list.sort(key=lambda x: (x["stream_name"].lower(), x["station_name"].lower()))

    with _lock:
        _meta_cache["ts"] = time.time()
        _meta_cache["by_dbc"] = by_dbc
        _meta_cache["list"] = stations_list
    return by_dbc


def get_stations_list(force: bool = False):
    now = time.time()
    with _lock:
        if not force and _meta_cache["list"] and (now - _meta_cache["ts"] < META_TTL):
            return _meta_cache["list"]
    try:
        _load_meta_sync()
    except Exception:
        pass
    with _lock:
        return list(_meta_cache["list"])


def _get_station_meta(dbc: str):
    now = time.time()
    with _lock:
        if _meta_cache["by_dbc"] and (now - _meta_cache["ts"] < META_TTL):
            return _meta_cache["by_dbc"].get(dbc)
    try:
        by_dbc = _load_meta_sync()
        return by_dbc.get(dbc)
    except Exception:
        with _lock:
            return _meta_cache["by_dbc"].get(dbc)


def _calc_spa(level_cm, flow_m3s, meta):
    if not meta:
        return 0
    spa_typ = (meta.get("SPA_TYP") or "H").upper()
    if spa_typ == "Q" and flow_m3s is not None:
        val = flow_m3s
        keys = ("SPA1Q", "SPA2Q", "SPA3Q", "SPA4Q")
    else:
        val = level_cm
        keys = ("SPA1H", "SPA2H", "SPA3H", "SPA4H")

    if val is None:
        return 0

    spa = 0
    for idx, key in enumerate(keys, start=1):
        limit = meta.get(key)
        if limit is not None:
            try:
                if float(val) >= float(limit):
                    spa = idx
            except (TypeError, ValueError):
                pass
    return spa


def _fetch_hydro_sync(dbc: str):
    dbc = str(dbc).strip()
    if not dbc:
        return None

    meta = _get_station_meta(dbc)
    obj_id = meta.get("objID") if meta else f"0-203-1-{dbc}"
    url = f"{CHMI_HYDRO_DATA_BASE}{obj_id}.json"

    raw = _http_get(url)
    payload = json.loads(raw.decode("utf-8"))

    obj_list = payload.get("objList") or []
    if not obj_list:
        raise ValueError("Prázdný objList z ČHMÚ")

    ts_map = {}
    for ts in obj_list[0].get("tsList") or []:
        cid = ts.get("tsConID")
        if cid:
            ts_map[cid] = ts.get("tsData") or []

    def parse_series(series):
        pts = []
        for entry in series:
            val = entry.get("value")
            dt = _parse_iso_dt(entry.get("dt"))
            if val is None or dt is None:
                continue
            try:
                fval = float(val)
            except (TypeError, ValueError):
                continue
            pts.append((dt, fval))
        pts.sort(key=lambda x: x[0])
        return pts

    h_pts = parse_series(ts_map.get("H", []))
    hf_pts = parse_series(ts_map.get("H_F", []))
    q_pts = parse_series(ts_map.get("Q", []))

    current_level = h_pts[-1][1] if h_pts else None
    last_dt = h_pts[-1][0] if h_pts else None
    current_flow = round(q_pts[-1][1], 2) if q_pts else None

    # Trend oproti stavu před ~60 minutami
    trend = "steady"
    trend_diff = 0.0
    if len(h_pts) >= 2 and last_dt is not None:
        target_dt = last_dt - timedelta(minutes=60)
        ref_pt = min(h_pts, key=lambda p: abs((p[0] - target_dt).total_seconds()))
        trend_diff = round(current_level - ref_pt[1], 1)
        if trend_diff >= 2.0:
            trend = "rising"
        elif trend_diff <= -2.0:
            trend = "falling"

    # Předpověď: pouze budoucí body od posledního měření, max +36 hodin
    forecast_pts = []
    if hf_pts:
        ref_now = last_dt or datetime.now(timezone.utc)
        cutoff = ref_now + timedelta(hours=36)
        for dt, val in hf_pts:
            if dt >= ref_now and dt <= cutoff:
                forecast_pts.append((dt, val))

    forecast_max = None
    forecast_max_time = None
    forecast_max_spa = 0
    if forecast_pts:
        max_pt = max(forecast_pts, key=lambda p: p[1])
        forecast_max = round(max_pt[1], 1)
        forecast_max_time = _to_local(max_pt[0]).strftime("%H:%M")
        forecast_max_spa = _calc_spa(forecast_max, None, meta)

    spa_level = _calc_spa(current_level, current_flow, meta)
    measured_local = _to_local(last_dt) if last_dt else None

    # Sestavení bodů pro graf (epoch ms + hodnota v cm)
    history_chart = [
        {"t": int(dt.timestamp() * 1000), "v": round(v, 1)}
        for dt, v in h_pts
    ]
    forecast_chart = [
        {"t": int(dt.timestamp() * 1000), "v": round(v, 1)}
        for dt, v in forecast_pts
    ]

    result = {
        "ok": True,
        "dbc": dbc,
        "obj_id": obj_id,
        "station_name": (meta.get("STATION_NAME") if meta else f"Stanice {dbc}"),
        "stream_name": (meta.get("STREAM_NAME") if meta else "Vodní tok"),
        "level_cm": round(current_level, 1) if current_level is not None else None,
        "flow_m3s": current_flow,
        "measured_at": measured_local.strftime("%H:%M") if measured_local else None,
        "measured_iso": last_dt.isoformat() if last_dt else None,
        "trend": trend,
        "trend_diff_cm": trend_diff,
        "spa_level": spa_level,
        "spa_thresholds": {
            "dry": meta.get("DRYH") if meta else None,
            "spa1": meta.get("SPA1H") if meta else None,
            "spa2": meta.get("SPA2H") if meta else None,
            "spa3": meta.get("SPA3H") if meta else None,
            "spa4": meta.get("SPA4H") if meta else None,
        },
        "has_forecast": bool(forecast_chart),
        "forecast_max_cm": forecast_max,
        "forecast_max_at": forecast_max_time,
        "forecast_max_spa": forecast_max_spa,
        "history": history_chart,
        "forecast": forecast_chart,
        "chmi_url": (meta.get("WWW_CHMI") if meta else None) or CHMI_HYDRO_WEB_FALLBACK,
        "fetched_at": int(time.time()),
    }

    with _lock:
        _hydro_cache[dbc] = {"ts": time.time(), "data": result}
    return result


def _find_latest_cap_50_file():
    html = _http_get(CHMI_ALERTS_INDEX_URL).decode("utf-8", errors="ignore")
    # Příklad řádku: <a href="alert_cap_50_131234.xml">alert_cap_50_131234.xml</a>   13-Dec-2026 12:35   12345
    pattern = re.compile(
        r'href="(alert_cap_50_[^"]+\.xml)"[^>]*>[^<]+</a>\s+(\d{2}-[A-Za-z]{3}-\d{4}\s+\d{2}:\d{2})'
    )
    candidates = []
    for fname, dt_str in pattern.findall(html):
        try:
            dt = datetime.strptime(dt_str, "%d-%b-%Y %H:%M")
            candidates.append((dt, fname))
        except ValueError:
            continue

    if not candidates:
        # Fallback: pokud se změnil formát indexu, zkusit aspoň seznam souborů
        files = re.findall(r'href="(alert_cap_50_[^"]+\.xml)"', html)
        return files[-1] if files else None

    candidates.sort(key=lambda x: x[0])
    return candidates[-1][1]


def _format_alert_time(onset_dt, expires_dt, now_local):
    def fmt_day_time(dt):
        local = _to_local(dt)
        if local.date() == now_local.date():
            return local.strftime("%H:%M")
        if local.date() == (now_local.date() + timedelta(days=1)):
            return "zítřka " + local.strftime("%H:%M")
        return local.strftime("%d.%m. %H:%M")

    if onset_dt and expires_dt:
        onset_local = _to_local(onset_dt)
        if onset_local <= now_local:
            return f"do {fmt_day_time(expires_dt)}"
        return f"od {fmt_day_time(onset_dt)} do {fmt_day_time(expires_dt)}"
    if expires_dt:
        return f"do {fmt_day_time(expires_dt)}"
    if onset_dt:
        return f"od {fmt_day_time(onset_dt)}"
    return ""


def _fetch_alerts_sync(orp_code: str):
    orp_code = str(orp_code).strip()
    if not orp_code:
        return {"ok": True, "orp_code": "", "alerts": [], "fetched_at": int(time.time())}

    latest_file = _find_latest_cap_50_file()
    if not latest_file:
        raise ValueError("Nepodařilo se najít CAP XML soubor na ČHMÚ")

    xml_bytes = _http_get(CHMI_ALERTS_INDEX_URL + latest_file)
    root = ET.fromstring(xml_bytes)

    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone()

    alerts = []
    seen = set()

    for info in root.findall("cap:info", CAP_NS):
        lang = (info.findtext("cap:language", "", CAP_NS) or "").lower()
        if not lang.startswith("cs"):
            continue

        event = (info.findtext("cap:event", "", CAP_NS) or "").strip()
        if not event:
            continue
        low_event = event.lower()
        if low_event.startswith("žádná výstraha") or low_event.startswith("žádný výhled"):
            continue

        params = {}
        for p in info.findall("cap:parameter", CAP_NS):
            vn = (p.findtext("cap:valueName", "", CAP_NS) or "").strip()
            v = (p.findtext("cap:value", "", CAP_NS) or "").strip()
            if vn:
                params[vn] = v

        # Určení stupně nebezpečí (2=žlutá, 3=oranžová, 4=červená)
        level = 0
        color = "yellow"
        al = params.get("awareness_level", "")
        if al:
            parts = [x.strip().lower() for x in al.split(";")]
            try:
                level = int(parts[0])
            except (ValueError, IndexError):
                level = 0
            if len(parts) >= 2 and parts[1] in ("yellow", "orange", "red"):
                color = parts[1]
        else:
            sev = (info.findtext("cap:severity", "", CAP_NS) or "").lower()
            if sev == "moderate":
                level, color = 2, "yellow"
            elif sev == "severe":
                level, color = 3, "orange"
            elif sev == "extreme":
                level, color = 4, "red"

        if level < 2:
            continue

        # Kontrola, zda platí pro dané CISORP
        matches_orp = False
        for area in info.findall("cap:area", CAP_NS):
            for geo in area.findall("cap:geocode", CAP_NS):
                if (geo.findtext("cap:valueName", "", CAP_NS) or "").strip() == "CISORP":
                    if (geo.findtext("cap:value", "", CAP_NS) or "").strip() == orp_code:
                        matches_orp = True
                        break
            if matches_orp:
                break

        if not matches_orp:
            continue

        onset_str = info.findtext("cap:onset", "", CAP_NS) or ""
        expires_str = info.findtext("cap:expires", "", CAP_NS) or params.get("eventEndingTime", "")
        onset_dt = _parse_iso_dt(onset_str)
        expires_dt = _parse_iso_dt(expires_str)

        # Ignorovat již vypršené výstrahy
        if expires_dt and expires_dt.astimezone(timezone.utc) < now_utc:
            continue

        active_now = True
        if onset_dt and onset_dt.astimezone(timezone.utc) > now_utc:
            active_now = False

        dedup_key = (event, level, onset_str, expires_str)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        awareness_type = params.get("awareness_type", "")
        alerts.append({
            "event": event,
            "level": level,
            "color": color,
            "awareness_type": awareness_type,
            "active_now": active_now,
            "time_label": _format_alert_time(onset_dt, expires_dt, now_local),
            "onset": onset_str,
            "expires": expires_str,
        })

    alerts.sort(key=lambda a: (-a["level"], not a["active_now"], a["onset"]))

    result = {
        "ok": True,
        "orp_code": orp_code,
        "source_file": latest_file,
        "alerts": alerts,
        "chmi_url": CHMI_ALERTS_WEB_URL,
        "fetched_at": int(time.time()),
    }

    with _lock:
        _alerts_cache[orp_code] = {"ts": time.time(), "data": result}
    return result


def _trigger_bg_refresh(key, fn, *args):
    with _lock:
        if key in _refreshing:
            return
        _refreshing.add(key)

    def worker():
        try:
            fn(*args)
        except Exception:
            pass
        finally:
            with _lock:
                _refreshing.discard(key)

    threading.Thread(target=worker, daemon=True).start()


def get_hydro_data(dbc: str):
    dbc = str(dbc or "").strip()
    if not dbc:
        return None
    now = time.time()
    with _lock:
        entry = _hydro_cache.get(dbc)

    if entry:
        if now - entry["ts"] > HYDRO_TTL:
            _trigger_bg_refresh(("hydro", dbc), _fetch_hydro_sync, dbc)
        return entry["data"]

    try:
        return _fetch_hydro_sync(dbc)
    except Exception as e:
        return {"ok": False, "dbc": dbc, "error": str(e)}


def get_alerts_data(orp_code: str):
    orp_code = str(orp_code or "").strip()
    if not orp_code:
        return None
    now = time.time()
    with _lock:
        entry = _alerts_cache.get(orp_code)

    if entry:
        if now - entry["ts"] > ALERTS_TTL:
            _trigger_bg_refresh(("alerts", orp_code), _fetch_alerts_sync, orp_code)
        return entry["data"]

    try:
        return _fetch_alerts_sync(orp_code)
    except Exception as e:
        return {"ok": False, "orp_code": orp_code, "alerts": [], "error": str(e)}


def invalidate_cache():
    with _lock:
        _hydro_cache.clear()
        _alerts_cache.clear()
