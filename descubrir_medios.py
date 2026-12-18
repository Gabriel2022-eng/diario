#!/usr/bin/env python3
"""Descubre los feeds RSS de los medios web del Mapa de Medios Bonaerenses y guarda medios_gba.json.

Uso (una sola vez o cuando se quiera refrescar la lista): python descubrir_medios.py
Usa curl para las descargas (valida los certificados con el almacén de Windows).
"""
import json, os, re, subprocess, sys, urllib.parse
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))
API = "https://mapademedios.comunicacionpublica.gba.gob.ar/api/medios/publico?pagina={}&resultados=50"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppData Chrome/124 Safari/537.36"
REDES = re.compile(r"facebook\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|tiktok\.com|linktr\.ee|wa\.me|whatsapp", re.I)
RUTAS = ["/feed/", "/feed", "/rss", "/rss.xml", "/feed.xml", "/?feed=rss2", "/index.php/feed", "/rss/", "/feeds/posts/default?alt=rss", "/atom.xml"]


def curl(url, limite=250000):
    try:
        r = subprocess.run(["curl", "-sL", "--max-time", "12", "--max-filesize", str(limite * 4), "-A", UA, url],
                           capture_output=True, timeout=20)
        return r.stdout[:limite].decode("utf-8", "ignore")
    except Exception:
        return ""


def es_feed(txt):
    t = txt[:4000].lower()
    return ("<rss" in t or "<feed" in t or "<rdf" in t) and ("<item" in txt.lower() or "<entry" in txt.lower())


def buscar_feed(m):
    web = (m["web"] or "").strip()
    if not web or REDES.search(web):
        return None
    if not re.match(r"https?://", web):
        web = "http://" + web
    home = curl(web)
    candidatos = []
    for h in re.findall(r'<link[^>]+type=["\']application/(?:rss|atom)\+xml["\'][^>]*>', home, re.I):
        u = re.search(r'href=["\']([^"\']+)["\']', h)
        if u:
            candidatos.append(urllib.parse.urljoin(web, u.group(1).replace("&amp;", "&")))
    candidatos += [urllib.parse.urljoin(web, r) for r in RUTAS]
    vistos = []
    for c in candidatos:
        if c in vistos:
            continue
        vistos.append(c)
        if len(vistos) > 7:
            break
        if es_feed(curl(c, 80000)):
            return {"nombre": m["nombre"].strip(), "partido": m.get("partido"), "web": web, "feed": c}
    return None


def main():
    medios = []
    for p in range(1, 30):
        r = subprocess.run(["curl", "-s", "--max-time", "30", API.format(p)], capture_output=True)
        try:
            lote = json.loads(r.stdout.decode("utf-8"))["medios"]
        except Exception:
            break
        if not lote:
            break
        medios += lote
    web = [m for m in medios if m.get("tipo") == "Web" or any(f.get("tipo") == "Web" for f in (m.get("tipo_formato") or []))]
    print(f"{len(medios)} medios en total; {len(web)} web; con URL propia: {sum(1 for m in web if m.get('web') and not REDES.search(m['web']))}", file=sys.stderr)
    with ThreadPoolExecutor(16) as ex:
        res = [x for x in ex.map(buscar_feed, web) if x]
    json.dump(res, open(os.path.join(BASE, "medios_gba.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"feeds encontrados: {len(res)}")


if __name__ == "__main__":
    main()
