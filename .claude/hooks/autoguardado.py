"""Disparador Stop de Claude Code: al acabar cada turno, todo lo trabajado queda subido y fusionado en main.

Norma (Almudena, 30/11/2026; MANUAL.md 0.6, «Todo a la nube al terminar cada acción»): un encargo o un chat,
terminado, pendiente o parado, deja su trabajo fusionado en main en ese momento; nunca espera a que avance.

Qué hace, en este repositorio y en los repositorios hermanos que haya al lado (lanzamientos-ia, holding-sistema…):
1. Si hay cambios sin guardar: commit «Autoguardado» (se dejan fuera archivos de más de 25 MB y los que parecen claves).
2. Trae origin/main y lo fusiona en la rama de trabajo; sube la rama y la fusiona en main (push HEAD:main).
3. Si algo no se puede hacer solo (conflicto, push rechazado), bloquea el final del turno con el motivo,
   para que Claude lo arregle en ese mismo turno. Si no hay nada que guardar, no dice nada y no gasta tokens.

Se apaga con la variable AUTOGUARDADO=0 (solo para pruebas). Prueba: python Automatizacion/hooks/prueba_autoguardado.py
"""
import json
import os
import re
import subprocess
import sys
import time

HERMANOS = ("almudena-gazquez-sistema", "lanzamientos-ia", "holding-sistema", "trading-sistema", "Alojamiento-Web-Publico")
MAXIMO_MB = 25
CLAVES = re.compile(r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|.*credential.*|.*secret.*|settings\.local\.json|id_rsa.*|.*\.pfx)$", re.I)
AUTOR = ["-c", "user.name=Claude", "-c", "user.email=noreply@anthropic.com"]


def git(repo, *args, timeout=60):
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def tiene_autor(repo):
    return git(repo, "config", "user.email")[0] == 0


def subir(repo, *args):
    """git push con 3 reintentos ante fallos de red."""
    salida = ""
    for espera in (0, 2, 4):
        time.sleep(espera)
        codigo, salida = git(repo, "push", *args, timeout=90)
        if codigo == 0:
            return True, salida
        if "rejected" in salida or "non-fast-forward" in salida or "denied" in salida.lower():
            break
    return False, salida


def guardar(repo):
    """Devuelve una lista de problemas (vacía si todo quedó en main o no había nada)."""
    problemas, nombre = [], os.path.basename(repo)
    codigo, rama = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if codigo or rama == "HEAD":
        return []  # sin rama (detached): no se toca
    if os.path.exists(os.path.join(git(repo, "rev-parse", "--git-dir")[1], "MERGE_HEAD")):
        return [f"{nombre}: hay una fusión a medias; termínala y sube a main."]

    # 1. Commit de lo que haya sin guardar.
    if git(repo, "status", "--porcelain")[1]:
        git(repo, "add", "-A")
        fuera = []
        for ruta in git(repo, "diff", "--cached", "--name-only", "--diff-filter=AM")[1].splitlines():
            completa = os.path.join(repo, ruta)
            grande = os.path.isfile(completa) and os.path.getsize(completa) > MAXIMO_MB * 1024 * 1024
            if grande or CLAVES.search(ruta):
                git(repo, "reset", "-q", "HEAD", "--", ruta)
                fuera.append(ruta)
        if fuera:
            problemas.append(f"{nombre}: no subidos por tamaño o por parecer claves (van a Drive o a Bitwarden, o al .gitignore): {', '.join(fuera)}")
        if git(repo, "diff", "--cached", "--quiet")[0]:
            extra = [] if tiene_autor(repo) else AUTOR
            git(repo, *extra, "commit", "-q", "-m",
                f"Autoguardado: trabajo en curso de la sesión, subido y fusionado al acabar el turno ({time.strftime('%d/%m/%Y %H:%M')})\n\n"
                "Norma de Almudena del 30/11/2026: nada trabajado espera a que el encargo avance (MANUAL.md 0.6).")

    # 2. Traer main y ver si hay algo que fusionar.
    # Reintenta si otro git (el disparador de usuario y el del repositorio corren a la vez) tiene el ref bloqueado.
    for espera in (0, 3, 6):
        time.sleep(espera)
        codigo, salida = git(repo, "fetch", "-q", "origin", "main", timeout=90)
        if not codigo or "lock" not in salida:
            break
    if codigo:
        return problemas + [f"{nombre}: no se pudo traer main ({salida[-200:]})."]
    if git(repo, "rev-list", "--count", "origin/main..HEAD")[1] == "0":
        return problemas  # nada propio que no esté ya en main
    extra = [] if tiene_autor(repo) else AUTOR
    codigo, salida = git(repo, *extra, "merge", "-q", "--no-edit", "origin/main")
    if codigo:
        git(repo, "merge", "--abort")
        return problemas + [f"{nombre}: conflicto al fusionar main en «{rama}»; resuélvelo y sube a main ({salida[-300:]})."]

    # 3. Subir la rama y fusionarla en main.
    fallos = []
    if rama != "main":
        ok, salida = subir(repo, "-u", "origin", rama)
        if not ok:
            fallos.append(f"{nombre}: no se pudo subir la rama «{rama}» ({salida[-200:]}).")
    ok, salida = subir(repo, "origin", "HEAD:main")
    if not ok:
        fallos.append(f"{nombre}: la rama «{rama}» no se pudo fusionar en main ({salida[-300:]}); hazlo antes de acabar.")
    if fallos:  # si el otro disparador subió este mismo commit a la vez, el push se rechaza pero ya está en main
        git(repo, "fetch", "-q", "origin", "main", timeout=90)
        if git(repo, "merge-base", "--is-ancestor", "HEAD", "origin/main")[0]:
            problemas += fallos
    return problemas


def repositorios():
    base = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    codigo, raiz = git(base, "rev-parse", "--show-toplevel") if os.path.isdir(base) else (1, "")
    if codigo:  # chat sin carpeta de proyecto: el repositorio donde vive este script
        codigo, raiz = git(os.path.dirname(os.path.abspath(__file__)), "rev-parse", "--show-toplevel")
    if codigo:
        return []
    lista = []
    for ruta in [raiz] + [os.path.join(os.path.dirname(raiz), h) for h in HERMANOS]:
        ruta = os.path.realpath(ruta)
        if ruta not in lista and os.path.exists(os.path.join(ruta, ".git")):
            lista.append(ruta)
    return lista


def main():
    if os.environ.get("AUTOGUARDADO") == "0":
        return
    try:
        entrada = json.load(sys.stdin)
    except Exception:
        entrada = {}
    problemas = []
    for repo in repositorios():
        try:
            problemas += guardar(repo)
        except Exception as error:  # nunca rompe el turno por un fallo propio
            problemas.append(f"{os.path.basename(repo)}: el autoguardado falló ({error}).")
    if problemas and not entrada.get("stop_hook_active"):
        print(json.dumps({"decision": "block", "reason":
            "Autoguardado (norma del 30/11/2026: todo lo trabajado, fusionado en main al acabar cada turno, "
            "también si el encargo queda pendiente o parado). Arregla esto antes de acabar: " + " | ".join(problemas)},
            ensure_ascii=False))


if __name__ == "__main__":
    main()
