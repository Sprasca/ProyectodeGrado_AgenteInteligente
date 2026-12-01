"""Prueba de carga (Fase 8): N facturas distintas llegan a la vez por la API y por la carpeta vigilada.

Mide lo que pide el manual (2.3.4, p. 32): clasificar cada transacción en menos de 3 s y soportar el volumen diario
de una MiPyme del Grupo 2 ("decenas a cientos de transacciones/día") sin pasar de ese umbral.

Corre sobre una BASE TEMPORAL (en el servidor de DATABASE_URL, migrada, sembrada e indexada con el modelo de
embeddings real) que se borra al terminar, como medir_clasificacion.py --cola: la base de trabajo no se toca.
Dentro del mismo proceso, y siempre a través de la composición (el mismo flujo de producción):
- la API real (uvicorn en un puerto libre de 127.0.0.1), a la que se suben las facturas con un usuario AUXILIAR;
- el vigilante real sobre una carpeta temporal, a la que se copian las facturas;
- un trabajador de la cola del LLM (en producción corren dos, en la API y en el vigilante, pero el candado de la base
  deja trabajar a uno solo a la vez).

Las facturas se generan desde facturas/factura_comercio_contado.xml, todas distintas (número, adquirente, valor y
descripción). Las de "solo reglas" llevan una palabra clave de una regla activa; las del LLM, una descripción que
ninguna regla reconoce (las de la calibración de medir_clasificacion.py).

Dos modos de LLM:
- falso (--llm falso --latencia S): responde la primera cuenta recuperada después de S segundos (1,1 s por defecto,
  el promedio medido con Groq en la Fase 6A). Mide la capacidad del sistema sin el límite del proveedor.
- groq (--llm groq): Groq real con GROQ_API_KEY y GROQ_MODELO. Mide el sistema completo con el plan actual (gasta
  tokens de la clave).

Reporta, en total y por canal: facturas por minuto, procesamiento (duracion_clasificacion_ms: el criterio de 3 s que
ya aplica el sistema, sin la espera en la cola), tiempo en cola, tiempo de punta a punta (desde el envío hasta el
evento CLASIFICADA: incluye la subida HTTP o la espera de estabilidad de la carpeta, y la cola), errores y cuántas
superaron 3 s.

Uso:
    uv run python scripts/prueba_carga.py --n 100 --fraccion-llm 0            # solo reglas
    uv run python scripts/prueba_carga.py --n 100 --fraccion-llm 0.3          # mezcladas, LLM falso (1,1 s)
    uv run python scripts/prueba_carga.py --n 300 --fraccion-llm 0.3 --latencia 2
    uv run python scripts/prueba_carga.py --n 100 --fraccion-llm 0.3 --llm groq
    uv run python scripts/prueba_carga.py --n 20 --canal api                  # solo por la API
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import secrets
import shutil
import socket
import statistics
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from base_temporal import crear_base_temporal
from medir_clasificacion import CALIBRACION, PLANTILLA, percentil

import agente.application.clasificar_con_nlp as nlp
import agente.composicion as composicion
from agente.application.puertos.llm import ConsultaLinea, RespuestaLLM, SugerenciaCuenta
from agente.application.registrar_documento import LIMITE_MS
from agente.config import get_settings
from agente.domain.enums import EstadoTransaccion, Rol, TipoEvento
from agente.domain.puc import CatalogoPUC
from agente.infrastructure.conocimiento import embeddings

CANALES = ("api", "carpeta")
LATENCIA_GROQ_MEDIDA_S = 1.1  # LLM promedio con Groq, una factura a la vez (README, Fase 6A)
CENTAVO = Decimal("0.01")


# --- facturas ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Factura:
    numero: str
    canal: str  # "api" o "carpeta"
    con_llm: bool
    descripcion: str
    contenido: bytes


def descripciones_por_regla(catalogo: CatalogoPUC) -> list[str]:
    """Una por palabra clave de cada regla (el catálogo de la base trae solo las activas): la reconoce esa regla."""
    return [
        f"{palabra.capitalize()} pedido"
        for regla in sorted(catalogo.reglas, key=lambda r: r.codigo)
        for palabra in regla.palabras_clave
    ]


def xml_factura(plantilla: str, numero: str, descripcion: str, i: int, fecha: str) -> bytes:
    """La plantilla con otro número, fecha, adquirente, valor (IVA del 19 %) y descripción."""
    base = Decimal(50_000 + (i * 7_919) % 950_000)
    iva = (base * Decimal("0.19")).quantize(CENTAVO)
    total = base + iva
    reemplazos = [
        ("<cbc:ID>FV-1001</cbc:ID>", f"<cbc:ID>{numero}</cbc:ID>"),
        ("<cbc:IssueDate>2025-03-15</cbc:IssueDate>", f"<cbc:IssueDate>{fecha}</cbc:IssueDate>"),
        ("800987654", f"8{(i * 104_729) % 100_000_000:08d}"),
        ("Cliente Ejemplo", f"Cliente de carga {i}"),
        # El total antes que la base y el IVA: "19000.00" también está dentro de "119000.00".
        ("119000.00", f"{total:.2f}"),
        ("100000.00", f"{base:.2f}"),
        ("19000.00", f"{iva:.2f}"),
        ("Venta de mercancía varios productos", descripcion),
    ]
    for viejo, nuevo in reemplazos:
        if viejo not in plantilla:
            raise ValueError(f"La plantilla {PLANTILLA.name} ya no contiene {viejo!r}.")
        plantilla = plantilla.replace(viejo, nuevo)
    return plantilla.encode("utf-8")


def generar_facturas(
    n: int,
    fraccion_llm: float,
    canales: Sequence[str],
    por_regla: Sequence[str],
    semilla: int = 8,
    fecha: str | None = None,
) -> list[Factura]:
    """
    N facturas distintas entre sí, repartidas por turnos entre los canales. En cada canal, round(fraccion_llm * las
    del canal) pasan por el LLM, espaciadas a lo largo de su llegada.
    """
    if not por_regla:
        raise ValueError("No hay reglas activas para generar facturas que se clasifiquen solo con reglas.")
    indices_llm: set[int] = set()
    for c in range(len(canales)):
        del_canal = list(range(c, n, len(canales)))
        con_llm = round(len(del_canal) * fraccion_llm)
        indices_llm |= {del_canal[math.floor(k * len(del_canal) / con_llm)] for k in range(con_llm)}
    azar = random.Random(semilla)
    plantilla = PLANTILLA.read_text(encoding="utf-8")
    fecha = fecha or datetime.now(UTC).date().isoformat()
    marca = secrets.token_hex(3).upper()  # números distintos en cada corrida
    facturas = []
    for i in range(n):
        canal = canales[i % len(canales)]
        llm = i in indices_llm
        base = CALIBRACION[azar.randrange(len(CALIBRACION))][0] if llm else por_regla[azar.randrange(len(por_regla))]
        descripcion = f"{base} {i + 1}"
        numero = f"CARGA-{marca}-{i + 1:04d}"
        facturas.append(Factura(numero, canal, llm, descripcion, xml_factura(plantilla, numero, descripcion, i, fecha)))
    if len({f.contenido for f in facturas}) != n:
        raise AssertionError("Las facturas generadas no son todas distintas.")
    return facturas


# --- el LLM falso -------------------------------------------------------------------------------------------------


def llm_falso(latencia: float) -> Callable[[Sequence[ConsultaLinea]], RespuestaLLM]:
    """Una llamada por factura, como Groq: espera `latencia` y elige la cuenta más parecida de las recuperadas."""

    def sugerir(consultas: Sequence[ConsultaLinea]) -> RespuestaLLM:
        time.sleep(latencia)
        sugerencias = {
            c.id_linea: SugerenciaCuenta(
                cuenta=c.candidatas[0].codigo, confianza=0.85, justificacion="LLM falso de la prueba de carga."
            )
            for c in consultas
            if c.candidatas
        }
        return RespuestaLLM(modelo=f"falso ({latencia:g} s)", sugerencias=sugerencias)

    return sugerir


# --- estadísticas ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Estadistica:
    cantidad: int
    promedio_ms: float
    p95_ms: float
    maximo_ms: float
    sobre_limite: int  # cuántas superaron LIMITE_MS (3 s)


def estadistica(valores_ms: Sequence[float]) -> Estadistica | None:
    if not valores_ms:
        return None
    return Estadistica(
        len(valores_ms),
        statistics.mean(valores_ms),
        percentil(list(valores_ms), 95),
        max(valores_ms),
        sum(1 for v in valores_ms if v > LIMITE_MS),
    )


def _segundos(ms: float) -> str:
    return f"{ms / 1000:.2f} s".replace(".", ",")


def fila(nombre: str, e: Estadistica | None) -> str:
    if e is None:
        return f"| {nombre} | 0 | - | - | - | - |"
    return (
        f"| {nombre} | {e.cantidad} | {_segundos(e.promedio_ms)} | {_segundos(e.p95_ms)} | {_segundos(e.maximo_ms)} "
        f"| {e.sobre_limite} |"
    )


@dataclass
class Resultado:
    """Lo medido de una factura."""

    factura: Factura
    enviada: datetime
    error: str | None = None
    estado: EstadoTransaccion | None = None
    recibida: datetime | None = None
    clasificada: datetime | None = None
    procesamiento_ms: int | None = None
    cola_ms: int | None = None
    sin_sugerencia: str | None = None  # el motivo, si una línea con LLM quedó sin sugerencia

    @property
    def punta_a_punta_ms(self) -> float | None:
        if self.clasificada is None:
            return None
        return (self.clasificada - self.enviada).total_seconds() * 1000


def informe(resultados: Sequence[Resultado], titulo: str) -> str:
    """El informe en Markdown (para la consola y el README)."""
    registrados = [r for r in resultados if r.clasificada is not None]
    errores = Counter(r.error for r in resultados if r.error)
    lineas = [f"### {titulo}", ""]
    if registrados:
        inicio = min(r.enviada for r in resultados)
        fin = max(r.clasificada for r in registrados)
        minutos = (fin - inicio).total_seconds() / 60
        por_minuto = len(registrados) / minutos if minutos else float("inf")
        lineas.append(
            f"- **{len(registrados)} de {len(resultados)} clasificadas en {minutos * 60:.1f} s: "
            f"{por_minuto:.0f} facturas por minuto.**".replace(".", ",", 1)
        )
    estados = Counter(str(r.estado) for r in registrados)
    lineas.append(f"- Estados: {', '.join(f'{e} {c}' for e, c in sorted(estados.items())) or 'ninguno'}.")
    sin_sugerencia = Counter(r.sin_sugerencia for r in resultados if r.sin_sugerencia)
    lineas.append(f"- Errores: {sum(errores.values())}" + (f" ({dict(errores)})" if errores else "") + ".")
    if any(r.factura.con_llm for r in resultados):
        motivos = f" ({'; '.join(f'{m}: {c}' for m, c in sin_sugerencia.items())})" if sin_sugerencia else ""
        lineas.append(f"- Facturas con LLM sin sugerencia: {sum(sin_sugerencia.values())}{motivos}.")
    lineas += [
        "",
        "| Medida | Facturas | Promedio | p95 | Máximo | Más de 3 s |",
        "|---|---:|---:|---:|---:|---:|",
    ]

    def grupo(condicion: Callable[[Resultado], bool]) -> list[Resultado]:
        return [r for r in registrados if condicion(r)]

    reglas, llm = grupo(lambda r: not r.factura.con_llm), grupo(lambda r: r.factura.con_llm)
    filas = [
        ("Procesamiento, todas (criterio de 3 s)", [r.procesamiento_ms for r in registrados]),
        ("Procesamiento, solo reglas", [r.procesamiento_ms for r in reglas]),
        ("Procesamiento, con LLM", [r.procesamiento_ms for r in llm]),
        ("Tiempo en cola del LLM", [r.cola_ms for r in llm]),
        ("Punta a punta, todas", [r.punta_a_punta_ms for r in registrados]),
        ("Punta a punta, solo reglas", [r.punta_a_punta_ms for r in reglas]),
        ("Punta a punta, con LLM", [r.punta_a_punta_ms for r in llm]),
    ]
    for canal in CANALES:
        del_canal = grupo(lambda r, c=canal: r.factura.canal == c)
        if del_canal and len(del_canal) != len(registrados):
            filas.append((f"Punta a punta, por {canal}", [r.punta_a_punta_ms for r in del_canal]))
    for nombre, valores in filas:
        if nombre.endswith("con LLM") or nombre.startswith("Tiempo en cola"):
            if not llm:
                continue
        lineas.append(fila(nombre, estadistica([v for v in valores if v is not None])))
    return "\n".join(lineas)


# --- la corrida ------------------------------------------------------------------------------------------------------


@contextmanager
def _entorno(variables: dict[str, str]) -> Iterator[None]:
    """Variables de entorno de la corrida; al salir quedan como estaban."""
    anteriores = {k: os.environ.get(k) for k in variables}
    os.environ.update(variables)
    get_settings.cache_clear()
    try:
        yield
    finally:
        for k, v in anteriores.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _arrancar_api(puerto: int):
    import uvicorn

    from agente.api.main import app

    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="warning"))
    hilo = threading.Thread(target=servidor.run, name="api", daemon=True)
    hilo.start()
    limite = time.monotonic() + 30
    while not servidor.started:
        if not hilo.is_alive() or time.monotonic() > limite:
            raise RuntimeError("La API de la prueba no arrancó.")
        time.sleep(0.05)
    return servidor, hilo


def _enviar_por_api(cliente, url: str, token: str, factura: Factura) -> str | None:
    """None si la API la registró; si no, el error."""
    try:
        r = cliente.post(
            f"{url}/facturas/clasificar",
            headers={"Authorization": f"Bearer {token}"},
            files={"archivo": (f"{factura.numero}.xml", factura.contenido, "application/xml")},
        )
    except Exception as exc:  # tiempo agotado, conexión rechazada...
        return f"API: {type(exc).__name__}"
    if r.status_code != 200:
        return f"API: HTTP {r.status_code}"
    return None


def _copiar_a_la_carpeta(entrada: Path, temporal: Path, factura: Factura) -> None:
    """Como un sistema de facturación: escribe el archivo fuera y lo mueve a la carpeta vigilada."""
    origen = temporal / f"{factura.numero}.xml"
    origen.write_bytes(factura.contenido)
    os.replace(origen, entrada / origen.name)


def _sin_sugerencia(detalle_lineas: Sequence[dict]) -> str | None:
    """
    El motivo, si una línea que pasó por el LLM quedó sin sugerencia: salió de la cola por sus límites, falló el LLM
    o el LLM no propuso una cuenta. None si todas tienen la suya.
    """
    for linea in detalle_lineas:
        evidencia = linea.get("evidencia") or {}
        if evidencia.get("motivo") and not evidencia.get("llm"):
            return str(evidencia["motivo"])[:80]
    return None


def correr(args: argparse.Namespace) -> list[Resultado]:
    import httpx

    from agente.application.recepcion import ConfiguracionRecepcion
    from agente.infrastructure.db.repositorio import sembrar_desde_csv
    from agente.infrastructure.db.session import fabrica_compartida
    from agente.interfaces.vigilante.vigilante import VigilanteEntrada

    carpeta = Path(tempfile.mkdtemp(prefix="prueba_carga_"))
    entrada, fuera = carpeta / "entrada", carpeta / "por_copiar"
    entrada.mkdir()
    fuera.mkdir()
    variables = {
        "FUENTE_CATALOGO": "bd",
        "DIRECTORIO_ENTRADA": str(entrada),
        "DIRECTORIO_FACTURAS": str(entrada),
        "RAIZ_CARPETAS_VIGILADAS": str(entrada),
        "DIRECTORIO_RECIBIDOS": str(entrada / "recibidos"),
        "DIRECTORIO_NO_RECIBIDOS": str(entrada / "no_recibidos"),
        # La prueba arranca su propio trabajador de la cola y precalienta el modelo antes de medir.
        "COLA_LLM_TRABAJADOR": "false",
        "PRECALENTAR_EMBEDDINGS": "false",
    }
    contexto_anterior = nlp.contexto_por_defecto
    detener = threading.Event()
    hilos: list[threading.Thread] = []
    servidor = None
    with _entorno(variables):
        borrar = crear_base_temporal("agente_carga")
        try:
            settings = get_settings()
            sembrar_desde_csv(settings.directorio_puc, fabrica_sesiones=fabrica_compartida())
            embeddings.generador_por_defecto().vectores(["precalentamiento"])  # carga el modelo antes de medir
            composicion.indexacion_por_defecto(settings)()
            contexto = composicion.contexto_por_defecto()
            if args.llm == "falso":
                contexto = replace(contexto, sugeridor=llm_falso(args.latencia))
            nlp.contexto_por_defecto = lambda: contexto  # lo que usan la recepción y la cola

            contrasena = secrets.token_urlsafe(24)
            composicion.repositorio_usuarios().crear("prueba_carga", "Prueba de carga", contrasena, Rol.AUXILIAR)
            puerto = _puerto_libre()
            servidor, hilo_api = _arrancar_api(puerto)
            hilos.append(hilo_api)
            trabajador = composicion.trabajador_por_defecto(settings)
            hilos.append(threading.Thread(target=trabajador.ejecutar, args=(detener,), name="cola-llm", daemon=True))
            receptor = composicion.receptor_por_defecto(ConfiguracionRecepcion.desde_settings(settings))
            vigilante = VigilanteEntrada(receptor, intervalo=args.intervalo)
            hilos.append(threading.Thread(target=vigilante.ejecutar, args=(detener,), name="vigilante", daemon=True))
            for hilo in hilos[1:]:
                hilo.start()

            url = f"http://127.0.0.1:{puerto}"
            limites = httpx.Limits(max_connections=args.n, max_keepalive_connections=args.n)
            with httpx.Client(timeout=args.timeout_http, limits=limites) as cliente:
                r = cliente.post(f"{url}/auth/token", data={"username": "prueba_carga", "password": contrasena})
                r.raise_for_status()
                token = r.json()["access_token"]
                canales = CANALES if args.canal == "ambos" else (args.canal,)
                catalogo = composicion.catalogo_por_defecto()
                facturas = generar_facturas(args.n, args.fraccion_llm, canales, descripciones_por_regla(catalogo))
                time.sleep(1)  # que el vigilante ya observe la carpeta
                resultados = _enviar_todas(facturas, cliente, url, token, entrada, fuera)
            _esperar(resultados, entrada, args.espera_maxima)
            _medir(resultados, entrada)
            return resultados
        finally:
            detener.set()
            if servidor is not None:
                servidor.should_exit = True
            for hilo in hilos:
                hilo.join(timeout=30)
            nlp.contexto_por_defecto = contexto_anterior
            borrar()
            shutil.rmtree(carpeta, ignore_errors=True)


def _enviar_todas(facturas, cliente, url, token, entrada, fuera) -> list[Resultado]:
    """Todas a la vez: un hilo por factura, que esperan juntos en una barrera."""
    barrera = threading.Barrier(len(facturas))
    resultados: list[Resultado | None] = [None] * len(facturas)

    def enviar(i: int, factura: Factura) -> None:
        barrera.wait()
        enviada = datetime.now(UTC)
        if factura.canal == "api":
            error = _enviar_por_api(cliente, url, token, factura)
        else:
            _copiar_a_la_carpeta(entrada, fuera, factura)
            error = None
        resultados[i] = Resultado(factura, enviada, error)

    hilos = [threading.Thread(target=enviar, args=(i, f)) for i, f in enumerate(facturas)]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    return [r for r in resultados if r is not None]


def _esperar(resultados: Sequence[Resultado], entrada: Path, espera_maxima: float) -> None:
    """Hasta que no quede nada en la carpeta ni en la cola del LLM, y cada factura enviada tenga su transacción."""
    repositorio = composicion.repositorio_transacciones()
    esperadas = sum(1 for r in resultados if r.error is None)
    limite = time.monotonic() + espera_maxima
    siguiente_aviso = time.monotonic() + 15
    while time.monotonic() < limite:
        en_carpeta = len(list(entrada.glob("*.xml")))
        no_recibidas = len(list((entrada / "no_recibidos").glob("*.xml")))
        transacciones = repositorio.listar()
        en_cola = sum(1 for t in transacciones if t.estado is EstadoTransaccion.EN_COLA_LLM)
        if not en_carpeta and not en_cola and len(transacciones) + no_recibidas >= esperadas:
            return
        if time.monotonic() >= siguiente_aviso:
            print(f"  ... {len(transacciones)} registradas, {en_cola} en la cola del LLM, {en_carpeta} en la carpeta.")
            siguiente_aviso += 15
        time.sleep(1)
    print(f"  Se agotó la espera de {espera_maxima:.0f} s: lo que falte cuenta como error.")


def _medir(resultados: Sequence[Resultado], entrada: Path) -> None:
    """Completa cada resultado con su transacción y sus eventos; lo que no llegó queda como error."""
    repositorio = composicion.repositorio_transacciones()
    por_numero = {t.numero_factura: t for t in repositorio.listar()}
    motivos = {}
    for archivo in (entrada / "no_recibidos").glob("*.motivo.json"):
        datos = json.loads(archivo.read_text(encoding="utf-8"))
        motivos[archivo.name.split(".")[0]] = f"carpeta: {datos.get('tipo_error') or 'no recibida'}"
    for r in resultados:
        t = por_numero.get(r.factura.numero)
        if t is None:
            r.error = r.error or motivos.get(r.factura.numero, "sin registrar")
            continue
        eventos = repositorio.eventos(t.id)
        recibidas = [e.fecha for e in eventos if e.tipo is TipoEvento.RECIBIDA and e.fecha]
        clasificadas = [e.fecha for e in eventos if e.tipo is TipoEvento.CLASIFICADA and e.fecha]
        r.estado = t.estado
        r.recibida = min(recibidas) if recibidas else None
        r.clasificada = max(clasificadas) if clasificadas else None
        r.procesamiento_ms = t.duracion_clasificacion_ms
        r.cola_ms = t.duracion_cola_ms
        r.sin_sugerencia = _sin_sugerencia(t.detalle_lineas) if r.factura.con_llm else None
        if r.clasificada is None:
            r.error = r.error or "sin clasificar"


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows no siempre escribe en UTF-8
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=100, help="facturas (100 por defecto)")
    parser.add_argument("--fraccion-llm", type=float, default=0.3, help="fracción que pasa por el LLM (0,3)")
    parser.add_argument("--llm", choices=["falso", "groq"], default="falso")
    parser.add_argument("--latencia", type=float, default=LATENCIA_GROQ_MEDIDA_S, help="segundos del LLM falso")
    parser.add_argument("--canal", choices=["ambos", *CANALES], default="ambos")
    parser.add_argument("--intervalo", type=float, default=5.0, help="segundos entre revisiones del vigilante (5)")
    parser.add_argument("--timeout-http", type=float, default=120.0)
    parser.add_argument("--espera-maxima", type=float, default=3600.0, help="segundos máximos hasta que terminen")
    args = parser.parse_args(argv)
    if args.n < 1 or not 0 <= args.fraccion_llm <= 1:
        parser.error("--n debe ser positivo y --fraccion-llm estar entre 0 y 1.")
    if args.llm == "groq" and not get_settings().groq_api_key:
        parser.error("--llm groq necesita GROQ_API_KEY en el .env.")

    latencia = f"{args.latencia:g}".replace(".", ",")
    modo = f"Groq real ({get_settings().groq_modelo})" if args.llm == "groq" else f"LLM falso de {latencia} s"
    if args.fraccion_llm == 0:
        modo = "sin LLM (solo reglas)"
    canales = "API y carpeta, mitad y mitad" if args.canal == "ambos" else f"solo {args.canal}"
    titulo = f"{args.n} facturas, {args.fraccion_llm * 100:g} % con LLM; {modo}; {canales}"
    print(f"Prueba de carga: {titulo}. Preparando la base temporal...", flush=True)
    resultados = correr(args)
    print()
    print(informe(resultados, titulo))
    return 0 if all(r.error is None for r in resultados) else 1


if __name__ == "__main__":
    sys.exit(main())
