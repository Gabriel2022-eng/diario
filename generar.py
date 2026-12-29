#!/usr/bin/env python3
"""Lee noticias/datos/*.json y genera noticias/index.html (artifact Noticias del día)."""
import json, glob, os, html, datetime, sys, hashlib, re, io, base64, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))
SECCIONES = [
    ("olavarria", "Olavarría", "Informe, En Línea y notas locales de otros medios", "--c-ola"),
    ("mar_del_plata", "Mar del Plata", "La Capital, 0223 y notas locales de otros medios", "--c-mdp"),
    ("nacional", "Nacional y CABA", "La Nación, Infobae y notas nacionales de otros medios", "--c-nac"),
    ("caminos_rurales", "Caminos rurales", "Red vial rural, caminos de tierra y consorcios camineros", "--c-cam"),
    ("ingenieria", "Ingeniería", "Obras, infraestructura, hidráulica y técnica", "--c-ing"),
    ("movilidad", "Transporte y movilidad", "Transporte colectivo de pasajeros: colectivos, trenes y subtes", "--c-mov"),
    ("hidrologia", "Hidrología", "Ríos, cuencas, inundaciones, sequías y agua subterránea", "--c-hid"),
]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

e = lambda s: html.escape(str(s or ""), quote=True)


def cargar():
    items, fuentes, faltan = [], [], []
    for p in sorted(glob.glob(os.path.join(BASE, "datos", "*.json"))):
        if os.path.basename(p) in ("fuentes.json", "tendencias.json", "estado.json", "chismes.json", "modelos.json"):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception as ex:
            faltan.append(f"{os.path.basename(p)}: {ex}")
            continue
        if not str(d.get("fuente", "")).startswith("Tema:"):
            fuentes.append(d.get("fuente", os.path.basename(p)))
        for n in d.get("noticias", []):
            n["fuente"] = n.get("medio") or d.get("fuente", "")
            if n.get("ambito") not in ("olavarria", "mar_del_plata", "nacional", "caminos_rurales", "ingenieria", "movilidad", "hidrologia"):
                n["ambito"] = "nacional"
            items.append(n)
    vistos, out = set(), []
    for n in items:
        k = n.get("url") or n.get("titulo")
        if k and k not in vistos:
            vistos.add(k)
            out.append(n)
    return out, fuentes, faltan



UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
CACHE_P = os.path.join(BASE, "imagenes_cache.json")
META_RE = re.compile(r"""<meta[^>]+(?:property|name)=["'](?:og:image(?::secure_url)?|twitter:image)["'][^>]*>""", re.I)
CONT_RE = re.compile(r"""content=["']([^"']+)["']""", re.I)


def imagen(url):
    """og:image del artículo, reducida a JPEG 480px como data URI ('' si falla)."""
    try:
        from PIL import Image
        page = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=12).read(600000).decode("utf-8", "ignore")
        m = META_RE.search(page)
        c = CONT_RE.search(m.group(0)) if m else None
        if not c:
            return ""
        src = urllib.parse.urljoin(url, html.unescape(c.group(1)))
        raw = urllib.request.urlopen(urllib.request.Request(src, headers=UA), timeout=15).read(6000000)
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        im.thumbnail((480, 480))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=72, optimize=True)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        return ""


def imagenes(items):
    try:
        cache = json.load(open(CACHE_P, encoding="utf-8"))
    except Exception:
        cache = {}
    urls = [n["url"] for n in items if n.get("url")]
    falta = [u for u in urls if not cache.get(u)]
    with ThreadPoolExecutor(8) as ex:
        for u, d in zip(falta, ex.map(imagen, falta)):
            cache[u] = d
    cache = {u: cache.get(u, "") for u in urls}
    json.dump(cache, open(CACHE_P, "w", encoding="utf-8"))
    for n in items:
        n["img"] = cache.get(n.get("url"), "")
    print(f"imagenes: {sum(1 for n in items if n['img'])}/{len(items)}")


SECC = [
    ("olavarria", "Olavarría", "#b85f08"), ("mar_del_plata", "Mar del Plata", "#0a7ea4"), ("nacional", "Nacional", "#5a50bd"),
    ("caminos_rurales", "Caminos rurales", "#8a6a1f"), ("hidrologia", "Hidrología", "#1f6f9e"), ("ingenieria", "Ingeniería", "#2f7a55"), ("movilidad", "Transporte y movilidad", "#b0356a"),
]
COL = {k: c for k, _, c in SECC}


WMO = {0: ("Despejado", "☀️"), 1: ("Mayormente despejado", "🌤️"), 2: ("Parcialmente nublado", "⛅"), 3: ("Nublado", "☁️"),
       45: ("Niebla", "🌫️"), 48: ("Niebla", "🌫️"), 51: ("Llovizna", "🌦️"), 53: ("Llovizna", "🌦️"), 55: ("Llovizna", "🌦️"),
       61: ("Lluvia leve", "🌧️"), 63: ("Lluvia", "🌧️"), 65: ("Lluvia fuerte", "🌧️"), 71: ("Nieve", "🌨️"), 73: ("Nieve", "🌨️"),
       75: ("Nieve", "🌨️"), 80: ("Chubascos", "🌦️"), 81: ("Chubascos", "🌦️"), 82: ("Chubascos fuertes", "⛈️"),
       95: ("Tormenta", "⛈️"), 96: ("Tormenta con granizo", "⛈️"), 99: ("Tormenta con granizo", "⛈️")}
CIUDADES = [("Mar del Plata", -38.0055, -57.5426), ("Olavarría", -36.8927, -60.3225)]


def punto(g):
    return ["N", "NE", "E", "SE", "S", "SO", "O", "NO"][int((g + 22.5) % 360 // 45)]


def clima():
    """Pronóstico de hoy desde Open-Meteo (gratis, sin clave). Cadena vacía si falla."""
    tarjetas = []
    for nombre, la, lo in CIUDADES:
        try:
            url = (f"https://api.open-meteo.com/v1/forecast?latitude={la}&longitude={lo}&timezone=America%2FArgentina%2FBuenos_Aires&forecast_days=1"
                   "&current=temperature_2m,weather_code,wind_speed_10m,wind_direction_10m,relative_humidity_2m"
                   "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max")
            d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15))
            c, dy = d["current"], d["daily"]
            txt, ico = WMO.get(c["weather_code"], ("", "🌡️"))
            tarjetas.append(
                f'<div class="cl"><div class="cn">{e(nombre)}</div><div class="cg"><span class="ic">{ico}</span><span class="gr">{round(c["temperature_2m"])}°</span></div>'
                f'<div class="cd">{e(txt)}</div><div class="cm">mín {round(dy["temperature_2m_min"][0])}° · máx {round(dy["temperature_2m_max"][0])}°</div>'
                f'<div class="cm">Viento {punto(c["wind_direction_10m"])} {round(c["wind_speed_10m"])} km/h · Lluvia {dy["precipitation_probability_max"][0]}%</div></div>')
        except Exception as ex:
            print(f"clima {nombre}: {ex}", file=sys.stderr)
    return "".join(tarjetas)


def dolar():
    """Cinta de cotizaciones (dolarapi.com, sin clave). Cadena vacía si falla."""
    try:
        d = json.load(urllib.request.urlopen(urllib.request.Request("https://dolarapi.com/v1/dolares", headers=UA), timeout=15))
    except Exception as ex:
        print(f"dolar: {ex}", file=sys.stderr)
        return ""
    peso = lambda v: f"${v:,.0f}".replace(",", ".") if v else "—"
    items = "".join(f'<span class="cz"><span>{e(x.get("nombre", ""))}</span>compra <b style="all:unset;font-weight:700">{peso(x.get("compra"))}</b> venta <b style="all:unset;font-weight:700">{peso(x.get("venta"))}</b></span>' for x in d)
    return f'<div class="cinta" id="cinta"><b>Dólar</b><div class="cv"><div class="ct" id="ct">{items}{items}</div></div></div>'


def tendencias():
    """Columna de tendencias de X (datos/tendencias.json, generado por diario.py). Sin datos, no se muestra."""
    try:
        filas = json.load(open(os.path.join(BASE, "datos", "tendencias.json"), encoding="utf-8"))
    except Exception:
        return ""
    if not filas:
        return ""
    lis = ""
    for i, f in enumerate(filas):
        razon = f.get("razon", "")
        razon = "" if (not razon or razon.lower().startswith("sin contexto")) else razon
        vol = ("<small>" + e(f["vol"]) + " posts</small>") if f.get("vol") else ""
        lis += (f'<li><span class="num">{i + 1}</span><div><b><a href="https://x.com/search?q={urllib.parse.quote(f["nombre"])}" target="_blank" rel="noopener">{e(f["nombre"])}</a></b>{vol}'
                + (f"<em>{e(razon)}</em>" if razon else '<em class="sc">Sin contexto confirmado</em>') + "</div></li>")
    return (f'<section class="twb"><header><h2>Tendencias en X · Argentina</h2><span>Vía getdaytrends.com · el motivo se explica con titulares recientes</span></header>'
            f'<ol class="twl">{lis}</ol></section>')


def chismes():
    """Sección de chismes y rumores (datos/chismes.json, generado por diario.py). Sin datos, no se muestra."""
    try:
        filas = json.load(open(os.path.join(BASE, "datos", "chismes.json"), encoding="utf-8"))
    except Exception:
        return ""
    if not filas:
        return ""
    tarj = ""
    for f in filas:
        ok = f.get("estado") == "Confirmado"
        enlaces = " · ".join(f'<a href="{e(m["url"])}" target="_blank" rel="noopener">{e(m["medio"] or "fuente")}</a>' for m in f.get("medios", []))
        vol = f' · {e(f["vol"])} búsquedas' if f.get("vol") else ""
        tarj += (f'<article class="chi"><span class="est {"ok" if ok else "ru"}">{"Confirmado" if ok else "Sin confirmar"}</span><h3>{e(f["titulo"])}</h3>'
                 f'<p>{e(f["resumen"])}</p><small>{e(f.get("origen", ""))}{vol}</small><div class="med">{enlaces}</div></article>')
    return (f'<section class="sec" id="chismes" style="--a:#d6336c"><header><h2>Rumores</h2><span>Versiones que circulan ahora · se marca "Sin confirmar" lo que no respaldan al menos 2 medios</span></header>'
            f'<div class="grid chis">{tarj}</div></section>')


def estado_fuentes():
    try:
        d = json.load(open(os.path.join(BASE, "datos", "estado.json"), encoding="utf-8"))
    except Exception:
        return ""
    ok = " · ".join(f"{e(k)} {v}" for k, v in d.items() if v)
    caidas = ", ".join(e(k) for k, v in d.items() if not v)
    return f'<p class="pie" style="margin-top:-30px;border:0">Fuentes leídas: {ok}.' + (f" Sin respuesta: {caidas}." if caidas else "") + "</p>"


MODELOS = {"moonshotai/kimi-k3.1-pro": "Kimi K3.1 Pro", "z-ai/glm-5.3-flash": "GLM-5.3 Flash", "nvidia/nemotron-3-ultra-550b-a55b": "Nemotron 3 Ultra",
           "nvidia/nemotron-3.5-super-vl-120b-a12b": "Nemotron 3.5 Super", "qwen/qwen4-35b-a3b": "Qwen4 35B"}


def modelos():
    """Qué modelo redactó y cuál controló esta edición."""
    try:
        d = json.load(open(os.path.join(BASE, "datos", "modelos.json"), encoding="utf-8"))
    except Exception:
        return ""
    def lista(c, uno, varios):
        return ", ".join(f"{e(MODELOS.get(m, m.split('/')[-1]))} ({v} {uno if v == 1 else varios})" for m, v in sorted(c.items(), key=lambda x: -x[1]))
    red, con = lista(d.get("redaccion", {}), "nota nueva", "notas nuevas"), lista(d.get("control", {}), "tanda", "tandas")
    partes = ([f"Redactó: {red}"] if red else []) + ([f"Controló: {con}"] if con else [])
    return f'<p class="modelos">{" · ".join(partes)}</p>' if partes else ""


def jugadores():
    """Muñecos del juego de la cabecera: solo los modelos que contestaron algo en esta corrida."""
    try:
        d = json.load(open(os.path.join(BASE, "datos", "modelos.json"), encoding="utf-8"))
    except Exception:
        d = {}
    usados = {**d.get("redaccion", {}), **d.get("control", {}), **d.get("participaron", {})}
    equipo = [
        ("nvidia/", "NVIDIA", lambda: bicho("n", "#76b900", "#ffd400") + paraguas("#4f7f00")),
        ("qwen/", "Qwen", lambda: bicho_qwen("q", "#ff8a3d") + paraguas("#4a2bb8")),
        ("moonshotai/", "Kimi", lambda: bicho_logo("k", "#0b0b0d", "#1783ff", LOGO_KIMI) + paraguas("#1783ff")),
        ("z-ai/", "GLM", lambda: bicho_logo("z", "#2d2d2d", "#f2f3f5", LOGO_ZAI) + paraguas("#6b6b6b")),
    ]
    jugando = "".join(f'<div class="pj" data-n="{n}">{dibujo()}<span>{n}</span></div>' for pref, n, dibujo in equipo if any(m.startswith(pref) for m in usados))
    return jugando + director() if jugando else ""


def hace(iso):
    try:
        t = datetime.datetime.fromisoformat(iso)
        m = int((datetime.datetime.now(datetime.timezone.utc) - t).total_seconds() // 60)
    except Exception:
        return ""
    if m < 2:
        return "recién"
    if m < 60:
        return f"hace {m} min"
    if m < 1440:
        return f"hace {m // 60} h"
    return f"hace {m // 1440} d"


def tiempo(n):
    iso = n.get("fecha")
    return f'<time class="t" datetime="{e(iso)}">{hace(iso)}</time>' if iso else ""


def mezcla(hexa, con, t):
    """Mezcla dos colores #rrggbb: t=0 devuelve hexa, t=1 devuelve con."""
    x = [int(hexa[i:i + 2], 16) for i in (1, 3, 5)]
    y = [int(con[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(p + (q - p) * t):02x}" for p, q in zip(x, y))


def casco3d(uid, base):
    """Casco de obra redondo con volumen: cúpula con degradé, nervaduras, visera y brillo."""
    luz, sombra, borde = mezcla(base, "#ffffff", .55), mezcla(base, "#000000", .28), mezcla(base, "#000000", .42)
    return (
        f'<defs><linearGradient id="d{uid}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{luz}"/><stop offset=".45" stop-color="{base}"/>'
        f'<stop offset="1" stop-color="{sombra}"/></linearGradient>'
        f'<linearGradient id="v{uid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{base}"/><stop offset="1" stop-color="{sombra}"/></linearGradient></defs>'
        f'<ellipse cx="6" cy="3.15" rx="4.9" ry=".55" fill="#000" opacity=".22" shape-rendering="auto"/>'
        f'<g shape-rendering="auto">'
        f'<ellipse cx="6" cy="1.95" rx="5.9" ry=".95" fill="url(#v{uid})" stroke="{borde}" stroke-width=".12"/>'
        f'<path d="M1.5 1.9C1.5-1.2 3.5-2.4 6-2.4S10.5-1.2 10.5 1.9C8.9 2.35 3.1 2.35 1.5 1.9Z" fill="url(#d{uid})" stroke="{borde}" stroke-width=".12"/>'
        f'<path d="M5.35-2.35C5.15-.6 5.2.9 5.3 2.2L6.75 2.2C6.85.9 6.9-.6 6.65-2.35Z" fill="{luz}" opacity=".55"/>'
        f'<path d="M4.4-2C3.9-.5 3.9.9 4.1 2.1M7.6-2C8.1-.5 8.1.9 7.9 2.1" fill="none" stroke="{sombra}" stroke-width=".1" opacity=".5"/>'
        f'<ellipse cx="3.9" cy="-.5" rx=".75" ry="1.5" transform="rotate(22 3.9 -.5)" fill="#fff" opacity=".5"/>'
        f'<path d="M.5 2.05Q6 3.5 11.5 2.05" fill="none" stroke="#fff" stroke-width=".1" opacity=".5"/></g>')


def bicho(uid, color, casco, tocado="", extra=""):
    """Figura estilo juguete impreso en 3D: bloques con cara superior clara y lateral oscura, ojos de barra y casco de obra."""
    claro, oscuro = mezcla(color, "#ffffff", .3), mezcla(color, "#000000", .24)
    dx, dy = 1.0, -.8
    rect = lambda x, y, w, h, c, extra="": f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{c}" {extra}/>'
    poly = lambda pts, c: f'<polygon points="{pts}" fill="{c}"/>'

    def bloque(x, y, w, h):
        return (rect(x, y, w, h, color)
                + poly(f"{x},{y} {x + w},{y} {x + w + dx},{y + dy} {x + dx},{y + dy}", claro)
                + poly(f"{x + w},{y} {x + w + dx},{y + dy} {x + w + dx},{y + h + dy} {x + w},{y + h}", oscuro))

    cuerpo = "".join(bloque(c, 8, 1, 2) for c in (2, 4, 7, 9)) + bloque(2, 2, 8, 6) + bloque(0, 4, 2, 2) + bloque(10, 4, 2, 2)
    ojos1 = f'<g class="ojo o1">{rect(3.15, 3, .7, 1.9, "#1a1a1a", "rx=\".3\"")}{rect(8.15, 3, .7, 1.9, "#1a1a1a", "rx=\".3\"")}</g>'
    ojos2 = ('<g class="o2" fill="none" stroke="#1a1a1a" stroke-width=".5" stroke-linecap="round" stroke-linejoin="round">'
             '<polyline points="3,3.1 4.3,3.95 3,4.8"/><polyline points="9,3.1 7.7,3.95 9,4.8"/></g>')
    sombra = '<ellipse cx="6.6" cy="10.15" rx="5.4" ry=".4" fill="#000" opacity=".25"/>'
    brillo = f'<path d="M2.1 2.1H9.9" stroke="#fff" stroke-width=".12" opacity=".5"/>'
    return (f'<svg viewBox="-0.3 -3.2 13.7 13.7" width="68" height="68">' + sombra
            + f'<g shape-rendering="crispEdges">{cuerpo}</g>' + brillo + ojos1 + ojos2
            + (tocado or f'<g transform="translate(.5,-.55)">{casco3d(uid, casco)}</g>') + extra + '</svg>')


def director():
    """Claude Code dirige: gorra, silbato y pizarra. No juega ni suma puntos."""
    gorra = ('<g shape-rendering="auto"><path d="M2.4 1.5C2.4-1.3 4.2-2.3 6.4-2.3S10.6-1.3 10.6 1.5Z" fill="#1f3a5f" stroke="#12233a" stroke-width=".14"/>'
             '<path d="M8.6 .7Q12.6 .5 13.1 1.7Q10.8 1.9 8.4 1.6Z" fill="#16294a"/><path d="M6.4-2.3V1.4" stroke="#12233a" stroke-width=".12"/>'
             '<circle cx="6.4" cy="-2.35" r=".3" fill="#f2f3f5"/><text x="4.6" y=".9" font-size="1.7" font-weight="700" fill="#fff" font-family="sans-serif">DT</text></g>')
    extra = ('<g shape-rendering="auto"><path d="M4 7.2Q6 8.6 8 7.2" fill="none" stroke="#1a1a1a" stroke-width=".18"/><circle cx="6" cy="8" r=".55" fill="#e8e8e8" stroke="#555" stroke-width=".14"/>'
             '<g class="piz"><rect x="-.2" y="4.2" width="3.4" height="4.3" rx=".3" fill="#8a5a2b"/><rect x=".1" y="4.7" width="2.8" height="3.5" fill="#fff"/><rect x=".9" y="3.9" width="1.2" height=".6" rx=".2" fill="#9aa0a6"/>'
             '<path d="M.5 7.6Q1.2 5.4 2.4 5.6M2 5.2L2.5 5.6 2.1 6.1" fill="none" stroke="#d6336c" stroke-width=".2"/><path d="M.5 5.3L1 5.8M1 5.3L.5 5.8" stroke="#1f6f9e" stroke-width=".2"/></g></g>')
    return ('<div class="pj dt" id="dt"><b class="voz" id="voz"></b>' + bicho("c", "#d97757", "#f2f3f5", gorra, extra) + paraguas("#b4532f") + "<span>Claude Code<br>DT</span></div>")


def bicho_qwen(uid, casco):
    """Qwen: su logo violeta como cuerpo, con las mismas patas, ojos y casco que los otros jugadores."""
    v = "#613ae5"
    claro, oscuro = mezcla(v, "#ffffff", .3), mezcla(v, "#000000", .24)
    patas = "".join(f'<rect x="{x}" y="8.4" width="1.3" height="1.7" fill="{v}"/><polygon points="{x + 1.3},8.4 {x + 2},7.9 {x + 2},9.6 {x + 1.3},10.1" fill="{oscuro}"/>' for x in (3.6, 6.9))
    contorno = ("M717 24H975L1115 248H1628L1778 494 1650 726 1904 1176 1752 1428H1510L1235 1882H981L837 1655H315L163 1405 282 1180 28 729 178 481H435Z")
    logo = (f'<path d="{contorno}" transform="translate(110,-80)" fill="{oscuro}" stroke="{oscuro}" stroke-width="46" stroke-linejoin="round"/>'
            f'<path d="{contorno}" fill="{v}" stroke="{v}" stroke-width="46" stroke-linejoin="round"/>'
            '<path d="M717 46L848 271 715 498 1758 494 1629 718 588 721 452 498ZM178 505H437L957 1402 823 1636 310 1631 440 1405 703 1406ZM1363 736H1636L1886 1179H1626L1496 951 978 1856 848 1635Z" fill="#fff"/>')
    ojos = ('<g class="ojo o1"><rect x="800" y="775" width="105" height="270" rx="50" fill="#fff"/><rect x="1030" y="775" width="105" height="270" rx="50" fill="#fff"/></g>'
            '<g class="o2" fill="none" stroke="#fff" stroke-width="75" stroke-linecap="round" stroke-linejoin="round"><polyline points="790,800 915,880 790,960"/><polyline points="1145,800 1020,880 1145,960"/></g>')
    return ('<svg viewBox="-0.3 -3.2 13.7 13.7" width="68" height="68"><ellipse cx="6.6" cy="10.15" rx="5.4" ry=".4" fill="#000" opacity=".25"/>'
            + patas + f'<g transform="translate(1.55,.35) scale(.0046)">{logo}{ojos}</g>'
            + f'<path d="M4.4 .55H6" stroke="{claro}" stroke-width=".12"/><g transform="translate(1.6,-.85) scale(.74)">{casco3d(uid, casco)}</g></svg>')


LOGO_KIMI = ('<path d="M27 25H36V48L59 25H72.5L49 48 68 62Q70.5 63 73.5 62.7V73Q68 73 63.5 69.5L43 55 36 62V73H27Z" fill="#fff"/>'
             '<path d="M76 26V20A5.6 5.6 0 1 1 81.6 25.6Z" fill="#1783ff"/>')
LOGO_ZAI = ('<path d="M16.5 20H51.7L46.6 27.3Q45.4 29 43.5 29H16.5ZM56.7 20H85.2L43 80H14.8ZM83.5 80H48.3L53.4 72.7Q54.6 71 56.5 71H83.5Z" fill="#fff"/>')


def bicho_logo(uid, color, casco, logo):
    """Jugador con el logo de su marca en el cuerpo: cuadrado redondeado con volumen, ojos arriba, patas y casco."""
    lado, borde = mezcla(color, "#ffffff", .28), mezcla(color, "#ffffff", .42)
    patas = "".join(f'<rect x="{x}" y="8.4" width="1.5" height="1.7" fill="{color}" stroke="{borde}" stroke-width=".1"/><polygon points="{x + 1.5},8.4 {x + 2.2},7.9 {x + 2.2},9.6 {x + 1.5},10.1" fill="{lado}"/>' for x in (3.1, 7))
    cuerpo = (f'<rect x="2.6" y=".1" width="8.2" height="8.2" rx="1.7" fill="{lado}"/>'
              f'<rect x="1.8" y=".6" width="8.2" height="8.2" rx="1.7" fill="{color}" stroke="{borde}" stroke-width=".14"/>')
    ojos = ('<g class="ojo o1"><rect x="4" y="1.75" width=".75" height="1.6" rx=".35" fill="#fff"/><rect x="7.1" y="1.75" width=".75" height="1.6" rx=".35" fill="#fff"/></g>'
            '<g class="o2" fill="none" stroke="#fff" stroke-width=".5" stroke-linecap="round" stroke-linejoin="round"><polyline points="3.9,1.9 5,2.55 3.9,3.2"/><polyline points="7.9,1.9 6.8,2.55 7.9,3.2"/></g>')
    return ('<svg viewBox="-0.3 -3.2 13.7 13.7" width="68" height="68"><ellipse cx="6.6" cy="10.15" rx="5.4" ry=".4" fill="#000" opacity=".25"/>'
            + patas + cuerpo + f'<g transform="translate(2.65,2.55) scale(.065)">{logo}</g>' + ojos
            + f'<g transform="translate(.55,-.85) scale(.9)">{casco3d(uid, casco)}</g></svg>')


def paraguas(color):
    return ('<svg class="pg" viewBox="0 0 68 44" width="68" height="44"><path d="M2 30C4 12 20 2 34 2S64 12 66 30C61 26 56 26 50.5 30C45 26 40 26 34 30C28 26 23 26 17.5 30C12 26 7 26 2 30Z" fill="' + color + '"/>'
            '<path d="M34 2V30M19 6Q16 18 17.5 30M49 6Q52 18 50.5 30" stroke="#000" stroke-opacity=".28" fill="none"/>'
            '<path d="M34 30V40Q34 43.5 30.5 43.5M34 2V0" stroke="#3a3a3a" stroke-width="2" fill="none" stroke-linecap="round"/></svg>')


def nid(n):
    return hashlib.md5((n.get("url") or n.get("titulo", "")).encode("utf-8")).hexdigest()[:10]


def articulo(n):
    ps = "".join(f"<p>{e(p)}</p>" for p in n.get("parrafos", [])) or f"<p>{e(n.get('resumen', ''))}</p>"
    if n.get("contraste"):
        ps += f'<p class="contraste"><b>Entre fuentes.</b> {e(n["contraste"])}</p>'
    fs = "".join(f'<a href="{e(f.get("url", "#"))}" target="_blank" rel="noopener">{e(f.get("medio", ""))}</a>' for f in n.get("fuentes", []))
    img = f'<img src="{n["img"]}" alt="">' if n.get("img") else ""
    return f'<template>{img}<h2>{e(n.get("titulo", ""))}</h2><p class="mdl">{e(n.get("fuente", ""))} · {tiempo(n)}</p><p class="baj">{e(n.get("resumen", ""))}</p><div class="txt">{ps}</div><div class="fts"><span>Nota original en</span>{fs}</div></template>'


def tarjeta(n, clase=""):
    pop = f'<span class="pop">{n["pop"]} medios</span>' if n.get("pop", 1) > 1 else ""
    img = f'<div class="im"><img src="{n["img"]}" alt="" loading="lazy"></div>' if n.get("img") else ""
    sin = "" if n.get("img") else " sinimg"
    return (f'<article class="c {clase}{sin}" id="n-{nid(n)}" style="--a:{COL.get(n["ambito"], "#555")}" tabindex="0" role="button">'
            f'{img}<div class="cb"><div class="mt"><span>{e(n.get("categoria", ""))}</span>{pop}{tiempo(n)}</div>'
            f'<h3><a href="#n-{nid(n)}">{e(n.get("titulo", ""))}</a></h3><p>{e(n.get("resumen", ""))}</p>'
            f'<div class="ft">{e(n.get("fuente", ""))}</div></div>{articulo(n)}</article>')


def main():
    items, fuentes, faltan = cargar()
    imagenes(items)
    ahora = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-3)))
    hoy = ahora.date()
    fecha = f"{DIAS[hoy.weekday()]} {hoy.day} de {MESES[hoy.month-1]} de {hoy.year}"
    orden = sorted(items, key=lambda n: (-n.get("pop", 1), 0 if n.get("img") else 1))
    portada = [n for n in orden if n.get("img")][:3] or orden[:3]
    usados = {id(n) for n in portada}
    mas_cubiertas = [n for n in orden if n.get("pop", 1) > 1 and id(n) not in usados][:8]
    top = ""
    if portada:
        top = (f'<section class="top"><div class="lead">{tarjeta(portada[0], "grande")}</div>'
               f'<div class="dos">{"".join(tarjeta(n) for n in portada[1:])}</div>'
               f'<div class="lat"><aside class="rank"><h2>Lo más cubierto</h2><ol>'
               + "".join(f'<li id="n-{nid(n)}"><span class="num">{i + 1}</span><div><b><a href="#n-{nid(n)}">{e(n["titulo"])}</a></b><small>{n["pop"]} medios {tiempo(n)}</small>{articulo(n)}</div></li>'
                         for i, n in enumerate(mas_cubiertas))
               + "</ol></aside></div></section>" + tendencias() + chismes())
    secs, nav = [], []
    for clave, nombre, color in SECC:
        its = sorted((n for n in orden if n["ambito"] == clave and id(n) not in usados), key=lambda n: -n.get("prioridad", 0))
        if not its:
            continue
        nav.append(f'<a href="#{clave}" style="--a:{color}">{nombre}<i>{len(its)}</i></a>')
        secs.append(f'<section class="sec" id="{clave}" style="--a:{color}"><header><h2>{nombre}</h2><span>{len(its)} notas</span></header>'
                    f'<div class="grid">{"".join(tarjeta(n) for n in its)}</div></section>')
    aviso = f'<p class="aviso">Fuentes con problemas: {e("; ".join(faltan))}</p>' if faltan else ""
    h = ahora.hour
    saludo = "Buen día" if h < 12 else ("Buenas tardes" if h < 20 else "Buenas noches")
    page = (TEMPLATE.replace("{{SALUDO}}", saludo).replace("{{FECHA}}", fecha).replace("{{HORA}}", ahora.strftime("%H:%M"))
            .replace("{{JUGADORES}}", jugadores()).replace("{{ESTADO}}", estado_fuentes()).replace("{{MODELOS}}", modelos()).replace("{{CINTA}}", dolar()).replace("{{CLIMA}}", clima()).replace("{{TOTAL}}", str(len(items))).replace("{{NAV}}", "".join(nav)).replace("{{TOP}}", top)
            .replace("{{SECCIONES}}", "".join(secs)).replace("{{AVISO}}", aviso))
    open(os.path.join(BASE, "index.html"), "w", encoding="utf-8").write(page)
    print(f"index.html: {len(items)} notas de {len(fuentes)} fuentes")


TEMPLATE = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dossier</title>
<style>
:root{color-scheme:light dark;--bg:#f4f1ea;--sf:#fff;--tx:#1b1a17;--mu:#6b675d;--ln:#e3ded2;--sh:0 1px 2px rgba(0,0,0,.06),0 8px 24px rgba(0,0,0,.06);
--fd:Georgia,'Times New Roman',serif;--fb:system-ui,'Segoe UI',Roboto,sans-serif}
@media(prefers-color-scheme:dark){:root:not([data-tema="claro"]){--bg:#15140f;--sf:#1f1d17;--tx:#efece3;--mu:#a29d8e;--ln:#343126;--sh:0 1px 2px rgba(0,0,0,.4)}}
:root[data-tema="oscuro"]{color-scheme:dark;--bg:#15140f;--sf:#1f1d17;--tx:#efece3;--mu:#a29d8e;--ln:#343126;--sh:0 1px 2px rgba(0,0,0,.4)}
:root[data-tema="claro"]{color-scheme:light}
.cinta{display:flex;align-items:stretch;background:var(--tx);color:var(--bg);overflow:hidden;margin:0 -20px}
.cinta b{flex:0 0 auto;padding:8px 16px;font-size:11px;letter-spacing:.12em;text-transform:uppercase;background:#0a7ea4;color:#fff;display:flex;align-items:center}
.cv{flex:1;overflow:hidden}.ct{display:flex;width:max-content;animation:corre var(--dur,60s) linear infinite}.cv:hover .ct{animation-play-state:paused}
@keyframes corre{to{transform:translateX(-50%)}}
.cz{display:inline-flex;gap:8px;align-items:baseline;padding:8px 22px;white-space:nowrap;border-right:1px solid rgba(128,128,128,.35);font-size:14px}
.cz span{font-size:11px;text-transform:uppercase;letter-spacing:.08em;opacity:.7}.cz em{font-style:normal;opacity:.7;font-size:12px}
@media(prefers-reduced-motion:reduce){.ct{animation:none}.cv{overflow-x:auto}}
.tm{font:inherit;font-size:15px;line-height:1;padding:6px 11px;border:1px solid var(--ln);border-radius:999px;background:var(--sf);color:var(--tx);cursor:pointer}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--tx);font:16px/1.5 var(--fb)}
.w{max-width:1280px;margin:0 auto;padding:0 20px}
.cab{padding:14px 0 10px;min-height:150px;display:flex;flex-wrap:wrap;gap:8px 24px;align-items:flex-end;justify-content:space-between;border-bottom:3px double var(--tx)}
.cab h1{font:700 clamp(38px,5.5vw,62px)/.95 var(--fd);margin:0;letter-spacing:-.02em}
.cab p{margin:6px 0 0;color:var(--mu);font-size:14px}
.herr{display:flex;gap:6px;flex:0 0 auto}.herr input{font:inherit;font-size:14px;padding:6px 12px;border:1px solid var(--ln);border-radius:999px;background:var(--sf);color:var(--tx);width:160px}
.barra{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--ln);display:flex;gap:10px;align-items:center;padding:8px 0}nav{display:flex;gap:6px;overflow-x:auto;scrollbar-width:none;flex:1;min-width:0}
nav a{flex:0 0 auto;text-decoration:none;color:var(--tx);font-weight:600;font-size:14px;padding:6px 14px;border-radius:999px;border:1px solid var(--ln);background:var(--sf)}
nav a:hover{border-color:var(--a);color:var(--a)}nav a i{font-style:normal;color:var(--mu);font-weight:500;margin-left:6px}
.top{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(0,1fr) 300px;gap:20px;margin:20px 0 0;align-items:stretch}
.c{background:var(--sf);border-radius:14px;overflow:hidden;box-shadow:var(--sh);cursor:pointer;display:flex;flex-direction:column;border-top:3px solid var(--a);transition:transform .15s}
.c:hover{transform:translateY(-3px)}.c:focus-visible{outline:3px solid var(--a);outline-offset:2px}
.c .im{aspect-ratio:16/9;background:var(--ln);overflow:hidden}.c .im img{width:100%;height:100%;object-fit:cover;display:block}
.cb{padding:14px 16px 16px;display:flex;flex-direction:column;gap:8px;flex:1}
.mt{display:flex;gap:8px;align-items:center;font-size:11px;font-weight:700;letter-spacing:.07em;text-transform:uppercase;color:var(--a)}
.pop{background:var(--a);color:#fff;border-radius:999px;padding:1px 8px;letter-spacing:.02em;text-transform:none}
.c h3{font:700 19px/1.22 var(--fd);margin:0;text-wrap:balance}
.c p{margin:0;color:var(--mu);font-size:14.5px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.ft{margin-top:auto;font-size:12px;color:var(--mu);padding-top:4px}
.grande .im{aspect-ratio:auto;flex:1;min-height:300px}.grande h3{font-size:clamp(26px,3.2vw,40px);line-height:1.1}.grande p{font-size:17px;-webkit-line-clamp:4}.grande .cb{padding:18px 22px 22px}
.dos{display:flex;flex-direction:column;gap:20px}.dos .c{flex:1}.lead{display:flex}.lead .c{flex:1}
.rank{background:var(--sf);border-radius:14px;padding:16px 18px;box-shadow:var(--sh);border-top:3px solid var(--tx)}
.rank h2{font:700 20px var(--fd);margin:0 0 6px}.rank ol{list-style:none;margin:0;padding:0}
.rank li{display:flex;gap:12px;padding:12px 0;border-top:1px solid var(--ln);cursor:pointer}.rank li:first-child{border-top:0}
.rank .num{flex:0 0 28px;height:28px;border-radius:50%;background:var(--tx);color:var(--bg);display:grid;place-items:center;font-weight:700;font-size:14px}
.rank b{font:600 15px/1.3 var(--fd);display:block}.rank small{color:var(--mu)}
.sec{margin:34px 0 0;scroll-margin-top:60px}
.sec header{display:flex;align-items:baseline;gap:14px;border-bottom:2px solid var(--a);padding-bottom:8px;margin-bottom:18px}
.sec h2{font:700 clamp(24px,3vw,34px)/1 var(--fd);margin:0;color:var(--a)}.sec header span{color:var(--mu);font-size:13px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:16px}
.grid .c:first-child:not(.sinimg){grid-column:span 2}.grid .c:first-child:not(.sinimg) h3{font-size:24px}
.aviso,.pie{color:var(--mu);font-size:13px}.pie{margin:50px 0 40px;padding-top:16px;border-top:1px solid var(--ln)}
.oculto{display:none!important}
.lec{position:fixed;inset:0;z-index:20;background:rgba(10,9,6,.6);display:flex;justify-content:center;align-items:flex-start;padding:16px;overflow:auto}
.lec[hidden]{display:none}
.lp{background:var(--sf);width:min(780px,100%);border-radius:16px;overflow:hidden;box-shadow:0 24px 70px rgba(0,0,0,.4);position:relative;margin:auto}
.lp>img{width:100%;aspect-ratio:16/9;object-fit:cover;display:block}
.lp>div{padding:6px clamp(18px,5vw,46px) 34px}.lp h2{font:700 clamp(26px,4vw,38px)/1.12 var(--fd);margin:20px 0 10px;text-wrap:balance}
.lp .baj{font-size:18px;color:var(--mu);margin:0 0 18px}.lp .txt p{font:19px/1.7 var(--fd);margin:0 0 16px}
.lp .contraste{font:15px/1.5 var(--fb)!important;background:var(--bg);padding:12px 14px;border-radius:10px}
.lp .fts{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:22px;padding-top:16px;border-top:1px solid var(--ln);font-size:13px;color:var(--mu)}
.lp .fts a{color:var(--tx);border:1px solid var(--ln);border-radius:999px;padding:3px 12px;text-decoration:none;font-weight:600}.lp .fts a:hover{background:var(--tx);color:var(--bg)}
.c h3 a,.rank b a{color:inherit;text-decoration:none}.nt{display:inline-block;margin-top:16px;font-size:13px;color:var(--mu);text-decoration:none;border:1px solid var(--ln);border-radius:999px;padding:3px 12px}.nt:hover{color:var(--tx);border-color:var(--tx)}
.clima{display:flex;gap:12px;flex-wrap:wrap}.cl{background:var(--sf);border:1px solid var(--ln);border-radius:12px;padding:7px 12px;min-width:168px}
.cn{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--mu)}.cg{display:flex;align-items:center;gap:8px}.ic{font-size:26px}
.gr{font:700 28px/1 var(--fb);letter-spacing:-.02em}.cd{font-weight:600;font-size:14px}.cm{font-size:12px;color:var(--mu)}
.t{font-weight:500;text-transform:none;letter-spacing:0;color:var(--mu);margin-left:auto}.mdl{color:var(--mu);font-size:13px;margin:0}
.c p,.lp .baj,.lp .txt p,.pie{text-align:justify;text-justify:inter-word;hyphens:auto;-webkit-hyphens:auto}
.th{display:flex;align-items:flex-end;gap:22px;flex-wrap:wrap}.th h1{line-height:1}
.mb{position:relative;height:118px;width:300px;max-width:100%;margin:0 0 -6px}
.m{position:absolute;bottom:0;text-align:center;font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--mu)}
.m svg{display:block;margin:0 auto 4px}.m1{left:0;animation:h1 4s ease-in-out infinite}.m2{right:0;animation:h2 4s ease-in-out infinite}
.m .ojo{transform-box:fill-box;transform-origin:center;animation:parpadeo 4s infinite}
.bx{position:absolute;bottom:40px;left:84px;width:18px;animation:ida 4s ease-in-out infinite}
.by{width:18px;height:18px;border-radius:50%;background:var(--tx);border:3px solid var(--bg);box-shadow:0 0 0 2px var(--tx);animation:arco 4s ease-in-out infinite}
@keyframes ida{0%,100%{left:84px}50%{left:calc(100% - 102px)}}
@keyframes arco{0%,50%,100%{transform:translateY(0)}25%,75%{transform:translateY(-46px)}}
@keyframes h1{0%,100%{transform:translateY(-12px)}12%,88%{transform:translateY(0)}}
@keyframes h2{0%,38%,62%,100%{transform:translateY(0)}50%{transform:translateY(-12px)}}
@keyframes parpadeo{0%,90%,100%{transform:scaleY(1)}94%{transform:scaleY(.1)}}
@media(prefers-reduced-motion:reduce){.m,.bx,.by,.m .ojo{animation:none}.bx{left:calc(50% - 9px)}}
.cab{position:relative}.cancha{flex:1 1 240px;min-width:200px;align-self:stretch}@media(max-width:1060px){.cancha{display:none}}.juego{position:absolute;inset:0;pointer-events:none;z-index:4}
.pj{position:absolute;left:0;top:0;width:72px;text-align:center;font-size:10px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--mu);will-change:transform}
.pj svg{display:block;margin:0 auto 2px;transform-origin:center}.pj .ojo{transform-box:fill-box;transform-origin:center;animation:parpadeo 4s infinite}
.pel{position:absolute;left:0;top:0;width:24px;height:24px;filter:drop-shadow(0 3px 3px rgba(0,0,0,.4));will-change:transform}.pel svg{display:block}
.aro{position:absolute;left:0;top:0;will-change:transform;overflow:visible}.aro .red{transform-box:fill-box;transform-origin:top center}.aro.gol .red{animation:gol .6s}@keyframes gol{40%{transform:scaleY(1.3)}}
.marc{position:absolute;left:0;top:0;font:700 10px var(--fb);letter-spacing:.06em;color:var(--mu);white-space:nowrap;text-transform:uppercase}
.pj .o2{display:none}.pj.feliz .o1{display:none}.pj.feliz .o2{display:inline}
.pj .pg{display:none;position:absolute;left:2px;top:-40px;pointer-events:none}.pj.lluvia .pg{display:block;animation:balanceo 2.4s ease-in-out infinite;transform-origin:50% 100%}
@keyframes pizarra{50%{transform:rotate(-7deg)}}.dt{z-index:2}.dt .piz{transform-box:fill-box;transform-origin:center;animation:pizarra 1.6s ease-in-out infinite}.dt span{display:block;line-height:1.15;font-size:9px}
.voz{position:absolute;bottom:100%;left:50%;transform:translateX(-50%);margin-bottom:4px;background:var(--sf);color:var(--tx);border:1px solid var(--ln);border-radius:9px;padding:3px 8px;font:600 11px var(--fb);letter-spacing:0;text-transform:none;white-space:nowrap;opacity:0;transition:opacity .25s;box-shadow:var(--sh)}.voz.on{opacity:1}.pj.lluvia .voz{margin-bottom:40px}
@keyframes balanceo{50%{transform:rotate(4deg)}}
.gotas{position:absolute;inset:0;overflow:hidden;pointer-events:none}.gotas i{position:absolute;top:-16px;width:2px;height:14px;border-radius:2px;background:linear-gradient(transparent,rgba(130,180,255,.8));animation:cae .9s linear infinite}
@keyframes cae{to{transform:translateY(var(--hh,200px))}}
.lat{display:flex;flex-direction:column;gap:20px}.lat .rank{flex:1}.twb{margin:22px 0 0;background:var(--sf);border-radius:14px;padding:14px 20px 8px;box-shadow:var(--sh);border-top:3px solid #1d9bf0}.twb header{display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 16px;margin-bottom:6px}.twb h2{font:700 21px var(--fd);margin:0}.twb header span{font-size:11.5px;color:var(--mu)}.twl{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:0 28px}.twl li{display:flex;gap:10px;padding:9px 0;border-top:1px solid var(--ln);align-items:flex-start}.twl .num{flex:0 0 24px;height:24px;border-radius:50%;background:#1d9bf0;color:#fff;display:grid;place-items:center;font-weight:700;font-size:12px;margin-top:1px}.twl b{font:600 14px/1.3 var(--fb);display:block}.twl a{color:inherit;text-decoration:none}.twl a:hover{text-decoration:underline}.twl small{color:var(--mu);font-size:11.5px}.twl em{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;font-style:normal;color:var(--mu);font-size:12.5px;line-height:1.35;margin-top:1px}.twl em.sc{opacity:.55}
.chi{background:var(--sf);border-radius:14px;padding:14px 16px;box-shadow:var(--sh);border-top:3px solid #d6336c;display:flex;flex-direction:column;gap:6px}
.chi h3{font:700 16px/1.3 var(--fd);margin:0}.chi p{margin:0;font-size:13.5px;line-height:1.45;text-align:justify}.chi small{color:var(--mu);font-size:11.5px}
.chi .med{font-size:12px}.chi .med a{color:inherit;opacity:.8}.est{align-self:flex-start;font:700 10.5px var(--fb);text-transform:uppercase;letter-spacing:.04em;padding:2px 8px;border-radius:99px}
.est.ok{background:#2f9e4433;color:#2f9e44}.est.ru{background:#f0820033;color:#e67700}
.rank.tw{border-top-color:#1d9bf0}.rank.tw .num{background:#1d9bf0;color:#fff}.rank.tw li{cursor:default}.rank.tw em{display:block;font-style:normal;color:var(--mu);font-size:12.5px;margin-top:2px;line-height:1.35}.rank.tw em.sc{opacity:.6}.rank .fuente{margin:8px 0 0;font-size:11px;color:var(--mu)}.rank.tw a{color:inherit;text-decoration:none}.rank.tw a:hover{text-decoration:underline}
.x{position:absolute;top:10px;right:12px;width:40px;height:40px;border-radius:50%;border:0;background:rgba(255,255,255,.92);color:#111;font-size:26px;cursor:pointer;z-index:2}
@media(max-width:1060px){.top{grid-template-columns:minmax(0,1.5fr) minmax(0,1fr)}.lat{grid-column:1/-1;display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}}
@media(max-width:720px){.herr input{width:110px}.top{grid-template-columns:minmax(0,1fr)}.grid .c:first-child:not(.sinimg){grid-column:auto}.cab input{width:100%}.w{padding:0 14px}}
</style><script>try{var tm=localStorage.getItem('tema');if(tm)document.documentElement.dataset.tema=tm}catch(x){}</script></head><body><div class="w">
{{CINTA}}
<header class="cab"><div class="juego" id="juego" aria-hidden="true">{{JUGADORES}}<svg class="aro" id="aro" width="104" height="146" viewBox="0 0 80 112"><g class="red"><path d="M10 40L21 66M20 42L25 67M30 43L30 68M40 42L35 67M50 40L39 66" stroke="#fff" stroke-width="1" fill="none" opacity=".85"/><path d="M12 49Q30 54 48 49M15 58Q30 62 45 58" stroke="#fff" stroke-width=".9" fill="none" opacity=".85"/></g><rect x="62" y="0" width="7" height="50" rx="2.5" fill="#f2f2f2" stroke="#8a8a8a" stroke-width="1"/><rect x="63.5" y="26" width="4" height="12" fill="#e4572e"/><rect x="50" y="36" width="13" height="4.5" rx="1.5" fill="#e4572e"/><ellipse cx="30" cy="38" rx="22" ry="5" fill="none" stroke="#e4572e" stroke-width="3.2"/></svg><div class="marc" id="marc"></div><div class="pel" id="pel"><svg viewBox="0 0 24 24" width="24" height="24"><g fill="#3776ab"><rect x="2" y="2" width="14" height="10" rx="3.2"/><rect x="2" y="8" width="8" height="8" rx="3"/></g><g fill="#ffd43b"><rect x="8" y="12" width="14" height="10" rx="3.2"/><rect x="14" y="8" width="8" height="8" rx="3"/></g><circle cx="6.2" cy="5.4" r="1.1" fill="#fff"/><circle cx="17.8" cy="18.6" r="1.1" fill="#fff"/></svg></div></div><div><h1>Dossier</h1><p>{{SALUDO}} · {{FECHA}} · actualizado {{HORA}} · {{TOTAL}} notas redactadas a partir de varios medios argentinos</p>{{MODELOS}}</div>
<div class="cancha" id="cancha" aria-hidden="true"></div><div class="clima" id="clima" aria-label="Clima">{{CLIMA}}</div></header>
<div class="barra"><nav aria-label="Secciones">{{NAV}}</nav><div class="herr"><input id="q" type="search" placeholder="Buscar" aria-label="Buscar en las notas"><button class="tm" id="tm" type="button" title="Cambiar entre tema claro y oscuro" aria-label="Cambiar tema">◐</button></div></div>
{{AVISO}}{{TOP}}{{SECCIONES}}
<p class="pie">Cada nota es una redacción propia que combina lo publicado por los medios indicados. Los enlaces llevan a las notas originales.</p>{{ESTADO}}</div>
<div class="lec" id="lec" hidden><div class="lp"><button class="x" aria-label="Cerrar">&times;</button><div id="lc"></div></div></div>
<script>
var L=document.getElementById('lec'),C=document.getElementById('lc'),ult=null;
function hace(t){var m=Math.floor((Date.now()-Date.parse(t))/60000);if(isNaN(m))return'';return m<2?'recién':m<60?'hace '+m+' min':m<1440?'hace '+Math.floor(m/60)+' h':'hace '+Math.floor(m/1440)+' d'}
function tiempos(r){(r||document).querySelectorAll('time.t').forEach(function(x){var h=hace(x.getAttribute('datetime'));if(h)x.textContent=h})}
tiempos();setInterval(tiempos,60000);
(function(){var cab=document.querySelector('.cab'),E=[].slice.call(document.querySelectorAll('.pj[data-n]')),D=document.getElementById('dt'),Vz=document.getElementById('voz'),Pe=document.getElementById('pel'),Ar=document.getElementById('aro'),Mc=document.getElementById('marc');
if(!cab||!Pe||!Ar)return;if(!E.length){document.getElementById('juego').style.display='none';return}var W=800,H=200,pw=64,ph=84,g=.5,gb=.425,ESC=.8;
var AR={x:300,y:10},DX=0,dtx=null,tv=0,prox=200;
function decir(t){if(!Vz)return;Vz.textContent=t;Vz.classList.add('on');tv=130}
function azar(l){return l[Math.floor(Math.random()*l.length)]}
function dirigir(k){if(!D)return;var y=Math.max(0,H-94);if(dtx===null)dtx=DX;var meta=DX+Math.sin(performance.now()/2600)*16;dtx+=(meta-dtx)*.06*k;D.style.transform='translate('+dtx.toFixed(1)+'px,'+y.toFixed(1)+'px)';
if(tv>0){tv-=k;if(tv<=0)Vz.classList.remove('on')}prox-=k;if(prox<=0){prox=420+Math.random()*420;if(tv<=0)decir(lluvia?azar(['¡Se suspende!','¡Todos adentro!']):azar(['¡Abran la cancha!','¡Pasala, '+azar(E).dataset.n+'!','¡Vamos, '+azar(E).dataset.n+'!','¡Tirá!','¡Bajen a defender!']))}
D.classList.toggle('feliz',feliz>0)}
function medir(){var r=cab.getBoundingClientRect();W=r.width;H=r.height;var c=document.getElementById('cancha'),y=Math.max(8,H*.2);if(c&&c.offsetWidth>0){var q=c.getBoundingClientRect();AR={x:Math.max(0,q.right-r.left-112),y:y}}else AR={x:Math.max(300,W-112),y:y};var cl=document.getElementById('clima');if(cl){var m=cl.getBoundingClientRect(),mx=m.left-r.left,my=m.top-r.top;if(AR.x<mx+m.width+4&&AR.x+108>mx-4&&AR.y<my+m.height+4&&AR.y+146>my-4)AR.x=mx>W/2?Math.max(0,mx-116):Math.min(W-108,mx+m.width+8)}DX=c&&c.offsetWidth>0?Math.max(20,c.getBoundingClientRect().left-r.left+30):Math.max(0,W-92);document.getElementById('juego').style.setProperty('--hh',(H+30)+'px')}medir();addEventListener('resize',medir);if(window.ResizeObserver)new ResizeObserver(medir).observe(cab);setInterval(medir,1500);
function aro(){return AR}
function marcador(){Mc.textContent=E.map(function(e,i){return e.dataset.n+' '+(pts?pts[i]:0)}).join(' · ')}
var pts;marcador();
function ponerAro(){var h=aro();Ar.style.transform='translate('+h.x.toFixed(1)+'px,'+h.y.toFixed(1)+'px)';Mc.style.transform='translate('+Math.max(0,Math.min(h.x-44,W-Mc.offsetWidth)).toFixed(1)+'px,'+(h.y+118).toFixed(1)+'px)'}
if(matchMedia('(prefers-reduced-motion:reduce)').matches){ponerAro();var sy=Math.max(0,H-ph);E.forEach(function(e,i){e.style.transform='translate('+(20+85*i)+'px,'+sy+'px)'});if(D)D.style.transform='translate('+DX+'px,'+Math.max(0,H-94)+'px)';Pe.style.transform='translate(80px,'+Math.max(0,H-26)+'px)';return}
function Pj(e,x,v){this.e=e;this.s=e.querySelector('svg');this.x=x;this.y=0;this.vy=0;this.dir=1;this.cd=0;this.v=v}
var P=E.map(function(e,i){return new Pj(e,30+W*.3*i,[2.2,2.45,2.7,2.3][i%4])}),b={x:W/2,y:20,vx:3,vy:0,py:0,a:0},t0=performance.now(),pts=E.map(function(){return 0}),feliz=0,quiere=false,tq=420,ultimo=0,enTiro=false;
P.forEach(function(p){p.y=Math.max(0,H-ph)});
function lanzar(sentido){b.vy=-(9+Math.random()*5);b.vx=sentido*(2.5+Math.random()*5)+(Math.random()-.5)*2}
function tiro(i){var h=aro(),cx=h.x+39,ry=h.y+49,x0=b.x,y0=b.y,fallo=Math.random()<.22,tx=cx+(fallo?(Math.random()<.5?-1:1)*(46+Math.random()*16):0),ty=ry-18,T;
for(T=58;T>=24;T-=2){var vy=(ty-y0-gb*T*T/2)/T;if(vy*vy/(2*gb)<y0-12||T<=24){b.vx=(tx-x0)/T;b.vy=vy;break}}
ultimo=i;enTiro=true;quiere=false;tq=700+Math.random()*600}
function gol(){pts[ultimo]++;decir('¡Buena, '+E[ultimo].dataset.n+'!');marcador();feliz=110;enTiro=false;Ar.classList.add('gol');setTimeout(function(){Ar.classList.remove('gol')},650);P.forEach(function(p){if(p.y>=Math.max(0,H-ph)-1)p.vy=-9})}
function paso(t){var k=Math.min(2.2,(t-t0)/16.67)*ESC;t0=t;dirigir(k);var suelo=Math.max(0,H-ph);tq-=k;if(tq<=0&&!quiere)quiere=true;
if(lluvia){P.forEach(function(p,i){var tx=Math.max(0,AR.x-70-90*i),dx=tx-p.x;if(Math.abs(dx)>3){p.x+=Math.sign(dx)*Math.min(1.3*k,Math.abs(dx));p.dir=dx>0?1:-1}else p.dir=1;p.vy+=g*k;p.y+=p.vy*k;if(p.y>suelo){p.y=suelo;p.vy=0}p.e.style.transform='translate('+p.x.toFixed(1)+'px,'+p.y.toFixed(1)+'px)';p.s.style.transform='scaleX('+p.dir+')';p.e.classList.remove('feliz')});ponerAro();return}
P.forEach(function(p,i){var dx=b.x-(p.x+pw/2),otro=P.length>1?P[(i+1+Math.floor(Math.random()*(P.length-1)))%P.length]:null;
if(Math.abs(dx)>8){p.x+=Math.sign(dx)*Math.min(p.v*k,Math.abs(dx));p.dir=dx>0?1:-1}
var enSuelo=p.y>=suelo-.5;
if(enSuelo&&Math.abs(dx)<110&&b.y<p.y+ph*.6&&Math.random()<.08*k)p.vy=-(10+Math.random()*3);
if(enSuelo&&Math.random()<.004*k)p.vy=-12;
p.vy+=g*k;p.y+=p.vy*k;if(p.y>suelo){p.y=suelo;p.vy=0}if(p.y<0){p.y=0;p.vy=0}
P.forEach(function(o,j){var d=p.x-o.x;if(j!==i&&Math.abs(d)<58)p.x+=(d>0||(d===0&&i>j)?1:-1)*2*k});p.x=Math.max(0,Math.min(W-pw,p.x));if(p.cd>0)p.cd-=k;
if(p.cd<=0&&b.x>p.x-4&&b.x<p.x+pw+4&&b.y>p.y-4&&b.y<p.y+ph*.7){if(quiere)tiro(i);else{lanzar(otro?(otro.x>p.x?1:-1):(Math.random()<.5?1:-1));enTiro=false}p.cd=26;if(enSuelo)p.vy=-5}
p.e.style.transform='translate('+p.x.toFixed(1)+'px,'+p.y.toFixed(1)+'px)';p.s.style.transform='scaleX('+p.dir+')'});
if(feliz>0){feliz-=k;P.forEach(function(p){p.e.classList.add('feliz')})}else P.forEach(function(p){p.e.classList.remove('feliz')});
b.py=b.y;b.vy+=g*.85*k;b.x+=b.vx*k;b.y+=b.vy*k;
var h=aro(),cx=h.x+39,ry=h.y+49;
if(b.vy>0&&b.py<ry&&b.y>=ry&&Math.abs(b.x-cx)<21&&enTiro)gol();
[cx-29,cx+29].forEach(function(ex){var dx=b.x-ex,dy=b.y-ry,d=Math.sqrt(dx*dx+dy*dy);if(d<15&&d>0){b.vx+=dx/d*3.5;b.vy=-Math.abs(b.vy)*.55;b.x=ex+dx/d*15;b.y=ry+dy/d*15;enTiro=false}});
if(b.x>cx+29&&b.x<cx+44&&b.y>h.y-4&&b.y<h.y+65&&b.vx>0){b.vx=-Math.abs(b.vx)*.55;b.x=cx+29}
if(b.x<12){b.x=12;b.vx=Math.abs(b.vx)}if(b.x>W-12){b.x=W-12;b.vx=-Math.abs(b.vx)}if(b.y<12){b.y=12;b.vy=Math.abs(b.vy)*.6}
if(b.y>H-12){b.y=H-12;b.vy=-Math.abs(b.vy)*.82;b.vx*=.985;enTiro=false;if(Math.abs(b.vy)<3)lanzar(Math.random()<.5?-1:1)}
b.a+=b.vx*5*k;Pe.style.transform='translate('+(b.x-12).toFixed(1)+'px,'+(b.y-12).toFixed(1)+'px) rotate('+b.a.toFixed(0)+'deg)';ponerAro()}
var lluvia=/[?&]lluvia=1/.test(location.search),capa=null,J=document.getElementById('juego');
function aplicar(){if(D)D.classList.toggle('lluvia',lluvia);P.forEach(function(p){p.e.classList.toggle('lluvia',lluvia)});Pe.style.opacity=lluvia?0:1;if(lluvia&&!capa){capa=document.createElement('div');capa.className='gotas';var h='';for(var i=0;i<46;i++)h+='<i style="left:'+(Math.random()*100).toFixed(1)+'%;animation-delay:-'+(Math.random()).toFixed(2)+'s;animation-duration:'+(.7+Math.random()*.5).toFixed(2)+'s"></i>';capa.innerHTML=h;J.insertBefore(capa,J.firstChild)}if(capa)capa.style.display=lluvia?'block':'none';if(!lluvia){b.x=W/2;b.y=20;b.vy=0}}
var forzada=lluvia;window.hayLluvia=function(v){if(!forzada&&v!==lluvia){lluvia=v;aplicar()}};if(lluvia)aplicar();
var vis=true;if(window.IntersectionObserver)new IntersectionObserver(function(e){vis=e[0].isIntersecting}).observe(cab);
setInterval(function(){if(vis&&!document.hidden)paso(performance.now());else t0=performance.now()},16)})();
document.getElementById('tm').addEventListener('click',function(){var r=document.documentElement,osc=r.dataset.tema==='oscuro'||(r.dataset.tema!=='claro'&&matchMedia('(prefers-color-scheme:dark)').matches);
var n=osc?'claro':'oscuro';r.dataset.tema=n;try{localStorage.setItem('tema',n)}catch(x){}});
(function(){var W={0:['Despejado','☀️'],1:['Mayormente despejado','🌤️'],2:['Parcialmente nublado','⛅'],3:['Nublado','☁️'],45:['Niebla','🌫️'],48:['Niebla','🌫️'],51:['Llovizna','🌦️'],53:['Llovizna','🌦️'],55:['Llovizna','🌦️'],61:['Lluvia leve','🌧️'],63:['Lluvia','🌧️'],65:['Lluvia fuerte','🌧️'],80:['Chubascos','🌦️'],81:['Chubascos','🌦️'],82:['Chubascos fuertes','⛈️'],95:['Tormenta','⛈️'],96:['Tormenta con granizo','⛈️'],99:['Tormenta con granizo','⛈️']};
var C=[['Mar del Plata',-38.0055,-57.5426],['Olavarría',-36.8927,-60.3225]],P=['N','NE','E','SE','S','SO','O','NO'],box=document.getElementById('clima');
if(!box)return;
function llueve(c){return [51,53,55,56,57,61,63,65,66,67,80,81,82,95,96,99].indexOf(c.weather_code)>=0||(c.precipitation||0)>0}
function cargar(){Promise.all(C.map(function(c){return fetch('https://api.open-meteo.com/v1/forecast?latitude='+c[1]+'&longitude='+c[2]+'&timezone=America%2FArgentina%2FBuenos_Aires&forecast_days=1&current=temperature_2m,weather_code,wind_speed_10m,wind_direction_10m,precipitation&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max').then(function(r){return r.json()})})).then(function(R){
box.innerHTML=R.map(function(d,i){var c=d.current,y=d.daily,w=W[c.weather_code]||['','🌡️'];
return '<div class="cl"><div class="cn">'+C[i][0]+'</div><div class="cg"><span class="ic">'+w[1]+'</span><span class="gr">'+Math.round(c.temperature_2m)+'°</span></div><div class="cd">'+w[0]+'</div><div class="cm">mín '+Math.round(y.temperature_2m_min[0])+'° · máx '+Math.round(y.temperature_2m_max[0])+'°</div><div class="cm">Viento '+P[Math.floor(((c.wind_direction_10m+22.5)%360)/45)]+' '+Math.round(c.wind_speed_10m)+' km/h · Lluvia '+y.precipitation_probability_max[0]+'%</div></div>'}).join('');if(window.hayLluvia)window.hayLluvia(llueve(R[1].current))}).catch(function(){})}cargar();setInterval(cargar,1200000)})();
(function(){var ct=document.getElementById('ct');if(!ct)return;function vel(){ct.style.setProperty('--dur',Math.max(30,ct.scrollWidth/2/60)+'s')}vel();
function pesos(v){return v?'$'+Math.round(v).toLocaleString('es-AR'):'—'}
function vivo(){fetch('https://dolarapi.com/v1/dolares').then(function(r){return r.json()}).then(function(d){
var h=d.map(function(x){return '<span class="cz"><span>'+x.nombre+'</span>compra <b style="all:unset;font-weight:700">'+pesos(x.compra)+'</b> venta <b style="all:unset;font-weight:700">'+pesos(x.venta)+'</b></span>'}).join('');
ct.innerHTML=h+h;vel()}).catch(function(){})}vivo();setInterval(vivo,300000)})();
function abrir(el){var t=el.querySelector('template');if(!t)return;var p=L.querySelector('.lp>img');if(p)p.remove();C.innerHTML="";C.appendChild(t.content.cloneNode(true));
tiempos(C);var nb=document.createElement('a');nb.className='nt';nb.href='#'+el.id;nb.target='_blank';nb.rel='noopener';nb.textContent='Abrir en pestaña nueva ↗';C.insertBefore(nb,C.firstChild);
var im=C.querySelector('img');if(im){L.querySelector('.lp').insertBefore(im,C)}ult=el;L.hidden=false;document.body.style.overflow='hidden';L.scrollTop=0}
function cerrar(){L.hidden=true;document.body.style.overflow='';var p=L.querySelector('.lp>img');if(p)p.remove();if(ult&&ult.focus)ult.focus()}
document.addEventListener('click',function(e){
if(e.target.closest('.x')||e.target===L){cerrar();return}
if(e.target.closest('#lec'))return;
var el=e.target.closest('.c, .rank li');if(!el)return;
if(e.target.closest('a')&&(e.ctrlKey||e.metaKey||e.shiftKey))return;
e.preventDefault();abrir(el)});
if(location.hash.indexOf('#n-')===0){var h0=document.getElementById(location.hash.slice(1));if(h0)abrir(h0)}
document.addEventListener('keydown',function(e){if(e.key==='Escape'&&!L.hidden)cerrar();
if((e.key==='Enter'||e.key===' ')&&document.activeElement.classList.contains('c')){e.preventDefault();abrir(document.activeElement)}});
document.getElementById('q').addEventListener('input',function(e){var s=e.target.value.trim().toLowerCase();
document.querySelectorAll('.sec .c').forEach(function(c){c.classList.toggle('oculto',!!s&&c.textContent.toLowerCase().indexOf(s)<0)});
document.querySelectorAll('.sec').forEach(function(x){x.classList.toggle('oculto',!!s&&!x.querySelector('.c:not(.oculto)'))})});
</script></body></html>"""


if __name__ == "__main__":
    main()
