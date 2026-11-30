"""Cómo responde la API a los errores del dominio y de los puertos (código HTTP y cuerpo)."""

from dataclasses import asdict

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ...application.puertos.errores import CuentaNoSembradaError, RepositorioNoDisponibleError
from ...domain.errors import (
    AsientoInvalidoError,
    ConflictoReglaError,
    ConsolidacionBloqueadaError,
    ConsolidacionInconsistenteError,
    CuentaDuplicadaError,
    CuentaNoExisteError,
    DatosInvalidosError,
    ExportacionFallidaError,
    FacturaDuplicadaError,
    NotificacionNoEncontradaError,
    ReglaNoEncontradaError,
    ReporteNoEncontradoError,
    RutaNoPermitidaError,
    SinTransaccionesError,
    TransaccionNoEncontradaError,
    TransicionInvalidaError,
    UltimoAdministradorError,
    UsuarioDuplicadoError,
    UsuarioNoEncontradoError,
)

# Código HTTP de cada error del dominio y de los puertos. La interfaz web usa la misma tabla (web/errores.py).
CODIGO_POR_ERROR: dict[type[Exception], int] = {
    RepositorioNoDisponibleError: 503,
    CuentaNoSembradaError: 409,
    TransaccionNoEncontradaError: 404,
    FacturaDuplicadaError: 409,
    TransicionInvalidaError: 409,
    AsientoInvalidoError: 422,
    CuentaNoExisteError: 422,
    CuentaDuplicadaError: 409,
    ReglaNoEncontradaError: 404,
    UsuarioDuplicadoError: 409,
    UsuarioNoEncontradoError: 404,
    UltimoAdministradorError: 409,
    RutaNoPermitidaError: 403,
    ReporteNoEncontradoError: 404,
    NotificacionNoEncontradaError: 404,
    SinTransaccionesError: 409,
    # Errores de integridad del sistema (RF06 3.a, RF07 anomalía 4): no los resuelve el usuario.
    ConsolidacionInconsistenteError: 500,
    ExportacionFallidaError: 500,
    # Con cuerpo propio (ver registrar_manejadores).
    ConsolidacionBloqueadaError: 409,
    DatosInvalidosError: 422,
    ConflictoReglaError: 409,
}
_CON_CUERPO_PROPIO = (ConsolidacionBloqueadaError, DatosInvalidosError, ConflictoReglaError)


def _manejador(codigo: int):
    def manejar(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=codigo, content={"detail": str(exc)})

    return manejar


def registrar_manejadores(app: FastAPI) -> None:
    for error, codigo in CODIGO_POR_ERROR.items():
        if error not in _CON_CUERPO_PROPIO:
            app.add_exception_handler(error, _manejador(codigo))

    @app.exception_handler(ConsolidacionBloqueadaError)
    def _consolidacion_bloqueada(_: Request, exc: ConsolidacionBloqueadaError) -> JSONResponse:
        """RF06 1.a: informa el número de transacciones EN_ALERTA pendientes y de facturas en la cola del LLM."""
        contenido = {"detail": str(exc), "pendientes": exc.pendientes, "en_clasificacion": exc.en_clasificacion}
        return JSONResponse(status_code=CODIGO_POR_ERROR[ConsolidacionBloqueadaError], content=contenido)

    @app.exception_handler(DatosInvalidosError)
    def _datos_invalidos(_: Request, exc: DatosInvalidosError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc), "errores": list(exc.errores)})

    @app.exception_handler(ConflictoReglaError)
    def _conflicto_regla(_: Request, exc: ConflictoReglaError) -> JSONResponse:
        advertencias = [asdict(a) | {"mensaje": str(a)} for a in exc.advertencias]
        return JSONResponse(status_code=409, content={"detail": str(exc), "advertencias": advertencias})
