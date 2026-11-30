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


def _manejador(codigo: int):
    def manejar(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=codigo, content={"detail": str(exc)})

    return manejar


def registrar_manejadores(app: FastAPI) -> None:
    app.add_exception_handler(RepositorioNoDisponibleError, _manejador(503))
    app.add_exception_handler(CuentaNoSembradaError, _manejador(409))
    app.add_exception_handler(TransaccionNoEncontradaError, _manejador(404))
    app.add_exception_handler(FacturaDuplicadaError, _manejador(409))
    app.add_exception_handler(TransicionInvalidaError, _manejador(409))
    app.add_exception_handler(AsientoInvalidoError, _manejador(422))
    app.add_exception_handler(CuentaNoExisteError, _manejador(422))
    app.add_exception_handler(CuentaDuplicadaError, _manejador(409))
    app.add_exception_handler(ReglaNoEncontradaError, _manejador(404))
    app.add_exception_handler(UsuarioDuplicadoError, _manejador(409))
    app.add_exception_handler(UsuarioNoEncontradoError, _manejador(404))
    app.add_exception_handler(UltimoAdministradorError, _manejador(409))
    app.add_exception_handler(RutaNoPermitidaError, _manejador(403))
    app.add_exception_handler(ReporteNoEncontradoError, _manejador(404))
    app.add_exception_handler(NotificacionNoEncontradaError, _manejador(404))
    app.add_exception_handler(SinTransaccionesError, _manejador(409))
    # Errores de integridad del sistema (RF06 3.a, RF07 anomalía 4): no los resuelve el usuario.
    app.add_exception_handler(ConsolidacionInconsistenteError, _manejador(500))
    app.add_exception_handler(ExportacionFallidaError, _manejador(500))

    @app.exception_handler(ConsolidacionBloqueadaError)
    def _consolidacion_bloqueada(_: Request, exc: ConsolidacionBloqueadaError) -> JSONResponse:
        """RF06 1.a: informa el número de transacciones EN_ALERTA pendientes y de facturas en la cola del LLM."""
        contenido = {"detail": str(exc), "pendientes": exc.pendientes, "en_clasificacion": exc.en_clasificacion}
        return JSONResponse(status_code=409, content=contenido)

    @app.exception_handler(DatosInvalidosError)
    def _datos_invalidos(_: Request, exc: DatosInvalidosError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc), "errores": list(exc.errores)})

    @app.exception_handler(ConflictoReglaError)
    def _conflicto_regla(_: Request, exc: ConflictoReglaError) -> JSONResponse:
        advertencias = [asdict(a) | {"mensaje": str(a)} for a in exc.advertencias]
        return JSONResponse(status_code=409, content={"detail": str(exc), "advertencias": advertencias})
