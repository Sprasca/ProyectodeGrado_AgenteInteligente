"""Mide la clasificación de punta a punta con Groq real y el modelo de embeddings real, y ayuda a calibrar
SIMILITUD_MINIMA. No guarda nada en la base (solo lee la base de conocimiento ya indexada).

Clasifica:
- las facturas XML de tests/fixtures/ y facturas/;
- un conjunto de calibración SINTÉTICO: facturas generadas desde facturas/factura_comercio_contado.xml con
  descripciones que ninguna regla reconoce (pasan por el LLM), cada una con la cuenta que se espera. Las
  cuentas esperadas son un criterio provisional: deben revisarse con el contador y reemplazarse por facturas
  reales.

Requisitos: base migrada, sembrada e indexada (scripts/indexar_puc.py), FUENTE_CATALOGO=bd y GROQ_API_KEY.

Uso:
    uv run python scripts/medir_clasificacion.py                    # tiempos y calibración
    uv run python scripts/medir_clasificacion.py --repeticiones 3   # cada factura 3 veces
    uv run python scripts/medir_clasificacion.py --pausa 20         # espera 20 s antes de cada factura con LLM

Simulación de carga (--cola N): N facturas llegan juntas a la cola del LLM y un trabajador la vacía, con
las esperas reales de Groq (429). Corre sobre una BASE TEMPORAL (creada en el mismo servidor de DATABASE_URL,
migrada, sembrada e indexada con el modelo real) que se borra al terminar: la base de trabajo no se toca.

    uv run python scripts/medir_clasificacion.py --cola 30
    uv run python scripts/medir_clasificacion.py --cola 30 --modelo llama-3.3-70b-versatile

--pausa separa la latencia de Groq de su límite de tokens por minuto: sin pausa, en el plan gratuito
(8.000 tokens por minuto, unos 2.000 por factura) desde la quinta factura seguida Groq responde 429 y el SDK
reintenta después de esperar, así que el tiempo medido incluye esa espera.
"""

from __future__ import annotations

import argparse
import os
import statistics
import time
import uuid
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import agente.application.clasificar_con_nlp as nlp
import agente.composicion as composicion
from agente.application.registrar_documento import LIMITE_MS, clasificar_documento
from agente.config import get_settings
from agente.domain.enums import EstadoLinea, TipoDocumento
from agente.infrastructure.conocimiento.embeddings import generador_por_defecto

RAIZ = Path(__file__).resolve().parents[1]
PLANTILLA = RAIZ / "facturas" / "factura_comercio_contado.xml"
DESCRIPCION_PLANTILLA = "Venta de mercancía varios productos"

# (descripción sin palabras clave de las reglas, cuenta esperada). Criterio provisional, por revisar.
CALIBRACION = [
    ("Servicio de grúa para vehículos varados", "4145"),
    ("Encomienda nacional de paquetes", "4145"),
    ("Venta de electrodomésticos y muebles para el hogar", "4135"),
    ("Venta de cemento y varillas de construcción", "4135"),
    ("Venta de calzado deportivo", "4135"),
    ("Cena de gala para cien invitados", "4140"),
    ("Desayuno buffet para huéspedes del hotel", "4140"),
    ("Arrendamiento de bodega por un mes", "4155"),
    ("Asistencia técnica en contabilidad tributaria", "4155"),
    ("Corte de cabello y manicure", "4170"),
    ("Lavado de alfombras y cortinas", "4170"),
]


def facturas_de_prueba() -> list[tuple[str, bytes, str | None]]:
    """(nombre, contenido, cuenta esperada o None)."""
    archivos = sorted({*RAIZ.glob("tests/fixtures/*.xml"), *RAIZ.glob("facturas/*.xml")})
    facturas = [(f.relative_to(RAIZ).as_posix(), f.read_bytes(), None) for f in archivos]
    plantilla = PLANTILLA.read_text(encoding="utf-8")
    assert plantilla.count("FV-1001") == 1 and plantilla.count(DESCRIPCION_PLANTILLA) == 1
    for i, (descripcion, esperada) in enumerate(CALIBRACION, 1):
        xml = plantilla.replace("FV-1001", f"CAL-{i:03d}").replace(DESCRIPCION_PLANTILLA, descripcion)
        facturas.append((f"calibracion/CAL-{i:03d} «{descripcion}»", xml.encode("utf-8"), esperada))
    return facturas


def percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, max(0, round(p / 100 * (len(ordenados) - 1))))]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repeticiones", type=int, default=1)
    parser.add_argument("--pausa", type=float, default=0, help="segundos de espera antes de cada factura con LLM")
    parser.add_argument("--cola", type=int, default=0, help="simula N facturas que llegan juntas a la cola del LLM")
    parser.add_argument("--modelo", help="GROQ_MODELO para esta medición (por defecto, el de la configuración)")
    args = parser.parse_args(argv)
    if args.modelo:
        os.environ["GROQ_MODELO"] = args.modelo
        get_settings.cache_clear()
    if args.cola:
        return simular_cola(args.cola)
    settings = get_settings()

    inicio = time.perf_counter()
    generador_por_defecto().precalentar()
    carga_ms = round((time.perf_counter() - inicio) * 1000)
    # Sin compuerta, para ver la similitud de todas las elecciones del LLM (la calibración la decide).
    contexto = replace(nlp.contexto_por_defecto(), similitud_minima=0.0)
    nlp.contexto_por_defecto = lambda: contexto  # el que usa clasificar_documento

    print(f"Modelo de embeddings {settings.embeddings_modelo}: cargado en {carga_ms} ms (una vez por proceso).")
    print(f"LLM {settings.groq_modelo}; RAG_K={contexto.k}; tope {contexto.tope}; umbral {settings.umbral_confianza}.")
    print(
        "\n| Factura | Total ms | LLM ms | Embeddings ms | Estado | Línea → cuenta (similitud, confianza Groq) "
        "| Esperada (similitud, posición) |"
    )
    print("|---|---|---|---|---|---|---|")
    totales, llm, emb = [], [], []
    acertadas, erradas = [], []
    # Independiente del LLM: la similitud de la cuenta esperada (la que evaluaría la compuerta si el LLM
    # acierta) y la de la mejor cuenta equivocada entre las recuperadas.
    esperadas, mejores_erradas, fuera_de_k = [], [], 0
    for _ in range(args.repeticiones):
        for nombre, contenido, esperada in facturas_de_prueba():
            if args.pausa and esperada:
                time.sleep(args.pausa)
            r = clasificar_documento(contenido, TipoDocumento.XML, usar_nlp=True)
            t = r.tiempos
            totales.append(t.total_ms)
            if t.llm_ms:
                llm.append(t.llm_ms)
                emb.append(t.embeddings_ms)
            detalle = []
            etiqueta = esperada or ""
            for linea in r.lineas:
                ev = linea.evidencia or {}
                fragmentos = ev.get("fragmentos") or []
                if esperada and fragmentos:
                    por_cuenta = {f["cuenta"]: f["similitud"] for f in fragmentos}
                    if esperada in por_cuenta:
                        esperadas.append(por_cuenta[esperada])
                        posicion = [f["cuenta"] for f in fragmentos].index(esperada) + 1
                        etiqueta = f"{esperada} ({por_cuenta[esperada]:.4f}, {posicion}.ª)"
                    else:
                        fuera_de_k += 1
                        etiqueta = f"{esperada} (no recuperada)"
                    otras = [v for k, v in por_cuenta.items() if k != esperada]
                    if otras:
                        mejores_erradas.append(max(otras))
                sugerida = (ev.get("llm") or {}).get("cuenta")
                if linea.estado is EstadoLinea.CLASIFICADA:
                    detalle.append(f"{linea.id_linea} → {linea.cuenta_ingreso} (regla {linea.regla})")
                elif sugerida:
                    similitud = ev.get("similitud_cuenta_elegida")
                    detalle.append(f"{linea.id_linea} → {sugerida} ({similitud}, {ev['llm']['confianza']})")
                    if esperada and similitud is not None:
                        (acertadas if sugerida == esperada else erradas).append(similitud)
                else:
                    detalle.append(f"{linea.id_linea} → sin cuenta ({ev.get('motivo', linea.estado)})")
            print(
                f"| {nombre} | {t.total_ms} | {t.llm_ms} | {t.embeddings_ms} | {r.estado} | {'; '.join(detalle)} | "
                f"{etiqueta} |"
            )

    print(
        f"\nClasificaciones: {len(totales)}. Total: promedio {statistics.mean(totales):.0f} ms, "
        f"máximo {max(totales)} ms, p95 {percentil(totales, 95)} ms; por encima de {LIMITE_MS} ms: "
        f"{sum(1 for x in totales if x > LIMITE_MS)}."
    )
    if llm:
        print(
            f"Con LLM ({len(llm)}): LLM promedio {statistics.mean(llm):.0f} ms, máximo {max(llm)} ms; "
            f"embeddings promedio {statistics.mean(emb):.0f} ms, máximo {max(emb)} ms."
        )
    if esperadas or fuera_de_k:
        print(
            f"\nBúsqueda (sin LLM): la cuenta esperada quedó entre las {contexto.k} recuperadas en {len(esperadas)} "
            f"de {len(esperadas) + fuera_de_k} líneas."
        )
        print(
            f"  Similitud de la cuenta esperada: mín {min(esperadas):.4f}, p25 {percentil(esperadas, 25):.4f}, "
            f"mediana {statistics.median(esperadas):.4f}, máx {max(esperadas):.4f}."
        )
        print(
            f"  Similitud de la mejor cuenta equivocada: mín {min(mejores_erradas):.4f}, "
            f"mediana {statistics.median(mejores_erradas):.4f}, máx {max(mejores_erradas):.4f}."
        )
        print(f"  Esperada, ordenadas: {', '.join(f'{x:.4f}' for x in sorted(esperadas))}.")
        print(f"  Mejor equivocada, ordenadas: {', '.join(f'{x:.4f}' for x in sorted(mejores_erradas))}.")
    if acertadas or erradas:
        print(f"\nCalibración: {len(acertadas)} acertadas, {len(erradas)} erradas.")
        if acertadas:
            print(
                f"  Similitud de las acertadas: mín {min(acertadas):.4f}, p25 {percentil(acertadas, 25):.4f}, "
                f"mediana {statistics.median(acertadas):.4f}, máx {max(acertadas):.4f}."
            )
        if erradas:
            print(f"  Similitud de las erradas: {', '.join(f'{x:.4f}' for x in sorted(erradas))}.")
    return 0


def _base_temporal():
    """Base vacía y migrada en el servidor de DATABASE_URL, que pasa a apuntar a ella. Devuelve cómo borrarla."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    from agente.infrastructure.db.session import fabrica_compartida

    original = make_url(get_settings().database_url)
    nombre = f"agente_medicion_{uuid.uuid4().hex[:12]}"
    administracion = create_engine(original, isolation_level="AUTOCOMMIT")
    with administracion.connect() as conexion:
        conexion.execute(text(f'CREATE DATABASE "{nombre}"'))
    os.environ["DATABASE_URL"] = original.set(database=nombre).render_as_string(hide_password=False)
    get_settings.cache_clear()
    fabrica_compartida.cache_clear()
    composicion.catalogo_por_defecto.cache_clear()
    composicion.contexto_por_defecto.cache_clear()
    alembic = Config(str(RAIZ / "alembic.ini"))
    alembic.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(alembic, "head")

    def borrar():
        fabrica = fabrica_compartida()
        fabrica.kw["bind"].dispose()
        fabrica_compartida.cache_clear()
        with administracion.connect() as conexion:
            conexion.execute(text(f'DROP DATABASE IF EXISTS "{nombre}" WITH (FORCE)'))
        administracion.dispose()

    return borrar


def simular_cola(n: int) -> int:
    """N facturas sintéticas llegan juntas; un trabajador vacía la cola con las esperas reales de Groq."""
    from agente.application.cola_llm import TrabajadorColaLLM, atender_item, politica_desde
    from agente.composicion import indexacion_por_defecto, procesador_por_defecto
    from agente.domain.cola_llm import Reintentar
    from agente.infrastructure.db.cola_llm import ColaLLMSQL
    from agente.infrastructure.db.repositorio import sembrar_desde_csv
    from agente.infrastructure.db.session import fabrica_compartida
    from agente.infrastructure.db.transacciones import RepositorioSQL

    borrar = _base_temporal()
    try:
        settings = get_settings()
        sembrar_desde_csv(settings.directorio_puc, fabrica_sesiones=fabrica_compartida())
        generador_por_defecto().precalentar()
        indexacion_por_defecto(settings)()
        plantilla = PLANTILLA.read_text(encoding="utf-8")
        esperadas = {}
        procesar = procesador_por_defecto(usar_nlp=True)
        for i in range(n):
            descripcion, esperada = CALIBRACION[i % len(CALIBRACION)]
            numero = f"COLA-{i + 1:03d}"
            xml = plantilla.replace("FV-1001", numero).replace(DESCRIPCION_PLANTILLA, descripcion)
            esperadas[procesar(xml.encode("utf-8"), f"{numero}.xml", TipoDocumento.XML)] = (
                numero,
                descripcion,
                esperada,
            )
        cola = ColaLLMSQL(fabrica_compartida())
        print(f"Modelo {settings.groq_modelo}: {cola.pendientes()} facturas en la cola (llegaron juntas).")

        politica = politica_desde(settings)
        errores = Counter()

        def atender(item, ahora):
            desenlace = atender_item(item, ahora, politica)
            if isinstance(desenlace, Reintentar):
                errores["429" if "429" in desenlace.error else desenlace.error[:60]] += 1
            return desenlace

        inicio = time.perf_counter()
        atendidas = TrabajadorColaLLM(cola, politica, atender, reloj=lambda: datetime.now(UTC)).vaciar(time.sleep)
        vaciado_s = time.perf_counter() - inicio

        repo = RepositorioSQL(fabrica_compartida(), nlp.catalogo_por_defecto())
        procesamiento, llm, en_cola, tokens = [], [], [], []
        aciertos, por_descripcion = 0, {}
        for id_, (_numero, descripcion, esperada) in esperadas.items():
            t = repo.obtener(id_)
            procesamiento.append(t.duracion_clasificacion_ms)
            llm.append(t.duracion_llm_ms)
            en_cola.append(t.duracion_cola_ms)
            (linea,) = t.detalle_lineas
            evidencia = linea.get("evidencia") or {}
            if evidencia.get("tokens_prompt"):
                tokens.append(evidencia["tokens_prompt"])
            sugerida = (evidencia.get("llm") or {}).get("cuenta")
            aciertos += sugerida == esperada
            por_descripcion.setdefault(descripcion, (esperada, sugerida))
        print(f"Atendidas: {atendidas}. Cola vacía en {vaciado_s:.1f} s.")
        print(f"Reintentos: {sum(errores.values())} ({dict(errores) or 'ninguno'}).")
        print(
            f"Procesamiento por factura: promedio {statistics.mean(procesamiento):.0f} ms, máximo {max(procesamiento)} "
            f"ms; LLM por llamada: promedio {statistics.mean(llm):.0f} ms, máximo {max(llm)} ms."
        )
        print(f"Tiempo en cola: máximo {max(en_cola) / 1000:.1f} s, promedio {statistics.mean(en_cola) / 1000:.1f} s.")
        if tokens:
            print(f"Tokens del mensaje: promedio {statistics.mean(tokens):.0f}.")
        print(f"Aciertos en las {n} facturas: {aciertos}.")
        bien = sum(sugerida == esperada for esperada, sugerida in por_descripcion.values())
        print(f"Aciertos en las {len(por_descripcion)} líneas sintéticas (primera aparición): {bien}.")
        for descripcion, (esperada, sugerida) in por_descripcion.items():
            print(f"  {descripcion}: esperada {esperada}, Groq {sugerida or '-'}")
    finally:
        borrar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
