"""Disparador PostToolUse de Claude Code: cada 10 minutos de trabajo, lo hecho queda fusionado en main a mitad de turno.

Norma (Almudena, 30/11/2026: «ok, móntalo así en todos los repositorios y fusionalo»; MANUAL.md 0.6, «Traspaso y
guardado cada 10 minutos»): un encargo lanzado con `claude -p` es un solo turno largo y el disparador Stop
(autoguardado.py) solo actúa al final; si el proceso muere antes, se perdía lo hecho. Este disparador:
1. Como mucho una vez cada 10 minutos por sesión (marca de tiempo en la carpeta temporal), tras cualquier herramienta.
2. Hace lo mismo que el autoguardado (commit, fusión de main, rama subida y fusionada en main) en este repositorio
   y en los hermanos que haya al lado.
3. Le recuerda a Claude (contexto adicional, unas 60 palabras) que actualice su traspaso: qué está hecho, decisiones,
   el siguiente paso exacto y las rutas, en Automatizacion/traspasos/encargo-N.md o en el Estado.md del cliente.
Nunca bloquea: si algo falla, lo dice en el recordatorio y el Stop lo vuelve a intentar al final.

Se apaga con GUARDADO_PERIODICO=0 (solo pruebas); GUARDADO_CADA=segundos cambia el intervalo (pruebas).
Prueba: python Automatizacion/hooks/prueba_guardado_periodico.py
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autoguardado  # noqa: E402

CADA = int(os.environ.get("GUARDADO_CADA", "600"))

AVISO = ("Guardado de 10 minutos (norma de Almudena del 30/11/2026): {estado} Antes de seguir, actualiza tu traspaso "
         "en 3-6 líneas: qué está hecho, decisiones con su fecha, el siguiente paso exacto y las rutas "
         "(encargo: Automatizacion/traspasos/encargo-N.md en almudena-gazquez-sistema; cliente: su Estado.md). "
         "Si cualquier sesión lo abre ahora, debe poder seguir por ahí. Luego continúa sin parar.")


def marca(sesion):
    nombre = "".join(c for c in (sesion or "sin-sesion") if c.isalnum() or c in "-_")[:80]
    return os.path.join(tempfile.gettempdir(), f"claude-guardado-{nombre}.txt")


def toca(ruta, ahora):
    """True si han pasado CADA segundos desde la última vez (la primera llamada solo arranca el reloj)."""
    try:
        with open(ruta) as f:
            ultima = float(f.read().strip() or 0)
    except (OSError, ValueError):
        with open(ruta, "w") as f:
            f.write(str(ahora))
        return False
    if ahora - ultima < CADA:
        return False
    with open(ruta, "w") as f:
        f.write(str(ahora))
    return True


def main():
    if os.environ.get("GUARDADO_PERIODICO") == "0":
        return
    try:
        entrada = json.load(sys.stdin)
    except Exception:
        entrada = {}
    if not toca(marca(entrada.get("session_id")), time.time()):
        return
    problemas = []
    for repo in autoguardado.repositorios():
        try:
            problemas += autoguardado.guardar(repo)
        except Exception as error:
            problemas.append(f"{os.path.basename(repo)}: falló ({error}).")
    estado = ("lo hecho ya está en main." if not problemas
              else "no todo llegó a main: " + " | ".join(problemas) + " Arréglalo cuando acabes el bloque.")
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                             "additionalContext": AVISO.format(estado=estado)}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
