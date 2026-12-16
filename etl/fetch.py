"""Download dai servizi ArcGIS REST del SITG, con paginazione e controllo dello schema."""
import hashlib
import json
import time

import requests

from . import config

session = requests.Session()
session.headers["User-Agent"] = "ThermoGeneva-ETL (https://thermogeneva.ch)"


def _get(url, params, retries=5):
    for attempt in range(retries):
        try:
            r = session.get(url, params=params, timeout=90)
            r.raise_for_status()
            js = r.json()
            if "error" in js:
                raise RuntimeError(js["error"])
            return js
        except Exception as e:  # noqa: BLE001
            if attempt == retries - 1:
                raise
            wait = 2 ** attempt
            print(f"    errore ({e}); riprovo tra {wait}s")
            time.sleep(wait)


def layer_info(layer_url):
    return _get(layer_url, {"f": "json"})


def resolve_layer(service_urls):
    """Primo servizio che risponde tra quelli indicati (indirizzo attuale, poi i vecchi).
    Ritorna (url del primo layer, info del layer)."""
    errors = []
    for svc in service_urls:
        try:
            js = _get(svc, {"f": "json"}, retries=3)
            layer_id = (js.get("layers") or [{"id": 0}])[0]["id"]
            url = f"{svc}/{layer_id}"
            info = layer_info(url)
            print(f"    sorgente: {url}")
            return url, info
        except Exception as e:  # noqa: BLE001
            errors.append(f"{svc}: {e}")
    raise RuntimeError("Nessun indirizzo SITG risponde: " + " | ".join(errors))


def field_map(info):
    """Nomi dei campi in minuscolo -> nome reale nel servizio (il SITG cambia a volte maiuscole/minuscole)."""
    return {f["name"].lower(): f["name"] for f in info["fields"]}


def check_schema(info, required):
    """Ferma l'ETL se mancano campi obbligatori. Ritorna l'hash dello schema."""
    fields = {f["name"].lower(): f["type"] for f in info["fields"]}
    missing = required - fields.keys()
    if missing:
        raise RuntimeError(f"Schema drift: campi mancanti {sorted(missing)}")
    return hashlib.sha256(json.dumps(sorted(fields.items())).encode()).hexdigest()[:16]


def _lower(d):
    return {k.lower(): v for k, v in (d or {}).items()}


def _present(fields, fmap):
    """Solo i campi della allowlist che il servizio ha ancora (gli altri restano vuoti)."""
    missing = [f for f in fields if f not in fmap]
    if missing:
        print(f"    campi non più presenti nel servizio (restano vuoti): {missing}")
    return [fmap[f] for f in fields if f in fmap]


def fetch_attributes(layer_url, fields, page_size, fmap):
    """Tutte le righe, senza geometria (più veloce). Chiavi sempre in minuscolo."""
    q = f"{layer_url}/query"
    out_fields = _present(fields, fmap)
    total = _get(q, {"where": "1=1", "returnCountOnly": "true", "f": "json"})["count"]
    rows, offset = [], 0
    while offset < total:
        js = _get(q, {
            "where": "1=1", "outFields": ",".join(out_fields), "returnGeometry": "false",
            "orderByFields": fmap.get("objectid", "objectid"), "resultOffset": offset,
            "resultRecordCount": page_size, "f": "json",
        })
        feats = js.get("features", [])
        if not feats:
            break
        rows.extend({**{k: None for k in fields}, **_lower(f["attributes"])} for f in feats)
        offset += len(feats)
        print(f"    {offset}/{total}", end="\r")
    print()
    if len(rows) < total:
        raise RuntimeError(f"Download incompleto: {len(rows)}/{total}")
    return rows


def fetch_geometries(layer_url, objectids, fmap, batch=250):
    """GeoJSON (EPSG:2056) solo per gli objectid richiesti. Ritorna {objectid: geometry}."""
    q = f"{layer_url}/query"
    oid_field = fmap.get("objectid", "objectid")
    out, ids = {}, list(objectids)
    for i in range(0, len(ids), batch):
        chunk = ids[i:i + batch]
        js = _get(q, {
            "objectIds": ",".join(map(str, chunk)), "outFields": oid_field,
            "returnGeometry": "true", "outSR": config.SRID, "f": "geojson",
        })
        for f in js.get("features", []):
            oid = f.get("id") or _lower(f.get("properties")).get("objectid")
            out[int(oid)] = f.get("geometry")
        print(f"    geometrie {min(i + batch, len(ids))}/{len(ids)}", end="\r")
    print()
    return out


def fetch_features_geojson(layer_url, fields, fmap):
    """Layer piccoli (zone FTI): attributi + geometria in un colpo. Proprietà in minuscolo."""
    js = _get(f"{layer_url}/query", {
        "where": "1=1", "outFields": ",".join(_present(fields, fmap)),
        "returnGeometry": "true", "outSR": config.SRID, "f": "geojson",
    })
    feats = js["features"]
    for f in feats:
        f["properties"] = {**{k: None for k in fields}, **_lower(f.get("properties"))}
    return feats


def fetch_canton():
    """Confine del Canton de Genève in EPSG:2056 (GeoJSON geometry) + nome."""
    js = _get(config.CANTON_URL, {"geometryFormat": "geojson", "sr": config.SRID})
    feat = js["feature"]
    return feat["properties"].get("name", "Genève"), feat["geometry"]
