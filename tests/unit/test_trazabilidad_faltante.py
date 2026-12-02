"""RF08 situación 2: una transacción sin registro de trazabilidad se informa y se alerta al ADMIN, una vez."""

from autenticacion_pruebas import USUARIOS, encabezados
from fabricas import resultado_alerta_con_asiento
from web_pruebas import sesion_web

from agente.application import transacciones as casos
from agente.application.puertos.errores import RepositorioNoDisponibleError
from agente.domain.enums import ClaseNotificacion, Rol, TipoNotificacion

CONTADOR = encabezados(Rol.CONTADOR)
ID_ADMIN, ID_CONTADORA = USUARIOS[Rol.ADMIN].id, USUARIOS[Rol.CONTADOR].id


def _sin_eventos(entorno, catalogo, numero="FV-SIN-EVENTOS"):
    """Una transacción registrada a la que se le borran los eventos (el defecto que describe RF08)."""
    id_ = entorno.transacciones.guardar(resultado_alerta_con_asiento(catalogo, numero))
    entorno.transacciones._eventos[:] = [e for e in entorno.transacciones._eventos if e.transaccion_id != id_]
    return id_


def _sin_trazabilidad(entorno, usuario_id):
    return [
        n
        for n in entorno.notificaciones.listar(usuario_id)
        if n.tipo is TipoNotificacion.TRANSACCION_SIN_TRAZABILIDAD
    ]


def test_con_eventos_no_hay_aviso_ni_notificacion(entorno_api, catalogo):
    id_ = entorno_api.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-CON-EVENTOS"))
    trazabilidad = casos.consultar_trazabilidad(entorno_api.transacciones, entorno_api.notificaciones, id_)
    assert trazabilidad.aviso is None and len(trazabilidad.eventos) == 2
    assert _sin_trazabilidad(entorno_api, ID_ADMIN) == []


def test_sin_eventos_avisa_la_inconsistencia_y_notifica_al_admin(entorno_api, catalogo):
    id_ = _sin_eventos(entorno_api, catalogo)
    trazabilidad = casos.consultar_trazabilidad(entorno_api.transacciones, entorno_api.notificaciones, id_)
    assert trazabilidad.eventos == []
    assert "FV-SIN-EVENTOS" in trazabilidad.aviso and "no tiene registro de trazabilidad" in trazabilidad.aviso
    (notificacion,) = _sin_trazabilidad(entorno_api, ID_ADMIN)
    assert notificacion.clase is ClaseNotificacion.TECNICA and notificacion.transaccion_id == id_
    assert notificacion.se_atiende_a_mano and "FV-SIN-EVENTOS" in notificacion.mensaje
    assert _sin_trazabilidad(entorno_api, ID_CONTADORA) == []  # técnica: no llega al contador


def test_consultas_repetidas_dejan_una_sola_notificacion_abierta(entorno_api, catalogo):
    id_ = _sin_eventos(entorno_api, catalogo)
    for _ in range(3):
        r = entorno_api.cliente.get(f"/transacciones/{id_}/eventos", headers=CONTADOR)
        assert r.status_code == 200 and r.json() == []
        assert r.headers["x-trazabilidad"] == "inconsistente"
    assert len(_sin_trazabilidad(entorno_api, ID_ADMIN)) == 1


def test_otra_transaccion_sin_eventos_tiene_su_propia_notificacion(entorno_api, catalogo):
    for numero in ("FV-SIN-1", "FV-SIN-2"):
        id_ = _sin_eventos(entorno_api, catalogo, numero)
        casos.consultar_trazabilidad(entorno_api.transacciones, entorno_api.notificaciones, id_)
    assert len(_sin_trazabilidad(entorno_api, ID_ADMIN)) == 2


def test_con_eventos_la_api_no_lleva_el_encabezado(entorno_api, catalogo):
    id_ = entorno_api.transacciones.guardar(resultado_alerta_con_asiento(catalogo, "FV-CON-EVENTOS"))
    r = entorno_api.cliente.get(f"/transacciones/{id_}/eventos", headers=CONTADOR)
    assert r.status_code == 200 and "x-trazabilidad" not in r.headers


def test_el_detalle_web_muestra_el_aviso(entorno_web, catalogo):
    id_ = _sin_eventos(entorno_web, catalogo)
    sesion_web(entorno_web.cliente, Rol.CONTADOR)
    pagina = entorno_web.cliente.get(f"/web/transacciones/{id_}")
    assert pagina.status_code == 200
    assert 'role="alert"' in pagina.text and "no tiene registro de trazabilidad" in pagina.text
    assert len(_sin_trazabilidad(entorno_web, ID_ADMIN)) == 1


def test_si_la_notificacion_no_se_puede_registrar_la_consulta_responde_con_el_aviso(entorno_api, catalogo, caplog):
    id_ = _sin_eventos(entorno_api, catalogo)

    class NotificacionesCaidas:
        def registrar(self, causa):
            raise RepositorioNoDisponibleError("la base no responde")

    trazabilidad = casos.consultar_trazabilidad(entorno_api.transacciones, NotificacionesCaidas(), id_)
    assert trazabilidad.aviso is not None
    assert "No se pudo registrar la alerta técnica" in caplog.text
