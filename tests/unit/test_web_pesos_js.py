"""estatico/pesos.js (el cuadre en pantalla) lee y muestra los pesos igual que formato.py (el servidor).

Requiere Node.js; sin él, las pruebas se omiten (el servidor valida igual).
"""

import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

from agente.interfaces.web.formato import leer_pesos, pesos

NODE = shutil.which("node")
PESOS_JS = Path(__file__).resolve().parents[2] / "src" / "agente" / "interfaces" / "web" / "estatico" / "pesos.js"
TEXTOS = [
    "1.190.000", "1190000", "$ 1.190.000,50", "1190000,5", "1.190", "1190.5", " 100 ", "0,01",
    "", "abc", "1,2,3", "1.19.5", "1.190,555", "12e3", "-1.000",
]  # fmt: skip

pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js no está instalado")


def _en_node(expresion: str):
    codigo = f"const P = require({json.dumps(str(PESOS_JS))}); console.log(JSON.stringify({expresion}));"
    salida = subprocess.run([NODE, "-e", codigo], capture_output=True, text=True, check=True, timeout=30)
    return json.loads(salida.stdout)


def test_leer_igual_que_el_servidor():
    en_js = _en_node(f"{json.dumps(TEXTOS)}.map(P.leer)")
    for texto, centavos in zip(TEXTOS, en_js, strict=True):
        try:
            esperado = int(leer_pesos(texto) * 100)
        except ValueError:
            esperado = None
        assert centavos == esperado, texto


def test_formato_igual_que_el_servidor():
    valores = [0, 1, 99, 100, 119000000, 119000050, -1500000]
    assert _en_node(f"{json.dumps(valores)}.map(P.formato)") == [pesos(Decimal(v) / 100) for v in valores]


def test_cuadre():
    partidas = [
        {"naturaleza": "DEBITO", "valor": "119.000"},
        {"naturaleza": "CREDITO", "valor": "100.000"},
        {"naturaleza": "CREDITO", "valor": "19.000"},
        {"naturaleza": "CREDITO", "valor": ""},  # una fila vacía no cuenta
    ]
    cuadra = _en_node(f"P.cuadre({json.dumps(partidas)})")
    assert cuadra["cuadra"] is True and cuadra["partidas"] == 3 and cuadra["debitos"] == 11900000
    partidas[2]["valor"] = "18.000"
    descuadre = _en_node(f"P.cuadre({json.dumps(partidas)})")
    assert descuadre["cuadra"] is False and descuadre["diferencia"] == 100000
    partidas[2]["valor"] = "abc"
    invalido = _en_node(f"P.cuadre({json.dumps(partidas)})")
    assert invalido["cuadra"] is False and invalido["invalidos"] == 1
