#!/usr/bin/env python3
"""Diario personal: busca, agrupa por tema, ordena por popularidad, re-redacta y deja listo el HTML.

Flujo (todo local salvo las llamadas a modelos):
  1. Recolecta RSS de los medios y de búsquedas temáticas (sin IA).
  2. Nemotron 3 Ultra agrupa las notas que cuentan el mismo hecho, descarta lo que no es de Argentina y clasifica.
  3. Popularidad = cantidad de medios que cubren el mismo tema; con ese orden (y perfil.json) se ordena cada sección.
  4. Se descarga el texto de las fuentes de cada tema y Nemotron escribe una nota propia que las combina.
  5. Nemotron hace el control editorial del lote redactado (corrige o descarta).
  6. Se escribe datos/diario.json y se ejecuta generar.py. La publicación la hace la tarea programada de la app.

Uso: python diario.py [--sin-nemotron] [--sin-control]
"""
import argparse, collections, datetime, email.utils, glob, html, json, os, re, shutil, subprocess, sys, tempfile, time, threading
import urllib.error, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.abspath(__file__))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
NVIDIA = os.environ.get("NEMOTRON_BASE", "https://integrate.api.nvidia.com/v1").rstrip("/")
# Orden de preferencia. El último queda como red de seguridad.
MODELOS = [m for m in os.environ.get("DIARIO_MODELOS", "").split(",") if m] or [
    "moonshotai/kimi-k3.1-pro", "z-ai/glm-5.3-flash", "nvidia/nemotron-3-ultra-550b-a55b", "nvidia/nemotron-3.5-super-vl-120b-a12b", "qwen/qwen4-35b-a3b"]
CLAUDE = os.path.expanduser(r"~\.local\bin\claude.exe")
VENTANA_H = 36
POR_FUENTE = 14  # candidatas por medio que entran al agrupamiento

# clave, nombre, feeds, ámbito por defecto
FUENTES = [
    ("lanacion", "La Nación", ["https://www.lanacion.com.ar/arc/outboundfeeds/rss/?outputType=xml"], "nacional"),
    ("infobae", "Infobae", ["https://www.infobae.com/arc/outboundfeeds/rss/"], "nacional"),
    ("lacapitalmdp", "La Capital MdP", ["https://www.lacapitalmdp.com/feed/"], "mar_del_plata"),
    ("0223", "0223", ["https://www.0223.com.ar/rss"], "mar_del_plata"),
    ("informe", "Informe", ["https://www.infoeme.com/feed"], "olavarria"),
    ("enlinea", "En Línea Noticias", ["https://www.enlineanoticias.com.ar/feed/"], "olavarria"),
    ("tn", "TN", ["https://tn.com.ar/arc/outboundfeeds/rss/?outputType=xml"], "nacional"),
    ("perfil", "Perfil", ["https://www.perfil.com/feed"], "nacional"),
    ("ambito", "Ámbito", ["https://www.ambito.com/rss/pages/home.xml"], "nacional"),
    ("cronista", "El Cronista", ["https://www.cronista.com/files/rss/economia-politica.xml"], "nacional"),
    ("eldia", "El Día", ["https://www.eldia.com/.rss"], "nacional"),
    ("infocampo", "Infocampo", ["https://www.infocampo.com.ar/feed/"], "nacional"),
    ("colectibondi", "Colectibondi", ["https://revistacolectibondi.com.ar/feed/"], "nacional"),
    ("enelsubte", "enelSubte", ["https://www.enelsubte.com/feed/"], "nacional"),
    ("lanacion_eco", "La Nación", ["https://www.lanacion.com.ar/arc/outboundfeeds/rss/category/economia/?outputType=xml"], "nacional"),
    ("infobae_eco", "Infobae", ["https://www.infobae.com/arc/outboundfeeds/rss/category/economia/"], "nacional"),
]
HIDRO = re.compile(r"inundaci|inundad|inundar|\bcrecidas?\b|anegamient|anegad|hidrol[oó]g|h[ií]dric|hidr[aá]ulic|hidrom[eé]tric|\bcuencas?\b|sequ[ií]a|fre[aá]tic|\bnapas?\b|acu[ií]fero|aguas? subterr[aá]nea|\bbajante\b|"
                   r"desborde? (de|del|el) (r[ií]o|arroyo|canal)|desbord[oó]|(nivel|altura|caudal) (del|de los|de la) (r[ií]os?|laguna|arroyo)|r[ií]o salado|sudestada|escurrimiento|desag[uü]es? pluvial|evacuad[oa]s por|"
                   r"embalse|represa|(?-i:El Niño|S[uú]per ?[Nn]iño)\b|(evento|fen[oó]meno|fase|episodio)( de)? la niña\b|lluvias? (extrem|r[eé]cord|torrencial|hist[oó]ric|acumulad|intensas)|temporal de lluvia|dragado del|glaciar", re.I)
# la pelea política alrededor de una inundación va en Nacional; Hidrología es para el agua en sí
POLITICO = re.compile(r"milei|kicillof|santilli|katopodis|bianco|quirno|peronis|libertari|oficialis|oposici[oó]n|campaña|gobernador|diputad|senador|ministro", re.I)
VENTANA_HIDRO_H = 72


# Hidrología prioriza la cuenca del río Salado bonaerense (el Salado del Norte, en Santa Fe y Santiago del Estero, no es el mismo)
SALADO = re.compile(r"(cuenca|r[ií]o|plan maestro|dragado|obras?|canalizaci[oó]n) (integral )?(del |de la cuenca del )?(r[ií]o )?salado|lagunas encadenadas|vallimanca|la picasa", re.I)
CUERPOS_SALADO = re.compile(r"arroyo (tapalqu[eé]|del azul|azul|las flores|los huesos|langueyú|chapaleof[uú]|san miguel)|laguna (de )?(g[oó]mez|mar chiquita|el carpincho|monte|chascom[uú]s|bragado|lobos|navarro|alsina|cochic[oó])|canal (16|jauretche)\b", re.I)
AGUA = re.compile(r"cloaca|contaminaci|vertido|vertedero|vuelco[s]? (de|al|a la)|calidad del agua|cianobacteria|mortandad|saneamiento|compuerta|terrapl[eé]n|limpieza de|canaliz|nivel de agua", re.I)
PARTIDOS_SALADO = ("Junín|Chacabuco|Bragado|Alberti|Chivilcoy|25 de Mayo|9 de Julio|Nueve de Julio|Lincoln|General Viamonte|General Arenales|Leandro N. Alem|Florentino Ameghino|General Pinto|General Villegas|Rivadavia|"
                   "Trenque Lauquen|Pehuajó|Hipólito Yrigoyen|Carlos Casares|Carlos Tejedor|Daireaux|Bolívar|Saladillo|Roque Pérez|Lobos|Navarro|San Miguel del Monte|Monte|General Paz|General Belgrano|Las Flores|Chascomús|Lezama|Pila|"
                   "Castelli|Dolores|General Guido|Maipú|Olavarría|Azul|Tapalqué|Rauch|Ayacucho|Tandil|Laprida|General La Madrid|General Alvear|Benito Juárez").split("|")
_AMBIGUOS = {"Monte", "Azul", "Pila", "Dolores", "Navarro", "Lobos", "Maipú", "Rivadavia", "Castelli"}  # también son otras palabras u otros lugares
EN_SALADO = re.compile(r"\b(" + "|".join(re.escape(p) for p in PARTIDOS_SALADO if p not in _AMBIGUOS) + r")\b")
OTRO_SALADO = re.compile(r"santa fe|santiago del estero|chaco|corrientes|formosa|entre r[ií]os|litoral|paraguay|paran[aá]\b|uruguay|puente (general )?belgrano|salta\b|mendoza|la pampa|c[oó]rdoba|san juan|neuqu[eé]n", re.I)
VENTANA_SALADO_H = 336  # como en caminos rurales, son pocas notas: se miran dos semanas


def nivel_salado(n):
    """2: trata del río Salado o su cuenca; 1: hidrología en un partido de la cuenca; 0: el resto."""
    t = n["titulo"] + " " + n["desc"]
    if OTRO_SALADO.search(n["titulo"]):
        return 0
    if POLICIAL.search(n["titulo"]) or re.search(r"\bun auto\b|herederos|edicto", n["titulo"], re.I):
        return 0
    if SALADO.search(t) or (CUERPOS_SALADO.search(t) and (HIDRO.search(t) or AGUA.search(t))):
        return 2
    return int(bool(HIDRO.search(n["titulo"]) and (EN_SALADO.search(t) or n.get("partido") in PARTIDOS_SALADO)))


def es_hidro(titulo):
    return bool(HIDRO.search(titulo)) and (not POLITICO.search(titulo) or bool(SALADO.search(titulo)))



# secciones temáticas: se arman filtrando por palabras clave el conjunto de todos los medios
TEMAS = {
    "caminos_rurales": re.compile(r"camino[s]? rural|red vial rural|caminos? de tierra|consorcio[s]? caminero|vialidad rural|calles de tierra|caminos? vecinal", re.I),
    "ingenieria": re.compile(r"ingenier|obra p[uú]blica|hidr[aá]ulic|infraestructura|puente|autopista|ruta nacional|ruta provincial|vialidad (nacional|provincial)|obras? viales?|licitaci[oó]n|dique|acueducto|cloaca|represa|viaducto", re.I),
    "movilidad": re.compile(r"transporte (p[uú]blico|colectivo|urbano|interurbano|automotor|de pasajeros)|(?<!convenio )(?<!convenios )(?<!inconsciente )\bcolectivos?\b(?! de trabajo)|colectiver|\bbondis?\b|\bmicros\b|"
                            r"\b(?-i:UTA|AMBA|SUBE)\b|boleto|\btren(es)?\b|\bsubtes?\b|ferrocarril|ferroviari|metrob[uú]s", re.I),
    "hidrologia": HIDRO,
}
# Movilidad va enfocada en el transporte colectivo de pasajeros: esas notas entran primero; trenes y subtes completan
COLECTIVO = re.compile(r"transporte (p[uú]blico|colectivo|urbano|interurbano|automotor|de pasajeros)|(?<!convenio )(?<!convenios )(?<!inconsciente )\bcolectivos?\b(?! de trabajo)|colectiver|\bbondis?\b|"
                       r"\b(?-i:UTA)\b|boleto (de|del|estudiantil|urbano|plano|gratuito|integrado)|metrob[uú]s", re.I)
LOCAL = {"olavarria": re.compile(r"olavarr", re.I), "mar_del_plata": re.compile(r"mar del plata|marplatens|pueyrredon|bat[aá]n|aldosivi", re.I)}
TEMA_DESC = {"olavarria": "Olavarría y su zona", "mar_del_plata": "Mar del Plata y General Pueyrredon", "caminos_rurales": "caminos rurales y red vial rural", "ingenieria": "ingeniería, obras e infraestructura",
             "movilidad": "transporte colectivo de pasajeros: colectivos urbanos e interurbanos (servicio, líneas y recorridos, frecuencias, tarifas y boleto, subsidios, licitaciones, empresas, paros y conflictos, flota) y, "
                          "en segundo lugar, trenes y subtes como transporte público. No van choques, robos ni otros policiales, tránsito de autos, bicicletas, taxis, aplicaciones, camiones ni aviones",
             "hidrologia": "hidrología y recursos hídricos: ríos, arroyos, lagunas y cuencas, crecidas, bajantes, inundaciones y anegamientos, sequías, napas y acuíferos, lluvias extremas y pronósticos de El Niño o La Niña, "
                           "alertas y monitoreo hidrológico, contaminación y calidad del agua, manejo del agua, obras hidráulicas y de drenaje, y estudios científicos sobre el agua. No van las disputas o recorridas de políticos por una inundación, ni el pronóstico del tiempo diario, ni el turismo en lagunas o ríos"}
CUPO = {"olavarria": 12, "mar_del_plata": 12, "nacional": 14, "caminos_rurales": 14, "ingenieria": 8, "movilidad": 10, "hidrologia": 10}
AMBITOS = tuple(CUPO)
CATEGORIAS = ("politica", "economia", "sociedad", "policiales", "deportes", "espectaculos", "otra")
EXTERIOR = re.compile(r"/(el-mundo|mundo|internacional|international|usa|estados-unidos|europa|america|america-latina|asia|africa|oceania|"
                      r"colombia|espana|mexico|el-salvador|chile|peru|brasil|venezuela|bolivia|paraguay|ecuador|cuba|panama|costa-rica|guatemala|honduras|nicaragua|"
                      r"republica-dominicana|puerto-rico|francia|italia|alemania|reino-unido|portugal|china|japon|rusia|ucrania|israel|medio-oriente|india)/", re.I)
log = lambda *a: print(*a, file=sys.stderr)


def get(url, timeout=20, limite=None):
    r = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout)
    return (r.read(limite) if limite else r.read()).decode("utf-8", "ignore")


def limpiar(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


ATOM = "{http://www.w3.org/2005/Atom}"


def leer_feed(urls, ambito_def, timeout=20):
    for u in urls:
        try:
            raiz = ET.fromstring(get(u, timeout=timeout).encode("utf-8"))
        except Exception as ex:
            log(f"  {u[:60]} -> {str(ex)[:60]}")
            continue
        out = []
        for it in raiz.iter("item"):
            t = lambda tag: (it.findtext(tag) or "").strip()
            try:
                fecha = email.utils.parsedate_to_datetime(t("pubDate"))
                if fecha.tzinfo is None:
                    fecha = fecha.replace(tzinfo=datetime.timezone.utc)
            except Exception:
                fecha = datetime.datetime.now(datetime.timezone.utc)
            medio = limpiar(it.findtext("source") or "")
            titulo = limpiar(t("title"))
            if medio and titulo.endswith(" - " + medio):
                titulo = titulo[: -len(medio) - 3]
            cuerpo = it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
            desc = limpiar(t("description") or cuerpo)
            out.append({"titulo": titulo, "url": t("link"), "desc": desc[:350], "fecha": fecha, "medio": medio, "ambito_def": ambito_def,
                        "menciones": len(CAMINOS.findall(limpiar(cuerpo))) if ambito_def == "caminos_rurales" else 0})
        for it in raiz.iter(ATOM + "entry"):  # El Eco de Tandil y los blogs usan Atom en vez de RSS
            enlaces = {x.get("rel", "alternate"): x.get("href") for x in it.iter(ATOM + "link")}
            try:
                fecha = datetime.datetime.fromisoformat((it.findtext(ATOM + "published") or it.findtext(ATOM + "updated") or "").strip().replace("Z", "+00:00"))
                if fecha.tzinfo is None:
                    fecha = fecha.replace(tzinfo=datetime.timezone.utc)
            except Exception:
                continue
            desc = limpiar(it.findtext(ATOM + "summary") or it.findtext(ATOM + "content") or "")
            out.append({"titulo": limpiar(it.findtext(ATOM + "title")), "url": enlaces.get("alternate") or "", "desc": desc[:350], "fecha": fecha, "medio": "", "ambito_def": ambito_def,
                        "menciones": len(CAMINOS.findall(desc)) if ambito_def == "caminos_rurales" else 0})
        if out:
            return out
    return []


ESTADO = {}


def cargar_perfil():
    try:
        return json.load(open(os.path.join(BASE, "perfil.json"), encoding="utf-8"))
    except Exception:
        pass
    try:  # en la nube el perfil viaja cifrado con la misma contraseña del diario
        import base64
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
        d = json.load(open(os.path.join(BASE, "perfil.enc"), encoding="utf-8"))
        k = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=base64.b64decode(d["s"]), iterations=d["i"]).derive(os.environ["DIARIO_CLAVE"].encode())
        return json.loads(AESGCM(k).decrypt(base64.b64decode(d["n"]), base64.b64decode(d["c"]), None))
    except Exception:
        return {}


CAMINOS = re.compile(r"caminos? (rural|rurales|de tierra|vecinal|vecinales|del campo|productivos?)|red vial rural|consorcios? camineros?|vialidad rural|calles? rurales?", re.I)
VENTANA_CAMINOS_H = 336  # las notas de caminos rurales son pocas: se miran las últimas dos semanas


CAMINOS_DEBIL = re.compile(r"ripio|enripiad|engranz|estabilizad|motoniveladora|alcantarilla|cuneta|banquina|tasa (de )?(red )?vial|"
                           r"caminos? (consorcia\w+|secundari\w+|productiv\w+)|red vial (secundaria|terciaria|municipal)|consorcio caminero", re.I)
RURAL = re.compile(r"rural|campo|productor|chacra|agro|agropecuari|consorcio", re.I)


# un crimen o un vuelco "en un camino rural" no es una nota sobre caminos
POLICIAL = re.compile(r"asesin|homicid|crimen|femicid|muert[eoa]|falleci|detenid|detuvieron|robo|robaron|cuatrerismo|volc[oó]\b|vuelco|choque|choc[oó]\b|despist|siniestro|tiroteo|allanamiento", re.I)


TITULO_CAMINOS = re.compile(r"\bcaminos?\b|red vial|ente vial|tasa vial|\bvial(es)?\b|motoniveladora", re.I)


def es_caminos_rurales(texto):
    return bool(CAMINOS.search(texto) or (CAMINOS_DEBIL.search(texto) and RURAL.search(texto)))


def es_colectivo(n):
    return bool(COLECTIVO.search(n["titulo"] + " " + n["desc"]))


def es_foco(ambito, n):
    """Notas que definen a su sección: entran primero y no se repiten en las secciones generales ni locales."""
    return (ambito == "movilidad" and es_colectivo(n)) or (ambito == "hidrologia" and (es_hidro(n["titulo"]) or nivel_salado(n) == 2))


def tema_gba(texto, horas, titulo="", menciones=0):
    """Sección temática que le toca a una nota de los medios bonaerenses, según su contenido y antigüedad."""
    if (es_caminos_rurales(texto) or menciones >= 4) and not POLICIAL.search(titulo) and horas <= VENTANA_CAMINOS_H:
        return "caminos_rurales"
    if COLECTIVO.search(texto) and horas <= VENTANA_H and not NO_TEMA.search(texto):
        return "movilidad"
    if HIDRO.search(texto) and horas <= VENTANA_HIDRO_H and not NO_TEMA.search(texto):
        return "hidrologia"
    return None


def notas_gba(ahora, perfil):
    """Notas sobre caminos rurales y transporte colectivo de los medios web del Mapa de Medios Bonaerenses (medios_gba.json).
    Además del feed, que suele traer solo las últimas 10 notas, busca "caminos rurales" dentro de cada sitio que lo permite ("busca"). "caminos": false = conurbano, solo transporte."""
    try:
        medios = json.load(open(os.path.join(BASE, "medios_gba.json"), encoding="utf-8"))
    except Exception:
        return []

    def uno(m):
        out, vistos = [], set()
        notas = leer_feed([m["feed"]], "caminos_rurales", timeout=12)
        if m.get("busca"):
            notas = notas + leer_feed([m["busca"] + "?s=caminos+rurales&feed=rss2"], "caminos_rurales", timeout=15)
            if m["partido"] in PARTIDOS_SALADO or m["partido"].startswith("Agro"):
                notas = notas + leer_feed([m["busca"] + "?s=rio+salado&feed=rss2"], "caminos_rurales", timeout=15)
        for n in notas:
            if n["url"] in vistos:
                continue
            vistos.add(n["url"])
            t = n["titulo"] + " " + n["desc"]
            horas = (ahora - n["fecha"]).total_seconds() / 3600
            n["partido"] = m["partido"]
            n["tema"] = tema_gba(t, horas, n["titulo"], n["menciones"])
            if n["tema"] != "caminos_rurales" and horas <= VENTANA_SALADO_H and nivel_salado(n) and (HIDRO.search(t) or AGUA.search(t)):
                n["tema"] = "hidrologia"
            if n["tema"] == "caminos_rurales" and m.get("caminos") is False:
                continue
            if not n["titulo"] or not n["tema"] or EXTERIOR.search(n["url"]):
                continue
            n["fuente"] = m["nombre"]
            n["puntaje"] = max(0, 1 - horas / {"caminos_rurales": VENTANA_CAMINOS_H, "hidrologia": VENTANA_SALADO_H if nivel_salado(n) else VENTANA_HIDRO_H}.get(n["tema"], VENTANA_H)) + sum(
                w for k, w in perfil.get("palabras", {}).items() if k.lower() in t.lower())
            if n["tema"] == "caminos_rurales":  # primero las que tratan de caminos, después las que solo los mencionan
                n["puntaje"] += 20 if es_caminos_rurales(n["titulo"]) or TITULO_CAMINOS.search(n["titulo"]) else 10 if es_caminos_rurales(t) else 0
            out.append(n)
        return out

    with ThreadPoolExecutor(24) as ex:
        res = [n for lote in ex.map(uno, medios) for n in lote]
    log(f"medios bonaerenses ({len(medios)}):", dict(collections.Counter(n["tema"] for n in res)))
    return res


def recolectar():
    perfil = cargar_perfil()
    ahora = datetime.datetime.now(datetime.timezone.utc)
    pedidos = [(c, n, f, a) for c, n, f, a in FUENTES]
    with ThreadPoolExecutor(12) as ex:
        feeds = list(ex.map(lambda p: leer_feed(p[2], p[3]), pedidos))
    buckets, estado, vistos = {"general": []}, {}, set()
    pool = []
    for (clave, nombre, _, amb), notas in zip(pedidos, feeds):
        notas = [n for n in notas if n["titulo"] and n["url"] and n["url"] not in vistos
                 and (ahora - n["fecha"]).total_seconds() < VENTANA_H * 3600 and not EXTERIOR.search(n["url"])]
        for n in notas:
            vistos.add(n["url"])
            n["fuente"] = n["medio"] or nombre
            h = max(0, (ahora - n["fecha"]).total_seconds() / 3600)
            t = (n["titulo"] + " " + n["desc"]).lower()
            n["puntaje"] = max(0, 1 - h / VENTANA_H) + sum(w for k, w in perfil.get("palabras", {}).items() if k.lower() in t)
        notas.sort(key=lambda n: -n["puntaje"])
        pool += notas
        es_local = amb in LOCAL
        for n in notas:
            n["local"] = n["ambito_def"] if es_local else next((k for k, rx in LOCAL.items() if rx.search(n["titulo"] + " " + n["desc"])), None)
        buckets["general"] += [n for n in notas if not n["local"]][:POR_FUENTE]
        estado[nombre] = estado.get(nombre, 0) + min(POR_FUENTE, len(notas))
    for amb, rx in LOCAL.items():
        buckets[amb] = [n for n in pool if n["local"] == amb][:40]
        estado["Local " + amb] = len(buckets[amb])
    for amb, rx in TEMAS.items():
        cand = sorted((n for n in pool if rx.search(n["titulo"] + " " + n["desc"]) and not NO_TEMA.search(n["titulo"] + " " + n["desc"])), key=lambda n: (not es_foco(amb, n), -n["puntaje"]))[:30]
        buckets[amb] = cand
        estado["Tema " + amb] = len(cand)
    extra = notas_gba(ahora, perfil)
    for amb in ("caminos_rurales", "movilidad", "hidrologia"):
        vistos_t = {n["url"] for n in buckets[amb]}
        suma = [n for n in extra if n["tema"] == amb and n["url"] not in vistos_t]
        buckets[amb] = sorted(buckets[amb] + suma, key=lambda n: (amb == "hidrologia" and -nivel_salado(n), not es_foco(amb, n), -n["puntaje"]))[:40]
        estado[f"Tema {amb} (con medios GBA)"] = len(buckets[amb])
    buckets["hidrologia"].sort(key=lambda n: -nivel_salado(n))  # orden estable: Salado, partidos de la cuenca y después el resto
    estado["Tema cuenca del Salado"] = sum(nivel_salado(n) > 0 for n in buckets["hidrologia"])
    log("recolectadas:", estado)
    global ESTADO
    ESTADO = estado
    return buckets, perfil


def json_de(texto, forma="["):
    texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.S)
    m = re.search(r"\[.*\]" if forma == "[" else r"\{.*\}", texto, re.S)
    if not m:
        raise ValueError("sin JSON")
    return json.loads(m.group(0))


INICIO = time.time()
PRESUPUESTO_S = 22 * 60  # pasado este tiempo, la corrida deja de pedirle cosas a Nemotron y publica con lo que ya tiene


disponibles = list(MODELOS)  # en orden de preferencia; se van quitando los que no responden
_candado = threading.Lock()


def descartar(modelo, motivo):
    """Quita un modelo por el resto de la corrida. Devuelve False si era el último que quedaba."""
    with _candado:
        if modelo in disponibles:
            if len(disponibles) == 1:
                return False
            disponibles.remove(modelo)
            log(f"{modelo}: {motivo}; sigue {disponibles[0]}")
        return True


def _consultar(modelo, prompt, max_tokens, timeout):
    body = json.dumps({"model": modelo, "max_tokens": max_tokens, "temperature": 0.2, "chat_template_kwargs": {"enable_thinking": False},
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(NVIDIA + "/chat/completions", data=body,
                                 headers={"Authorization": f"Bearer {os.environ['NVIDIA_API_KEY']}", "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))["choices"][0]["message"].get("content")


CONTROL = os.environ.get("DIARIO_CONTROL", "qwen/qwen4-35b-a3b")  # el control lo hace siempre otro modelo que el que redacta
CONTROL_S = 420  # tope de espera total para el modelo de control, que suele estar saturado
_ultimo = threading.local()  # modelo que contestó la última consulta de cada hilo
CONTROLES = collections.Counter()  # tandas controladas por cada modelo
PARTICIPARON = collections.Counter()  # respuestas útiles de cada modelo en toda la corrida (agrupar, redactar, controlar, unificar, rumores)
_control = {"desde": None}


def controlar(prompt, max_tokens=3000):
    """Consulta de control (devuelve la lista JSON): siempre primero a CONTROL; si no contesta, la hace el modelo que redacta para que nada salga sin control."""
    with _candado:
        _control["desde"] = _control["desde"] or time.time()
    for intento in range(2):
        resta = CONTROL_S - (time.time() - _control["desde"])
        if resta < 20:
            break
        try:
            res = json_de(_consultar(CONTROL, prompt, max_tokens, min(180, resta)) or "")
            CONTROLES[CONTROL] += 1
            PARTICIPARON[CONTROL] += 1
            return res
        except Exception as ex:
            log(f"  control con {CONTROL}, intento {intento + 1}: {str(ex)[:80]}")
            if getattr(ex, "code", None) in (403, 404, 410):
                break
            time.sleep(5)
    res = json_de(nemotron(prompt, max_tokens))
    CONTROLES[_ultimo.modelo] += 1
    return res


def sondear_modelos(timeout=40):
    """Al empezar, prueba todos los modelos a la vez y deja solo los que contestan (los gratuitos suelen estar saturados o retirados)."""
    def probar(m):
        try:
            _consultar(m, "Respondé solo: hola", 20, timeout)
            return None
        except urllib.error.HTTPError as ex:
            return None if ex.code == 429 else f"HTTP {ex.code}"
        except Exception as ex:
            return type(ex).__name__
    with ThreadPoolExecutor(len(MODELOS)) as ex:
        fallas = dict(zip(MODELOS, ex.map(probar, MODELOS)))
    vivos = [m for m in MODELOS if not fallas[m]]
    if vivos:
        disponibles[:] = vivos
    log("modelos:", ", ".join(f"{m} ({fallas[m] or 'ok'})" for m in MODELOS), "| se usa", disponibles[0])


def nemotron(prompt, max_tokens=4000, timeout=75):
    """Consulta al primer modelo disponible de MODELOS (el nombre quedó de cuando solo se usaba Nemotron)."""
    if not os.environ.get("NVIDIA_API_KEY"):
        raise RuntimeError("falta NVIDIA_API_KEY")
    esperas = iter((15, 40, 90))  # el plan gratuito limita las llamadas por minuto (HTTP 429)
    while True:
        if time.time() - INICIO > PRESUPUESTO_S:
            raise RuntimeError("presupuesto de tiempo agotado")
        modelo = disponibles[0]
        try:
            contenido = _consultar(modelo, prompt, max_tokens, timeout)
            if not contenido:
                raise RuntimeError(f"{modelo} devolvió contenido vacío")
            _ultimo.modelo = modelo
            PARTICIPARON[modelo] += 1
            return contenido
        except urllib.error.HTTPError as ex:
            if ex.code in (403, 404, 410):  # NVIDIA retiró el modelo o la cuenta ya no lo tiene
                if not descartar(modelo, f"no disponible (HTTP {ex.code})"):
                    raise
                continue
            espera = next(esperas, None)
            if ex.code not in (429, 502, 503) or espera is None:
                raise
            time.sleep(espera)
        except (TimeoutError, urllib.error.URLError):
            if not descartar(modelo, f"no respondió en {timeout}s"):
                raise


def con_reintento(fn, veces=2):
    for i in range(veces):
        try:
            return fn()
        except Exception as ex:
            log(f"  intento {i + 1}: {str(ex)[:80]}")
    return None


PALABRAS_VACIAS = set("""para como pero esta este esto sobre entre desde hasta tras cuando donde segun tambien mas muy sus
los las una uno unos unas del con por que quien ante bajo cada fueron seran habia hacer tiene tienen estan estos estas otros otras
despues antes ahora hoy ayer mientras durante contra puede pueden luego todo todos toda todas nuevo nueva nuevos nuevas
gobierno presidente argentina argentino argentinos nacional ministro ministerio semana millones tras segun comercial acuerdo medidas proyecto situacion ciudad provincia sociedad empresa empresas""".split())


def claves(n):
    import unicodedata
    t = unicodedata.normalize("NFD", (n["titulo"] + " " + n["desc"][:150]).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return {w for w in re.findall(r"[a-z0-9]{5,}", t) if w not in PALABRAS_VACIAS}


def depurar_grupo(notas):
    """Deja solo las notas que cuentan el mismo hecho: comparten al menos 2 palabras significativas (o 1 larga) con la nota central."""
    if len(notas) < 2:
        return notas
    K = [claves(n) for n in notas]
    puntos = [sum(len(K[i] & K[j]) for j in range(len(K)) if j != i) for i in range(len(K))]
    c = max(range(len(K)), key=lambda i: puntos[i])
    keep = [(len(K[j] & K[c]) if j != c else 99, j) for j in range(len(K))
            if j == c or len(K[j] & K[c]) >= 2 or any(len(w) >= 8 for w in K[j] & K[c])]
    keep.sort(key=lambda x: -x[0])
    return [notas[j] for _, j in keep][:6]


NO_TEMA = re.compile(r"causa vialidad|cristina|kirchner|condena|procesad|imputad", re.I)


def agrupar(nombre, cands):
    """Nemotron agrupa por hecho, descarta lo no argentino y clasifica. Devuelve lista de temas."""
    tema = nombre != "general"
    lineas = "\n".join(f'{i}|{n["fuente"]}|{n["titulo"]}|{n["desc"][:160]}' for i, n in enumerate(cands))
    regla = (f"Esta sección es SOLO sobre {TEMA_DESC[nombre]}: descartá lo que no trate realmente de eso. " if tema else
             "Para cada tema indicá ambito: olavarria si trata de Olavarría, mar_del_plata si trata de Mar del Plata/Gral. Pueyrredon, "
             "nacional para el resto (por el contenido, no por el medio). ")
    prompt = ("Sos editor de un diario argentino. Recibís notas en formato indice|medio|titulo|extracto. Agrupá las que cuentan el MISMO hecho "
              "(aunque las firmen medios distintos). Un tema agrupa SOLO notas del mismo hecho concreto (mismo suceso, anuncio o declaración): nunca uses un grupo como categoría, como lista de descartadas ni para juntar temas parecidos; una nota sin par va sola o no se incluye. SOLO Argentina: hechos ocurridos en el país o que lo involucren directamente; descartá lo demás, "
              "y también avisos, horóscopo, recetas y relleno. " + regla +
              ("PRIORIDAD: incluí primero todas las notas sobre la cuenca del río Salado bonaerense y los partidos que la integran, y después el resto. " if nombre == "hidrologia" else "") +
              f"Devolvé como máximo {CUPO.get(nombre, 24) + 6} temas, priorizando los que cubren más medios. Respondé únicamente un array JSON: "
              '[{"ids":[0,5],"categoria":"politica|economia|sociedad|policiales|deportes|espectaculos|otra","ambito":"..."}]\n\n' + lineas)
    out, usados = [], set()
    for g in json_de(nemotron(prompt, 6000)):
        ids = [int(i) for i in g.get("ids", []) if str(i).lstrip("-").isdigit() and 0 <= int(i) < len(cands) and int(i) not in usados]
        if not ids:
            continue
        usados.update(ids)
        ids = [cands.index(n) for n in depurar_grupo([cands[i] for i in ids])]
        amb = nombre if tema else g.get("ambito")
        cat = g.get("categoria") if g.get("categoria") in CATEGORIAS else "otra"
        if tema and cat in ("policiales", "deportes", "espectaculos"):  # esas notas no son de ingeniería, caminos ni movilidad
            continue
        out.append({"notas": [cands[i] for i in ids], "categoria": cat, "ambito": amb if amb in AMBITOS else "nacional"})
    if not out:
        raise RuntimeError("sin temas")
    del_tema = {"caminos_rurales": es_caminos_rurales, "movilidad": lambda t: COLECTIVO.search(t) and not POLICIAL.search(t), "hidrologia": es_hidro}.get(nombre)
    if nombre == "hidrologia" and len(out) >= CUPO[nombre]:  # ya hay de sobra: solo se rescatan las del Salado
        del_tema, salado = es_hidro, True
    else:
        salado = False
    if del_tema:  # el modelo omite notas válidas de forma despareja: las que tratan el tema en el título entran igual (después se validan y se unifican)
        puestas = {n["url"] for t in out for n in t["notas"]}
        sueltas = [n for n in cands if n["url"] not in puestas and del_tema(n["titulo"]) and (not salado or nivel_salado(n))]
        out += [{"notas": [n], "categoria": "sociedad", "ambito": nombre} for n in sueltas]
        log(f"{nombre}: {len(out)} temas, {len(sueltas)} rescatados")
    return out


def agrupar_respaldo(nombre, cands):
    """Sin Nemotron: cada nota es un tema; el ámbito sale de palabras clave."""
    out = []
    for n in cands:
        t = f'{n["titulo"]} {n["desc"]}'.lower()
        amb = nombre if nombre != "general" else ("olavarria" if "olavarr" in t else "mar_del_plata" if re.search(r"mar del plata|pueyrredon", t) else n["ambito_def"])
        out.append({"notas": [n], "categoria": "otra", "ambito": amb})
    return out


def texto_nota(n):
    """Texto de la nota original (párrafos), para que Nemotron la reescriba. Vacío si no se puede leer."""
    try:
        pagina = get(n["url"], timeout=15, limite=900000)
        ps = [limpiar(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", pagina, re.S | re.I)]
        return " ".join(p for p in ps if len(p) > 70)[:2200]
    except Exception:
        return ""


SIN_DATOS = re.compile(r"sin informaci[oó]n|informaci[oó]n suficiente|no contiene|no se puede redactar|no es posible redactar|datos period[ií]sticos|"
                       r"no hay (suficiente )?informaci[oó]n|fuente (disponible|proporcionada|consultada|provista)|seg[uú]n la fuente|texto (disponible|proporcionado)", re.I)


def _normal(x):
    return re.sub(r"[.,\s]", "", x)


def sin_fundamento(texto_salida, fuentes_txt):
    """Años y cifras de 4+ dígitos que la nota menciona y que NO aparecen en ninguna fuente (señal de que el modelo rellenó de memoria)."""
    base = _normal(fuentes_txt)
    for anio in set(re.findall(r"\b(?:19|20)\d{2}\b", texto_salida)):
        if anio not in fuentes_txt:
            return f"año {anio}"
    for cifra in set(re.findall(r"\d[\d.,]{3,}\d", texto_salida)):
        if _normal(cifra) not in base:
            return f"cifra {cifra}"
    return ""


def aoracion(t):
    t = limpiar(t)
    return t.lower().capitalize() if t.isupper() else t


def redactar(tema):
    """Una nota propia que combina todas las fuentes del tema, sin agregar nada que las fuentes no digan."""
    notas = tema["notas"][:4]
    material = sum(len(n.get("texto") or n["desc"]) for n in notas)
    if material < 80:  # sin material no se inventa una nota
        return {"descartar": True}
    poco = material < 500
    bloques = []
    for k, n in enumerate(notas, 1):
        cuerpo = n.get("texto") or n["desc"] or "(sin texto disponible)"
        bloques.append(f'[{k}] {n["fuente"]} — {n["titulo"]}\n{cuerpo}')
    aviso = ("HAY MUY POCO TEXTO de las fuentes: escribí SOLO titulo y bajada (máximo 2 frases) y dejá parrafos como lista vacía. " if poco else "")
    prompt = ("Sos redactor de un diario argentino. Con las fuentes siguientes escribí UNA nota propia, en español rioplatense neutro y con palabras tuyas "
              "(no copies frases; parafraseá). Si alguna fuente trata de OTRO hecho distinto, ignorala. Combiná los datos de las fuentes que sí cuentan el mismo hecho para que sea lo más detallada posible; si difieren en un dato, "
              "marcalo. REGLA CLAVE: usá SOLO información que esté escrita en las fuentes. No agregues contexto, años, fechas, cifras, nombres ni declaraciones de tu memoria; "
              "si un dato no está en las fuentes, no lo escribas. Las fechas son de 2026: no menciones otros años salvo que aparezcan en las fuentes. " + aviso +
              'Respondé únicamente un objeto JSON: {"titulo":"título propio, distinto a los de las fuentes","bajada":"1-2 frases",'
              '"parrafos":["...","..."],"contraste":"diferencias entre fuentes o cadena vacía","fuentes_usadas":[1,2]}\n\n' + "\n\n".join(bloques))
    r = con_reintento(lambda: json_de(nemotron(prompt, 3500), "{"))
    modelo = getattr(_ultimo, "modelo", "")
    n0 = notas[0]
    original = {"titulo": aoracion(n0["titulo"]), "bajada": n0["desc"][:240], "parrafos": [], "contraste": ""} if n0["desc"] else {"descartar": True}
    if not r or not (r.get("parrafos") or (poco and r.get("bajada"))):
        return original
    salida = " ".join([str(r.get("titulo", "")), str(r.get("bajada", "")), " ".join(map(str, r.get("parrafos", []))), str(r.get("contraste", ""))])
    if SIN_DATOS.search(salida):
        return {"descartar": True}  # la IA avisó que no tenía datos: no se publica
    fuentes_txt = " ".join((n.get("texto") or "") + " " + n["titulo"] + " " + n["desc"] for n in tema["notas"])
    motivo = sin_fundamento(salida, fuentes_txt)
    if motivo:  # el modelo agregó datos que ninguna fuente respalda: se publica solo lo que dice la fuente
        log(f"  nota sin fundamento ({motivo}): {n0['titulo'][:60]}")
        return original
    usadas = [int(x) - 1 for x in r.get("fuentes_usadas", []) if str(x).isdigit() and 1 <= int(x) <= len(notas)]
    return {"titulo": aoracion(r.get("titulo", "")) or aoracion(n0["titulo"]), "bajada": limpiar(r.get("bajada", "")),
            "parrafos": [limpiar(p) for p in r.get("parrafos", []) if limpiar(p)], "contraste": limpiar(r.get("contraste", "")),
            "usadas": usadas or [0], "modelo": modelo}


CRITERIOS = {
    "olavarria": "ocurre en el partido de Olavarría o es de interés directo para sus vecinos (no otras ciudades)",
    "mar_del_plata": "ocurre en Mar del Plata o el partido de General Pueyrredon, o es de interés directo para sus vecinos (NO La Plata, Lobería, Necochea ni otras ciudades)",
    "caminos_rurales": "trata del estado, las obras, el mantenimiento, el financiamiento (incluida la tasa vial), los reclamos o las herramientas para reportar problemas de caminos rurales o de la red vial rural",
    "ingenieria": "trata de obras de infraestructura, ingeniería civil, hidráulica o vial, o proyectos técnicos de construcción (NO obituarios, educación general ni política)",
    "movilidad": "trata de la actualidad del transporte público de pasajeros en Argentina (colectivos, trenes o subtes): servicio, recorridos, tarifas, subsidios, licitaciones, empresas, paros, flota u obras (NO choques ni policiales, tránsito de autos, bicicletas, taxis, camiones ni aviones, ni notas históricas o de modelos antiguos o extranjeros)",
    "hidrologia": "trata del agua en Argentina o en cuencas que la afectan: ríos, crecidas, inundaciones, anegamientos, sequías, napas, acuíferos, lluvias extremas, El Niño, monitoreo, contaminación de ríos y lagunas, manejo hídrico, obras hidráulicas o ciencia del agua (NO disputas, recorridas o declaraciones de políticos, pronóstico diario ni turismo)",
}


def por_tandas(prompt, lineas, que, tam=25):
    """Manda a controlar las líneas en tandas simultáneas y junta las respuestas; una tanda que falla no arrastra a las demás."""
    def una(tanda):
        try:
            return [r for r in controlar(prompt + "\n".join(tanda)) if isinstance(r, dict) and str(r.get("i", "")).isdigit()]
        except Exception as ex:
            log(f"{que}: una tanda quedó sin control:", str(ex)[:100])
            return []
    with ThreadPoolExecutor(4) as ex:
        return [r for res in ex.map(una, [lineas[k:k + tam] for k in range(0, len(lineas), tam)]) for r in res]


def validar_secciones(temas):
    """Segunda verificación: una nota se queda en su sección solo si cumple el criterio de esa sección."""
    sujetos = [(i, t) for i, t in enumerate(temas) if t["ambito"] in CRITERIOS]
    if not sujetos:
        return temas
    prompt = ("Sos un verificador estricto. Para cada nota (formato indice|criterio de la sección|titulo|bajada) respondé si la nota CUMPLE el criterio: "
              "ok true solo si el tema principal de la nota es ese; ante la duda, false. Respondé únicamente un array JSON: [{\"i\":0,\"ok\":true}]\n\n")
    lineas = [f'{i}|{CRITERIOS[t["ambito"]]}|{t["titulo"]}|{t["bajada"][:160]}' for i, t in sujetos]
    veredicto = {int(r["i"]): bool(r.get("ok")) for r in por_tandas(prompt, lineas, "Validación de secciones")}
    quitar = {i for i, ok in veredicto.items() if not ok}
    if quitar:
        log(f"Validación: {len(quitar)} notas fuera de su sección: " + "; ".join(temas[i]["titulo"][:45] for i in sorted(quitar)))
    for i in list(quitar):  # una nota de colectivos que no va en Movilidad (p. ej. un choque) vuelve a su sección general o local
        if temas[i].get("foco"):
            temas[i]["ambito"] = temas[i]["notas"][0].get("local") or "nacional"
            quitar.discard(i)
    return [t for i, t in enumerate(temas) if i not in quitar]


def _fuentes_de(t):
    """Todo el texto con el que se escribió la nota (el mismo que recibió el redactor)."""
    notas = [t["notas"][k] for k in t.get("usadas") or [0] if k < len(t["notas"])]
    return " ".join(n["titulo"] + ". " + (n.get("texto") or n["desc"]) for n in notas)


def objecion_valida(t, dato):
    """El control tiene que citar qué dato de la nota no está en la fuente: se comprueba que la cita sea de la nota y que la fuente no lo diga."""
    propias = {w[:6] for w in claves({"titulo": t["titulo"], "desc": ""}) | set(re.findall(r"[a-z0-9]{4,}", _sin_tildes(t["bajada"])))}
    fuente = {w[:6] for w in re.findall(r"[a-z0-9]{4,}", _sin_tildes(_fuentes_de(t)))}
    cita = {w[:6] for w in re.findall(r"[a-z0-9]{4,}", _sin_tildes(str(dato)))}
    if not cita or len(cita & propias) < .7 * len(cita):
        return False
    # un nombre propio o una cifra que la fuente no trae pesa más que las palabras comunes, que pueden ser sinónimos
    texto = _sin_tildes(_fuentes_de(t))
    duros = re.findall(r"\b\d[\d.,]*\d\b", str(dato)) + re.findall(r"(?<=[a-záéíóúñ,] )[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{3,}", str(dato))
    return any(_normal(_sin_tildes(x)) not in _normal(texto) for x in duros) or len(cita & fuente) < .4 * len(cita)


def _sin_tildes(x):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", x.lower()) if unicodedata.category(c) != "Mn")


def control_editorial(temas):
    """El control revisa las notas redactadas contra el extracto de las fuentes: corrige la bajada o descarta."""
    prompt = ("Sos el editor responsable. Revisá estas notas (indice|titulo propio|bajada|texto de la fuente). Marcá SOLO las defectuosas: "
              "que afirmen un dato que la fuente no dice o contradice. El título y la bajada son propios a propósito: que estén resumidos o dichos con otras palabras NO es un defecto. Lo normal es que casi todas estén bien. "
              'Respondé únicamente un array JSON: corregir {"i":0,"bajada":"nueva"}, descartar {"i":0,"descartar":true,"dato":"palabras exactas del título o la bajada que la fuente no respalda"}; todo bien: [].\n\n')
    lineas = [(f'{i}|{t["titulo"]}|{t["bajada"]}|{_fuentes_de(t)[:2400]}').replace("\n", " ") for i, t in enumerate(temas)]
    cambios = por_tandas(prompt, lineas, "Control editorial", 12)  # tandas chicas: cada nota va con su fuente completa
    quitar = set()
    for c in cambios:
        i = int(c.get("i", -1))
        if 0 <= i < len(temas):
            if c.get("descartar"):
                if objecion_valida(temas[i], c.get("dato", "")):
                    quitar.add(i)
                else:
                    log(f"  objeción sin sustento, la nota sigue: {temas[i]['titulo'][:60]} ({str(c.get('dato', ''))[:60]})")
            elif c.get("bajada"):
                temas[i]["bajada"] = limpiar(c["bajada"])
    if len(quitar) > max(2, len(temas) // 5):  # un control que descarta de más no es confiable: solo se aplican las correcciones
        log(f"El control pidió descartar {len(quitar)} de {len(temas)}; se ignoran los descartes")
        quitar = set()
    log(f"Control: {len(cambios)} observaciones, {len(quitar)} descartadas")
    return [t for i, t in enumerate(temas) if i not in quitar]


def tendencias_x():
    """Tendencias de X en Argentina (getdaytrends.com) con una explicación basada solo en titulares recientes."""
    t = get("https://getdaytrends.com/argentina/")
    lista, vistos = [], set()
    for m in re.finditer(r'class="pos">\d+</th><td class="main"><a [^>]*href="[^"]+"[^>]*>(.*?)</a>((?:(?!class="pos").)*)', t, re.S):
        nombre = limpiar(m.group(1))
        if nombre.lower() in vistos:
            continue
        vistos.add(nombre.lower())
        v = re.search(r"([\d.,]+\s?[KMB]?)\s*tweets", m.group(2))
        lista.append({"nombre": nombre, "vol": v.group(1).strip() if v else ""})
        if len(lista) == 12:
            break

    def titulares(tr):
        q = tr["nombre"].lstrip("#")
        q = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", q)  # #QuieroLaPrimeraVuelta -> Quiero La Primera Vuelta
        url = "https://news.google.com/rss/search?hl=es-419&gl=AR&ceid=AR:es-419&q=" + urllib.parse.quote(f'"{q}" when:2d')
        try:
            r = ET.fromstring(get(url).encode("utf-8"))
            return [re.sub(r"\s+-\s+[^-]+$", "", limpiar(i.findtext("title") or "")) for i in list(r.iter("item"))[:4]]
        except Exception:
            return []

    with ThreadPoolExecutor(6) as ex:
        for tr, tit in zip(lista, ex.map(titulares, lista)):
            tr["titulares"] = tit
    lineas = "\n".join(f'{i}|{tr["nombre"]}|' + (" ; ".join(tr["titulares"]) or "(sin titulares)") for i, tr in enumerate(lista))
    prompt = ("Para cada tendencia de X en Argentina (formato indice|tendencia|titulares recientes) escribí en UNA frase corta por qué es tendencia, usando SOLO lo que dicen los titulares. "
              "Solo explicá si algún titular menciona explícitamente la tendencia (la persona, el hashtag o el tema); si no, o si no hay titulares, respondé exactamente 'Sin contexto confirmado'. No relaciones por parecido ni inventes. "
              'Respondé únicamente un array JSON: [{"i":0,"razon":"..."}]\n\n' + lineas)
    try:
        for r in json_de(nemotron(prompt, 3000)):
            lista[int(r["i"])]["razon"] = limpiar(r.get("razon", ""))
    except Exception as ex:
        log("Tendencias sin explicación:", str(ex)[:100])
    return [{"nombre": tr["nombre"], "vol": tr["vol"], "razon": tr.get("razon", "")} for tr in lista]


NOMBRES_COMUNES = {"mile", "gobi", "arge", "javi", "casa", "rosa", "pres", "naci", "asunto:"}  # primeras 4 letras; aparecen en casi todos los rumores


def chismes(nombres_x):
    """Chismes y rumores del momento sin pagar APIs: lo más buscado en Google Trends AR + tendencias de X, cruzados con titulares de medios.
    Un tema figura como confirmado solo si 2 o más medios distintos lo afirman; si no, queda como rumor/sin confirmar."""
    cand = []
    try:
        r = ET.fromstring(get("https://trends.google.com/trending/rss?geo=AR").encode("utf-8"))
        ns = "{https://trends.google.com/trending/rss}"
        for it in list(r.iter("item"))[:20]:
            notas = [{"medio": limpiar(n.findtext(ns + "news_item_source") or ""), "titulo": limpiar(n.findtext(ns + "news_item_title") or ""),
                      "url": (n.findtext(ns + "news_item_url") or "").strip()} for n in it.findall(ns + "news_item")]
            cand.append({"tema": limpiar(it.findtext("title") or ""), "origen": "Google Trends", "vol": (it.findtext(ns + "approx_traffic") or "").strip(), "notas": notas})
    except Exception as ex:
        log("Google Trends omitido:", str(ex)[:100])

    def noticias_de(nombre):
        q = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", nombre.lstrip("#"))
        url = "https://news.google.com/rss/search?hl=es-419&gl=AR&ceid=AR:es-419&q=" + urllib.parse.quote(f'"{q}" when:2d')
        try:
            out = []
            for i in list(ET.fromstring(get(url).encode("utf-8")).iter("item"))[:5]:
                t = limpiar(i.findtext("title") or "")
                medio = limpiar(i.findtext("source") or "")
                out.append({"medio": medio, "titulo": re.sub(r"\s+-\s+[^-]+$", "", t), "url": (i.findtext("link") or "").strip()})
            return out
        except Exception:
            return []

    with ThreadPoolExecutor(6) as ex:
        for nom, notas in zip(nombres_x, ex.map(noticias_de, nombres_x)):
            cand.append({"tema": nom, "origen": "X", "vol": "", "notas": notas})
    cand = [c for c in cand if c["tema"] and c["notas"]]
    if not cand:
        return []
    lineas = "\n".join(f'{i}|{c["tema"]}|' + " ; ".join(f'[{n["medio"]}] {n["titulo"]}' for n in c["notas"][:5]) for i, c in enumerate(cand))
    prompt = ("Sos editor de la sección de RUMORES de un diario argentino. Solo interesan rumores y versiones sin confirmar sobre política, gobierno, economía, empresas, justicia, "
              "medidas, cambios de gabinete, conflictos gremiales o institucionales de ARGENTINA. DESCARTÁ: farándula, espectáculos, vida de famosos, deportes y fichajes, otros países, "
              "y las noticias ya confirmadas y consumadas (un hecho ocurrido no es un rumor). Para cada tema (formato indice|tema|titulares con su medio) decidí si encaja. "
              'Respondé únicamente un array JSON con SOLO los temas que encajan: [{"i":0,"asunto":"tema de fondo en 1-3 palabras, igual para todos los que hablen de lo mismo","titulo":"título corto","resumen":"1-2 frases con lo que dicen los titulares, '
              'sin afirmar como hecho lo que es versión; usá \'se dice\', \'según\'","confirmado":false}]. confirmado=true solo si al menos dos titulares de medios distintos afirman el mismo hecho. '
              "Si dos temas son el mismo hecho, devolvé solo uno, y no más de 2 sobre el mismo asunto. Usá SOLO los titulares; no inventes datos, nombres ni cifras. Si ninguno encaja, respondé [].\n\n" + lineas)
    salida, vistos, por_asunto = [], set(), collections.Counter()
    propios = {w[:4].lower() for c in cand for t in [c["tema"]] + [n["titulo"] for n in c["notas"]] for w in re.findall(r"(?<=[a-záéíóúñ,] )[A-ZÁÉÍÓÚÑ][\wáéíóúñ]{3,}", t)} - NOMBRES_COMUNES
    try:
        for r in json_de(nemotron(prompt, 4000)):
            i = int(r["i"])
            c = cand[i]
            if i in vistos or not limpiar(r.get("resumen", "")):
                continue
            nombres = {w[:4].lower() for w in re.findall(r"\w{4,}", limpiar(r.get("titulo", "")) + " " + c["tema"])} & propios  # "Cuba", "cubanos" y "cubana" cuentan como lo mismo
            nombres.add("asunto:" + str(r.get("asunto", "")).strip().lower())
            if any(por_asunto[x] >= 2 for x in nombres):  # como máximo 2 rumores por asunto o protagonista
                continue
            por_asunto.update(nombres)
            vistos.add(i)
            medios = {n["medio"] for n in c["notas"] if n["medio"]}
            ok = bool(r.get("confirmado")) and len(medios) >= 2
            salida.append({"titulo": limpiar(r.get("titulo", "")) or c["tema"], "resumen": limpiar(r["resumen"]), "estado": "Confirmado" if ok else "Sin confirmar",
                           "origen": c["origen"], "vol": c["vol"], "medios": [{"medio": n["medio"], "url": n["url"]} for n in c["notas"][:4] if n["url"]]})
    except Exception as ex:
        log("Chismes omitidos:", str(ex)[:100])
        return []
    return salida[:12]


ARCHIVO = os.path.join(BASE, "cache", "archivo.json")
VIDA_H = 24  # cada nota queda en la página 24 horas desde que se cargó


def unificar_repetidas(noticias):
    """Junta las notas que cuentan el mismo hecho aunque vengan de corridas o secciones distintas. Queda la mejor redactada, con las fuentes de todas."""
    lineas = "\n".join(f'{i}|{n["titulo"]}|{n["resumen"][:160]}' for i, n in enumerate(noticias))
    prompt = ("Sos editor de un diario. Recibís las notas de la página (formato indice|titulo|resumen). Encontrá las REPETIDAS: las que informan el MISMO hecho concreto y dejarían "
              "al lector con la sensación de leer dos veces lo mismo. NO juntes notas que solo comparten tema, protagonista o contexto: el hecho principal, la reacción de una persona, "
              "el efecto en los mercados y el análisis de un experto son notas distintas. Ante la duda, no las juntes. "
              "Respondé únicamente un array JSON con los grupos de 2 o más índices: [[0,7],[3,9,12]]. Si no hay repetidas: [].\n\n" + lineas)
    try:
        grupos = json_de(nemotron(prompt, 3000))
    except Exception as ex:
        log("Unificación de repetidas omitida:", str(ex)[:100])
        return noticias
    K = [claves({"titulo": n["titulo"], "desc": n["resumen"]}) for n in noticias]
    pares = {(min(a, b), max(a, b)) for g in grupos if isinstance(g, list) for ids in [[int(x) for x in g if str(x).isdigit() and int(x) < len(noticias)][:12]] for a in ids for b in ids if a != b}
    pares |= {(a, b) for a in range(len(K)) for b in range(a + 1, len(K)) if len(K[a] & K[b]) >= 5}  # muy parecidas aunque el modelo no las haya visto
    pares = sorted(p for p in pares if len(K[p[0]] & K[p[1]]) >= 2)[:150]
    if not pares:
        return noticias
    # Segunda pasada, par por par: la primera tiende a juntar de más (p. ej. fallecimientos de personas distintas)
    ficha = lambda n: f'«{n["titulo"]}. {(n["resumen"] + " " + " ".join(n["parrafos"]))[:330]}»'
    def verificar(tanda):
        prompt = ("Verificador estricto. Para cada par de notas decidí si informan EXACTAMENTE el mismo suceso: mismos protagonistas, mismo lugar y mismo hecho. "
                  "Son DISTINTAS si hablan de personas distintas (dos fallecimientos, dos accidentes), si una cuenta el hecho y la otra la reacción de alguien, sus efectos o un análisis. "
                  'Ante la duda, false. Respondé únicamente un array JSON: [{"p":0,"mismo":true}]\n\n'
                  + "\n".join(f"{k}| A: {ficha(noticias[a])} | B: {ficha(noticias[b])}" for k, (a, b) in enumerate(tanda)))
        r = con_reintento(lambda: json_de(nemotron(prompt, 3000))) or []
        return [tanda[int(x["p"])] for x in r if isinstance(x, dict) and x.get("mismo") is True and str(x.get("p")).isdigit() and int(x["p"]) < len(tanda)]
    with ThreadPoolExecutor(4) as ex:
        iguales = {p for r in ex.map(verificar, [pares[k:k + 15] for k in range(0, len(pares), 15)]) for p in r}
    orden = sorted(range(len(noticias)), key=lambda i: (bool(noticias[i]["parrafos"]), noticias[i]["pop"], noticias[i].get("cargada", "")), reverse=True)
    fuera = set()
    for mejor in orden:  # cada repetida se suma a la mejor nota con la que fue verificada; sin encadenar parecidos
        if mejor in fuera:
            continue
        n = noticias[mejor]
        for i in orden:
            if i == mejor or i in fuera or (min(i, mejor), max(i, mejor)) not in iguales:
                continue
            fuera.add(i)
            log(f"  repetida: {noticias[i]['titulo'][:70]} -> {n['titulo'][:70]}")
            vistas = {f["url"] for f in n["fuentes"]}
            n["fuentes"] += [f for f in noticias[i]["fuentes"] if f["url"] not in vistas]
            n["prioridad"] = max(n.get("prioridad", 0), noticias[i].get("prioridad", 0))
            if n["ambito"] == "nacional":  # la sección más específica gana
                n["ambito"] = noticias[i]["ambito"]
            medios = sorted({f["medio"] for f in n["fuentes"]})
            n["medio"], n["pop"] = ", ".join(medios), len(medios)
    log(f"repetidas unificadas: {len(fuera)}")
    return [n for i, n in enumerate(noticias) if i not in fuera]


def fusionar_24h(nuevas, unificar=True):
    """Las notas de corridas anteriores siguen publicadas hasta cumplir VIDA_H horas. Si una nota nueva cuenta la misma historia (comparten alguna fuente), reemplaza a la vieja."""
    ahora = datetime.datetime.now(datetime.timezone.utc)
    for n in nuevas:
        n["cargada"] = ahora.isoformat()
    try:
        previas = json.load(open(ARCHIVO, encoding="utf-8"))
    except Exception:
        previas = []
    urls_nuevas = {n["url"] for n in nuevas} | {f["url"] for n in nuevas for f in n["fuentes"]}
    conservadas = []
    for p in previas:
        try:
            edad = ahora - datetime.datetime.fromisoformat(p["cargada"])
        except Exception:
            continue
        if edad >= datetime.timedelta(hours=VIDA_H) or ({p["url"]} | {f["url"] for f in p.get("fuentes", [])}) & urls_nuevas:
            continue
        conservadas.append(p)
    salida = []
    for amb in AMBITOS:  # las nuevas siempre entran; las viejas completan hasta el doble del cupo de la sección
        nuevas_amb = [n for n in nuevas if n["ambito"] == amb]
        viejas = sorted((p for p in conservadas if p["ambito"] == amb), key=lambda p: (p.get("prioridad", 0), p["pop"], p["cargada"]), reverse=True)
        salida += nuevas_amb + viejas[: max(0, CUPO[amb] * 2 - len(nuevas_amb))]
    log(f"notas: {len(nuevas)} nuevas + {len(salida) - len(nuevas)} de corridas anteriores (últimas {VIDA_H} h)")
    if unificar:
        salida = unificar_repetidas(salida)
    os.makedirs(os.path.dirname(ARCHIVO), exist_ok=True)
    json.dump(salida, open(ARCHIVO, "w", encoding="utf-8"), ensure_ascii=False)
    return salida


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-nemotron", action="store_true")
    ap.add_argument("--sin-control", "--sin-haiku", dest="sin_haiku", action="store_true")
    a = ap.parse_args()
    buckets, perfil = recolectar()
    if not any(buckets.values()):
        sys.exit("No se pudo recolectar ninguna nota; no se publica nada.")

    if not a.sin_nemotron:
        sondear_modelos()

    # 2-3: agrupar por tema y ordenar por popularidad
    def agr(item):
        nombre, cands = item
        if not cands:
            return []
        if a.sin_nemotron:
            return agrupar_respaldo(nombre, cands)
        r = con_reintento(lambda: agrupar(nombre, cands))
        return r or agrupar_respaldo(nombre, cands)

    with ThreadPoolExecutor(4) as ex:
        temas = [t for r in ex.map(agr, buckets.items()) for t in r]
    log("grupos por ámbito:", dict(collections.Counter(t["ambito"] for t in temas)))
    for t in temas:
        t["medios"] = sorted({n["fuente"] for n in t["notas"]})
        t["pop"] = len(t["medios"])
        t["score"] = max(n["puntaje"] for n in t["notas"]) + perfil.get("categorias", {}).get(t["categoria"], 0) + perfil.get("ambitos", {}).get(t["ambito"], 0)
    for t in temas:
        t["foco"] = any(es_foco(t["ambito"], n) for n in t["notas"])
        t["salado"] = max(nivel_salado(n) for n in t["notas"]) if t["ambito"] == "hidrologia" else 0
    # las de foco que entran en Movilidad o Hidrología se quedan ahí: no se repiten en las secciones generales ni locales
    foco = [t for amb in ("movilidad", "hidrologia") for t in sorted((t for t in temas if t["foco"] and t["ambito"] == amb), key=lambda t: (-t["salado"], -t["pop"], -t["score"]))[: CUPO[amb]]]
    usadas = {n["url"] for t in foco for n in t["notas"]}
    for t in sorted(temas, key=lambda t: t["ambito"] in TEMAS):  # después las generales y locales, y al final las temáticas
        if any(t is f for f in foco):
            continue
        if t["ambito"] not in TEMAS:
            t["notas"] = [n for n in t["notas"] if n["url"] not in usadas]
        if t["ambito"] in TEMAS:
            t["notas"] = [n for n in t["notas"] if n["url"] not in usadas]
        elif t["pop"] >= 1:
            usadas.update(n["url"] for n in t["notas"])
    temas = [t for t in temas if t["notas"]]
    elegidos = []
    for amb in AMBITOS:
        propios = sorted((t for t in temas if t["ambito"] == amb), key=lambda t: (-t["salado"], not t["foco"], -t["pop"], -t["score"]))
        elegidos += propios[: CUPO[amb]]
    log(f"temas: {len(temas)} agrupados, {len(elegidos)} elegidos; con 2+ medios: {sum(t['pop'] > 1 for t in elegidos)}")

    # 4: texto de las fuentes y redacción propia
    pend = [n for t in elegidos for n in t["notas"][:4]]
    with ThreadPoolExecutor(12) as ex:
        for n, tx in zip(pend, ex.map(texto_nota, pend)):
            n["texto"] = tx
    if a.sin_nemotron:
        for t in elegidos:
            n = t["notas"][0]
            t.update({"titulo": n["titulo"], "bajada": (n["desc"] or n["titulo"])[:240], "parrafos": [], "contraste": ""})
    else:
        with ThreadPoolExecutor(6) as ex:
            for t, r in zip(elegidos, ex.map(redactar, elegidos)):
                t.update(r)
                if r.get("descartar"):
                    continue
                if r.get("usadas"):  # solo quedan las fuentes que cuentan el mismo hecho
                    t["notas"] = [t["notas"][i] for i in r["usadas"] if i < len(t["notas"])] or t["notas"][:1]
                    t["medios"] = sorted({n["fuente"] for n in t["notas"]})
                    t["pop"] = len(t["medios"])
    elegidos = [t for t in elegidos if not t.get("descartar")]
    propias = sum(1 for t in elegidos if t.get("usadas"))  # "usadas" solo existe si el modelo escribió la nota
    log(f"notas: {len(elegidos)}; redactadas por el modelo: {propias} ({disponibles[0]})")
    if elegidos and not propias and not a.sin_nemotron:  # antes se publicaban los textos originales y la corrida figuraba como exitosa
        if os.environ.get("GITHUB_ACTIONS"):
            print("::error title=Dossier sin redacción::El modelo no redactó ninguna nota (revisar NVIDIA_API_KEY y los modelos). No se publica.")
        sys.exit("El modelo no redactó ninguna nota; no se publica.")
    elegidos = validar_secciones(elegidos)
    if not a.sin_haiku:
        elegidos = control_editorial(elegidos)

    # 6: salida
    noticias = []
    for t in elegidos:
        notas = t["notas"]
        principal = notas[0]
        noticias.append({"titulo": t["titulo"], "resumen": t["bajada"], "parrafos": t["parrafos"], "contraste": t["contraste"],
                         "url": principal["url"], "categoria": t["categoria"], "ambito": t["ambito"], "medio": ", ".join(t["medios"]),
                         "pop": t["pop"], "prioridad": t.get("salado", 0), "fecha": max(n["fecha"] for n in notas).isoformat(), "fuentes": [{"medio": n["fuente"], "url": n["url"]} for n in notas]})
    noticias = fusionar_24h(noticias, unificar=not a.sin_nemotron)
    textos = {}
    for t in elegidos:
        n0 = t["notas"][0]
        textos[n0["url"]] = " || ".join((n.get("texto") or n["desc"])[:500] for n in t["notas"][:3])
    for p in glob.glob(os.path.join(BASE, "datos", "*.json")):
        os.remove(p)
    os.makedirs(os.path.join(BASE, "datos"), exist_ok=True)
    json.dump(textos, open(os.path.join(BASE, "datos", "fuentes.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({k: v for k, v in ESTADO.items() if not k.startswith(("Tema", "Local"))}, open(os.path.join(BASE, "datos", "estado.json"), "w", encoding="utf-8"), ensure_ascii=False)
    tx = []
    try:
        tx = tendencias_x()
        json.dump(tx, open(os.path.join(BASE, "datos", "tendencias.json"), "w", encoding="utf-8"), ensure_ascii=False)
    except Exception as ex:
        log("Tendencias de X omitidas:", str(ex)[:100])
    try:
        json.dump(chismes([t["nombre"] for t in tx]), open(os.path.join(BASE, "datos", "chismes.json"), "w", encoding="utf-8"), ensure_ascii=False)
    except Exception as ex:
        log("Chismes omitidos:", str(ex)[:100])
    json.dump({"redaccion": dict(collections.Counter(t["modelo"] for t in elegidos if t.get("usadas") and t.get("modelo"))), "control": dict(CONTROLES), "participaron": dict(PARTICIPARON)},
              open(os.path.join(BASE, "datos", "modelos.json"), "w", encoding="utf-8"))
    json.dump({"fuente": "Diario", "fecha": datetime.date.today().isoformat(), "noticias": noticias},
              open(os.path.join(BASE, "datos", "diario.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    r = subprocess.run([sys.executable, os.path.join(BASE, "generar.py")], capture_output=True, text=True, encoding="utf-8")
    print(r.stdout.strip(), r.stderr.strip()[-300:])
    if r.returncode:
        sys.exit("generar.py falló")
    if os.environ.get("DIARIO_REPO") or os.environ.get("GITHUB_ACTIONS"):  # publicación en GitHub Pages sin servidores propios
        p = subprocess.run([sys.executable, os.path.join(BASE, "publicar_github.py")], capture_output=True, text=True, encoding="utf-8")
        print((p.stdout or p.stderr).strip()[-300:])


if __name__ == "__main__":
    main()
