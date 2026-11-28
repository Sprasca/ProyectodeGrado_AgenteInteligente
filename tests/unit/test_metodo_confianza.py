"""METODO_CONFIANZA: confianza de la factura por promedio de líneas (por defecto) o ponderada por valor."""

from decimal import Decimal

import pytest
from fabricas import factura

from agente.config import Settings
from agente.domain.clasificador import clasificar, confianza_de_la_factura
from agente.domain.enums import EstadoLinea
from agente.domain.resultado import ClasificacionLinea


def _linea(confianza):
    return ClasificacionLinea("1", "x", EstadoLinea.CLASIFICADA, "4135", "R", (), (), Decimal(confianza))


def test_por_lineas_es_el_promedio_simple():
    lineas = [_linea("1"), _linea("0")]
    assert confianza_de_la_factura(lineas, [Decimal("900"), Decimal("100")]) == Decimal("0.500")


def test_por_valor_pondera_cada_linea_por_su_valor():
    lineas = [_linea("1"), _linea("0")]
    assert confianza_de_la_factura(lineas, [Decimal("900"), Decimal("100")], "valor") == Decimal("0.900")


def test_por_valor_con_todo_en_cero_usa_el_promedio_simple():
    lineas = [_linea("1"), _linea("0")]
    assert confianza_de_la_factura(lineas, [Decimal("0"), Decimal("0")], "valor") == Decimal("0.500")


def test_con_solo_reglas_lineas_da_lo_mismo_que_el_metodo_original(catalogo):
    # Una línea reconocida (mercancía) y otra sin regla: 1 de 2 clasificadas.
    r = clasificar(factura(descripciones=("Venta de mercancía", "Servicio de grúa")), catalogo)
    assert r.confianza == Decimal("0.500")


def test_metodo_confianza_en_la_configuracion(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("METODO_CONFIANZA", raising=False)
    assert Settings().metodo_confianza == "lineas"
    monkeypatch.setenv("METODO_CONFIANZA", "Valor")
    assert Settings().metodo_confianza == "valor"
    monkeypatch.setenv("METODO_CONFIANZA", "otro")
    with pytest.raises(ValueError, match="METODO_CONFIANZA"):
        Settings()
