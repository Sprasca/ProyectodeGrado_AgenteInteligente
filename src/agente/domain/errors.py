class ErrorDeDominio(Exception):
    """Base de los errores de reglas de negocio."""


class AsientoInvalidoError(ErrorDeDominio):
    """El asiento no cumple la partida doble o tiene partidas inválidas."""


class CuentaNoExisteError(ErrorDeDominio):
    """La cuenta no existe en el catálogo del PUC cargado."""


class CatalogoInvalidoError(ErrorDeDominio):
    """El catálogo de data/puc es inconsistente (códigos repetidos, reglas mal dirigidas)."""


class RolesCuentasInvalidosError(CatalogoInvalidoError):
    """data/puc/roles_cuentas.csv nombra un rol desconocido o apunta a una cuenta que no está en el catálogo."""


class RolSinCuentaError(CuentaNoExisteError):
    """Un rol contable no tiene cuenta (ni en roles_cuentas.csv ni por las preferencias del catálogo)."""


class FacturaDuplicadaError(ErrorDeDominio):
    """
    Ya existe una transacción con ese número de factura, CUFE o documento (SHA-256).
    id_existente es la transacción original, para que el contador la ubique (None si no se pudo saber).
    """

    def __init__(self, mensaje: str, id_existente: object | None = None) -> None:
        super().__init__(mensaje)
        self.id_existente = id_existente


class TransicionInvalidaError(ErrorDeDominio):
    """El cambio de estado pedido no está permitido desde el estado actual."""


class TransaccionNoEncontradaError(ErrorDeDominio):
    """No existe una transacción con el id indicado."""


class DatosInvalidosError(ErrorDeDominio):
    """Los datos enviados tienen errores que impiden guardarlos."""

    def __init__(self, errores: tuple[str, ...] | list[str]) -> None:
        self.errores = tuple(errores)
        super().__init__(" ".join(self.errores))


class ReglaInvalidaError(DatosInvalidosError):
    """La regla tiene errores de validación (RF09)."""


class CuentaInvalidaError(DatosInvalidosError):
    """La cuenta nueva tiene errores de validación."""


class ConflictoReglaError(ErrorDeDominio):
    """La regla es válida pero sus palabras clave chocan con otras reglas activas; falta confirmar."""

    def __init__(self, advertencias: tuple) -> None:
        self.advertencias = tuple(advertencias)
        super().__init__(
            "La regla tiene palabras clave que ya usan otras reglas activas con otra cuenta. "
            "Revise las advertencias y repita la solicitud con confirmar=true para guardarla."
        )


class CuentaDuplicadaError(ErrorDeDominio):
    """Ya existe una cuenta con ese código en el catálogo."""


class ReglaNoEncontradaError(ErrorDeDominio):
    """No existe una regla con ese código."""


class UsuarioInvalidoError(DatosInvalidosError):
    """Los datos del usuario tienen errores de validación."""


class UsuarioDuplicadoError(ErrorDeDominio):
    """Ya existe un usuario con ese nombre de usuario."""


class UsuarioNoEncontradoError(ErrorDeDominio):
    """No existe un usuario con ese id."""


class UltimoAdministradorError(ErrorDeDominio):
    """El cambio dejaría el sistema sin ningún ADMIN activo."""


class MotivoInvalidoError(DatosInvalidosError):
    """Falta el motivo de una acción del contador o es demasiado corto."""


class RutaNoPermitidaError(ErrorDeDominio):
    """La carpeta pedida está fuera de DIRECTORIO_ENTRADA."""


class CarpetaInvalidaError(DatosInvalidosError):
    """
    La carpeta elegida para la recepción automática no se puede vigilar: no existe, está fuera de
    RAIZ_CARPETAS_VIGILADAS o es (o está dentro de) la de recibidos o la de no recibidos.
    """


class DocumentoInvalidoError(ErrorDeDominio):
    """El archivo no es un XML o PDF de factura completo y legible (no se reintenta)."""


# --- Reportes diarios (RF06, RF07) ----------------------------------------------------------------------


class ConsolidacionBloqueadaError(ErrorDeDominio):
    """
    Hay transacciones EN_ALERTA sin resolver (RF06 1.a) o facturas en la cola del LLM (EN_COLA_LLM) en la
    jornada: no se consolida.
    """

    def __init__(self, pendientes: int, en_clasificacion: int = 0) -> None:
        partes = []
        if pendientes:
            partes.append(
                f"hay {pendientes} transacción(es) EN_ALERTA sin resolver en la jornada. El contador debe "
                "resolverlas (aprobar, corregir o rechazar) antes de consolidar."
            )
        if en_clasificacion:
            partes.append(
                f"{en_clasificacion} facturas en clasificación (esperan la sugerencia del LLM en la cola). Se "
                "podrá consolidar cuando salgan de la cola."
            )
        super().__init__("No se puede consolidar: " + " Además, ".join(partes) if partes else "No se puede consolidar.")
        self.pendientes = pendientes
        self.en_clasificacion = en_clasificacion


class SinTransaccionesError(ErrorDeDominio):
    """No hay transacciones aprobadas sin reporte en la jornada: no se crea un reporte vacío."""


class ConsolidacionInconsistenteError(ErrorDeDominio):
    """Error de integridad del sistema (RF06 3.a): débitos y créditos no cuadran o falta un asiento."""


class ReporteNoEncontradoError(ErrorDeDominio):
    """No existe un reporte con el id indicado."""


class ExportacionFallidaError(ErrorDeDominio):
    """No se pudo generar el archivo de exportación (RF07 anomalía 4): el reporte sigue CONSOLIDADO."""


class JornadaCerradaError(TransicionInvalidaError):
    """La jornada ya tiene un reporte de cierre vigente: no admite más reportes salvo que ese cierre se anule."""


class LimiteDeReportesError(TransicionInvalidaError):
    """La jornada ya tiene 4 reportes parciales vigentes; el quinto cupo es del reporte de cierre."""


class JornadaNoTerminadaError(TransicionInvalidaError):
    """El reporte de cierre se hace cuando ya pasó la HORA_CIERRE de esa jornada."""


class HorarioInvalidoError(DatosInvalidosError):
    """Horas con formato inválido o apertura que no es anterior al cierre."""


class XmlInvalidoError(ErrorDeDominio):
    """El XML generado no cumple el esquema XSD versionado del reporte (RF07 anomalía 4)."""


class NotificacionNoEncontradaError(ErrorDeDominio):
    """No existe la notificación o no es de este usuario (cada usuario solo ve las suyas)."""
