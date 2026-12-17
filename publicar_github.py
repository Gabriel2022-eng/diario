#!/usr/bin/env python3
"""Cifra index.html con una contraseña y lo publica en un repositorio de GitHub Pages (gratis).

El repositorio es público pero el contenido va cifrado (AES-256-GCM, clave derivada con PBKDF2): sin la contraseña
la página solo muestra un cuadro de ingreso.

Variables de entorno de usuario:
  DIARIO_CLAVE   contraseña para abrir el diario (obligatoria)
  DIARIO_REPO    URL del repositorio, p. ej. https://github.com/usuario/diario.git (obligatoria para publicar)
Uso: python publicar_github.py [--solo-cifrar]   (con --solo-cifrar deja docs/index.html local y no hace push)
"""
import base64, os, shutil, subprocess, sys
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

BASE = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.join(BASE, "pages_repo")
ITER = 300_000

PLANTILLA = """<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>Dossier</title>
<style>body{font:16px system-ui,sans-serif;background:#eef3f6;color:#16222c;display:grid;place-items:center;min-height:100vh;margin:0}
form{background:#fff;padding:28px;border-radius:16px;box-shadow:0 6px 24px rgba(0,0,0,.1);display:grid;gap:12px;width:min(320px,90vw)}
input,button{font:inherit;padding:10px 12px;border-radius:10px;border:1px solid #cdd8e0}button{background:#0a7ea4;color:#fff;border:0;cursor:pointer}
#e{color:#b3261e;min-height:1.2em;font-size:14px}</style></head><body>
<form id="f"><b>Dossier</b><input id="p" type="password" placeholder="Contraseña" autocomplete="current-password" autofocus>
<button>Abrir</button><span id="e"></span></form>
<script>
var D=%s;
function b(s){return Uint8Array.from(atob(s),function(c){return c.charCodeAt(0)})}
async function abrir(pw){
var k=await crypto.subtle.importKey('raw',new TextEncoder().encode(pw),'PBKDF2',false,['deriveKey']);
var key=await crypto.subtle.deriveKey({name:'PBKDF2',salt:b(D.s),iterations:D.i,hash:'SHA-256'},k,{name:'AES-GCM',length:256},false,['decrypt']);
var t=await crypto.subtle.decrypt({name:'AES-GCM',iv:b(D.n)},key,b(D.c));
return new TextDecoder().decode(t)}
async function ir(pw,silencioso){try{var h=await abrir(pw);try{localStorage.setItem('dk',pw)}catch(x){}document.open();document.write(h);document.close()}
catch(x){if(!silencioso)document.getElementById('e').textContent='Contraseña incorrecta'}}
document.getElementById('f').addEventListener('submit',function(ev){ev.preventDefault();ir(document.getElementById('p').value,false)});
try{var g=localStorage.getItem('dk');if(g)ir(g,true)}catch(x){}
</script></body></html>"""


def cifrar(html_bytes, clave):
    sal, iv = os.urandom(16), os.urandom(12)
    k = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sal, iterations=ITER).derive(clave.encode("utf-8"))
    c = AESGCM(k).encrypt(iv, html_bytes, None)
    e = lambda b: base64.b64encode(b).decode()
    return '{"s":"%s","n":"%s","i":%d,"c":"%s"}' % (e(sal), e(iv), ITER, e(c))


def git(*args, check=True):
    r = subprocess.run(["git", "-C", REPO_DIR, *args], capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode:
        sys.exit(f"git {' '.join(args)}: {(r.stderr or r.stdout).strip()[:300]}")
    return r


def main():
    clave = os.environ.get("DIARIO_CLAVE")
    if not clave:
        sys.exit("Falta la variable de entorno DIARIO_CLAVE")
    html = open(os.path.join(BASE, "index.html"), "rb").read()
    pagina = PLANTILLA % cifrar(html, clave)
    if "--solo-cifrar" in sys.argv:
        open(os.path.join(BASE, "docs_prueba.html"), "w", encoding="utf-8").write(pagina)
        print("escrito docs_prueba.html")
        return
    if os.environ.get("GITHUB_ACTIONS"):
        os.makedirs(os.path.join(BASE, "docs"), exist_ok=True)
        open(os.path.join(BASE, "docs", "index.html"), "w", encoding="utf-8").write(pagina)
        print("docs/index.html listo para desplegar")
        return
    repo = os.environ.get("DIARIO_REPO")
    if not repo:
        sys.exit("Falta la variable de entorno DIARIO_REPO")
    if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
        r = subprocess.run(["git", "clone", repo, REPO_DIR], capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            sys.exit("git clone: " + (r.stderr or r.stdout).strip()[:300])
    else:
        git("pull", "--rebase", "--quiet", check=False)
    os.makedirs(os.path.join(REPO_DIR, "docs"), exist_ok=True)
    open(os.path.join(REPO_DIR, "docs", "index.html"), "w", encoding="utf-8").write(pagina)
    git("add", "docs/index.html")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print("sin cambios")
        return
    git("-c", "user.name=diario", "-c", "user.email=diario@localhost", "commit", "-m", "Actualiza diario", "--quiet")
    git("push", "--quiet")
    print("publicado en GitHub Pages")


if __name__ == "__main__":
    main()
