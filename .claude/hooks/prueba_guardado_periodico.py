"""Prueba de guardado_periodico.py con repositorios de juguete (no toca nada real).
Uso: python Automatizacion/hooks/prueba_guardado_periodico.py"""
import json
import os
import subprocess
import sys
import tempfile
import uuid

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "guardado_periodico.py")


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False).stdout.strip()


def git(cwd, *args):
    return sh(cwd, "git", "-c", "user.name=t", "-c", "user.email=t@t", *args)


def lanzar(proyecto, sesion, cada):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=proyecto, GUARDADO_CADA=str(cada))
    r = subprocess.run([sys.executable, SCRIPT], input=json.dumps({"session_id": sesion}),
                       capture_output=True, text=True, env=env)
    return r.stdout.strip()


def main():
    fallos, sesion = [], "prueba-" + uuid.uuid4().hex[:8]
    with tempfile.TemporaryDirectory() as base:
        remoto = os.path.join(base, "remoto.git")
        sh(base, "git", "init", "-q", "--bare", "-b", "main", remoto)
        local = os.path.join(base, "almudena-gazquez-sistema")
        sh(base, "git", "clone", "-q", remoto, local)
        git(local, "checkout", "-q", "-b", "main")
        open(os.path.join(local, "a.md"), "w").write("uno\n")
        git(local, "add", "."); git(local, "commit", "-q", "-m", "inicio"); git(local, "push", "-q", "-u", "origin", "main")
        git(local, "checkout", "-q", "-b", "claude/prueba")
        git(local, "config", "user.name", "t"); git(local, "config", "user.email", "t@t")
        open(os.path.join(local, "b.md"), "w").write("a medias\n")
        # 1. Primera herramienta: solo arranca el reloj, no guarda ni habla.
        if lanzar(local, sesion, 600):
            fallos.append("1: habló en la primera llamada")
        if sh(base, "git", "--git-dir", remoto, "show", "main:b.md"):
            fallos.append("1: guardó antes de tiempo")
        # 2. Antes de 10 minutos: silencio.
        if lanzar(local, sesion, 600):
            fallos.append("2: habló antes de los 10 minutos")
        # 3. Pasado el intervalo (0 s en la prueba): guarda en main y recuerda el traspaso.
        salida = lanzar(local, sesion, 0)
        if sh(base, "git", "--git-dir", remoto, "show", "main:b.md") != "a medias":
            fallos.append("3: b.md no llegó a main")
        try:
            texto = json.loads(salida)["hookSpecificOutput"]["additionalContext"]
        except Exception:
            texto = ""
            fallos.append(f"3: salida no válida ({salida!r})")
        if "traspaso" not in texto or "ya está en main" not in texto:
            fallos.append(f"3: recordatorio incompleto ({texto[:120]!r})")
        # 4. Apagado: GUARDADO_PERIODICO=0 no hace nada.
        env = dict(os.environ, CLAUDE_PROJECT_DIR=local, GUARDADO_CADA="0", GUARDADO_PERIODICO="0")
        r = subprocess.run([sys.executable, SCRIPT], input=json.dumps({"session_id": sesion}),
                           capture_output=True, text=True, env=env)
        if r.stdout.strip():
            fallos.append("4: habló apagado")
    try:
        os.remove(os.path.join(tempfile.gettempdir(), f"claude-guardado-{sesion}.txt"))
    except OSError:
        pass
    print("OK" if not fallos else "FALLOS:\n" + "\n".join(fallos))
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
