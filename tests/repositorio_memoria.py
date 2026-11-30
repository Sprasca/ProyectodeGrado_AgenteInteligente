"""Repositorio de transacciones en memoria. SOLO para pruebas; misma interfaz que RepositorioSQL."""

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from itertools import count

from repositorio_jornada_memoria import RepositorioHorarioMemoria
from repositorio_notificaciones_memoria import RepositorioNotificacionesMemoria

from agente.domain.asiento import Partida
from agente.domain.documento import DocumentoOriginal, DocumentoRegistrado
from agente.domain.enums import CanalRecepcion, EstadoTransaccion, TipoEvento, TipoNotificacion
from agente.domain.errors import TransaccionNoEncontradaError
from agente.domain.jornada import jornada_de
from agente.domain.notificaciones import (
    causa_transaccion_en_alerta,
    clave_jornada,
    clave_transaccion,
    resolucion_jornada_sin_alertas,
    resolucion_transaccion,
)
from agente.domain.puc import CatalogoPUC
from agente.domain.reportes import exigir_sin_reporte
from agente.domain.resultado import ResultadoClasificacion
from agente.domain.transacciones import (
    CriteriosBusqueda,
    exigir_motivo,
    motivo_opcional,
    validar_aprobacion,
    validar_correccion,
    validar_rechazo,
)
from agente.infrastructure.db.transacciones import (
    CuentaNoSembradaError,
    EventoTransaccion,
    TransaccionRegistrada,
    canal_de_recepcion,
    columnas_de_tiempo,
    datos_clasificacion,
    datos_recepcion,
    detalle_lineas,
    documento_duplicado,
    estado_y_partidas,
    factura_duplicada,
)


@dataclass
class FilaCola:
    """Una fila de cola_llm."""

    encolada_en: datetime
    proximo_intento_en: datetime
    intentos: int = 0
    ultimo_error: str | None = None
    primer_intento_en: datetime | None = None
    pausa_desde: datetime | None = None


class RepositorioMemoria:
    def __init__(
        self,
        catalogo: CatalogoPUC,
        cuentas_en_bd: set[str] | None = None,
        horario: RepositorioHorarioMemoria | None = None,
        reloj: Callable[[], datetime] | None = None,
        notificaciones: RepositorioNotificacionesMemoria | None = None,
    ) -> None:
        """
        cuentas_en_bd simula la tabla cuenta_puc (llave foránea); por defecto, las del catálogo.
        horario: el de la jornada (comparte la tabla horario_jornada con la API). reloj: el instante de
        recepción de cada factura (por defecto, ahora), para probar a qué jornada pertenece.
        """
        self.horario = horario if horario is not None else RepositorioHorarioMemoria()
        # Las notificaciones (comparten la base en SQL). None: las pruebas que no las usan no las crean.
        self.notificaciones = notificaciones
        self.reloj = reloj or (lambda: datetime.now(UTC))
        self._catalogo = catalogo
        self._cuentas_en_bd = cuentas_en_bd if cuentas_en_bd is not None else {c.codigo for c in catalogo.cuentas}
        self._por_id: dict[uuid.UUID, TransaccionRegistrada] = {}
        self._eventos: list[EventoTransaccion] = []
        self._documentos: dict[uuid.UUID, DocumentoOriginal] = {}
        self._ids_evento = count(1)
        self.cola: dict[uuid.UUID, FilaCola] = {}  # transacción EN_COLA_LLM → su fila (tabla cola_llm)

    def _verificar_llave_foranea(self, partidas: Sequence[Partida]) -> None:
        for p in partidas:
            if p.cuenta not in self._cuentas_en_bd:
                raise CuentaNoSembradaError(p.cuenta)

    def _registrar(self, transaccion_id, tipo, usuario_id, *, motivo=None, antes=None, despues=None) -> None:
        self._eventos.append(
            EventoTransaccion(
                next(self._ids_evento), transaccion_id, tipo, usuario_id, datetime.now(UTC), motivo, antes, despues
            )
        )

    def guardar(
        self,
        resultado: ResultadoClasificacion,
        *,
        usuario_id: int | None = None,
        documento: DocumentoOriginal | None = None,
        canal: CanalRecepcion | None = None,
    ) -> uuid.UUID:
        factura = resultado.factura
        por_numero = next((t.id for t in self._por_id.values() if t.numero_factura == factura.numero), None)
        if por_numero is not None:
            raise factura_duplicada(factura.numero, id_existente=por_numero)
        por_cufe = next((t.id for t in self._por_id.values() if factura.cufe and t.cufe == factura.cufe), None)
        if por_cufe is not None:
            raise factura_duplicada(factura.numero, factura.cufe, por_cufe)
        if documento is not None:
            existente = next((i for i, d in self._documentos.items() if d.sha256 == documento.sha256), None)
            if existente is not None:
                raise documento_duplicado(documento.sha256, existente)
        if resultado.asiento is not None:
            self._verificar_llave_foranea(resultado.asiento.partidas)
        recibida = self.reloj()
        registro = TransaccionRegistrada(
            id=uuid.uuid4(),
            numero_factura=factura.numero,
            fecha=factura.fecha,
            nit_adquirente=factura.adquirente.nit,
            valor_total=factura.total_a_pagar,
            estado=resultado.estado,
            confianza=resultado.confianza,
            reglas_aplicadas=tuple(resultado.reglas_aplicadas),
            motivos_alerta=tuple(resultado.motivos_alerta),
            detalle_lineas=tuple(detalle_lineas(resultado)),
            partidas=resultado.asiento.partidas if resultado.asiento is not None else (),
            creado_en=recibida,
            cufe=factura.cufe,
            fecha_jornada=jornada_de(recibida, self.horario.vigente().hora_cierre),
            **columnas_de_tiempo(resultado),
        )
        self._por_id[registro.id] = registro
        if documento is not None:
            self._documentos[registro.id] = replace(documento, recibido_en=datetime.now(UTC))
        recepcion = datos_recepcion(resultado, documento, canal)
        self._registrar(registro.id, TipoEvento.RECIBIDA, usuario_id, despues=recepcion)
        if registro.estado is EstadoTransaccion.EN_COLA_LLM:
            # Como la fila de cola_llm: la cola registra CLASIFICADA (y la notificación) al terminar.
            self.cola[registro.id] = FilaCola(encolada_en=recibida, proximo_intento_en=recibida)
        else:
            self._registrar(registro.id, TipoEvento.CLASIFICADA, None, despues=datos_clasificacion(resultado))
        if self.notificaciones is not None and registro.estado is EstadoTransaccion.EN_ALERTA:
            self.notificaciones.notificar(causa_transaccion_en_alerta(registro))
        return registro.id

    def terminar_en_cola(self, id_transaccion: uuid.UUID, resultado: ResultadoClasificacion, despues: dict) -> None:
        """Lo que hace la cola del LLM al terminar una factura (como aplicar_clasificacion en SQL)."""
        t = self._por_id[id_transaccion]
        if resultado.asiento is not None:
            self._verificar_llave_foranea(resultado.asiento.partidas)
        self._por_id[t.id] = replace(
            t,
            estado=resultado.estado,
            confianza=resultado.confianza,
            reglas_aplicadas=tuple(resultado.reglas_aplicadas),
            motivos_alerta=tuple(resultado.motivos_alerta),
            detalle_lineas=tuple(detalle_lineas(resultado)),
            partidas=resultado.asiento.partidas if resultado.asiento is not None else (),
            **columnas_de_tiempo(resultado),
        )
        self._registrar(t.id, TipoEvento.CLASIFICADA, None, despues=despues)
        del self.cola[t.id]
        if self.notificaciones is not None and resultado.estado is EstadoTransaccion.EN_ALERTA:
            self.notificaciones.notificar(causa_transaccion_en_alerta(self._por_id[t.id]))

    def documento_original(self, id_transaccion: uuid.UUID) -> DocumentoOriginal | None:
        return self._documentos.get(id_transaccion)

    def obtener(self, id_transaccion: uuid.UUID) -> TransaccionRegistrada | None:
        return self._por_id.get(id_transaccion)

    def listar(self, estado: EstadoTransaccion | None = None) -> list[TransaccionRegistrada]:
        return [t for t in self._por_id.values() if estado is None or t.estado == estado]

    def buscar(self, criterios: CriteriosBusqueda, limite: int | None = None) -> list[TransaccionRegistrada]:
        encontradas = [
            t
            for t in self._por_id.values()
            if criterios.cumple(
                fecha=t.fecha,
                fecha_jornada=t.fecha_jornada,
                estado=t.estado,
                nit_adquirente=t.nit_adquirente,
                cuentas=[p.cuenta for p in t.partidas],
            )
        ]
        return encontradas[:limite] if limite is not None else encontradas

    def _cargar(self, id_transaccion: uuid.UUID) -> TransaccionRegistrada:
        t = self._por_id.get(id_transaccion)
        if t is None:
            raise TransaccionNoEncontradaError(f"No existe la transacción {id_transaccion}.")
        return t

    def _resolver_alerta(self, id_transaccion, accion, usuario_id) -> None:
        if self.notificaciones is None:
            return
        self.notificaciones.atender_causa(
            TipoNotificacion.TRANSACCION_EN_ALERTA,
            clave_transaccion(id_transaccion),
            resolucion_transaccion(accion, usuario_id),
        )
        jornada = self._por_id[id_transaccion].fecha_jornada
        alertas = [t for t in self._por_id.values() if t.estado is EstadoTransaccion.EN_ALERTA]
        if not any(t.fecha_jornada == jornada for t in alertas):
            self.notificaciones.atender_causa(
                TipoNotificacion.CONSOLIDACION_BLOQUEADA, clave_jornada(jornada), resolucion_jornada_sin_alertas()
            )

    def aprobar(
        self, id_transaccion: uuid.UUID, *, usuario_id: int | None = None, motivo: str | None = None
    ) -> TransaccionRegistrada:
        motivo = motivo_opcional(motivo)
        t = self._cargar(id_transaccion)
        validar_aprobacion(t.estado, bool(t.partidas))
        self._por_id[t.id] = replace(t, estado=EstadoTransaccion.APROBADA_CONTADOR)
        self._registrar(
            t.id,
            TipoEvento.APROBADA,
            usuario_id,
            motivo=motivo,
            antes={"estado": t.estado.value},
            despues={"estado": EstadoTransaccion.APROBADA_CONTADOR.value},
        )
        self._resolver_alerta(t.id, "aprobó", usuario_id)
        return self._por_id[t.id]

    def corregir(
        self,
        id_transaccion: uuid.UUID,
        partidas: Sequence[Partida],
        *,
        motivo: str,
        usuario_id: int | None = None,
    ) -> TransaccionRegistrada:
        motivo = exigir_motivo(motivo, "corregir")
        t = self._cargar(id_transaccion)
        exigir_sin_reporte(t.reporte_id, "corregir")
        asiento = validar_correccion(t.estado, partidas, self._catalogo)
        self._verificar_llave_foranea(asiento.partidas)
        self._por_id[t.id] = replace(
            t,
            partidas=asiento.partidas,
            estado=EstadoTransaccion.CORREGIDA_CONTADOR,
            asiento_propuesto=t.asiento_propuesto if t.asiento_propuesto is not None else t.partidas,
            corregido_en=datetime.now(UTC),
        )
        self._registrar(
            t.id,
            TipoEvento.CORREGIDA,
            usuario_id,
            motivo=motivo,
            antes=estado_y_partidas(t.estado, t.partidas),
            despues=estado_y_partidas(EstadoTransaccion.CORREGIDA_CONTADOR, asiento.partidas),
        )
        self._resolver_alerta(t.id, "corrigió", usuario_id)
        return self._por_id[t.id]

    def rechazar(
        self, id_transaccion: uuid.UUID, *, motivo: str, usuario_id: int | None = None
    ) -> TransaccionRegistrada:
        motivo = exigir_motivo(motivo, "rechazar")
        t = self._cargar(id_transaccion)
        exigir_sin_reporte(t.reporte_id, "rechazar")
        validar_rechazo(t.estado)
        self._por_id[t.id] = replace(t, estado=EstadoTransaccion.RECHAZADA)
        self._registrar(
            t.id,
            TipoEvento.RECHAZADA,
            usuario_id,
            motivo=motivo,
            antes={"estado": t.estado.value},
            despues={"estado": EstadoTransaccion.RECHAZADA.value},
        )
        self._resolver_alerta(t.id, "rechazó", usuario_id)
        return self._por_id[t.id]

    def eventos(self, id_transaccion: uuid.UUID) -> list[EventoTransaccion]:
        self._cargar(id_transaccion)
        return [e for e in self._eventos if e.transaccion_id == id_transaccion]

    def documento(self, id_transaccion: uuid.UUID) -> DocumentoOriginal | None:
        self._cargar(id_transaccion)
        return self._documentos.get(id_transaccion)

    def documento_registrado(self, sha256: str) -> DocumentoRegistrado | None:
        for id_transaccion, documento in self._documentos.items():
            if documento.sha256 == sha256:
                recibida = next(
                    (e for e in self._eventos if e.transaccion_id == id_transaccion and e.tipo is TipoEvento.RECIBIDA),
                    None,
                )
                canal = canal_de_recepcion(recibida.despues if recibida else None)
                return DocumentoRegistrado(id_transaccion, documento.nombre_archivo, canal)
        return None
