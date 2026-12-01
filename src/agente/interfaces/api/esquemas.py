"""Esquemas de entrada de la API (Pydantic) y cómo se presentan algunas respuestas."""

from dataclasses import asdict
from datetime import date
from decimal import Decimal

from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict

from ...application.carpetas import CarpetaEnEsteEntorno
from ...application.puertos.catalogo import ReglaGuardada
from ...domain.enums import (
    Naturaleza,
    Rol,
    TipoReporte,
)
from ...domain.jornada import Horario
from ...domain.notificaciones import Notificacion


class SolicitudCarpeta(BaseModel):
    # Relativa a DIRECTORIO_ENTRADA (o absoluta, pero dentro de él). Si es None se usa DIRECTORIO_FACTURAS.
    ruta: str | None = None
    recursivo: bool = False
    usar_nlp: bool = True


class PartidaEntrada(BaseModel):
    cuenta: str
    naturaleza: Naturaleza
    valor: Decimal
    descripcion: str = ""


class SolicitudCorreccion(BaseModel):
    partidas: list[PartidaEntrada]
    motivo: str  # al menos 10 caracteres (si no, 422)


class SolicitudRechazo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: str  # al menos 10 caracteres (si no, 422)


class SolicitudAprobacion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: str | None = None


class SolicitudAnulacion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    motivo: str  # al menos 10 caracteres (si no, 422)


class CuentaEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codigo: str
    nombre: str
    naturaleza: Naturaleza


class ReglaEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codigo: str
    cuenta_ingreso: str
    palabras_clave: list[str]
    descripcion: str = ""


class ReglaEdicion(BaseModel):
    """El código va en la ruta; si se envía en el cuerpo debe ser el mismo (no se puede cambiar)."""

    model_config = ConfigDict(extra="forbid")

    codigo: str | None = None
    cuenta_ingreso: str
    palabras_clave: list[str]
    descripcion: str = ""


class UsuarioEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre_usuario: str
    nombre_completo: str
    contrasena: str
    rol: Rol
    email: str | None = None  # opcional: para recibir las notificaciones por correo


class SolicitudConsolidacion(BaseModel):
    """PARCIAL: la jornada en curso. CIERRE: por defecto la última jornada terminada (o la de fecha_jornada)."""

    model_config = ConfigDict(extra="forbid")

    tipo: TipoReporte = TipoReporte.PARCIAL
    fecha_jornada: date | None = None


class CarpetaVigiladaEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Absoluta o relativa a RAIZ_CARPETAS_VIGILADAS; siempre dentro de ella.
    ruta: str


class HorarioEntrada(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hora_apertura: str  # HH:MM, hora de Colombia
    hora_cierre: str


class UsuarioEdicion(BaseModel):
    """Solo los campos que se envían cambian. Para desactivar: {"activo": false}."""

    model_config = ConfigDict(extra="forbid")

    rol: Rol | None = None
    activo: bool | None = None
    nombre_completo: str | None = None
    email: str | None = None  # "" quita el correo


def carpeta_vigilada_respuesta(carpeta: CarpetaEnEsteEntorno) -> dict:
    """ruta: absoluta, como la ve este servidor; relativa: lo que se guarda (relativa a RAIZ_CARPETAS_VIGILADAS)."""
    return {
        "ruta": carpeta.ruta,
        "relativa": carpeta.relativa,
        "actualizado_por": carpeta.actualizado_por,
        "actualizado_en": carpeta.actualizado_en,
    }


def horario_respuesta(horario: Horario) -> dict:
    return {
        "hora_apertura": f"{horario.hora_apertura:%H:%M}",
        "hora_cierre": f"{horario.hora_cierre:%H:%M}",
        "zona_horaria": "America/Bogota",
        "actualizado_por": horario.actualizado_por,
        "actualizado_en": horario.actualizado_en,
    }


def regla_respuesta(guardada: ReglaGuardada) -> dict:
    """La regla guardada y las advertencias que se confirmaron (vacías si no hubo conflicto)."""
    advertencias = [asdict(a) | {"mensaje": str(a)} for a in guardada.advertencias]
    return jsonable_encoder(guardada.regla) | {"advertencias": advertencias}


def notificacion_respuesta(notificacion: Notificacion) -> dict:
    return jsonable_encoder(asdict(notificacion) | {"se_atiende_a_mano": notificacion.se_atiende_a_mano})
