from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.exc import InterfaceError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from ...domain.enums import AccionHistorial, Naturaleza, OrigenRegla
from ...domain.errors import CatalogoInvalidoError, CuentaNoExisteError, RolesCuentasInvalidosError
from ...domain.puc import CatalogoPUC, CuentaPUC, ReglaIngreso
from ..roles_cuentas import catalogo_desde_csv
from .catalogo import instantanea, registrar_historial, regla_desde_fila
from .models import CuentaPUCModel, ReglaClasificacionModel
from .session import crear_sessionmaker
from .transacciones import RepositorioNoDisponibleError

# Autor de los cambios de reglas hechos por la siembra (historial_regla.usuario).
USUARIO_SIEMBRA = "scripts/sembrar_puc.py"


@dataclass
class ResumenSiembra:
    cuentas_insertadas: int = 0
    cuentas_sobrescritas: int = 0
    cuentas_omitidas: int = 0
    reglas_insertadas: int = 0
    reglas_sobrescritas: int = 0
    reglas_omitidas: int = 0
    # Con --sincronizar: reglas "csv" activas que ya no están en reglas_ingreso.csv, y reglas activas (de
    # cualquier origen) cuya cuenta quedó inactiva.
    reglas_desactivadas: list[str] = field(default_factory=list)
    # Con --sincronizar: cuentas "csv" que ya no están en cuentas_ventas.csv, y las que volvieron.
    cuentas_desactivadas: list[str] = field(default_factory=list)
    cuentas_reactivadas: list[str] = field(default_factory=list)
    # Los roles de roles_cuentas.csv (rol → cuenta), validados contra las cuentas activas de la base.
    roles: dict[str, str] = field(default_factory=dict)

    @property
    def insertadas(self) -> int:
        return self.cuentas_insertadas + self.reglas_insertadas

    @property
    def sobrescritas(self) -> int:
        return self.cuentas_sobrescritas + self.reglas_sobrescritas

    @property
    def omitidas(self) -> int:
        return self.cuentas_omitidas + self.reglas_omitidas


def sembrar_catalogo(
    sesion: Session, catalogo: CatalogoPUC, forzar: bool = False, sincronizar: bool = False
) -> ResumenSiembra:
    """
    Carga las cuentas y reglas de los CSV en la base. Se puede ejecutar varias veces.

    Sin forzar solo INSERTA lo que no existe: nunca toca lo que el contador editó en la base.
    Con forzar sobrescribe las existentes con lo de los CSV (nombre y naturaleza de la cuenta;
    cuenta, palabras clave y descripción de la regla). No cambia si una regla está activa.
    Las filas iguales a los CSV cuentan como omitidas. Cada regla insertada o sobrescrita
    deja su fila en historial_regla (usuario "scripts/sembrar_puc.py").

    Con sincronizar:
    - desactiva (no borra) las cuentas de origen "csv" que ya no están en cuentas_ventas.csv y reactiva las que
      volvieron a estar. Nunca toca las cuentas de origen "contador";
    - desactiva las reglas ACTIVAS de origen "csv" cuyo código ya no está en reglas_ingreso.csv, y las reglas
      activas de cualquier origen cuya cuenta quedó inactiva (con DESACTIVAR en el historial).
    """
    resumen = ResumenSiembra()

    cuentas = {c.codigo: c for c in sesion.scalars(select(CuentaPUCModel))}
    for c in catalogo.cuentas:
        fila = cuentas.get(c.codigo)
        if fila is None:
            sesion.add(CuentaPUCModel(codigo=c.codigo, nombre=c.nombre, naturaleza=c.naturaleza.value))
            resumen.cuentas_insertadas += 1
        elif forzar and (fila.nombre, fila.naturaleza) != (c.nombre, c.naturaleza.value):
            fila.nombre, fila.naturaleza = c.nombre, c.naturaleza.value
            resumen.cuentas_sobrescritas += 1
        else:
            resumen.cuentas_omitidas += 1
    sesion.flush()

    reglas = {r.codigo: r for r in sesion.scalars(select(ReglaClasificacionModel))}
    for r in catalogo.reglas:
        fila = reglas.get(r.codigo)
        valores = (r.cuenta_ingreso, list(r.palabras_clave), r.descripcion)
        if fila is None:
            ahora = datetime.now(UTC)
            fila = ReglaClasificacionModel(
                codigo=r.codigo,
                cuenta_codigo=r.cuenta_ingreso,
                palabras_clave=list(r.palabras_clave),
                descripcion=r.descripcion,
                activa=True,
                creado_en=ahora,
                actualizado_en=ahora,
                origen=OrigenRegla.CSV.value,
            )
            sesion.add(fila)
            sesion.flush()  # la fila de historial referencia la regla (llave foránea)
            registrar_historial(
                sesion, r.codigo, AccionHistorial.CREAR, None, instantanea(regla_desde_fila(fila)), USUARIO_SIEMBRA
            )
            resumen.reglas_insertadas += 1
        elif forzar and (fila.cuenta_codigo, list(fila.palabras_clave), fila.descripcion) != valores:
            antes = instantanea(regla_desde_fila(fila))
            fila.cuenta_codigo, fila.palabras_clave, fila.descripcion = valores
            fila.actualizado_en = datetime.now(UTC)
            registrar_historial(
                sesion, r.codigo, AccionHistorial.EDITAR, antes, instantanea(regla_desde_fila(fila)), USUARIO_SIEMBRA
            )
            resumen.reglas_sobrescritas += 1
        else:
            resumen.reglas_omitidas += 1
    sesion.flush()

    if sincronizar:
        resumen.cuentas_desactivadas, resumen.cuentas_reactivadas = _sincronizar_cuentas(
            sesion, {c.codigo for c in catalogo.cuentas}
        )
        resumen.reglas_desactivadas = _desactivar_reglas_obsoletas(sesion, {r.codigo for r in catalogo.reglas})
    return resumen


def _sincronizar_cuentas(sesion: Session, codigos_csv: set[str]) -> tuple[list[str], list[str]]:
    """Cuentas "csv": activas si están en cuentas_ventas.csv, inactivas si no. Devuelve (desactivadas, reactivadas)."""
    desactivadas: list[str] = []
    reactivadas: list[str] = []
    for fila in sesion.scalars(
        select(CuentaPUCModel)
        .where(CuentaPUCModel.origen == OrigenRegla.CSV.value)
        .order_by(CuentaPUCModel.codigo.collate("C"))
        .with_for_update()
    ):
        activa = fila.codigo in codigos_csv
        if fila.activa is not activa:
            fila.activa = activa
            (reactivadas if activa else desactivadas).append(fila.codigo)
    sesion.flush()
    return desactivadas, reactivadas


def _desactivar_reglas_obsoletas(sesion: Session, codigos_csv: set[str]) -> list[str]:
    """
    Se desactivan (no se borran) las reglas activas "csv" que ya no están en los CSV y las reglas activas de
    cualquier origen cuya cuenta está inactiva (una regla no puede usar una cuenta que ya no está en el catálogo).
    """
    cuentas_inactivas = select(CuentaPUCModel.codigo).where(CuentaPUCModel.activa.is_(False))
    obsoletas = sesion.scalars(
        select(ReglaClasificacionModel)
        .where(
            ReglaClasificacionModel.activa,
            or_(
                (ReglaClasificacionModel.origen == OrigenRegla.CSV.value)
                & ReglaClasificacionModel.codigo.not_in(codigos_csv),
                ReglaClasificacionModel.cuenta_codigo.in_(cuentas_inactivas),
            ),
        )
        .order_by(ReglaClasificacionModel.codigo.collate("C"))
        .with_for_update()
    ).all()
    for fila in obsoletas:
        antes = instantanea(regla_desde_fila(fila))
        fila.activa = False
        fila.actualizado_en = datetime.now(UTC)
        registrar_historial(
            sesion,
            fila.codigo,
            AccionHistorial.DESACTIVAR,
            antes,
            instantanea(regla_desde_fila(fila)),
            USUARIO_SIEMBRA,
        )
    sesion.flush()
    return [fila.codigo for fila in obsoletas]


def sembrar_desde_csv(
    directorio: Path,
    forzar: bool = False,
    fabrica_sesiones: sessionmaker[Session] | None = None,
    sincronizar: bool = False,
) -> ResumenSiembra:
    """
    Lee data/puc (validando el catálogo y roles_cuentas.csv) y lo siembra en una sola transacción. Al final valida
    los roles contra las cuentas activas de la base: si alguno apunta a una cuenta inactiva, RolesCuentasInvalidosError
    y no se guarda nada.
    """
    catalogo = catalogo_desde_csv(directorio)
    fabrica = fabrica_sesiones or crear_sessionmaker()
    with fabrica() as sesion, sesion.begin():
        resumen = sembrar_catalogo(sesion, catalogo, forzar=forzar, sincronizar=sincronizar)
        activas = [
            CuentaPUC(c.codigo, c.nombre, Naturaleza(c.naturaleza))
            for c in sesion.scalars(select(CuentaPUCModel).where(CuentaPUCModel.activa))
        ]
        resumen.roles = CatalogoPUC(activas, [], catalogo.roles).roles  # solo valida los roles
        return resumen


def cargar_catalogo(sesion: Session, roles: Mapping[str, str] | None = None) -> CatalogoPUC:
    """
    El catálogo vigente: solo las cuentas activas y las reglas activas. roles: los de data/puc/roles_cuentas.csv
    (cada uno debe apuntar a una cuenta activa: RolesCuentasInvalidosError si no).
    """
    cuentas = [
        CuentaPUC(c.codigo, c.nombre, Naturaleza(c.naturaleza))
        for c in sesion.scalars(select(CuentaPUCModel).where(CuentaPUCModel.activa))
    ]
    reglas = [
        ReglaIngreso(r.codigo, r.cuenta_codigo, tuple(r.palabras_clave), r.descripcion)
        for r in sesion.scalars(select(ReglaClasificacionModel).where(ReglaClasificacionModel.activa))
    ]
    return CatalogoPUC(cuentas, reglas, roles)


def cargar_catalogo_bd(fabrica_sesiones: sessionmaker[Session], roles: Mapping[str, str] | None = None) -> CatalogoPUC:
    """
    Catálogo desde PostgreSQL (cuentas activas y reglas activas) con los roles de roles_cuentas.csv.

    Lanza RepositorioNoDisponibleError si no hay conexión o si la base no tiene cuentas
    (sin sembrar): en ambos casos la API responde 503 con un mensaje claro. Si roles_cuentas.csv apunta a una
    cuenta que no está activa en la base, RolesCuentasInvalidosError (el arranque falla con ese mensaje).
    """
    try:
        with fabrica_sesiones() as sesion:
            try:
                catalogo = cargar_catalogo(sesion, roles)
            except RolesCuentasInvalidosError:
                raise
            except (CatalogoInvalidoError, CuentaNoExisteError) as exc:
                raise RepositorioNoDisponibleError(_mensaje_reglas_invalidas(sesion, exc)) from exc
    except (OperationalError, InterfaceError) as exc:
        raise RepositorioNoDisponibleError(
            "No hay conexión con PostgreSQL para cargar el catálogo. Verifique que la base esté levantada "
            "(docker compose up -d db) y que DATABASE_URL sea correcta, o use FUENTE_CATALOGO=csv."
        ) from exc
    if not catalogo.cuentas:
        raise RepositorioNoDisponibleError(
            "El catálogo de la base de datos está vacío. Ejecute scripts/sembrar_puc.py."
        )
    return catalogo


def _mensaje_reglas_invalidas(sesion: Session, exc: Exception) -> str:
    """Nombra las reglas activas que impiden cargar el catálogo y cómo resolverlo."""
    cuentas = {c.codigo: c for c in sesion.scalars(select(CuentaPUCModel))}
    invalidas: list[str] = []
    for regla in sesion.scalars(
        select(ReglaClasificacionModel)
        .where(ReglaClasificacionModel.activa)
        .order_by(ReglaClasificacionModel.codigo.collate("C"))
    ):
        cuenta = cuentas.get(regla.cuenta_codigo)
        if cuenta is None:
            invalidas.append(f"{regla.codigo} (la cuenta {regla.cuenta_codigo} no existe)")
        elif not cuenta.activa:
            invalidas.append(f"{regla.codigo} (la cuenta {regla.cuenta_codigo} está inactiva)")
        elif not cuenta.codigo.startswith("4") or cuenta.naturaleza != Naturaleza.CREDITO.value:
            invalidas.append(
                f"{regla.codigo} (cuenta {cuenta.codigo} {cuenta.nombre}, {cuenta.naturaleza}: "
                "no es de clase 4 con naturaleza CREDITO)"
            )
    if not invalidas:
        return f"El catálogo de la base de datos es inválido: {exc}"
    return (
        f"El catálogo de la base de datos tiene reglas activas inválidas: {'; '.join(invalidas)}. "
        "Ejecute scripts/sembrar_puc.py --sincronizar (desactiva las reglas de los CSV que ya no existen y las "
        "de cuentas inactivas) "
        "o desactive la regla con POST /reglas/{codigo}/desactivar."
    )
