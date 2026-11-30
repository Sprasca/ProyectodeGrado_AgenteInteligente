"""Casos de uso del catálogo que administra el contador (RF09): cuentas, reglas y su historial.

La validación de una regla (cuenta de ingreso, palabras clave, conflictos con otras reglas que hay que confirmar)
es del dominio; el repositorio la aplica y deja cada cambio en el historial con su autor. Cada cambio invalida la
caché del catálogo de clasificación (lo conecta la raíz de composición).
"""

from __future__ import annotations

from collections.abc import Sequence

from ..domain.enums import Naturaleza
from ..domain.puc import CuentaPUC, ReglaIngreso
from ..domain.reglas import ReglaAdministrada
from .puertos.catalogo import EntradaHistorial, ReglaGuardada, RepositorioCatalogo


def listar_cuentas(repositorio: RepositorioCatalogo) -> list[CuentaPUC]:
    """El catálogo vigente (solo las cuentas activas)."""
    return repositorio.listar_cuentas()


def crear_cuenta(repositorio: RepositorioCatalogo, codigo: str, nombre: str, naturaleza: Naturaleza) -> CuentaPUC:
    """CuentaInvalidaError si los datos no sirven; CuentaDuplicadaError si el código ya existe."""
    return repositorio.crear_cuenta(codigo, nombre, naturaleza)


def listar_reglas(repositorio: RepositorioCatalogo, activa: bool | None = None) -> list[ReglaAdministrada]:
    return repositorio.listar_reglas(activa)


def obtener_regla(repositorio: RepositorioCatalogo, codigo: str) -> ReglaAdministrada | None:
    return repositorio.obtener_regla(codigo)


def crear_regla(
    repositorio: RepositorioCatalogo, regla: ReglaIngreso, *, confirmar: bool = False, usuario: str | None = None
) -> ReglaGuardada:
    """Errores → ReglaInvalidaError. Conflictos sin confirmar → ConflictoReglaError (RF09 2.a: no guarda)."""
    return repositorio.crear_regla(regla, confirmar=confirmar, usuario=usuario)


def editar_regla(
    repositorio: RepositorioCatalogo,
    codigo: str,
    cuenta_ingreso: str,
    palabras_clave: Sequence[str],
    descripcion: str = "",
    *,
    confirmar: bool = False,
    usuario: str | None = None,
) -> ReglaGuardada:
    """Como crear_regla. El código de una regla no se puede cambiar."""
    return repositorio.editar_regla(
        codigo, cuenta_ingreso, palabras_clave, descripcion, confirmar=confirmar, usuario=usuario
    )


def activar_regla(repositorio: RepositorioCatalogo, codigo: str, *, usuario: str | None = None) -> ReglaAdministrada:
    return repositorio.activar_regla(codigo, usuario=usuario)


def desactivar_regla(
    repositorio: RepositorioCatalogo, codigo: str, *, usuario: str | None = None
) -> ReglaAdministrada:
    return repositorio.desactivar_regla(codigo, usuario=usuario)


def historial_regla(repositorio: RepositorioCatalogo, codigo: str) -> list[EntradaHistorial]:
    return repositorio.historial(codigo)
