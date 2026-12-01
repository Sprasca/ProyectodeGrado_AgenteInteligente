"""Los números en el texto que lee una persona (motivos, mensajes, correos y la web); los datos quedan sin formato."""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import pytest
from fabricas import resultado_alerta_con_asiento

from agente.domain.conocimiento import nombre_en_fragmento, texto_fragmento
from agente.domain.enums import TipoReporte
from agente.domain.notificaciones import causa_reporte_disponible, causa_transaccion_en_alerta
from agente.domain.texto import cifra, pesos


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (Decimal("1190000"), "$ 1.190.000"),
        (Decimal("1190000.5"), "$ 1.190.000,50"),
        (Decimal("-1.00"), "-$ 1"),
        ("238000.00", "$ 238.000"),
        (None, ""),
        ("no es un número", ""),
    ],
)
def test_pesos(valor, esperado):
    assert pesos(valor) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (0.5853, "0,59"),
        (Decimal("0.80"), "0,80"),
        (Decimal("1.000"), "1,00"),  # no "1.000", que en Colombia se lee mil
        ("0.500", "0,50"),
        (Decimal("1234.567"), "1.234,57"),
        (None, ""),
        ("nan", ""),
    ],
)
def test_cifra_con_coma_y_dos_decimales(valor, esperado):
    assert cifra(valor) == esperado


def test_el_motivo_de_confianza_baja_se_escribe_con_coma(catalogo):
    r = resultado_alerta_con_asiento(catalogo, "FV-TX1")
    assert "Confianza 1,00 por debajo del umbral 1,01." in r.motivos_alerta
    assert r.confianza == Decimal("1.000")  # el dato, sin formato


def test_el_nombre_de_la_cuenta_se_lee_de_su_fragmento(catalogo):
    for cuenta in catalogo.cuentas:
        assert nombre_en_fragmento(cuenta.codigo, texto_fragmento(cuenta.codigo, catalogo, None)) == cuenta.nombre
    assert nombre_en_fragmento("4145", "Cuenta 4145: TRANSPORTE S.A..\nDescripción: algo.") == "TRANSPORTE S.A."
    assert nombre_en_fragmento("4145", "Cuenta 4135: COMERCIO.") is None  # el fragmento es de otra cuenta
    assert nombre_en_fragmento("4145", None) is None and nombre_en_fragmento("4145", "sin formato") is None


@dataclass
class _Transaccion:
    id: uuid.UUID
    numero_factura: str
    detalle_lineas: list
    motivos_alerta: tuple
    valor_total: Decimal
    nit_adquirente: str
    fecha_jornada: date


def _alerta(evidencia: dict) -> _Transaccion:
    linea = {"id_linea": "1", "descripcion": "Servicio de grúa", "evidencia": evidencia}
    return _Transaccion(
        uuid.uuid4(),
        "FV-TX2",
        [linea],
        ("Línea 1: falta validar.",),
        Decimal("416500"),
        "900123456",
        date(2026, 11, 30),
    )


def test_la_sugerencia_lleva_codigo_y_nombre_de_la_cuenta_y_cifras_con_coma():
    evidencia = {
        "llm": {"cuenta": "421505", "justificacion": "transporte"},
        "fragmentos": [
            {"cuenta": "421505", "similitud": 0.5853, "texto": "Cuenta 421505: Servicio de transporte.\nOtra línea."},
            {"cuenta": "4170", "similitud": 0.41, "texto": "Cuenta 4170: Otros servicios."},
        ],
        "similitud_cuenta_elegida": 0.5853,
        "confianza_linea": "0.850",
    }
    causa = causa_transaccion_en_alerta(_alerta(evidencia))
    assert "Sugerencia del agente: línea 1 → 421505 · Servicio de transporte (similitud 0,59, confianza 0,85)." in (
        causa.mensaje
    )
    (resumen,) = causa.datos["evidencia"]  # los datos, sin formato
    assert (resumen["similitud"], resumen["confianza"]) == (0.5853, "0.850")
    assert resumen["nombre_cuenta_sugerida"] == "Servicio de transporte"
    assert resumen["cuentas_consultadas"][0] == {"cuenta": "421505", "similitud": 0.5853}


def test_evidencia_sin_el_texto_del_fragmento_deja_solo_el_codigo():
    evidencia = {
        "llm": {"cuenta": "4145"},
        "fragmentos": [{"cuenta": "4145", "similitud": 0.6}],
        "similitud_cuenta_elegida": 0.6,
        "confianza_linea": None,
    }
    causa = causa_transaccion_en_alerta(_alerta(evidencia))
    assert "línea 1 → 4145 (similitud 0,60, confianza descartada)" in causa.mensaje
    assert causa.datos["evidencia"][0]["nombre_cuenta_sugerida"] is None


@dataclass
class _Reporte:
    id: uuid.UUID
    fecha_jornada: date
    tipo: TipoReporte
    numero: int
    numero_transacciones: int
    valor_total: Decimal


def test_el_reporte_disponible_escribe_el_valor_en_pesos_y_guarda_el_dato_sin_formato():
    causa = causa_reporte_disponible(
        _Reporte(uuid.uuid4(), date(2026, 11, 30), TipoReporte.PARCIAL, 1, 2, Decimal("238000.00"))
    )
    assert "valor total $ 238.000." in causa.mensaje
    assert causa.datos["valor_total"] == "238000.00"
