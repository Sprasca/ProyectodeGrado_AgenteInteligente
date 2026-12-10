"""Catálogo PUC cargado desde data/puc/*.csv.

Las cuentas y reglas las mantiene el contador en los CSV. El dominio no fija
códigos contables: resuelve caja, bancos, clientes e IVA a partir del catálogo
cargado (por código preferido o por nombre).

Cuentas por rol (data/puc/roles_cuentas.csv, columnas rol,cuenta): el contador asigna o cambia la cuenta de un rol
sin tocar código. Si un rol está en el CSV se usa esa cuenta (que debe estar en el catálogo); si no, se resuelve
como siempre (_PREFERENCIAS). Los roles de ROLES_SOLO_CSV y los tributo_<código> solo tienen cuenta si el CSV se la
asigna. El CSV lo lee la infraestructura y llega al catálogo ya leído (parámetro roles).
"""

from __future__ import annotations

import csv
import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .enums import Naturaleza
from .errors import CatalogoInvalidoError, CuentaNoExisteError, RolesCuentasInvalidosError, RolSinCuentaError

ARCHIVO_ROLES = "data/puc/roles_cuentas.csv"

# Roles sin cuenta por defecto: solo la tienen si roles_cuentas.csv se la asigna (decisión del contador).
ROLES_SOLO_CSV = frozenset({"descuentos_ventas_servicios", "redondeo", "cargos_pie", "anticipos_clientes"})

# tributo_<código>: la cuenta de un tributo de la tabla de tributos de la DIAN (cac:TaxScheme/cbc:ID) que no tiene
# rol propio. El IVA (01), el INC (04) y las retenciones (05, 06, 07) tienen sus roles: iva_bienes, iva_servicios,
# inc y retencion_*.
_RE_ROL_TRIBUTO = re.compile(r"tributo_([0-9A-Za-z]{2})")
_TRIBUTOS_CON_ROL_PROPIO = {
    "01": "iva_bienes e iva_servicios",
    "04": "inc",
    "05": "retencion_iva",
    "06": "retencion_fuente",
    "07": "retencion_ica",
}

# Nombres de tributos verificados en el anexo técnico de la factura electrónica de venta (versión 1.9, Resolución
# 000165 de 2023; conceptos DIAN 1124 y 1144 de 2023 sobre los impuestos saludables). Los demás se nombran por su
# código.
NOMBRES_TRIBUTO = {
    "34": "IBUA, impuesto a las bebidas ultraprocesadas azucaradas",
    "35": "ICUI, impuesto a los comestibles ultraprocesados",
}


def rol_tributo(codigo: str) -> str:
    """El rol de la cuenta de un tributo de la DIAN: tributo_34 (IBUA), tributo_35 (ICUI)..."""
    return f"tributo_{codigo}"


def linea_roles(rol: str, cuenta: str = "<cuenta>") -> str:
    """La línea de roles_cuentas.csv que asigna la cuenta al rol (texto para los motivos de alerta)."""
    return f"{rol},{cuenta}"


@dataclass(frozen=True)
class CuentaPUC:
    codigo: str
    nombre: str
    naturaleza: Naturaleza

    def __post_init__(self) -> None:
        if not self.codigo.isdigit():
            raise ValueError(f"Código PUC inválido: {self.codigo!r}")

    @property
    def clase(self) -> str:
        return self.codigo[0]


@dataclass(frozen=True)
class ReglaIngreso:
    """Asocia palabras clave de la descripción de una línea con una cuenta de ingreso."""

    codigo: str
    cuenta_ingreso: str
    palabras_clave: tuple[str, ...]
    descripcion: str = ""

    def palabras_coincidentes(self, palabras_texto: tuple[str, ...]) -> tuple[str, ...]:
        """Palabras clave distintas de la regla que aparecen en el texto (ya dividido con palabras())."""
        return tuple(clave for clave in dict.fromkeys(self.palabras_clave) if coincide_clave(clave, palabras_texto))


_RE_PALABRA = re.compile(r"\w+")


def normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFD", texto)
    sin_tildes = "".join(c for c in sin_tildes if unicodedata.category(c) != "Mn")
    return sin_tildes.lower().strip()


def palabras(texto: str) -> tuple[str, ...]:
    """Normaliza el texto y lo divide en palabras (expresión regular \\w+)."""
    return tuple(_RE_PALABRA.findall(normalizar(texto)))


def _misma_palabra(palabra: str, clave: str) -> bool:
    """Igualdad exacta o plural simple (clave + "s" o clave + "es")."""
    return palabra in (clave, clave + "s", clave + "es")


def coincide_clave(clave: str, palabras_texto: tuple[str, ...]) -> bool:
    """
    Una clave de una palabra coincide con una palabra completa del texto (o su plural).
    Una clave de varias palabras coincide si aparecen consecutivas; el plural solo se
    admite en la última. Nunca coincide como subcadena ("local" no está en "localidad").
    """
    partes = palabras(clave)
    if not partes:
        return False
    n = len(partes)
    for i in range(len(palabras_texto) - n + 1):
        ventana = palabras_texto[i : i + n]
        if ventana[:-1] == partes[:-1] and _misma_palabra(ventana[-1], partes[-1]):
            return True
    return False


class CatalogoPUC:
    """Catálogo en memoria alimentado por CSV (o BD). Fuente de verdad: data/puc/."""

    # Preferencias de resolución cuando el contador renumera cuentas.
    # Se prueban en orden; si ninguno existe, se busca por fragmentos del nombre. El catálogo solo trae las
    # cuentas activas (cargar_catalogo): una cuenta inactiva nunca se elige.
    _PREFERENCIAS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
        "caja": (("1105",), ("caja",)),
        "bancos": (("1110",), ("deposito", "banco", "financiera", "cooperativa")),
        "clientes": (("1306", "1308", "1305"), ("cliente", "venta de bienes", "prestacion de servicios")),
        "clientes_bienes": (("1306", "1305"), ("venta de bienes", "cliente")),
        "clientes_servicios": (("1308", "1305"), ("prestacion de servicios", "cliente")),
        "iva": (("241005", "2408"), ("impuesto al valor", "iva")),
        # El catálogo del experto separa el IVA por venta de bienes y de servicios.
        "iva_bienes": (("24100501", "241005", "2408"), ("impuesto al valor", "iva")),
        "iva_servicios": (("24100502", "241005", "2408"), ("impuesto al valor", "iva")),
        # Impuesto nacional al consumo: el catálogo del experto no tiene cuenta (decisión del contador; propuesta
        # 241010). Mientras no exista, una factura con INC queda EN_ALERTA sin asiento.
        "inc": (("241010",), ("impuesto nacional al consumo", "impoconsumo")),
        # Retenciones que el cliente practicó (anticipos de impuestos a favor). Entre paréntesis, las del decreto.
        "retencion_fuente": (("170502", "135515"), ("retencion en la fuente",)),
        "retencion_iva": (("171004", "135517"), ("impuesto a las ventas retenido", "iva retenido")),
        "retencion_ica": (("171010", "135518"), ("industria y comercio retenido", "ica retenido")),
        # Descuento comercial en la factura (venta de bienes).
        "descuentos_ventas": (("4175",), ("rebajas y descuentos en venta", "devoluciones en ventas")),
    }

    def __init__(
        self, cuentas: list[CuentaPUC], reglas: list[ReglaIngreso], roles: Mapping[str, str] | None = None
    ) -> None:
        repetidos = sorted(codigo for codigo, n in Counter(c.codigo for c in cuentas).items() if n > 1)
        if repetidos:
            raise CatalogoInvalidoError(
                f"Códigos de cuenta repetidos en el catálogo: {', '.join(repetidos)}. "
                "Cada código debe aparecer una sola vez en data/puc/cuentas_ventas.csv."
            )
        self._cuentas = {c.codigo: c for c in cuentas}
        self._reglas = list(reglas)
        for r in self._reglas:
            cuenta = self.obtener(r.cuenta_ingreso)
            if cuenta.clase != "4" or cuenta.naturaleza is not Naturaleza.CREDITO:
                raise CatalogoInvalidoError(
                    f"La regla {r.codigo} apunta a la cuenta {cuenta.codigo} ({cuenta.nombre}, "
                    f"clase {cuenta.clase}, {cuenta.naturaleza}); una regla de ingreso debe apuntar "
                    "a una cuenta de clase 4 con naturaleza CREDITO. Revise data/puc/reglas_ingreso.csv."
                )
        self._roles = self._validar_roles(roles or {})

    def _validar_roles(self, roles: Mapping[str, str]) -> dict[str, str]:
        """Cada rol de roles_cuentas.csv debe ser conocido y apuntar a una cuenta del catálogo (las activas)."""
        errores: list[str] = []
        for rol, cuenta in roles.items():
            if m := _RE_ROL_TRIBUTO.fullmatch(rol):
                if propio := _TRIBUTOS_CON_ROL_PROPIO.get(m.group(1)):
                    errores.append(f"el rol {rol!r} no se usa: el tributo {m.group(1)} tiene su propio rol ({propio})")
                    continue
            elif rol not in self._PREFERENCIAS and rol not in ROLES_SOLO_CSV:
                errores.append(f"el rol {rol!r} no existe")
                continue
            if cuenta not in self._cuentas:
                errores.append(
                    f"el rol {rol!r} apunta a la cuenta {cuenta}, que no existe en el catálogo o está inactiva "
                    "(agréguela a data/puc/cuentas_ventas.csv o corrija la línea "
                    f"«{linea_roles(rol, cuenta)}»)"
                )
        if errores:
            conocidos = ", ".join(sorted({*self._PREFERENCIAS, *ROLES_SOLO_CSV, "tributo_<código>"}))
            raise RolesCuentasInvalidosError(
                f"{ARCHIVO_ROLES} no es válido: {'; '.join(errores)}. Roles conocidos: {conocidos}."
            )
        return dict(roles)

    @property
    def cuentas(self) -> tuple[CuentaPUC, ...]:
        return tuple(self._cuentas.values())

    @property
    def reglas(self) -> tuple[ReglaIngreso, ...]:
        return tuple(self._reglas)

    @property
    def roles(self) -> dict[str, str]:
        """Los roles asignados en roles_cuentas.csv (rol → cuenta)."""
        return dict(self._roles)

    def existe(self, codigo: str) -> bool:
        return codigo in self._cuentas

    def obtener(self, codigo: str) -> CuentaPUC:
        try:
            return self._cuentas[codigo]
        except KeyError:
            raise CuentaNoExisteError(f"La cuenta {codigo} no existe en el catálogo PUC.") from None

    def resolver(self, rol: str) -> str:
        """
        Devuelve el código de cuenta para un rol operativo: la de roles_cuentas.csv si el rol está allí; si no, la
        de las preferencias del catálogo actual. RolSinCuentaError si no hay ninguna.
        """
        if rol in self._roles:
            return self._roles[rol]
        if rol in ROLES_SOLO_CSV or _RE_ROL_TRIBUTO.fullmatch(rol):
            raise RolSinCuentaError(
                f"El rol {rol!r} no tiene cuenta: agregue en {ARCHIVO_ROLES} la línea «{linea_roles(rol)}»."
            )
        if rol not in self._PREFERENCIAS:
            raise CuentaNoExisteError(f"Rol contable desconocido: {rol!r}")
        codigos, fragmentos = self._PREFERENCIAS[rol]
        for codigo in codigos:
            if codigo in self._cuentas:
                return codigo
        for cuenta in self._cuentas.values():
            nombre = normalizar(cuenta.nombre)
            if any(frag in nombre for frag in fragmentos):
                return cuenta.codigo
        raise RolSinCuentaError(
            f"No hay cuenta para el rol {rol!r} en el catálogo actual. "
            f"Actualice data/puc/cuentas_ventas.csv o agregue en {ARCHIVO_ROLES} la línea «{linea_roles(rol)}»."
        )

    def cuenta_de_rol(self, rol: str) -> str | None:
        """La cuenta del rol, o None si no tiene (resolver() sin excepción)."""
        try:
            return self.resolver(rol)
        except RolSinCuentaError:
            return None

    # Ingresos por venta de bienes (agropecuario e industrias manufactureras / comercio).
    _PREFIJOS_INGRESO_BIENES = ("4120", "4135")

    def cuenta_debito_venta(self, *, a_credito: bool, efectivo: bool, cuenta_ingreso: str | None = None) -> str:
        """
        Elige la cuenta de débito según condición de pago y tipo de ingreso.

        A crédito: ingresos 4120 o 4135 → clientes por venta de bienes; cualquier otro
        ingreso de clase 4 → clientes por prestación de servicios.
        """
        if a_credito:
            if cuenta_ingreso and cuenta_ingreso.startswith(self._PREFIJOS_INGRESO_BIENES):
                return self.resolver("clientes_bienes")
            if cuenta_ingreso and cuenta_ingreso.startswith("4"):
                return self.resolver("clientes_servicios")
            return self.resolver("clientes")
        if efectivo:
            return self.resolver("caja")
        return self.resolver("bancos")

    def es_ingreso_de_bienes(self, cuenta_ingreso: str) -> bool:
        """Ingresos 4120 o 4135: venta de bienes. Cualquier otro ingreso: prestación de servicios."""
        return cuenta_ingreso.startswith(self._PREFIJOS_INGRESO_BIENES)

    def cuenta_iva(self, bienes: bool = True) -> str:
        """IVA generado por venta de bienes (24100501) o de servicios (24100502), según el catálogo."""
        return self.resolver("iva_bienes" if bienes else "iva_servicios")

    @classmethod
    def desde_csv(cls, directorio: Path, roles: Mapping[str, str] | None = None) -> CatalogoPUC:
        """Cuentas y reglas de data/puc. roles: los de roles_cuentas.csv, ya leídos por la infraestructura."""
        with (directorio / "cuentas_ventas.csv").open(encoding="utf-8", newline="") as f:
            cuentas = [CuentaPUC(r["codigo"], r["nombre"], Naturaleza(r["naturaleza"])) for r in csv.DictReader(f)]
        with (directorio / "reglas_ingreso.csv").open(encoding="utf-8", newline="") as f:
            reglas = [
                ReglaIngreso(
                    codigo=r["codigo_regla"],
                    cuenta_ingreso=r["cuenta_ingreso"],
                    palabras_clave=tuple(normalizar(p) for p in r["palabras_clave"].split("|") if p),
                    descripcion=r["descripcion"],
                )
                for r in csv.DictReader(f)
            ]
        return cls(cuentas, reglas, roles)
