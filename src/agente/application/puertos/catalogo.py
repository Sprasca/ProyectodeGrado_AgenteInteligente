"""Puerto del catálogo administrado por el contador (RF09): cuentas, reglas y su historial."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from ...domain.enums import AccionHistorial, Naturaleza
from ...domain.puc import CuentaPUC, ReglaIngreso
from ...domain.reglas import (
    ConflictoPalabra,
    ReglaAdministrada,
)


@dataclass(frozen=True)
class EntradaHistorial:
    id: int
    regla_codigo: str
    accion: AccionHistorial
    antes: dict[str, Any] | None
    despues: dict[str, Any] | None
    usuario: str | None
    fecha: datetime | None

@dataclass(frozen=True)
class ReglaGuardada:
    """Regla tal como quedó y las advertencias que el contador confirmó al guardarla."""

    regla: ReglaAdministrada
    advertencias: tuple[ConflictoPalabra, ...] = ()

class RepositorioCatalogo(Protocol):
    def listar_cuentas(self) -> list[CuentaPUC]: ...

    def crear_cuenta(self, codigo: str, nombre: str, naturaleza: Naturaleza) -> CuentaPUC:
        """CuentaInvalidaError si los datos no sirven; CuentaDuplicadaError si el código ya existe."""
        ...

    def listar_reglas(self, activa: bool | None = None) -> list[ReglaAdministrada]: ...

    def obtener_regla(self, codigo: str) -> ReglaAdministrada | None: ...

    def crear_regla(
        self, regla: ReglaIngreso, *, confirmar: bool = False, usuario: str | None = None
    ) -> ReglaGuardada:
        """ReglaInvalidaError con errores; ConflictoReglaError con advertencias y sin confirmar."""
        ...

    def editar_regla(
        self,
        codigo: str,
        cuenta_ingreso: str,
        palabras_clave: Sequence[str],
        descripcion: str = "",
        *,
        confirmar: bool = False,
        usuario: str | None = None,
    ) -> ReglaGuardada:
        """Como crear_regla; el código no cambia. ReglaNoEncontradaError si no existe."""
        ...

    def activar_regla(self, codigo: str, *, usuario: str | None = None) -> ReglaAdministrada: ...

    def desactivar_regla(self, codigo: str, *, usuario: str | None = None) -> ReglaAdministrada: ...

    def historial(self, codigo: str) -> list[EntradaHistorial]:
        """Cambios de la regla, del más antiguo al más reciente. ReglaNoEncontradaError si no existe."""
        ...
