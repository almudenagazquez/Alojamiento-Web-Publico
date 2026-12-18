"""Disparador Stop de Claude Code: avisa si Almudena da una norma y no se escribe en ningún sitio,
si se envía algo por WhatsApp sin dejar el chat como no leído (0.3a, 18/12/2026),
y si un turno que ya está ejecutando acaba pidiéndole permiso para un paso de su orden (grupo 1, 0.2; 16 y 17/12/2026).
Deja pasar lo que solo puede ella y los avisos de riesgo que llevan sus tres partes: motivo, opción mejor y lo que se hace mientras.

Lee el JSON que Claude Code manda por la entrada estándar. Si en el turno que acaba hay un mensaje suyo
con pinta de norma y después no se tocó ningún sitio de guardado, contesta {"decision":"block","reason":...};
si no, no dice nada y no gasta tokens. Nunca escribe en archivos ni copia su texto al aviso.
Prueba: python Automatizacion/hooks/prueba_aviso_norma.py · Medir: python Automatizacion/hooks/medir_aviso_norma.py
"""
import glob
import json
import os
import re
import sys

MOTIVO = (
    "Almudena puede haber dado una norma en este turno y no se ha guardado en ningún sitio. "
    "Si es una norma, aplica la skill escribir-norma. "
    "Si no es una norma, contesta solo «No es norma» y nada más."
)

MOTIVO_PERMISO = (
    "Has terminado preguntándole permiso para un paso que hace falta para su orden (grupo 1; "
    "holding-sistema/INSTRUCCIONES.md 0.2): si la única respuesta que deja terminar su orden es sí, es sí. "
    "Hazlo y sigue hasta terminar, sin preguntar. Si de verdad es de lo que solo puede ella "
    "(dinero, publicar o enviar, borrar sin copia, claves, altas o permisos), contesta solo «Es de lo que solo puede ella». "
    "Si es un aviso de riesgo, dáselo con sus tres partes: el motivo, la opción mejor y lo que haces mientras contesta."
)
# Pregunta de permiso para seguir: «¿quieres que…?», «¿lo fusiono?», «¿sigo?»…
PERMISO = re.compile(
    r"\b(quieres que|prefieres que|te parece|confirmas|doy (el|los) paso|me pongo|le doy|hago (el|la|los|las)"
    r"|l[oa]s? (hago|ejecuto|fusiono|subo|aplico|arreglo|corrijo|monto|lanzo|termino|dejo|cierro|pruebo|guardo|paso|meto|arranco|empiezo)"
    r"|sigo|contin[uú]o|seguimos|procedo|empiezo|arranco|avanzo|ejecuto)\b",
    re.I,
)
# Lo que solo puede ella: esa pregunta sí vale (0.2 y 0.3), y la estrategia del principio también.
SOLO_ELLA = re.compile(
    r"dinero|\bpag(o|ar|ue|as)\b|\bcobr|€|precio|cr[eé]ditos?\b|publi[cq]|\benv[ií]|\bborr(ar|o|e|es|amos)\b|elimin"
    r"|contrase|credencial|\bclaves?\b|c[oó]digo de|\balta\b|\baltas\b|permiso de|\bformaci[oó]n\b|whatsapp"
    r"|estrategia|visto bueno",
    re.I,
)
# Aviso de riesgo (0.2, grupo 3): lleva las tres partes, en cualquier orden, en el último mensaje.
RIESGO_MOTIVO = re.compile(r"\b(porque|motivo|riesgo|peligro|pone en juego)\b", re.I)
RIESGO_OPCION = re.compile(r"opci[oó]n mejor|mejor opci[oó]n|\brecomiendo\b|\brecomendaci[oó]n\b|\bmi consejo\b", re.I)
RIESGO_MIENTRAS = re.compile(r"\bmientras\b", re.I)
ESCRIBE_CONSOLA = re.compile(r"\bgit\b[^|;&\n]*\b(commit|push|merge)\b|\bgh pr (create|merge)\b|\bsed -i\b|Set-Content|Out-File|\bcp\b|\bmv\b|>\s*[\w./]")
EJECUTA = ("Edit", "Write", "MultiEdit", "NotebookEdit")

MOTIVO_WHATSAPP = (
    "Has enviado algo por WhatsApp y el chat no ha quedado marcado como no leído (holding-sistema/INSTRUCCIONES.md 0.3a; "
    "Almudena, 18/12/2026). Pulsa Escape para cerrar el chat y pega en javascript_tool "
    "almudena-gazquez-sistema/Automatizacion/whatsapp/marcar_no_leido.js con el nombre del chat; tiene que decir «OK no leído». "
    "Si en realidad no enviaste nada (solo leíste o buscaste), contesta solo «No envié nada»."
)
CHROME = "mcp__claude-in-chrome__"
# Envío: Intro en el cuadro del mensaje o un clic cuyo resumen dice que envía.
ENVIA = re.compile(r"\benv(í|i)(a|o|ar)\b|\bsend", re.I)
NO_LEIDO = re.compile(r"no le(í|i)do|marcar_no_leido|unread", re.I)

NORMA = re.compile(
    r"\b(a partir de ahora|de ahora en adelante|desde ahora|de aqu[ií] en adelante|en adelante"
    r"|que no se vuelva a|no se vuelva a|no vuelvas a|no volv[aá]is a"
    r"|cada vez que|como regla|nueva (norma|regla)|(norma|regla) nueva|cambia la norma"
    r"|siempre|nunca|jam[aá]s)\b",
    re.I,
)
# Habla normal que no es norma: se quita de la frase antes de buscar.
FRASE_HECHA = re.compile(r"\b(como|de|para|casi|no) siempre\b|\bsiempre y cuando\b|\bcasi nunca\b|\bnunca m[aá]s\b", re.I)
# Lo ya pasado («no he hecho esto nunca», «siempre he contado con») cuenta su historia, no manda nada.
PASADO = re.compile(r"\b(he|has|ha|hemos|han|hab[ií]a\w*)\s+(\w+\s+){0,2}?\w+(ado|ido|cho|sto)\b", re.I)
ENTRECOMILLADO = re.compile(r"«[^»]*»|\"[^\"]*\"|“[^”]*”")
# shortcut: más de 3000 caracteres se toma por material pegado, no por una orden; subir si se escapan normas.
LARGO_MAXIMO = 3000
ENCARGO_AUTOMATICO = re.compile(
    r"^\s*(Lee Automatizaci[oó]n/|Background \(from the session|This session is being continued)|Autorizaci[oó]n de Almudena"
)
BLOQUES_AJENOS = re.compile(r"<(pasted_content|system-reminder)\b[^>]*>.*?(</\1>|\Z)", re.S)
LINEA_UTIL = re.compile(r'"type":\s*"(user|assistant)"|"queued_command"|"stop_hook_summary"')
GIT_COMMIT = re.compile(r"\bgit\b[^|;&\n]*\bcommit\b")


def texto_de(contenido):
    if isinstance(contenido, str):
        return contenido
    if isinstance(contenido, list):
        return "\n".join(b.get("text", "") for b in contenido if isinstance(b, dict) and b.get("type") == "text")
    return ""


def limpiar(texto):
    """Su texto sin lo pegado ni los avisos del sistema; vacío si no es de ella."""
    texto = BLOQUES_AJENOS.sub("", texto or "").strip()
    if texto.startswith("<") or ENCARGO_AUTOMATICO.search(texto):
        return ""
    return texto


def mensaje_suyo(e):
    """El texto si el evento es un mensaje escrito por ella; si no, cadena vacía."""
    if e.get("type") == "attachment":  # lo que escribe a mitad de turno llega así, no como «user»
        a = e.get("attachment") or {}
        if a.get("type") != "queued_command" or a.get("commandMode") != "prompt" or a.get("isMeta"):
            return ""
        return limpiar(texto_de(a.get("prompt")))
    if e.get("type") != "user" or e.get("isMeta") or e.get("isSidechain"):
        return ""
    if (e.get("origin") or {}).get("kind", "human") != "human":
        return ""
    return limpiar(texto_de((e.get("message") or {}).get("content")))


def frases_de_norma(texto):
    if len(texto) > LARGO_MAXIMO:
        return []
    salen = []
    for frase in re.findall(r"[^.!?\n]+[.!?]*", ENTRECOMILLADO.sub("", texto)):
        frase = frase.strip()
        if frase.endswith("?") or frase.startswith("¿") or PASADO.search(frase):
            continue
        if NORMA.search(FRASE_HECHA.sub("", frase)):
            salen.append(frase)
    return salen


def guarda(e):
    """True si el evento toca un sitio de guardado: un .md editado o un commit."""
    if e.get("type") != "assistant":
        return False
    contenido = (e.get("message") or {}).get("content")
    for b in contenido if isinstance(contenido, list) else []:
        if not isinstance(b, dict) or b.get("type") != "tool_use":
            continue
        entrada = b.get("input") or {}
        if b.get("name") in ("Edit", "Write", "MultiEdit") and str(entrada.get("file_path", "")).lower().endswith(".md"):
            return True
        if b.get("name") in ("Bash", "PowerShell") and GIT_COMMIT.search(str(entrada.get("command", ""))):
            return True
    return False


def frontera(e):
    """Evento que marca el final de un turno."""
    if e.get("type") == "system":
        return e.get("subtype") == "stop_hook_summary"
    return e.get("type") == "assistant" and (e.get("message") or {}).get("stop_reason") in ("end_turn", "stop_sequence")


def leer(ruta):
    """Eventos útiles del archivo; se saltan por texto las líneas enormes que no importan (resultados, capturas)."""
    eventos = []
    with open(ruta, encoding="utf-8", errors="replace") as f:
        for linea in f:
            if '"tool_use_id"' in linea or not LINEA_UTIL.search(linea):
                continue
            try:
                eventos.append(json.loads(linea))
            except ValueError:
                pass
    return eventos


def turno_actual(eventos):
    """Los eventos del turno que acaba, tanto si su último mensaje ya está escrito en el archivo como si no."""
    fin = len(eventos)
    while fin and frontera(eventos[fin - 1]):
        fin -= 1
    inicio = fin
    while inicio and not frontera(eventos[inicio - 1]):
        inicio -= 1
    return eventos[inicio:]


def subagentes_guardan(transcript, desde, hasta=None):
    """Mira si un subagente guardó algo después de `desde` (hora del mensaje) y, al medir, antes de `hasta`."""
    carpeta = os.path.splitext(transcript)[0]
    for ruta in glob.glob(os.path.join(glob.escape(carpeta), "subagents", "**", "*.jsonl"), recursive=True):
        for e in leer(ruta):
            if guarda(e) and e.get("timestamp", "") >= desde and (hasta is None or e.get("timestamp", "") <= hasta):
                return True
    return False


def hay_norma_sin_guardar(eventos, transcript, hasta=None):
    """Decide sobre los eventos de un turno."""
    primera = next((i for i, e in enumerate(eventos) if frases_de_norma(mensaje_suyo(e))), None)
    if primera is None:
        return False
    if any(guarda(e) for e in eventos[primera:]):
        return False
    return not subagentes_guardan(transcript, eventos[primera].get("timestamp", ""), hasta)


def ejecuta(e):
    """True si el evento cambia algo: un archivo editado o un commit."""
    if e.get("type") != "assistant":
        return False
    contenido = (e.get("message") or {}).get("content")
    for b in contenido if isinstance(contenido, list) else []:
        if isinstance(b, dict) and b.get("type") == "tool_use":
            if b.get("name") in EJECUTA:
                return True
            if b.get("name") in ("Bash", "PowerShell") and ESCRIBE_CONSOLA.search(str((b.get("input") or {}).get("command", ""))):
                return True
    return False


def ultimo_texto(eventos):
    for e in reversed(eventos):
        if e.get("type") == "assistant":
            t = texto_de((e.get("message") or {}).get("content")).strip()
            if t:
                return t
    return ""


def pide_permiso(eventos, ultimo=None):
    """True si el turno ya ejecutaba y acaba con una pregunta de permiso que no es de lo que solo puede ella.
    Un turno sin cambios (la estrategia del principio, 0.2) puede acabar pidiendo su visto bueno."""
    if not any(ejecuta(e) for e in eventos):
        return False
    texto = ultimo or ultimo_texto(eventos)
    if RIESGO_MOTIVO.search(texto) and RIESGO_OPCION.search(texto) and RIESGO_MIENTRAS.search(texto):
        return False  # aviso de riesgo con sus tres partes: vale
    lineas = [re.sub(r"[*_`>#\s]+$|^[*_`>#\-\s]+", "", l) for l in texto.splitlines()]
    for final in [l for l in lineas if l][-3:]:
        if final.endswith("?") and PERMISO.search(final) and not SOLO_ELLA.search(final):
            return True
    return False


def bloques_chrome(eventos):
    for e in eventos:
        if e.get("type") != "assistant":
            continue
        contenido = (e.get("message") or {}).get("content")
        for b in contenido if isinstance(contenido, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and str(b.get("name", "")).startswith(CHROME):
                yield b.get("input") or {}


def whatsapp_sin_no_leido(eventos):
    """True si en el turno se envió algo en WhatsApp Web y después nada lo marcó como no leído (0.3a)."""
    entradas = list(bloques_chrome(eventos))
    if not any("whatsapp" in json.dumps(x, ensure_ascii=False).lower() for x in entradas):
        return False
    ultimo_envio = None
    for i, x in enumerate(entradas):
        tecla = x.get("action") == "key" and str(x.get("text", "")).strip().lower() in ("return", "enter")
        clic = x.get("action") in ("left_click", "double_click") and ENVIA.search(str(x.get("action_summary", "")))
        if tecla or clic:
            ultimo_envio = i
    if ultimo_envio is None:
        return False
    return not any(NO_LEIDO.search(json.dumps(x, ensure_ascii=False)) for x in entradas[ultimo_envio + 1:])


def main():
    datos = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    if datos.get("stop_hook_active"):  # ya avisó en este turno: sin esto entraría en bucle
        return
    ruta = datos["transcript_path"]
    todos = leer(ruta)
    eventos = turno_actual(todos)
    if hay_norma_sin_guardar(eventos, ruta):
        sys.stdout.write(json.dumps({"decision": "block", "reason": MOTIVO}))
    elif whatsapp_sin_no_leido(eventos):
        sys.stdout.write(json.dumps({"decision": "block", "reason": MOTIVO_WHATSAPP}))
    elif pide_permiso(eventos, datos.get("last_assistant_message") or ultimo_texto(todos)):
        sys.stdout.write(json.dumps({"decision": "block", "reason": MOTIVO_PERMISO}))


if __name__ == "__main__":
    try:
        main()
    except BaseException:  # nunca debe bloquearla ni enseñarle un error
        pass
    sys.exit(0)
