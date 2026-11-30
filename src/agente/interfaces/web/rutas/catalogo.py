"""Catálogo (RF09): reglas de clasificación y cuentas del PUC. Las consultan el contador y el auxiliar; solo el
contador las crea, edita, activa y desactiva.

Una regla con errores no se guarda y los errores se muestran junto al formulario. Una regla válida cuyas palabras
clave ya usan otras reglas activas con otra cuenta tampoco se guarda todavía: se muestran las advertencias antes de
guardar y el contador decide si la guarda de todos modos (RF09 2.a). La validación es la del dominio, como en la API.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import Response

from ....application import catalogo as catalogo_casos
from ....domain.enums import Naturaleza
from ....domain.errors import ConflictoReglaError, DatosInvalidosError
from ....domain.puc import ReglaIngreso
from ...api.dependencias import RepoCatalogo
from ..permisos import SesionAutorizada
from ..plantillas import pagina, redirigir

router = APIRouter()


def palabras_de(texto: str) -> list[str]:
    """Las palabras clave, separadas por comas o por renglones."""
    return [p.strip() for p in re.split(r"[,\n;]", texto or "") if p.strip()]


def _cuentas_de_ingreso(repositorio) -> list:
    return [c for c in catalogo_casos.listar_cuentas(repositorio) if c.codigo.startswith("4")]


def _formulario(
    request: Request, repositorio, valores: dict, *, editar: str | None, errores=(), advertencias=(), status_code=200
) -> Response:
    contexto = {
        "valores": valores,
        "editar": editar,
        "errores": list(errores),
        "advertencias": [str(a) for a in advertencias],
        "cuentas_ingreso": _cuentas_de_ingreso(repositorio),
    }
    if editar:
        contexto["historial"] = catalogo_casos.historial_regla(repositorio, editar)
        contexto["regla"] = catalogo_casos.obtener_regla(repositorio, editar)
    return pagina(request, "regla.html", contexto, status_code=status_code)


def _guardar(request: Request, repositorio, guardar, valores: dict, editar: str | None) -> Response:
    try:
        guardada = guardar()
    except ConflictoReglaError as exc:
        return _formulario(request, repositorio, valores, editar=editar, advertencias=exc.advertencias, status_code=409)
    except DatosInvalidosError as exc:
        return _formulario(request, repositorio, valores, editar=editar, errores=exc.errores, status_code=422)
    confirmadas = f" con {len(guardada.advertencias)} advertencia(s) confirmada(s)" if guardada.advertencias else ""
    return redirigir(
        request, f"/web/reglas/{guardada.regla.codigo}", f"Se guardó la regla {guardada.regla.codigo}{confirmadas}."
    )


@router.get("/reglas")
def listar_reglas(request: Request, sesion: SesionAutorizada, repositorio: RepoCatalogo, activa: str = "") -> Response:
    filtro = {"true": True, "false": False}.get(activa)
    reglas = catalogo_casos.listar_reglas(repositorio, filtro)
    cuentas = {c.codigo: c.nombre for c in catalogo_casos.listar_cuentas(repositorio)}
    return pagina(request, "reglas.html", {"reglas": reglas, "cuentas": cuentas, "activa": activa})


@router.get("/reglas/nueva")
def nueva_regla(request: Request, sesion: SesionAutorizada, repositorio: RepoCatalogo) -> Response:
    valores = {"codigo": "", "cuenta_ingreso": "", "palabras_clave": "", "descripcion": ""}
    return _formulario(request, repositorio, valores, editar=None)


@router.post("/reglas")
def crear_regla(
    request: Request,
    sesion: SesionAutorizada,
    repositorio: RepoCatalogo,
    codigo: Annotated[str, Form()] = "",
    cuenta_ingreso: Annotated[str, Form()] = "",
    palabras_clave: Annotated[str, Form()] = "",
    descripcion: Annotated[str, Form()] = "",
    confirmar: Annotated[bool, Form()] = False,
) -> Response:
    valores = {
        "codigo": codigo,
        "cuenta_ingreso": cuenta_ingreso,
        "palabras_clave": palabras_clave,
        "descripcion": descripcion,
    }
    nueva = ReglaIngreso(
        codigo.strip(), cuenta_ingreso.strip(), tuple(palabras_de(palabras_clave)), descripcion.strip()
    )
    return _guardar(
        request,
        repositorio,
        lambda: catalogo_casos.crear_regla(
            repositorio, nueva, confirmar=confirmar, usuario=sesion.usuario.nombre_usuario
        ),
        valores,
        editar=None,
    )


@router.get("/reglas/{codigo}")
def ver_regla(request: Request, codigo: str, sesion: SesionAutorizada, repositorio: RepoCatalogo) -> Response:
    regla = catalogo_casos.obtener_regla(repositorio, codigo)
    if regla is None:
        raise HTTPException(404, f"No existe la regla {codigo}.")
    valores = {
        "codigo": regla.codigo,
        "cuenta_ingreso": regla.cuenta_ingreso,
        "palabras_clave": ", ".join(regla.palabras_clave),
        "descripcion": regla.descripcion,
    }
    return _formulario(request, repositorio, valores, editar=codigo)


@router.post("/reglas/{codigo}")
def editar_regla(
    request: Request,
    codigo: str,
    sesion: SesionAutorizada,
    repositorio: RepoCatalogo,
    cuenta_ingreso: Annotated[str, Form()] = "",
    palabras_clave: Annotated[str, Form()] = "",
    descripcion: Annotated[str, Form()] = "",
    confirmar: Annotated[bool, Form()] = False,
) -> Response:
    """El código de una regla no cambia (va en la ruta)."""
    valores = {
        "codigo": codigo,
        "cuenta_ingreso": cuenta_ingreso,
        "palabras_clave": palabras_clave,
        "descripcion": descripcion,
    }
    return _guardar(
        request,
        repositorio,
        lambda: catalogo_casos.editar_regla(
            repositorio,
            codigo,
            cuenta_ingreso.strip(),
            palabras_de(palabras_clave),
            descripcion.strip(),
            confirmar=confirmar,
            usuario=sesion.usuario.nombre_usuario,
        ),
        valores,
        editar=codigo,
    )


@router.post("/reglas/{codigo}/activar")
def activar_regla(request: Request, codigo: str, sesion: SesionAutorizada, repositorio: RepoCatalogo) -> Response:
    catalogo_casos.activar_regla(repositorio, codigo, usuario=sesion.usuario.nombre_usuario)
    return redirigir(request, f"/web/reglas/{codigo}", f"Se activó la regla {codigo}.")


@router.post("/reglas/{codigo}/desactivar")
def desactivar_regla(request: Request, codigo: str, sesion: SesionAutorizada, repositorio: RepoCatalogo) -> Response:
    catalogo_casos.desactivar_regla(repositorio, codigo, usuario=sesion.usuario.nombre_usuario)
    return redirigir(request, f"/web/reglas/{codigo}", f"Se desactivó la regla {codigo}: ya no clasifica.")


@router.get("/cuentas")
def listar_cuentas(request: Request, sesion: SesionAutorizada, repositorio: RepoCatalogo) -> Response:
    contexto = {"cuentas": catalogo_casos.listar_cuentas(repositorio), "valores": {}, "errores": []}
    return pagina(request, "cuentas.html", contexto)


@router.post("/cuentas")
def crear_cuenta(
    request: Request,
    sesion: SesionAutorizada,
    repositorio: RepoCatalogo,
    codigo: Annotated[str, Form()] = "",
    nombre: Annotated[str, Form()] = "",
    naturaleza: Annotated[str, Form()] = "",
) -> Response:
    """Código repetido → 409 (mensaje junto al formulario). Datos inválidos → 422. Las cuentas no se borran."""
    valores = {"codigo": codigo, "nombre": nombre, "naturaleza": naturaleza}
    errores: list[str] = []
    if naturaleza not in Naturaleza.__members__:
        errores.append("Elija si la cuenta es de naturaleza débito o crédito.")
    else:
        try:
            cuenta = catalogo_casos.crear_cuenta(repositorio, codigo.strip(), nombre.strip(), Naturaleza(naturaleza))
            return redirigir(request, "/web/cuentas", f"Se creó la cuenta {cuenta.codigo} {cuenta.nombre}.")
        except DatosInvalidosError as exc:
            errores.extend(exc.errores)
    contexto = {"cuentas": catalogo_casos.listar_cuentas(repositorio), "valores": valores, "errores": errores}
    return pagina(request, "cuentas.html", contexto, status_code=422)
