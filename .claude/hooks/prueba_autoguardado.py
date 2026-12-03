"""Prueba de autoguardado.py con repositorios de juguete (no toca nada real). Uso: python Automatizacion/hooks/prueba_autoguardado.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "autoguardado.py")


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False).stdout.strip()


def git(cwd, *args):
    return sh(cwd, "git", "-c", "user.name=t", "-c", "user.email=t@t", *args)


def lanzar(proyecto, script=SCRIPT):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=proyecto)
    r = subprocess.run([sys.executable, script], input="{}", capture_output=True, text=True, env=env)
    return r.stdout.strip()


def montar(base):
    remoto = os.path.join(base, "remoto.git")
    sh(base, "git", "init", "-q", "--bare", "-b", "main", remoto)
    local = os.path.join(base, "almudena-gazquez-sistema")
    sh(base, "git", "clone", "-q", remoto, local)
    git(local, "checkout", "-q", "-b", "main")
    open(os.path.join(local, "a.md"), "w").write("uno\n")
    git(local, "add", "."); git(local, "commit", "-q", "-m", "inicio"); git(local, "push", "-q", "-u", "origin", "main")
    git(local, "checkout", "-q", "-b", "claude/prueba")
    return remoto, local


def main():
    fallos = []
    with tempfile.TemporaryDirectory() as base:
        remoto, local = montar(base)
        # 1. Nada que guardar: silencio.
        if lanzar(local):
            fallos.append("1: habla sin nada que guardar")
        # 2. Trabajo a medias en la rama: commit, rama subida y fusionada en main.
        open(os.path.join(local, "b.md"), "w").write("a medias\n")
        open(os.path.join(local, ".env"), "w").write("CLAVE=x\n")  # no está ignorado aquí: debe quedar fuera
        salida = lanzar(local)
        en_main = sh(base, "git", "--git-dir", remoto, "show", "main:b.md")
        if en_main != "a medias":
            fallos.append(f"2: b.md no llegó a main ({en_main!r})")
        if ".env" in sh(base, "git", "--git-dir", remoto, "ls-tree", "-r", "--name-only", "main"):
            fallos.append("2: subió .env")
        if ".env" not in salida:
            fallos.append("2: no avisó del .env dejado fuera")
        os.remove(os.path.join(local, ".env"))
        # 3. Otra sesión cambia main; el turno siguiente lo fusiona sin perder nada.
        otro = os.path.join(base, "otro")
        sh(base, "git", "clone", "-q", remoto, otro)
        open(os.path.join(otro, "c.md"), "w").write("de otra sesión\n")
        git(otro, "add", "."); git(otro, "commit", "-q", "-m", "otra"); git(otro, "push", "-q", "origin", "main")
        open(os.path.join(local, "d.md"), "w").write("más trabajo\n")
        lanzar(local)
        arbol = sh(base, "git", "--git-dir", remoto, "ls-tree", "-r", "--name-only", "main").split()
        if not {"b.md", "c.md", "d.md"} <= set(arbol):
            fallos.append(f"3: main no tiene los tres archivos ({arbol})")
        # 4. Conflicto: avisa con bloqueo y no deja la fusión a medias.
        open(os.path.join(otro, "a.md"), "w").write("versión otra\n")
        git(otro, "pull", "-q", "--no-rebase", "origin", "main"); git(otro, "commit", "-qam", "x"); git(otro, "push", "-q", "origin", "main")
        open(os.path.join(local, "a.md"), "w").write("versión local\n")
        salida = lanzar(local)
        if '"block"' not in salida or "conflicto" not in salida:
            fallos.append(f"4: no bloqueó el conflicto ({salida[:200]})")
        if os.path.exists(os.path.join(local, ".git", "MERGE_HEAD")):
            fallos.append("4: dejó la fusión a medias")
    with tempfile.TemporaryDirectory() as base:
        # 5. Chat sin carpeta de proyecto (la carpeta no es un repositorio): guarda el repositorio donde vive el script.
        remoto, local = montar(base)
        copia = shutil.copy(SCRIPT, local)
        lanzar(base, copia)
        if "autoguardado.py" not in sh(base, "git", "--git-dir", remoto, "ls-tree", "-r", "--name-only", "main"):
            fallos.append("5: sin carpeta de proyecto no guardó nada")
    with tempfile.TemporaryDirectory() as base:
        # 6. Otro disparador sube el mismo commit a la vez: el push propio se rechaza, pero ya está en main y no avisa.
        remoto, local = montar(base)
        git(local, "checkout", "-q", "main")
        gancho = os.path.join(local, ".git", "hooks", "pre-push")
        open(gancho, "w", newline="\n").write("#!/bin/sh\ngit push -q --no-verify origin HEAD:main\n")
        os.chmod(gancho, 0o755)
        open(os.path.join(local, "e.md"), "w").write("a la vez\n")
        salida = lanzar(local)
        if salida or "e.md" not in sh(base, "git", "--git-dir", remoto, "ls-tree", "-r", "--name-only", "main"):
            fallos.append(f"6: dos a la vez ({salida[:300]})")
    print("OK" if not fallos else "FALLOS:\n" + "\n".join(fallos))
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
