"""Extracción del texto oficial del PUC (Decreto 2650 de 1993), sin red: un HTML pequeño con las variantes de la
página real de la CREG (cp1252 con entidades, encabezados en tabla y en párrafos, columnas en cualquier orden,
filas que ocupan las dos columnas, notas de vigencia en el JS)."""

import csv
from pathlib import Path

import pytest

from agente.infrastructure.conocimiento.decreto_2650 import (
    COLUMNAS,
    URL_DECRETO,
    analizar,
    decodificar,
    fila_csv,
    reparar_doble_codificacion,
)

RAIZ = Path(__file__).resolve().parents[2]


def _encabezado(cuenta: str) -> str:
    return (
        "<table><tr><td>CLASE</td><td>GRUPO</td><td>CUENTA</td></tr>"
        f"<tr><td>4. INGRESOS</td><td>41 OPERACIONALES</td><td>{cuenta}</td></tr></table>"
    )


PAGINA = (
    "<html><head><meta charset='UTF-8'></head><body>"
    # Catálogo
    "<p>41\tOPERACIONALES</p>"
    "<p>4135\tCOMERCIO AL POR MAYOR Y AL POR MENOR</p>"
    "<p>413595\tVENTA DE OTROS PRODUCTOS</p>"
    "<p>4170 \tOTRAS ACTIVIDADES</p>"
    "<p>4175\tDEVOLUCIONES EN VENTAS (DB) &lt;Cuenta redenominada por el </p>"
    "<p>\tart&iacute;culo 7 del Decreto 2894 de 1994&gt;</p>"
    "<p>417501 a 417598\t </p>"
    # Grupo (no es una cuenta): su descripción no se pega a ninguna cuenta
    "<table><tr><td>CLASE</td><td>GRUPO</td></tr><tr><td>4. INGRESOS</td><td>41 OPERACIONALES</td></tr></table>"
    "<p class='centrado'>DESCRIPCION </p><p>Texto del grupo 41.</p>"
    # 4135: CREDITOS primero, una fila que ocupa las dos columnas
    + _encabezado("4135 COMERCIO AL POR MAYOR Y AL POR MENOR")
    + "<p class='centrado'>DESCRIPCION </p>"
    "<p>Registra el valor de los ingresos obtenidos por el ente econ&oacute;mico en las actividades de compra, </p>"
    "<p>venta y reparaci&oacute;n.</p>"
    "<p class='centrado'>DINAMICA </p>"
    "<table><tr><td>CREDITOS</td><td>DEBITOS</td></tr>"
    "<tr><td>a. Por el valor de los ingresos por venta</td><td>a. Por la cancelaci&oacute;n de saldos.</td></tr>"
    "<tr><td colspan='2'>b Por el valor de los ajustes por inflaci&oacute;n.</td></tr>"
    # El encabezado de la cuenta siguiente viene DENTRO de la tabla de la dinámica (como 1355 en la página)
    "<tr><td>CLASE</td><td>GRUPO</td><td>CUENTA</td></tr>"
    "<tr><td>4. INGRESOS</td><td>41 OPERACIONALES</td><td>4170 OTRAS ACTIVIDADES</td></tr></table>"
    "<div><a class='caja_vja_encabezado' href='javascript:insRow7()'>Notas de Vigencia</a></div>"
    "<p>&lt;Descripci&oacute;n y Din&aacute;mica modificadas por el art&iacute;culo 8 del Decreto 2894 de 1994. "
    "El nuevo texto es el siguiente:&gt; </p>"
    "<p>Descripci&oacute;n</p><p>Registra otras actividades.</p>"
    "<p>DINAMICA</p>"
    "<table><tr><td><span>D&eacute;bitos</span></td><td colspan='2'><span>Cr&eacute;ditos</span></td></tr>"
    "<tr><td>a) Por la cancelaci&oacute;n;</td><td colspan='2'>a) Por los ingresos;</td></tr></table>"
    "<p>c) Por el valor del traslado de la cuenta 2408 - </p>"
    # Aviso de la cuenta siguiente, con su encabezado escrito en párrafos (como 4218 en la página)
    "<p>&lt;Cuenta, Descripci&oacute;n y Din&aacute;mica adicionadas por el Decreto 95 de 1997. El nuevo texto es "
    "el siguiente:&gt; </p>"
    "<p>Clase &#160;&#160;\tGrupo &#160;\t\tCuenta </p>"
    "<p>4. Ingresos &#160;\t42 no operacionales &#160;\t4218 ingresos m&eacute;todo de </p>"
    "<p class='centrado'>DESCRIPCION </p><p>Registra la participaci&oacute;n.</p>"
    "</body></html>"
)
NOTAS_JS = (
    "function insRow7()\r\n{\r\nvar description = new Array();\r\n"
    'description[0] = "<tbody><tr><td><p>- Descripci&oacute;n modificada por el Decreto 2894 de 1994.</p>'
    "</td></tr></tbody>\";\r\nvar z=1;\r\n}\r\n"
)


@pytest.fixture(scope="module")
def decreto():
    return analizar(PAGINA, NOTAS_JS)


def test_catalogo_con_nombres_oficiales_y_notas_separadas(decreto):
    assert decreto.catalogo["4135"] == "COMERCIO AL POR MAYOR Y AL POR MENOR"
    assert decreto.catalogo["413595"] == "VENTA DE OTROS PRODUCTOS"
    assert decreto.catalogo["4170"] == "OTRAS ACTIVIDADES"  # con un espacio antes del tabulador
    assert decreto.catalogo["4175"] == "DEVOLUCIONES EN VENTAS (DB)"
    assert decreto.notas_catalogo["4175"] == "<Cuenta redenominada por el artículo 7 del Decreto 2894 de 1994>"
    assert "417501" not in decreto.catalogo  # "417501 a 417598" no tiene nombre


def test_descripcion_y_dinamica_por_columna_y_lo_que_no_tiene_columna(decreto):
    s = decreto.secciones["4135"]
    assert s.descripcion == [
        "Registra el valor de los ingresos obtenidos por el ente económico en las actividades de compra,",
        "venta y reparación.",
    ]
    assert s.creditos == ["a. Por el valor de los ingresos por venta"]
    assert s.debitos == ["a. Por la cancelación de saldos."]
    assert s.sin_columna == ["b Por el valor de los ajustes por inflación."]


def test_encabezado_dentro_de_la_tabla_anterior_columnas_en_otro_orden_y_notas(decreto):
    s = decreto.secciones["4170"]
    assert s.descripcion == ["Registra otras actividades."]
    assert (s.debitos, s.creditos) == (["a) Por la cancelación;"], ["a) Por los ingresos;"])
    assert s.sin_columna == ["c) Por el valor del traslado de la cuenta 2408 -"]  # párrafo después de la tabla
    assert s.notas[0] == "- Descripción modificada por el Decreto 2894 de 1994."  # del JS
    assert s.notas[1].startswith("<Descripción y Dinámica modificadas por el artículo 8")
    assert not any("Decreto 95 de 1997" in n for n in s.notas)  # ese aviso es de la cuenta siguiente


def test_encabezado_escrito_en_parrafos_recibe_su_aviso(decreto):
    s = decreto.secciones["4218"]
    assert s.descripcion == ["Registra la participación."]
    assert s.notas == [
        "<Cuenta, Descripción y Dinámica adicionadas por el Decreto 95 de 1997. El nuevo texto es el siguiente:>"
    ]


def test_la_descripcion_de_un_grupo_no_se_pega_a_ninguna_cuenta(decreto):
    assert all("grupo 41" not in " ".join(s.descripcion) for s in decreto.secciones.values())


def test_fila_de_una_subcuenta_usa_la_descripcion_de_su_cuenta_y_lo_indica(decreto):
    fila = fila_csv("413595", decreto, "2026-11-28")
    assert set(fila) == set(COLUMNAS)
    assert (fila["nombre_oficial"], fila["descripcion_de_la_cuenta"], fila["existe_en_decreto"]) == (
        "VENTA DE OTROS PRODUCTOS",
        "4135",
        "si",
    )
    assert fila["nombre_de_la_cuenta"] == "COMERCIO AL POR MAYOR Y AL POR MENOR"
    assert fila["descripcion"].startswith("Registra el valor de los ingresos")
    assert (fila["fuente"], fila["fecha_extraccion"]) == (URL_DECRETO, "2026-11-28")


def test_un_codigo_que_no_esta_queda_vacio(decreto):
    fila = fila_csv("241005", decreto, "2026-11-28")
    assert fila["existe_en_decreto"] == "no"
    assert fila["nombre_oficial"] == fila["descripcion"] == fila["dinamica_debitos"] == ""


def test_codificacion_cp1252_con_entidades_y_doble_codificacion():
    texto, codificacion = decodificar("Econ&oacute;mico\xa0Ñ".encode("cp1252"))
    assert (texto, codificacion) == ("Econ&oacute;mico\xa0Ñ", "cp1252")
    assert decodificar("económico".encode())[1] == "utf-8"
    assert reparar_doble_codificacion("ComisiÃ³n") == ("Comisión", True)
    assert reparar_doble_codificacion("Comisión") == ("Comisión", False)


# --- El CSV generado (data/puc/descripciones_puc.csv) ---------------------------------------------------------


def test_el_csv_generado_tiene_las_columnas_y_las_cuentas_pedidas():
    with (RAIZ / "data" / "puc" / "descripciones_puc.csv").open(encoding="utf-8", newline="") as f:
        filas = {fila["codigo"]: fila for fila in csv.DictReader(f)}
    with (RAIZ / "data" / "puc" / "cuentas_ventas.csv").open(encoding="utf-8", newline="") as f:
        nuestras = {fila["codigo"] for fila in csv.DictReader(f)}
    assert nuestras | {"2408", "1355"} == set(filas)
    assert list(next(iter(filas.values()))) == list(COLUMNAS)
    assert filas["4135"]["nombre_oficial"] == "COMERCIO AL POR MAYOR Y AL POR MENOR"
    assert "ente económico" in filas["4135"]["descripcion"]  # tildes bien codificadas
    assert filas["2408"]["nombre_oficial"] == "IMPUESTO SOBRE LAS VENTAS POR PAGAR"
    assert filas["241005"]["existe_en_decreto"] == "no"
    assert (filas["171010"]["descripcion_de_la_cuenta"], filas["171010"]["nombre_de_la_cuenta"]) == (
        "1710",
        "CARGOS DIFERIDOS",
    )
