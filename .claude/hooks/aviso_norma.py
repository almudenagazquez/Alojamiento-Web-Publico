"""Disparador Stop de Claude Code: avisa si Almudena da una norma y no se escribe en ningún sitio,
si se envía algo por WhatsApp sin dejar el chat como no leído (0.3a, 18/12/2026),
y si un turno que ya está ejecutando acaba pidiéndole permiso para un paso de su orden (grupo 1, 0.2; 16 y 17/12/2026).
También repasa el último mensaje (`repasar`, «normas a programas 1/5», 24/12/2026): código o comandos sin que los pida,
un archivo sin su ruta entera, pedirle que copie o traiga algo de otro chat, un PDF que no ha pedido y el IVA en una pieza.
Y las tres de «Plazos, estados y relevos, comprobados» (0.5, encargo 847): un plazo a ojo, un «sigue en el chat X» sin comprobar
y pararse a esperar que ella lance algo que su orden ya cubría (`sin_comprobar`).
Y «Primero, la pregunta que te conviene» (0.2b, encargo 929): pide un trabajo nuevo y la respuesta no trae esas líneas (`falta_pregunta`).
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
    if PREGUNTA_DADA.search(MARCAS.sub("", texto)):
        return False  # le ha dado la pregunta que le conviene y espera a que elija (0.2b)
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


# Repaso del último mensaje (0.3b y 0.4; 24/12/2026). Cada aviso se calla si ella ha hablado de eso en el turno.
CODIGO = re.compile(
    r"^[ \t]*```[ \t]*(?i:python|py|bash|sh|shell|zsh|powershell|ps1|cmd|bat|js|javascript|ts|typescript|jsx|tsx|json|ya?ml|toml|html|css|sql|diff)\b"
    r"|^[ \t]*(\$ |PS [A-Z]:\\|>>> )?(git (add|commit|push|pull|merge|checkout|fetch|status)|gh (pr|run|api|auth|repo)|npm (run|i|install)|npx"
    r"|pip install|winget|claude (update|mcp|login)|python3? \S+\.py)\b"
    r"|`(git|gh|npm|npx|pip|python3?|winget) \S+ [^`\n]+`|^(diff --git |@@ -\d)", re.M)
PIDE_CODIGO = re.compile(r"c[oó]digo|comando|script|terminal|consola|powershell|\bbash\b|\b(el|un|este|ese) (prompt|programa)\b|\bgit\b|\bjson\b|\bhtml\b", re.I)
DOCUMENTO = r"[^`*«»\"“”()\[\]|<>\n]{1,120}\.(?:pdf|docx?|xlsx?|pptx?|png|jpe?g|mp4|mov|mp3|wav|zip)"
SIN_RUTA = re.compile(r"(?:`|«|\*\*|\"|“)" + DOCUMENTO + r"(?:`|»|\*\*|\"|”)", re.I)
CON_RUTA = re.compile(r"https?:|\]\(|\b[A-Z]:[\\/]|\\\\", re.I)  # con enlace o con la ruta desde la unidad
OTRO_CHAT = re.compile(
    r"\b(copia y pega|c[oó]pia(me|lo|la|los|las|melo)|copiar(me|lo|la)?|p[eé]ga(me|lo|la|los|las|melo)|pegar(me|lo|la)?|me copias|me pegas|copies|pegues"
    r"|tr[aá]e(me|lo|la|melo)|traigas|p[aá]sa(me|melo)|dime|cu[eé]ntame)\b"
    r"[^.\n]{0,80}\b(otr[oa]s? (chat|conversaci[oó]n|sesi[oó]n)|(en|al) (un )?(chat nuevo|nuevo chat)|(el|del|al) chat (de|que|«))"
    r"|\bdel otro chat\b[^.\n]{0,40}\b(tr[aá]e|c[oó]pia|p[eé]ga|p[aá]sa)me\b", re.I)
DE_WHATSAPP = re.compile(r"whatsapp|\bgrupo\b", re.I)  # un mensaje que solo puede mandar ella no es de otro chat de Claude
IVA = re.compile(r"(€|\beuros?)\W{0,3}(\+|\bm[aá]s|\bsin|\bcon)\s*(el\s+)?(\d+\s*%\s*(de\s+)?)?IVA\b|\bIVA\s+(incl|aparte|no incl)", re.I)
HABLA_IVA = re.compile(r"\bIVA\b|factura|impuesto|hacienda|gestor", re.I)

MOTIVO_REPASO = (
    "Tu último mensaje a Almudena %s. Mándale solo esa parte corregida, corta y sin repetir el resto. "
    "Si aquí la norma no se aplica, contesta solo «Está bien así»."
)
AVISOS_REPASO = {
    "codigo": "lleva código o comandos y ella no los ha pedido (0.4): cuéntalo con palabras, qué se ha hecho y qué ha salido",
    "ruta": "nombra un archivo sin su ruta entera ni enlace (0.4): ponle la ruta completa como ella la ve, o el enlace directo",
    "otro_chat": "le pide copiar o traer algo de otro chat (0.4): léelo o búscalo tú",
    "pdf": "le manda un PDF que no ha pedido (0.4): la respuesta va en el chat; el PDF, solo si lo pide, si es un entregable de un cliente o de un agente de IA, o si es un contrato, una factura, una propuesta, un regalo, una guía para el público o un carrusel",
    "plazo": "da un plazo en horas o días sin decir que es una estimación y de dónde sale (0.5): compruébalo en la fuente real, o di que es estimación, por qué, y separa el trabajo de las esperas",
    "relevo": "dice que algo sigue o está en marcha en otro chat sin haberlo comprobado después de abrirlo (0.5): mira la lista de chats y, si no existe, ábrelo",
    "espera": "se para esperando que ella lance algo que su orden ya cubría (0.2 y 0.6): hazlo y sigue hasta terminar, salvo lo que necesita su ok (0.3a: gastar, publicar, enviar o borrar)",
    "pregunta": "no trae la pregunta que le conviene y ella ha pedido un trabajo nuevo (0.2b): dale tres líneas, qué ha pedido, cuál es la pregunta que le conviene y por qué lleva a un resultado mejor, o una sola diciendo que su pregunta ya es la buena; si la nueva cambia el resultado, para y espera a que ella elija",
    "iva": "menciona el IVA junto a un precio (0.3b): el precio va limpio («40 €»), sin nombrar el IVA",
}


# Plazos, estados y relevos, comprobados (0.5; Almudena, 17/12/2026; encargo 847)
CANTIDAD = r"(?:\d+(?:[.,]\d+)?|una?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|doce|quince|media|(?:un )?par de)"
PLAZO = re.compile(  # solo lo que promete Claude: ni el pasado («tardó») ni los días que faltan para una fecha
    r"\b(?:tardar[eé]|tardar[aá]n?|tardaremos|tardo|tarda|(?:me |nos )?llevar[aá]n?|me lleva|faltan?|quedan?|necesit(?:o|ar[eé]|amos)|calculo"
    r"|estar[aá]n?|(?:lo |la |los |las )(?:tienes|tendr[aá]s)|tendr[eé]|(?:lo |la )?(?:termino|terminar[eé]|acabo|acabar[eé])|list[oa]s?|pasos? [\d y,a-]+[,:]?)"
    r"(?:\s+(?!(?:no|hace|cada|durante|disponibles?|desde)\b)\w+){0,3}?\s+" + CANTIDAD
    + r"(?:\s*(?:-|–|a|o|y)\s*" + CANTIDAD + r")?\s*(?:h|horas?|d[ií]as?|semanas?)\b(?!\s+(?:para (?:el|la|los|las|que)|hasta|de (?:prueba|plazo|garant[ií]a|grabaci[oó]n))\b)", re.I)
MARCAS = re.compile(r"[*_~≈]+")
ESTIMA = re.compile(r"\bestima\w*", re.I)
DE_DONDE = re.compile(r"\bporque\b|\bya que\b|\bsale de\b|\bseg[uú]n\b|\bmedid[oa]s?\b|\ba partir de\b|\bbasad[oa]\b|\blo que (tard|llev)\w+", re.I)
RELEVO = re.compile(
    r"\b(?:sigue|seguir[aá]|contin[uú]a|continuar[aá])\b[^.\n]{0,40}\b(?:en|con) (?:el|un|otro) (?:nuevo )?chat\b"
    r"|\b(?:chat|sesi[oó]n|relevo|continuaci[oó]n|encargo)\b[^.\n]{0,60}\bya est[aá]n? (?:en marcha|trabajando|arrancad[oa]|abiert[oa])"
    r"|\bya est[aá]n? en marcha\b[^.\n]{0,40}\b(?:chat|sesi[oó]n|relevo|continuaci[oó]n)\b", re.I)
ESPERA = re.compile(
    r"\bcuando (?:quieras|me digas|t[uú] digas)\b[^.\n]{0,40}\b(?:dime|lanz\w+|arranc\w+|sigo|empiezo|contin[uú]o)\b"
    r"|\b(?:dime|di|escr[ií]beme) [«\"“](?:lanza|sigue|adelante|arranca|contin[uú]a)"
    r"|\bno l[oa]s? he (?:arrancado|lanzado)\b|\b(?:espero|a la espera de) (?:a )?que (?:l[oa]s? )?(?:lances|arranques|me digas)\b", re.I)
ORDEN_TODO = re.compile(
    r"\b(?:avanza|sigue|contin[uú]a|adelante) con todo\b|\bterm[ií]na(?:lo|la|los|las)? tod[oa]s?\b|\bhasta (?:el final|terminar(?:lo)?|acabar(?:lo)?)\b"
    r"|\b(?:sigue|haz|termina|ejecuta) (?:con )?el encargo\b", re.I)
# Con «sigue el encargo» a secas no se lanza la creación de un agente; con «avanza con todo», sí (0.6, 17/12/2026).
SOLO_ENCARGO = re.compile(r"el encargo\b", re.I)
# Esperar su visto bueno aquí es lo correcto (0.3a), además de SOLO_ELLA.
CON_SU_OK = re.compile(r"campa[ñn]a|anuncio|\bmeta\b|\bsetter\b|\bleads?\b|\bcliente", re.I)
LANZA_RELEVO = re.compile(r"\bpython\w*\s+\S*lanzar_relevo\.py(?![^|;&\n]*--prueba)")
VE_CHATS = re.compile(r"(?:list_sessions|get_session)$")


def usos(eventos):
    for e in eventos:
        contenido = (e.get("message") or {}).get("content") if e.get("type") == "assistant" else None
        for b in contenido if isinstance(contenido, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                yield str(b.get("name", "")), b.get("input") or {}


def chat_comprobado(eventos, todos):
    """True si se miró la lista de chats después de abrir el último, o lo lanzó lanzar_relevo.py, que ya comprueba que arranca.
    Si en la conversación no se ha abierto ninguno, solo vale haber mirado la lista en este turno."""
    abierto = visto = False
    for nombre, entrada in usos(todos):
        if nombre.endswith("start_session"):
            abierto, visto = True, False
        elif LANZA_RELEVO.search(str(entrada.get("command", ""))):
            abierto = visto = True
        elif VE_CHATS.search(nombre):
            visto = True
    return visto if abierto else any(VE_CHATS.search(nombre) for nombre, _ in usos(eventos))


def sin_comprobar(eventos, ultimo, todos):
    """Plazo a ojo, relevo sin comprobar o espera innecesaria en el último mensaje, sin contar lo que va entre comillas."""
    faltas, texto = [], MARCAS.sub("", ENTRECOMILLADO.sub("", ultimo))
    if PLAZO.search(texto) and not (ESTIMA.search(texto) and DE_DONDE.search(texto)):
        faltas.append("plazo")
    if RELEVO.search(texto) and not chat_comprobado(eventos, todos):
        faltas.append("relevo")
    ordenes = [m.group() for m in map(ORDEN_TODO.search, map(mensaje_suyo, todos)) if m]
    solo_encargo = all(SOLO_ENCARGO.search(o) for o in ordenes)
    # Si le ha dado la pregunta que le conviene, esperar a que elija es lo que toca (0.2b).
    if ordenes and not PREGUNTA_DADA.search(texto) and any(ESPERA.search(l) and not SOLO_ELLA.search(l) and not CON_SU_OK.search(l)
                       and not (solo_encargo and "agente" in l.lower()) for l in ultimo.splitlines()):
        faltas.append("espera")
    return faltas


# Primero, la pregunta que te conviene (0.2b; Almudena, 27/12/2026; encargo 929)
# shortcut: solo un trabajo pedido con «un…» o «nuevo…»; «el mapa», «la estrategia» suelen ser algo en marcha. Ampliar si se escapan muchos.
QUIERE = r"(?:vamos a|quiero|voy a querer|querr[ií]a|necesit(?:o|amos)|me gustar[ií]a|me encantar[ií]a|tienes que|tenemos que|hay que|habr[ií]a que|deber[ií]amos|deberemos|me vas a|te propongo que|puedes|podr[ií]as)"
CREAR = (r"(?:cre(?:ar|es|emos)|hac(?:er|emos)|hag(?:as|amos)|gener(?:ar|es|emos)|mont(?:ar|es|emos)|dise[ñn](?:ar|es|emos)|prepar(?:ar|es|emos)"
         r"|desarroll(?:ar|es|emos)|constru(?:ir|yas|yamos)|elabor(?:ar|es|emos))(?:me|nos|le|les)?")
MANDA = r"(?:cr[eé]a|haz|gen[eé]ra|m[oó]nta|dis[eé][ñn]a|prep[aá]ra|desarr[oó]lla|constr[uú]ye|elab[oó]ra|escr[ií]be)(?:me|nos|le|les)?"
OBRA = re.compile(
    r"(?:(?<!si )(?<!no )\b" + QUIERE + r"\s+(?:(?!(?:si|no|saber)\b)\w+\s+){0,4}?" + CREAR
    + r"|(?<!si )(?<!no )\b(?:quiero|necesit(?:o|amos)|querr[ií]a|me (?:creas|haces|generas|montas|preparas|dise[ñn]as))"
    r"|(?:^|[.,;:!?¿¡\n]|\b(?:y|ahora|querido|arquitecto|hola|favor|tambi[eé]n|vale|ok))\s*" + MANDA + r")"
    r"\s+(?:(?:ya|ahora|tambi[eé]n|aqu[ií])\s+)?(?:(?:el|la|los|las)\s+)?(?:una?|unos|unas|otr[oa]|nuev[oa]s?)\s+(?:(?!(?:de|del|para|en|con|que|y|a|al|sobre|por|revisi[oó]n|copia|prueba|comprobaci[oó]n)\b)[\w-]+\s+){0,2}?"
    r"(estudio|mapa|agente|estrategia|producto|sistema|skill|programa|app|aplicaci[oó]n|plan|embudo|laboratorio|manual|formaci[oó]n|curso)(?:e?s)?\b", re.I)
OBRAS = re.compile(r"(?<!si )(?<!no )\b" + QUIERE + r"\s+(?:(?!(?:si|no|saber)\b)\w+\s+){0,4}?" + CREAR
                   + r"\s+(estudio|mapa|agente|estrategia|producto|sistema|skill|programa|app|embudo|curso)s\b", re.I)  # «quiero crear agentes para…»
EN_MARCHA = re.compile(r"^\W*(sigue|contin[uú]a|termina|retoma)\b|\bencargo \d", re.I)
ACEPTA = re.compile(r"^\W*(ok|s[ií]|vale|adelante|perfecto|hazlo|de acuerdo)\b", re.I)
TRASPASO = re.compile(r"^\s*(Background \(from the session|Lee \S+[/\\]|(ejecuta|sigue|termina|haz)\b.{0,12}\bencargo \d)|\btraspasos/", re.I)
PREGUNTA_DADA = re.compile(
    r"\b(?:pregunta|petici[oó]n)\b[^.\n]{0,40}\b(?:conviene|buena|correcta|acertada|adecuada|bien (?:planteada|hecha|formulada))\b"
    r"|\bconviene\b[^.\n]{0,30}\bpregunta(?:r|rme)?\b|\bmejor pregunta\b", re.I)


def trabajo_nuevo(eventos, todos):
    """True si en este turno pide un trabajo nuevo: ni contesta a Claude sobre ese trabajo (pregunta o propuesta), ni lo había pedido ya en el chat.
    En los chats que abre otro chat, igual (Almudena, 27/12/2026: «actívalo también en los chats de continuación»); solo se salta la orden que los abre."""
    actuales, pedidos, previo = {id(e) for e in eventos}, set(), ""
    for e in todos:
        suyo = mensaje_suyo(e)
        if suyo and len(suyo) <= LARGO_MAXIMO:
            limpio = ENTRECOMILLADO.sub("", suyo)
            obras = {o.lower() for o in OBRA.findall(limpio) + OBRAS.findall(limpio)}
            hablado = any(re.search(r"\b%s(e?s)?\b" % o, previo, re.I) for o in obras)  # Claude acababa de hablar de ese trabajo
            contesta = hablado and (ACEPTA.search(suyo) or "?" in previo[-3:])
            if id(e) in actuales and obras - pedidos and not (contesta or EN_MARCHA.search(suyo) or TRASPASO.search(suyo)):
                return True
            pedidos |= obras
        elif e.get("type") == "assistant":
            previo = texto_de((e.get("message") or {}).get("content")).strip() or previo
    return False


def falta_pregunta(eventos, ultimo, todos):
    dicho = [texto_de((e.get("message") or {}).get("content")) for e in eventos if e.get("type") == "assistant"]
    return not any(PREGUNTA_DADA.search(MARCAS.sub("", t)) for t in dicho + [ultimo]) and trabajo_nuevo(eventos, todos)


# 0.4, «PDF, solo donde se usan» (30/12/2026). «Agente» a secas no basta: también son agentes los ayudantes de Claude.
PDF_PERMITIDO = re.compile(r"\bcliente|\bcontrato|\bfactura|\bpropuesta|\bregalo|\bguía|\bcarrusel|"
                           r"\b(?:manual(?:es)?|mapas?|estudios?|textos?)\b[^\n]{0,80}\bagente|\bagentes?\b[^\n]{0,80}\b(?:manual(?:es)?|mapas?|estudios?|textos?)\b", re.I)


def pdf_enviado(eventos):
    for e in eventos:
        contenido = (e.get("message") or {}).get("content") if e.get("type") == "assistant" else None
        for b in contenido if isinstance(contenido, list) else []:
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "SendUserFile":
                if any(str(f).lower().endswith(".pdf") for f in (b.get("input") or {}).get("files") or []):
                    return True
    return False


def repasar(eventos, ultimo, todos):
    """Las normas de forma que se salta el último mensaje (claves de AVISOS_REPASO). Las de forma, solo si el turno lo abrió ella."""
    suyos = "\n".join(filter(None, map(mensaje_suyo, eventos)))
    faltas = sin_comprobar(eventos, ultimo, todos)  # también si el turno lo abrió un aviso: ahí se dicen los relevos
    if not suyos:
        return faltas
    if CODIGO.search(ultimo) and not PIDE_CODIGO.search(suyos):
        faltas.append("codigo")
    lineas = ultimo.splitlines()
    if any(SIN_RUTA.search(l) and not CON_RUTA.search(l) for l in lineas):
        faltas.append("ruta")
    if any(not re.search(r"\bno\b[^.;:\n]{0,20}$", l[:m.start()], re.I)
           for l in lineas if not DE_WHATSAPP.search(l) for m in OTRO_CHAT.finditer(l)):
        faltas.append("otro_chat")
    hablado = "\n".join(filter(None, map(mensaje_suyo, todos)))
    if pdf_enviado(eventos) and not re.search(r"\bpdf|documento|\bcliente", hablado, re.I) and not PDF_PERMITIDO.search(ultimo):
        faltas.append("pdf")
    if IVA.search(ultimo) and not HABLA_IVA.search(suyos):
        faltas.append("iva")
    if falta_pregunta(eventos, ultimo, todos):
        faltas.append("pregunta")
    return faltas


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
    else:
        ultimo = datos.get("last_assistant_message") or ultimo_texto(todos)
        if pide_permiso(eventos, ultimo):
            sys.stdout.write(json.dumps({"decision": "block", "reason": MOTIVO_PERMISO}))
            return
        faltas = repasar(eventos, ultimo, todos)
        if faltas:
            motivo = MOTIVO_REPASO % "; ".join(AVISOS_REPASO[f] for f in faltas)
            sys.stdout.write(json.dumps({"decision": "block", "reason": motivo}))


if __name__ == "__main__":
    try:
        main()
    except BaseException:  # nunca debe bloquearla ni enseñarle un error
        pass
    sys.exit(0)
