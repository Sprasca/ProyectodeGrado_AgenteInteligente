"""Diagnóstico de cobertura: qué impide que cada factura de una carpeta termine con un asiento propuesto.

Por cada XML (también los que vienen dentro de un .zip, leídos en memoria):

1. Clasificación con las reglas (sin LLM), como la haría el agente: estado y motivos.
2. Asiento con cuentas provisionales: a las líneas sin regla (o ambiguas) les asigna una cuenta provisional
   (4135 si la descripción parece un bien; 4145 si parece un servicio de transporte o comunicaciones; 4170 si
   parece otro servicio, incluidas las suscripciones y el entretenimiento), marcada como «provisional», y pasa
   la factura por verificar_cuadre y armar_asiento. Así se ven los bloqueos del asiento que hoy quedan ocultos
   detrás de «ninguna regla coincide».

Al final imprime los motivos agrupados por tipo, con su conteo, y las descripciones sin regla.

No escribe en la base de datos ni mueve archivos. No imprime datos del adquirente (ni su identificación, ni
correos ni teléfonos): de cada factura solo el número, el emisor y las descripciones de las líneas.

Uso:
    uv run python scripts/diagnostico_facturas.py datos_reales/
    uv run python scripts/diagnostico_facturas.py tests/fixtures facturas
    uv run python scripts/diagnostico_facturas.py datos_reales/ --bd     # catálogo de la base (solo lectura)
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from agente.domain.asiento import AsientoContable
from agente.domain.asiento_venta import armar_asiento, verificar_cuadre
from agente.domain.clasificador import clasificar
from agente.domain.enums import EstadoLinea, TipoDocumento
from agente.domain.errors import AsientoInvalidoError, CuentaNoExisteError
from agente.domain.factura import Factura
from agente.domain.puc import CatalogoPUC, palabras
from agente.domain.texto import pesos
from agente.infrastructure.dian.documentos import leer_documento
from agente.infrastructure.roles_cuentas import catalogo_desde_csv

RAIZ = Path(__file__).resolve().parents[1]

# Heurística de la cuenta provisional (solo para el diagnóstico, nunca para el asiento real).
_SERVICIO_COMUNICACIONES = {
    "recarga", "recargas", "movil", "datos", "minutos", "internet", "telefonia", "celular",
    "transporte", "flete", "fletes", "envio", "envios", "mensajeria", "domicilio", "domicilios", "encomienda",
}  # fmt: skip
_SERVICIO_OTRO = {
    "servicio", "servicios", "mantenimiento", "reparacion", "instalacion", "asesoria", "consultoria", "honorarios",
    "arriendo", "alquiler", "mensualidad", "comision", "soporte", "capacitacion", "afiliacion",
    # suscripciones y entretenimiento
    "suscripcion", "suscripciones", "premium", "streaming", "membresia", "membresias", "entretenimiento",
}  # fmt: skip


def cuenta_provisional(descripcion: str) -> tuple[str, str]:
    """(cuenta, por qué) según si la descripción parece un bien o un servicio."""
    tokens = set(palabras(descripcion))
    if tokens & _SERVICIO_COMUNICACIONES:
        return "4145", "parece servicio de transporte o comunicaciones"
    if tokens & _SERVICIO_OTRO or tokens & {"plan", "planes"}:
        return "4170", "parece otro servicio (suscripción, entretenimiento...)"
    return "4135", "parece un bien"


# --- agrupación de motivos por tipo ----------------------------------------------------------------------------

_TIPOS: list[tuple[str, re.Pattern[str]]] = [
    ("Línea sin regla", re.compile(r"ninguna regla coincide")),
    ("Línea ambigua", re.compile(r"es ambigua entre")),
    ("Ninguna línea clasificada", re.compile(r"Ninguna línea pudo clasificarse")),
    ("La factura no cuadra con lo que informa", re.compile(r"no cuadra con lo que informa")),
    ("INC sin cuenta", re.compile(r"impuesto nacional al consumo \(INC\)")),
    ("Tributo {0} sin contabilizar", re.compile(r"tributo con código (\w+)")),
    ("Retención {0} sin contabilizar", re.compile(r"retención con código (\w+)")),
    ("Descuento al pie en factura con servicios", re.compile(r"Descuento al pie .* con servicios")),
    ("Cargo al pie sin cuenta", re.compile(r"Cargo al pie")),
    ("Anticipo sin cuenta", re.compile(r"Anticipo \(PrepaidAmount\)")),
    ("Redondeo sin cuenta", re.compile(r"Redondeo del total")),
    ("IVA sin separar entre bienes y servicios", re.compile(r"vende bienes y servicios y no informa el IVA")),
    ("Descuento condicionado", re.compile(r"descuento condicionado")),
    ("Rol {0} sin cuenta", re.compile(r"No hay cuenta para el rol '(\w+)'")),
    ("Cuenta inexistente en el catálogo", re.compile(r"no existe en el catálogo")),
    ("El asiento no cuadra (débitos ≠ créditos)", re.compile(r"Asiento descuadrado|al menos dos partidas")),
    ("Documento no es de venta", re.compile(r"no es de venta")),
    ("Factura sin número", re.compile(r"Factura sin número")),
    ("Descuento al pie que repite los de las líneas (aviso)", re.compile(r"repite los descuentos de las líneas")),
    ("Descuentos que no coinciden con ninguna lectura", re.compile(r"no coinciden con ninguna lectura")),
    ("Descuento al pie que no se puede leer", re.compile(r"no se puede saber si el descuento al pie")),
    ("Confianza bajo el umbral", re.compile(r"por debajo del umbral")),
]


def tipo_de_motivo(motivo: str) -> str:
    for nombre, patron in _TIPOS:
        if m := patron.search(motivo):
            return nombre.format(*m.groups())
    return "Otro: " + motivo[:80]


# --- lectura ----------------------------------------------------------------------------------------------------


def documentos(carpeta: Path) -> list[tuple[str, bytes]]:
    """(nombre, contenido) de cada .xml de la carpeta (recursivo), incluidos los de los .zip, en memoria."""
    salida: list[tuple[str, bytes]] = []
    for ruta in sorted(p for p in carpeta.rglob("*") if p.is_file()):
        nombre = ruta.relative_to(carpeta).as_posix()
        if ruta.suffix.lower() == ".xml":
            salida.append((nombre, ruta.read_bytes()))
        elif ruta.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(BytesIO(ruta.read_bytes())) as z:
                    for miembro in sorted(z.namelist()):
                        if miembro.lower().endswith(".xml"):
                            salida.append((f"{nombre}!{miembro}", z.read(miembro)))
            except zipfile.BadZipFile:
                salida.append((nombre, b""))
    return salida


# --- diagnóstico de una factura -------------------------------------------------------------------------------


@dataclass
class Diagnostico:
    nombre: str
    factura: Factura | None = None
    error: str = ""
    estado_reglas: str = ""
    motivos_reglas: list[str] = field(default_factory=list)
    # (línea, descripción, cuenta provisional, por qué)
    provisionales: list[tuple[str, str, str, str]] = field(default_factory=list)
    sin_regla: list[str] = field(default_factory=list)
    bloqueos: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    arma_asiento: bool = False
    partidas: list[str] = field(default_factory=list)


def diagnosticar(nombre: str, contenido: bytes, catalogo: CatalogoPUC) -> Diagnostico:
    d = Diagnostico(nombre)
    try:
        factura = leer_documento(contenido, TipoDocumento.XML)
    except Exception as exc:  # un archivo defectuoso no detiene a los demás
        d.error = f"No se pudo leer: {exc}"
        return d
    d.factura = factura

    resultado = clasificar(factura, catalogo)
    d.estado_reglas = resultado.estado.value
    d.motivos_reglas = list(resultado.motivos_alerta)

    cuentas: dict[str, str] = {}
    for linea in resultado.lineas:
        if linea.cuenta_ingreso:
            cuentas[linea.id_linea] = linea.cuenta_ingreso
            continue
        cuenta, porque = cuenta_provisional(linea.descripcion)
        cuentas[linea.id_linea] = cuenta
        d.provisionales.append((linea.id_linea, linea.descripcion, cuenta, porque))
        if linea.estado is EstadoLinea.SIN_REGLA:
            d.sin_regla.append(linea.descripcion)

    if not factura.es_venta:
        d.bloqueos.append(f"Tipo de documento {factura.tipo_documento!r} no es de venta (RN01).")
        return d
    d.bloqueos += verificar_cuadre(factura)
    if d.bloqueos:
        return d
    try:
        propuesta = armar_asiento(factura, catalogo, cuentas)
    except CuentaNoExisteError as exc:
        d.bloqueos.append(str(exc))
        return d
    d.avisos = list(propuesta.avisos)
    d.bloqueos += propuesta.bloqueos
    if d.bloqueos:
        return d
    try:
        for p in propuesta.partidas:
            catalogo.obtener(p.cuenta)
        AsientoContable(propuesta.partidas)
    except (CuentaNoExisteError, AsientoInvalidoError) as exc:
        d.bloqueos.append(str(exc))
        return d
    d.arma_asiento = True
    d.partidas = [
        f"{p.naturaleza.value:7} {p.cuenta:9} {pesos(p.valor):>14}  {p.descripcion}" for p in propuesta.partidas
    ]
    return d


# --- reporte ----------------------------------------------------------------------------------------------------


def imprimir(d: Diagnostico) -> None:
    print(f"\n=== {d.nombre}")
    if d.factura is None:
        print(f"  {d.error}")
        return
    f = d.factura
    print(f"  Número: {f.numero} · Emisor: {f.emisor.nombre or '(sin nombre)'} (NIT {f.emisor.nit or '—'})")
    print(f"  Líneas: {len(f.lineas)} · Total a pagar: {pesos(f.total_a_pagar)}")
    print(f"  Con las reglas: {d.estado_reglas}")
    for m in d.motivos_reglas:
        print(f"    - {m}")
    for lid, desc, cuenta, porque in d.provisionales:
        print(f"  Línea {lid} «{desc}» → {cuenta} (provisional: {porque})")
    print(f"  Asiento con provisionales: {'SE ARMA' if d.arma_asiento else 'NO SE ARMA'}")
    for b in d.bloqueos:
        print(f"    - bloqueo: {b}")
    for partida in d.partidas:
        print(f"    {partida}")
    for a in d.avisos:
        print(f"    - aviso: {a}")


def resumen(diagnosticos: list[Diagnostico]) -> None:
    leidas = [d for d in diagnosticos if d.factura is not None]
    print("\n" + "=" * 100)
    print("RESUMEN")
    print(f"  Archivos: {len(diagnosticos)} · leídos: {len(leidas)} · ilegibles: {len(diagnosticos) - len(leidas)}")
    aprobadas = sum(d.estado_reglas == "APROBADA_AUTOMATICA" for d in leidas)
    print(f"  Con las reglas, sin LLM: {aprobadas} aprobadas automáticamente, {len(leidas) - aprobadas} en alerta")
    armadas = sum(d.arma_asiento for d in leidas)
    print(f"  Con cuentas provisionales en las líneas sin regla: {armadas} arman asiento, {len(leidas) - armadas} no")

    def agrupar(titulo: str, motivos: list[str]) -> None:
        print(f"\n  {titulo}")
        conteo = Counter(tipo_de_motivo(m) for m in motivos)
        if not conteo:
            print("    (ninguno)")
        for tipo, n in conteo.most_common():
            print(f"    {n:4d}  {tipo}")

    agrupar("Motivos con las reglas (sin LLM), por tipo:", [m for d in leidas for m in d.motivos_reglas])
    agrupar("Bloqueos del asiento con cuentas provisionales, por tipo:", [b for d in leidas for b in d.bloqueos])
    agrupar("Avisos del asiento con cuentas provisionales, por tipo:", [a for d in leidas for a in d.avisos])
    agrupar("Archivos ilegibles:", [d.error for d in diagnosticos if d.factura is None])

    sin_regla = Counter(desc for d in leidas for desc in d.sin_regla)
    print(f"\n  Descripciones sin regla ({len(sin_regla)} distintas):")
    for desc, n in sin_regla.most_common():
        print(f"    {n:4d}  {desc}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("carpetas", nargs="+", type=Path, help="carpetas con XML (y .zip) de facturas, o archivos")
    parser.add_argument(
        "--bd", action="store_true", help="catálogo de la base de datos (solo lectura); por defecto data/puc"
    )
    args = parser.parse_args()

    if args.bd:
        from agente.composicion import catalogo_por_defecto

        catalogo = catalogo_por_defecto()
    else:
        catalogo = catalogo_desde_csv(RAIZ / "data" / "puc")

    diagnosticos: list[Diagnostico] = []
    for carpeta in args.carpetas:
        if carpeta.is_file():
            pares = [(carpeta.name, carpeta.read_bytes())]
            carpeta = carpeta.parent
        elif carpeta.is_dir():
            pares = documentos(carpeta)
        else:
            print(f"No existe: {carpeta}", file=sys.stderr)
            return 2
        for nombre, contenido in pares:
            d = diagnosticar(f"{carpeta.as_posix().rstrip('/')}/{nombre}", contenido, catalogo)
            imprimir(d)
            diagnosticos.append(d)
    resumen(diagnosticos)
    return 0


if __name__ == "__main__":
    sys.exit(main())
