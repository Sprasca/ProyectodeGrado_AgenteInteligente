"""Catálogo administrado por el contador (RF09): cuentas, reglas y su historial."""

from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder

from ....application import catalogo as catalogo_casos
from ....domain.puc import ReglaIngreso
from ..dependencias import (
    Autorizado,
    RepoCatalogo,
)
from ..esquemas import (
    CuentaEntrada,
    ReglaEdicion,
    ReglaEntrada,
    regla_respuesta,
)
from ..permisos import UsuarioAutorizado

router = APIRouter()


@router.get("/catalogo/cuentas", dependencies=[Autorizado])
def listar_cuentas(repositorio: RepoCatalogo):
    return jsonable_encoder(catalogo_casos.listar_cuentas(repositorio))


@router.post("/catalogo/cuentas", status_code=status.HTTP_201_CREATED, dependencies=[Autorizado])
def crear_cuenta(cuenta: CuentaEntrada, repositorio: RepoCatalogo):
    """Código repetido → 409. Datos inválidos → 422. Las cuentas no se borran."""
    return jsonable_encoder(catalogo_casos.crear_cuenta(repositorio, cuenta.codigo, cuenta.nombre, cuenta.naturaleza))


@router.get("/reglas", dependencies=[Autorizado])
def listar_reglas(repositorio: RepoCatalogo, activa: bool | None = None):
    return jsonable_encoder(catalogo_casos.listar_reglas(repositorio, activa))


@router.get("/reglas/{codigo}", dependencies=[Autorizado])
def obtener_regla(codigo: str, repositorio: RepoCatalogo):
    regla = catalogo_casos.obtener_regla(repositorio, codigo)
    if regla is None:
        raise HTTPException(404, f"No existe la regla {codigo}.")
    return jsonable_encoder(regla)


@router.post("/reglas", status_code=status.HTTP_201_CREATED)
def crear_regla(regla: ReglaEntrada, usuario: UsuarioAutorizado, repositorio: RepoCatalogo, confirmar: bool = False):
    """Errores → 422. Advertencias de conflicto sin confirmar=true → 409 (no guarda)."""
    nueva = ReglaIngreso(regla.codigo, regla.cuenta_ingreso, tuple(regla.palabras_clave), regla.descripcion)
    guardada = catalogo_casos.crear_regla(repositorio, nueva, confirmar=confirmar, usuario=usuario.nombre_usuario)
    return regla_respuesta(guardada)


@router.put("/reglas/{codigo}")
def editar_regla(
    codigo: str, regla: ReglaEdicion, usuario: UsuarioAutorizado, repositorio: RepoCatalogo, confirmar: bool = False
):
    """Como POST /reglas. El código de una regla no se puede cambiar."""
    if regla.codigo is not None and regla.codigo.strip() != codigo:
        raise HTTPException(422, "El código de una regla no se puede cambiar.")
    guardada = catalogo_casos.editar_regla(
        repositorio,
        codigo,
        regla.cuenta_ingreso,
        regla.palabras_clave,
        regla.descripcion,
        confirmar=confirmar,
        usuario=usuario.nombre_usuario,
    )
    return regla_respuesta(guardada)


@router.post("/reglas/{codigo}/activar")
def activar_regla(codigo: str, usuario: UsuarioAutorizado, repositorio: RepoCatalogo):
    return jsonable_encoder(catalogo_casos.activar_regla(repositorio, codigo, usuario=usuario.nombre_usuario))


@router.post("/reglas/{codigo}/desactivar")
def desactivar_regla(codigo: str, usuario: UsuarioAutorizado, repositorio: RepoCatalogo):
    return jsonable_encoder(catalogo_casos.desactivar_regla(repositorio, codigo, usuario=usuario.nombre_usuario))


@router.get("/reglas/{codigo}/historial", dependencies=[Autorizado])
def historial_regla(codigo: str, repositorio: RepoCatalogo):
    return jsonable_encoder(catalogo_casos.historial_regla(repositorio, codigo))
