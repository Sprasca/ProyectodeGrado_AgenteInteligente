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

--pausa separa la latencia de Groq de su límite de tokens por minuto: sin pausa, en el plan gratuito
(8.000 tokens por minuto, unos 2.000 por factura) desde la quinta factura seguida Groq responde 429 y el SDK
reintenta después de esperar, así que el tiempo medido incluye esa espera.
"""

from __future__ import annotations

import argparse
import statistics
import time
from dataclasses import replace
from pathlib import Path

import agente.application.clasificar_con_nlp as nlp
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
    args = parser.parse_args(argv)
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

    print(f"\nClasificaciones: {len(totales)}. Total: promedio {statistics.mean(totales):.0f} ms, "
          f"máximo {max(totales)} ms, p95 {percentil(totales, 95)} ms; por encima de {LIMITE_MS} ms: "
          f"{sum(1 for x in totales if x > LIMITE_MS)}.")
    if llm:
        print(f"Con LLM ({len(llm)}): LLM promedio {statistics.mean(llm):.0f} ms, máximo {max(llm)} ms; "
              f"embeddings promedio {statistics.mean(emb):.0f} ms, máximo {max(emb)} ms.")
    if esperadas or fuera_de_k:
        print(
            f"\nBúsqueda (sin LLM): la cuenta esperada quedó entre las {contexto.k} recuperadas en {len(esperadas)} "
            f"de {len(esperadas) + fuera_de_k} líneas."
        )
        print(f"  Similitud de la cuenta esperada: mín {min(esperadas):.4f}, p25 {percentil(esperadas, 25):.4f}, "
              f"mediana {statistics.median(esperadas):.4f}, máx {max(esperadas):.4f}.")
        print(f"  Similitud de la mejor cuenta equivocada: mín {min(mejores_erradas):.4f}, "
              f"mediana {statistics.median(mejores_erradas):.4f}, máx {max(mejores_erradas):.4f}.")
        print(f"  Esperada, ordenadas: {', '.join(f'{x:.4f}' for x in sorted(esperadas))}.")
        print(f"  Mejor equivocada, ordenadas: {', '.join(f'{x:.4f}' for x in sorted(mejores_erradas))}.")
    if acertadas or erradas:
        print(f"\nCalibración: {len(acertadas)} acertadas, {len(erradas)} erradas.")
        if acertadas:
            print(f"  Similitud de las acertadas: mín {min(acertadas):.4f}, p25 {percentil(acertadas, 25):.4f}, "
                  f"mediana {statistics.median(acertadas):.4f}, máx {max(acertadas):.4f}.")
        if erradas:
            print(f"  Similitud de las erradas: {', '.join(f'{x:.4f}' for x in sorted(erradas))}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
