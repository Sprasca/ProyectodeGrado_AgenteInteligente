"""Interfaz web: auditoría (RF08) por fechas, jornada, estado, cuenta PUC y adquirente."""

from dataclasses import replace
from datetime import date

from fabricas import resultado_alerta_con_asiento, resultado_alerta_sin_asiento, resultado_aprobado
from web_pruebas import sesion_web

from agente.domain.enums import Rol
from agente.domain.factura import Tercero

C, A = Rol.CONTADOR, Rol.AUXILIAR


def _guardar(entorno_web, resultado, nit="800987654", fecha=date(2025, 3, 15)):
    factura = replace(resultado.factura, adquirente=Tercero(nit, "Cliente"), fecha=fecha)
    return entorno_web.transacciones.guardar(replace(resultado, factura=factura))


def _numeros(pagina: str, *candidatos: str) -> set[str]:
    return {n for n in candidatos if f">{n}</a>" in pagina}


def test_sin_filtros_solo_el_formulario(entorno_web, catalogo):
    _guardar(entorno_web, resultado_aprobado(catalogo, "FV-AU1"))
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/auditoria").text
    assert "Fecha de la factura desde" in pagina and "FV-AU1" not in pagina


def test_filtros_combinados(entorno_web, catalogo):
    _guardar(entorno_web, resultado_aprobado(catalogo, "FV-AU1"), nit="900111222", fecha=date(2025, 3, 1))
    _guardar(entorno_web, resultado_alerta_con_asiento(catalogo, "FV-AU2"), nit="900111222", fecha=date(2025, 4, 1))
    _guardar(entorno_web, resultado_alerta_sin_asiento(catalogo, "FV-AU3"), nit="800333444", fecha=date(2025, 4, 2))
    todos = ("FV-AU1", "FV-AU2", "FV-AU3")
    sesion_web(entorno_web.cliente, A)

    def buscar(consulta):
        r = entorno_web.cliente.get(f"/web/auditoria?{consulta}")
        assert r.status_code == 200, r.text
        return _numeros(r.text, *todos)

    assert buscar("adquirente=900111") == {"FV-AU1", "FV-AU2"}
    assert buscar("desde=2025-04-01&hasta=2025-04-30") == {"FV-AU2", "FV-AU3"}
    assert buscar("estado=EN_ALERTA&adquirente=900111222") == {"FV-AU2"}
    assert buscar("cuenta=4135") == {"FV-AU1", "FV-AU2"}  # la que no tiene asiento no tiene partidas
    assert buscar("desde=&hasta=&estado=&cuenta=&adquirente=800333") == {"FV-AU3"}  # vacíos no filtran
    pagina = entorno_web.cliente.get("/web/auditoria?adquirente=900111").text
    assert "2 transacciones por $ 238.000" in pagina


def test_filtros_invalidos_se_explican_en_espanol(entorno_web):
    sesion_web(entorno_web.cliente, C)
    r = entorno_web.cliente.get("/web/auditoria?desde=2025-05-01&hasta=2025-04-01&cuenta=41x")
    assert r.status_code == 422
    assert "La fecha inicial del rango es posterior a la final." in r.text and "solo dígitos" in r.text
    r = entorno_web.cliente.get("/web/auditoria?desde=ayer&estado=INVENTADO")
    assert r.status_code == 422 and "no es una fecha válida" in r.text and "El estado elegido no existe." in r.text
    assert 'value="ayer"' in r.text  # se conserva lo que escribió


def test_cada_resultado_lleva_a_su_trazabilidad(entorno_web, catalogo):
    id_ = _guardar(entorno_web, resultado_aprobado(catalogo, "FV-AU9"))
    sesion_web(entorno_web.cliente, C)
    pagina = entorno_web.cliente.get("/web/auditoria?adquirente=800987654").text
    assert f'href="/web/transacciones/{id_}"' in pagina
    assert "Trazabilidad" in entorno_web.cliente.get(f"/web/transacciones/{id_}").text
