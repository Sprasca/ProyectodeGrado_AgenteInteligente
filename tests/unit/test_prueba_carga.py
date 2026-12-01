"""scripts/prueba_carga.py sin base de datos: las facturas que genera, el LLM falso y el informe."""

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agente.application.puertos.llm import Candidata, ConsultaLinea
from agente.application.registrar_documento import clasificar_documento
from agente.domain.enums import EstadoLinea, EstadoTransaccion, TipoDocumento

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.fixture
def carga(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))  # importa base_temporal y medir_clasificacion, como al ejecutarlo
    spec = importlib.util.spec_from_file_location("prueba_carga", SCRIPTS / "prueba_carga.py")
    modulo = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "prueba_carga", modulo)  # dataclasses lo busca ahí
    spec.loader.exec_module(modulo)
    yield modulo
    sys.modules.pop("medir_clasificacion", None)
    sys.modules.pop("base_temporal", None)


def test_las_facturas_son_distintas_y_se_reparten_entre_canales(carga, catalogo):
    facturas = carga.generar_facturas(100, 0.3, carga.CANALES, carga.descripciones_por_regla(catalogo))
    assert len({f.contenido for f in facturas}) == len({f.numero for f in facturas}) == 100
    assert sum(f.con_llm for f in facturas) == 30
    for canal in carga.CANALES:
        del_canal = [f for f in facturas if f.canal == canal]
        assert len(del_canal) == 50
        assert 14 <= sum(f.con_llm for f in del_canal) <= 16  # la misma proporción en cada canal


def test_las_de_reglas_se_clasifican_con_reglas_y_las_demas_esperan_al_llm(carga, catalogo):
    facturas = carga.generar_facturas(40, 0.5, ("api",), carga.descripciones_por_regla(catalogo))
    for factura in facturas:
        r = clasificar_documento(factura.contenido, TipoDocumento.XML, catalogo, usar_nlp=False)
        (linea,) = r.lineas
        assert r.factura.numero == factura.numero
        if factura.con_llm:
            assert linea.estado is not EstadoLinea.CLASIFICADA, factura.descripcion
        else:
            assert linea.estado is EstadoLinea.CLASIFICADA, factura.descripcion
            assert r.estado is EstadoTransaccion.APROBADA_AUTOMATICA, (factura.descripcion, r.motivos_alerta)


def test_todas_las_palabras_clave_generan_una_descripcion(carga, catalogo):
    descripciones = carga.descripciones_por_regla(catalogo)
    assert len(descripciones) == sum(len(r.palabras_clave) for r in catalogo.reglas)
    with pytest.raises(ValueError, match="reglas activas"):
        carga.generar_facturas(3, 0, ("api",), [])


def test_el_llm_falso_elige_la_primera_candidata_despues_de_su_latencia(carga):
    consultas = [
        ConsultaLinea("1", "Servicio de grúa", (Candidata("4145", "Cuenta 4145", 0.6), Candidata("4135", "", 0.4))),
        ConsultaLinea("2", "Sin candidatas", ()),
    ]
    respuesta = carga.llm_falso(0)(consultas)
    assert respuesta.sugerencias["1"].cuenta == "4145"
    assert "2" not in respuesta.sugerencias


def test_informe_cuenta_por_minuto_los_que_pasan_de_3_s_y_los_errores(carga, catalogo):
    facturas = carga.generar_facturas(4, 0.5, carga.CANALES, carga.descripciones_por_regla(catalogo))
    inicio = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
    resultados = []
    for i, factura in enumerate(facturas[:3]):
        r = carga.Resultado(factura, inicio, estado=EstadoTransaccion.APROBADA_AUTOMATICA)
        r.clasificada = inicio + timedelta(seconds=[1, 2, 30][i])
        r.procesamiento_ms, r.cola_ms = [100, 200, 3500][i], 20_000 if factura.con_llm else None
        resultados.append(r)
    resultados.append(carga.Resultado(facturas[3], inicio, error="API: HTTP 503"))
    texto = carga.informe(resultados, "prueba")
    assert "3 de 4 clasificadas en 30,0 s: 6 facturas por minuto" in texto
    assert "Errores: 1 ({'API: HTTP 503': 1})" in texto
    assert "| Procesamiento, todas (criterio de 3 s) | 3 | 1,27 s | 3,50 s | 3,50 s | 1 |" in texto
    assert "| Punta a punta, todas | 3 | 11,00 s | 30,00 s | 30,00 s | 1 |" in texto
    assert carga.estadistica([]) is None


def test_informe_dice_por_que_una_factura_con_llm_quedo_sin_sugerencia(carga, catalogo):
    (factura,) = carga.generar_facturas(1, 1, ("api",), carga.descripciones_por_regla(catalogo))
    inicio = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
    detalle = [{"id_linea": "1", "evidencia": {"motivo": "El LLM no propuso una cuenta.", "modelo_llm": "m"}}]
    r = carga.Resultado(factura, inicio, estado=EstadoTransaccion.EN_ALERTA, clasificada=inicio + timedelta(seconds=2))
    r.sin_sugerencia = carga._sin_sugerencia(detalle)
    assert "Facturas con LLM sin sugerencia: 1 (El LLM no propuso una cuenta.: 1)." in carga.informe([r], "prueba")
    con_llm = [{"id_linea": "1", "evidencia": {"motivo": "pendiente", "llm": {"cuenta": "4145"}}}]
    assert carga._sin_sugerencia(con_llm) is None


def test_no_acepta_una_fraccion_fuera_de_rango(carga, capsys):
    with pytest.raises(SystemExit):
        carga.main(["--fraccion-llm", "1.5"])
    assert "--fraccion-llm" in capsys.readouterr().err
