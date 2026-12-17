#!/usr/bin/env python3
"""Auditoría diaria con Haiku (11:00, hora de Argentina). Solo lee y reporta: no modifica ni retira notas.

Compara cada nota redactada con el texto de sus fuentes y lista las que afirman datos que las fuentes no respaldan,
copian textual o mezclan hechos distintos. El informe va al resumen de la ejecución en GitHub Actions.
Requiere el CLI `claude` y la variable CLAUDE_CODE_OAUTH_TOKEN (se genera con `claude setup-token`).
"""
import json, os, re, shutil, subprocess, sys, tempfile

BASE = os.path.dirname(os.path.abspath(__file__))


def main():
    exe = shutil.which("claude")
    if not exe or not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        print("Auditoría omitida: falta el CLI de Claude o CLAUDE_CODE_OAUTH_TOKEN")
        return
    notas = json.load(open(os.path.join(BASE, "datos", "diario.json"), encoding="utf-8"))["noticias"]
    try:
        fuentes = json.load(open(os.path.join(BASE, "datos", "fuentes.json"), encoding="utf-8"))
    except Exception:
        fuentes = {}
    bloques = []
    for i, n in enumerate(notas):
        cuerpo = " ".join(n.get("parrafos") or [n.get("resumen", "")])[:900]
        bloques.append(f'#{i} | {n["titulo"]}\nNOTA: {cuerpo}\nFUENTES: {fuentes.get(n["url"], "(sin texto de la fuente)")[:900]}')
    prompt = ("Sos auditor de un diario. Para cada nota (NOTA) compará con el texto de sus fuentes (FUENTES). Señalá SOLO las que: "
              "(a) afirman cifras, nombres o declaraciones que no aparecen en las fuentes, (b) copian frases textuales largas, o "
              "(c) mezclan hechos distintos. Si las fuentes no tienen texto, no lo uses como prueba de error. "
              'Respondé únicamente un array JSON: [{"i":0,"problema":"...","gravedad":"alta|media|baja"}] o [] si todo está bien.\n\n'
              + "\n\n".join(bloques))
    env = dict(os.environ)
    r = subprocess.run([exe, "-p", "--model", "haiku"], input=prompt, capture_output=True, text=True, encoding="utf-8",
                       timeout=600, env=env, cwd=tempfile.gettempdir())
    if r.returncode:
        print("Auditoría fallida:", (r.stderr or r.stdout)[:300])
        return
    m = re.search(r"\[.*\]", r.stdout, re.S)
    hallazgos = json.loads(m.group(0)) if m else []
    lineas = [f"## Auditoría de Haiku: {len(notas)} notas revisadas, {len(hallazgos)} observaciones", ""]
    for h in hallazgos:
        try:
            n = notas[int(h["i"])]
            lineas.append(f'- **[{h.get("gravedad", "?")}]** {n["titulo"]}: {h.get("problema", "")}')
        except Exception:
            continue
    if not hallazgos:
        lineas.append("Sin observaciones.")
    texto = "\n".join(lineas)
    print(texto)
    resumen = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen:
        open(resumen, "a", encoding="utf-8").write(texto + "\n")


if __name__ == "__main__":
    main()
