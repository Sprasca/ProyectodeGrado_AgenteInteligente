"""Las facturas de prueba de la Fase 6B por POST /facturas/clasificar: asiento, estado y detalle de las líneas."""

from decimal import Decimal
from pathlib import Path

import pytest
from autenticacion_pruebas import encabezados

from agente.domain.enums import Rol

CONTADOR = encabezados(Rol.CONTADOR)
AUXILIAR = encabezados(Rol.AUXILIAR)
FASE_6B = Path(__file__).resolve().parents[1] / "fixtures" / "fase6b"

# Caso → (estado, partidas (cuenta, naturaleza, valor) o None si queda sin asiento).
ESPERADO = {
    "a_descuento_linea.xml": (
        "APROBADA_AUTOMATICA",
        [
            ("1105", "DEBITO", "107100.00"),
            ("4175", "DEBITO", "10000.00"),
            ("4135", "CREDITO", "100000.00"),
            ("24100501", "CREDITO", "17100.00"),
        ],
    ),
    "b_descuento_pie.xml": (
        "APROBADA_AUTOMATICA",
        [
            ("1306", "DEBITO", "233000.00"),
            ("4175", "DEBITO", "5000.00"),
            ("4135", "CREDITO", "200000.00"),
            ("24100501", "CREDITO", "38000.00"),
        ],
    ),
    "c_iva_tarifas.xml": (
        "APROBADA_AUTOMATICA",
        [
            ("1110", "DEBITO", "379000.00"),
            ("4135", "CREDITO", "350000.00"),
            ("24100501", "CREDITO", "19000.00"),
            ("24100501", "CREDITO", "10000.00"),
        ],
    ),
    "d_servicios_iva.xml": (
        "APROBADA_AUTOMATICA",
        [("1308", "DEBITO", "595000.00"), ("4145", "CREDITO", "500000.00"), ("24100502", "CREDITO", "95000.00")],
    ),
    # INC con la cuenta del rol inc (241010, data/puc/roles_cuentas.csv).
    "e_inc.xml": (
        "APROBADA_AUTOMATICA",
        [("1105", "DEBITO", "108000.00"), ("4140", "CREDITO", "100000.00"), ("241010", "CREDITO", "8000.00")],
    ),
    "f_retenciones_contado.xml": (
        "APROBADA_AUTOMATICA",
        [
            ("1110", "DEBITO", "1111840.00"),
            ("170502", "DEBITO", "40000.00"),
            ("171004", "DEBITO", "28500.00"),
            ("171010", "DEBITO", "9660.00"),
            ("4155", "CREDITO", "1000000.00"),
            ("24100502", "CREDITO", "190000.00"),
        ],
    ),
    "g_retenciones_credito.xml": (
        "APROBADA_AUTOMATICA",
        [("1308", "DEBITO", "1190000.00"), ("4155", "CREDITO", "1000000.00"), ("24100502", "CREDITO", "190000.00")],
    ),
    "h_redondeo.xml": ("EN_ALERTA", None),
}


@pytest.mark.parametrize("nombre", sorted(ESPERADO))
def test_cada_factura_de_prueba_por_la_api(entorno_api, nombre):
    estado, partidas = ESPERADO[nombre]
    r = entorno_api.cliente.post(
        "/facturas/clasificar",
        files={"archivo": (nombre, (FASE_6B / nombre).read_bytes(), "application/xml")},
        params={"usar_nlp": "false"},
        headers=AUXILIAR,
    )
    assert r.status_code == 200, r.text
    t = entorno_api.cliente.get(f"/transacciones/{r.json()['id']}", headers=CONTADOR).json()
    assert t["estado"] == estado
    obtenidas = [(p["cuenta"], p["naturaleza"], f"{Decimal(p['valor']):.2f}") for p in t["partidas"]]
    assert obtenidas == (partidas or [])


def test_el_detalle_de_la_linea_muestra_el_descuento_y_la_tarifa(entorno_api):
    r = entorno_api.cliente.post(
        "/facturas/clasificar",
        files={"archivo": ("c.xml", (FASE_6B / "c_iva_tarifas.xml").read_bytes(), "application/xml")},
        params={"usar_nlp": "false"},
        headers=AUXILIAR,
    )
    t = entorno_api.cliente.get(f"/transacciones/{r.json()['id']}", headers=CONTADOR).json()
    tarifas = [[i["porcentaje"] for i in linea["impuestos"]] for linea in t["detalle_lineas"]]
    assert tarifas == [["19.00"], ["5.00"], ["0.00"]]  # la tercera, exenta

    r = entorno_api.cliente.post(
        "/facturas/clasificar",
        files={"archivo": ("a.xml", (FASE_6B / "a_descuento_linea.xml").read_bytes(), "application/xml")},
        params={"usar_nlp": "false"},
        headers=AUXILIAR,
    )
    (linea,) = entorno_api.cliente.get(f"/transacciones/{r.json()['id']}", headers=CONTADOR).json()["detalle_lineas"]
    assert (linea["valor"], linea["descuento"]) == ("90000.00", "10000.00")
