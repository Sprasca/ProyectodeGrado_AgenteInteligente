"""RF02 situación 1: una factura con la descripción de la venta incompleta queda en alerta para revisión."""

import uuid

import pytest
from autenticacion_pruebas import USUARIOS, encabezados
from fabricas import xml_factura

from agente.application.registrar_documento import clasificar_documento
from agente.domain.enums import EstadoTransaccion, Rol, TipoDocumento, TipoNotificacion

AUXILIAR = encabezados(Rol.AUXILIAR)
ID_CONTADORA = USUARIOS[Rol.CONTADOR].id


@pytest.mark.parametrize("descripcion", ["", "   "])
def test_la_linea_sin_descripcion_deja_la_factura_en_alerta_sin_asiento(catalogo, descripcion):
    resultado = clasificar_documento(
        xml_factura("FV-SIN-DESC", descripcion=descripcion), TipoDocumento.XML, catalogo, usar_nlp=False
    )
    assert resultado.estado is EstadoTransaccion.EN_ALERTA
    assert resultado.asiento is None
    assert resultado.motivos_alerta


def test_la_alerta_por_descripcion_incompleta_llega_al_contador_para_revision(entorno_api):
    r = entorno_api.cliente.post(
        "/facturas/clasificar",
        files={"archivo": ("sin_descripcion.xml", xml_factura("FV-SIN-DESC", descripcion=""), "application/xml")},
        params={"usar_nlp": "false"},
        headers=AUXILIAR,
    )
    assert r.status_code == 200
    id_ = uuid.UUID(r.json()["id"])
    assert entorno_api.transacciones.obtener(id_).estado is EstadoTransaccion.EN_ALERTA
    (alerta,) = [
        n for n in entorno_api.notificaciones.listar(ID_CONTADORA) if n.tipo is TipoNotificacion.TRANSACCION_EN_ALERTA
    ]
    assert "FV-SIN-DESC" in alerta.mensaje and not alerta.informativa
