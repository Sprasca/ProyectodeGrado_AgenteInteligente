"""Interfaz web: el horario de la jornada (lo consultan el contador y el auxiliar; solo el contador lo cambia)."""

from datetime import time

import pytest
from autenticacion_pruebas import USUARIOS
from web_pruebas import htmx, sesion_web

from agente.domain.enums import Rol

C, A = Rol.CONTADOR, Rol.AUXILIAR


def test_consultar_el_horario(entorno_web):
    sesion_web(entorno_web.cliente, A)
    pagina = entorno_web.cliente.get("/web/horario").text
    assert "de <strong>08:00</strong> a <strong>18:00</strong>" in pagina and "Instalación" in pagina
    assert "Cambiar el horario" not in pagina


def test_el_contador_cambia_el_horario_y_queda_quien(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, C)
    cierre = entorno_web.horario.vigente().hora_cierre  # mismo cierre: no mueve la jornada en curso
    datos = {"hora_apertura": "07:30", "hora_cierre": f"{cierre:%H:%M}"}
    r = entorno_web.cliente.post("/web/horario", data=datos, headers=htmx(cabeceras))
    assert r.headers["HX-Redirect"] == "/web/horario"
    vigente = entorno_web.horario.vigente()
    assert vigente.hora_apertura == time(7, 30) and vigente.actualizado_por == USUARIOS[C].id
    pagina = entorno_web.cliente.get("/web/horario").text
    assert "El horario de la jornada ahora es de 07:30" in pagina and "Contadora de Prueba" in pagina


@pytest.mark.parametrize(
    ("datos", "mensaje"),
    [
        ({"hora_apertura": "25:00", "hora_cierre": "18:00"}, "formato HH:MM"),
        ({"hora_apertura": "19:00", "hora_cierre": "18:00"}, "anterior a la de cierre"),
    ],
)
def test_horario_invalido(entorno_web, datos, mensaje):
    cabeceras = sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.post("/web/horario", data=datos, headers=htmx(cabeceras))
    assert r.status_code == 422 and mensaje in r.text
    assert entorno_web.horario.vigente().hora_apertura == time(8, 0)


def test_el_auxiliar_no_cambia_el_horario(entorno_web):
    cabeceras = sesion_web(entorno_web.cliente, A)
    r = entorno_web.cliente.post(
        "/web/horario", data={"hora_apertura": "07:00", "hora_cierre": "18:00"}, headers=htmx(cabeceras)
    )
    assert r.status_code == 403 and len(entorno_web.horario.historial()) == 1
