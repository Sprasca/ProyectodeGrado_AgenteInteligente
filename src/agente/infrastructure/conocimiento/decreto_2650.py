"""Extracción programática del texto oficial del PUC (Decreto 2650 de 1993) desde el gestor normativo de la CREG.

Nada se redacta, resume ni completa: el texto sale tal como está en la página, palabra por palabra (solo se
unen los espacios y saltos de línea). Lo que no se encuentra queda vacío y se informa.

La página declara UTF-8, pero el cuerpo viene en Windows-1252 con las tildes como entidades HTML (&oacute;):
se decodifica como cp1252 si no es UTF-8 válido y luego se resuelven las entidades. Si apareciera texto con
doble codificación (Ã³ en lugar de ó), se repara y se informa.

Estructura de la página:
- Catálogo: un párrafo por cuenta, "CODIGO<tab>NOMBRE".
- Descripciones y dinámicas, al nivel de cuenta de 4 dígitos: una tabla CLASE / GRUPO / CUENTA cuya última
  celda es "CODIGO NOMBRE", luego el párrafo DESCRIPCION, el texto, el párrafo DINAMICA y una tabla de dos
  columnas (CREDITOS y DEBITOS, en el orden que indique su encabezado).
- Una fila que ocupa las dos columnas (colspan) o un párrafo después de la tabla no se puede asignar a una
  columna con certeza: queda en dinamica_sin_columna.
- Las notas de vigencia se cargan desde js/decreto_2650_1993.js (funciones insRowN); los avisos de
  modificación dentro del texto ("<Descripción y Dinámica modificada por ...>") también son notas.
"""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass, field

from lxml import html as lxml_html

URL_DECRETO = "https://gestornormativo.creg.gov.co/gestor/entorno/docs/decreto_2650_1993.htm"
URL_NOTAS = "https://gestornormativo.creg.gov.co/gestor/entorno/docs/js/decreto_2650_1993.js"

_DOBLE_CODIFICACION = re.compile("[ÃÂ][\u0080-¿]")
_LINEA_CATALOGO = re.compile(r"^(\d{1,8})[ ]*\t(.*)$", re.DOTALL)  # "4170 \tOTRAS..." trae un espacio
_ENCABEZADO_CUENTA = re.compile(r"^(\d{4})\s+(.+)$", re.DOTALL)
_NOTA_EN_TEXTO = re.compile(r"^<.*(modificad|adicionad|derogad|subrogad|sustituid).*>$", re.IGNORECASE | re.DOTALL)
_FUNCION_NOTA = re.compile(
    r'function insRow(\d+)\(\)\s*\{\s*var description = new Array\(\);\s*description\[0\] = "(.*?)";\r?\n', re.DOTALL
)


def decodificar(datos: bytes) -> tuple[str, str]:
    """(texto, codificación usada). UTF-8 si es válido; si no, Windows-1252 (lo que trae la página)."""
    try:
        return datos.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return datos.decode("cp1252"), "cp1252"


def reparar_doble_codificacion(texto: str) -> tuple[str, bool]:
    """'ComisiÃ³n' → 'Comisión'. Devuelve (texto, si se reparó)."""
    if not _DOBLE_CODIFICACION.search(texto):
        return texto, False
    try:
        return texto.encode("cp1252").decode("utf-8"), True
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texto, False


def limpiar(texto: str) -> str:
    """Entidades resueltas y espacios unidos. No cambia ninguna palabra."""
    texto = html.unescape(texto).replace(" ", " ")
    return re.sub(r"\s+", " ", texto).strip()


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn").upper()


def _texto(elemento) -> str:
    return elemento.text_content()


@dataclass
class SeccionCuenta:
    codigo: str
    nombre_en_seccion: str
    descripcion: list[str] = field(default_factory=list)
    debitos: list[str] = field(default_factory=list)
    creditos: list[str] = field(default_factory=list)
    sin_columna: list[str] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)


@dataclass
class Decreto:
    catalogo: dict[str, str]  # código → nombre oficial (cuentas y subcuentas del catálogo, sin notas)
    notas_catalogo: dict[str, str]  # código → nota que acompaña su nombre en el catálogo ("<Cuenta redenominada...>")
    secciones: dict[str, SeccionCuenta]  # código de 4 dígitos → descripción y dinámica
    reparaciones: list[str]  # textos en los que se reparó doble codificación


def _bloques(raiz):
    """Párrafos, tablas y enlaces de notas de vigencia, en el orden del documento, sin entrar en las tablas."""
    for el in raiz.iter("p", "table", "div"):
        if any(a.tag == "table" for a in el.iterancestors()):
            continue
        if el.tag == "div":
            enlace = el.find(".//a[@href]")
            if enlace is not None and "insRow" in enlace.get("href", "") and "VIGENCIA" in _sin_tildes(_texto(el)):
                yield ("nota", re.search(r"insRow(\d+)", enlace.get("href")).group(1))
            continue
        yield (el.tag, el)


def _filas(tabla) -> list[list[str]]:
    return [[_texto(td) for td in tr if td.tag in ("td", "th")] for tr in tabla.iter("tr")]


def _palabras(texto: str) -> list[str]:
    return _sin_tildes(limpiar(texto)).split()


def _es_fila_encabezado(celdas: list[str]) -> bool:
    """La fila CLASE / GRUPO / CUENTA (o CLASE / GRUPO) que antecede a cada descripción."""
    nombres = [_sin_tildes(limpiar(c)) for c in celdas if limpiar(c)]
    return bool(nombres) and nombres[0] == "CLASE" and set(nombres) <= {"CLASE", "GRUPO", "CUENTA"}


class _Analizador:
    def __init__(self, notas_js: dict[str, str]) -> None:
        self.notas_js = notas_js
        self.catalogo: dict[str, str] = {}
        self.notas_catalogo: dict[str, str] = {}
        self.secciones: dict[str, SeccionCuenta] = {}
        self.reparaciones: list[str] = []
        self.actual: SeccionCuenta | None = None
        self.en_descripciones = False  # ya pasó el catálogo
        self.estado: str | None = None  # "antes", "descripcion", "dinamica", "despues"
        self.columnas: list[str] | None = None
        self.encabezado_pendiente = False  # la fila (o el párrafo) CLASE GRUPO CUENTA: la cuenta viene después
        self.ultimo_catalogo: str | None = None
        # Un aviso "<... adicionada por ...>" después de la dinámica puede ser de la cuenta siguiente: espera.
        self.notas_pendientes: list[str] = []

    def reparar(self, texto: str) -> str:
        reparado, hubo = reparar_doble_codificacion(texto)
        if hubo:
            self.reparaciones.append(reparado[:80])
        return reparado

    def iniciar_seccion(self, texto_cuenta: str) -> None:
        """Nueva sección si el encabezado termina en una cuenta de 4 dígitos; si es una clase o un grupo, ninguna."""
        self.en_descripciones = True
        self.encabezado_pendiente = False
        self.columnas = None
        coincidencia = _ENCABEZADO_CUENTA.match(limpiar(texto_cuenta))
        if coincidencia is None:
            self.soltar_notas()
            self.actual, self.estado = None, None
            return
        codigo = coincidencia.group(1)
        self.actual = SeccionCuenta(codigo, self.reparar(limpiar(coincidencia.group(2))))
        self.actual.notas.extend(self.notas_pendientes)
        self.notas_pendientes = []
        self.secciones.setdefault(codigo, self.actual)
        self.estado = "antes"

    # --- tablas: se recorren fila por fila (una tabla de dinámica puede traer el encabezado de la cuenta siguiente)

    def tabla(self, tabla) -> None:
        for celdas in _filas(tabla):
            if _es_fila_encabezado(celdas):
                self.encabezado_pendiente = True
                continue
            if self.encabezado_pendiente:
                self.iniciar_seccion(celdas[-1] if celdas else "")
                continue
            if self.actual is None or self.estado not in ("dinamica", "despues"):
                continue
            nombres = [_sin_tildes(limpiar(c)) for c in celdas]
            if sorted(nombres) == ["CREDITOS", "DEBITOS"]:
                self.columnas = nombres
                self.estado = "dinamica"
                continue
            if self.columnas is None:
                continue
            textos = [self.reparar(limpiar(c)) for c in celdas]
            if len(textos) == 2:
                for nombre, texto in zip(self.columnas, textos, strict=True):
                    if texto:
                        (self.actual.creditos if nombre == "CREDITOS" else self.actual.debitos).append(texto)
            else:
                # Una fila que ocupa las dos columnas: no se sabe a cuál pertenece.
                self.actual.sin_columna.extend(t for t in textos if t)
        if self.estado == "dinamica" and self.columnas is not None:
            self.estado = "despues"

    # --- párrafos

    def parrafo(self, elemento) -> None:
        crudo = _texto(elemento)
        if not self.en_descripciones:
            self.linea_catalogo(crudo)
            return
        texto = self.reparar(limpiar(crudo))
        if not texto:
            return
        palabras = _palabras(texto)
        if palabras and palabras[0] == "CLASE" and set(palabras) <= {"CLASE", "GRUPO", "CUENTA"}:
            self.encabezado_pendiente = True  # encabezado escrito en párrafos (p. ej. 4218)
            return
        if self.encabezado_pendiente:
            codigos = re.findall(r"(?<!\d)(\d{4})\s+(\D.*?)(?=\s+\d{1,4}\s|$)", texto)
            self.iniciar_seccion(f"{codigos[-1][0]} {codigos[-1][1]}" if codigos else "")
            return
        if self.actual is None:
            return
        if _NOTA_EN_TEXTO.match(texto):
            if self.estado == "despues":
                self.notas_pendientes.append(texto)
            else:
                self.actual.notas.append(texto)
            return
        self.soltar_notas()
        marca = _sin_tildes(texto)
        if marca == "DESCRIPCION":
            self.estado = "descripcion"
        elif marca == "DINAMICA":
            self.estado = "dinamica"
        elif self.estado == "descripcion":
            self.actual.descripcion.append(texto)
        elif self.estado == "despues":
            # Texto después de la tabla de la dinámica (continuación de un ítem): no se sabe de qué columna.
            self.actual.sin_columna.append(texto)

    def linea_catalogo(self, crudo: str) -> None:
        linea = crudo.replace("\u00a0", " ").strip("\r\n ")
        if (coincidencia := _LINEA_CATALOGO.match(linea)) is not None:
            codigo, resto = coincidencia.group(1), self.reparar(limpiar(coincidencia.group(2)))
            if not resto:
                self.ultimo_catalogo = None
                return
            nombre, _, nota = resto.partition("<")
            if codigo not in self.catalogo:
                self.catalogo[codigo] = nombre.strip()
                if nota:
                    self.notas_catalogo[codigo] = "<" + nota
            self.ultimo_catalogo = codigo
            return
        # Continuación de la nota del renglón anterior ("<Cuenta redenominada por el" + "artículo 7 ...>").
        anterior = self.ultimo_catalogo
        if anterior and anterior in self.notas_catalogo and not self.notas_catalogo[anterior].endswith(">"):
            self.notas_catalogo[anterior] += " " + self.reparar(limpiar(linea))

    def soltar_notas(self) -> None:
        """No vino un encabezado: los avisos pendientes eran de la cuenta actual."""
        if self.actual is not None:
            self.actual.notas.extend(self.notas_pendientes)
        self.notas_pendientes = []

    def nota(self, numero: str) -> None:
        self.soltar_notas()
        if self.actual is not None and self.notas_js.get(numero):
            self.actual.notas.append(self.reparar(self.notas_js[numero]))


def _notas_js(notas_js: str) -> dict[str, str]:
    notas = {}
    for numero, contenido in _FUNCION_NOTA.findall(notas_js):
        contenido = contenido.replace('\\"', '"')
        notas[numero] = limpiar(lxml_html.fromstring(f"<div>{contenido}</div>").text_content())
    return notas


def analizar(pagina: str, notas_js: str = "") -> Decreto:
    analizador = _Analizador(_notas_js(notas_js))
    for tipo, valor in _bloques(lxml_html.fromstring(pagina)):
        if tipo == "nota":
            analizador.nota(valor)
        elif tipo == "table":
            analizador.tabla(valor)
        else:
            analizador.parrafo(valor)
    return Decreto(analizador.catalogo, analizador.notas_catalogo, analizador.secciones, analizador.reparaciones)


# --- Filas del CSV ---------------------------------------------------------------------------------------------

COLUMNAS = (
    "codigo",
    "nombre_oficial",
    "descripcion",
    "dinamica_debitos",
    "dinamica_creditos",
    "dinamica_sin_columna",
    "descripcion_de_la_cuenta",
    "nombre_de_la_cuenta",
    "notas_vigencia",
    "existe_en_decreto",
    "fuente",
    "fecha_extraccion",
)
SEPARADOR_ITEMS = "\n"


def fila_csv(codigo: str, decreto: Decreto, fecha: str) -> dict[str, str]:
    """
    Una subcuenta (6 u 8 dígitos) no tiene descripción propia: usa la de su cuenta de 4 dígitos y lo indica en
    descripcion_de_la_cuenta, con el nombre oficial de esa cuenta en nombre_de_la_cuenta (para decidir si ese
    texto corresponde a la subcuenta del catálogo). Si el código o su cuenta no están en el decreto, los campos
    quedan vacíos.
    """
    cuenta = codigo[:4]
    seccion = decreto.secciones.get(cuenta)
    notas = ([decreto.notas_catalogo[codigo]] if codigo in decreto.notas_catalogo else []) + (
        seccion.notas if seccion else []
    )
    return {
        "codigo": codigo,
        "nombre_oficial": decreto.catalogo.get(codigo, ""),
        "descripcion": " ".join(seccion.descripcion) if seccion else "",
        "dinamica_debitos": SEPARADOR_ITEMS.join(seccion.debitos) if seccion else "",
        "dinamica_creditos": SEPARADOR_ITEMS.join(seccion.creditos) if seccion else "",
        "dinamica_sin_columna": SEPARADOR_ITEMS.join(seccion.sin_columna) if seccion else "",
        "descripcion_de_la_cuenta": cuenta if seccion and cuenta != codigo else "",
        "nombre_de_la_cuenta": decreto.catalogo.get(cuenta, "") if seccion and cuenta != codigo else "",
        "notas_vigencia": SEPARADOR_ITEMS.join(notas),
        "existe_en_decreto": "si" if codigo in decreto.catalogo else "no",
        "fuente": URL_DECRETO,
        "fecha_extraccion": fecha,
    }
