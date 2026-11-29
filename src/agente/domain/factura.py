import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .enums import CondicionPago
from .puc import normalizar

# InvoiceTypeCode de la DIAN que el agente trata como venta (RN01).
TIPOS_VENTA = frozenset({"01", "02", "03"})
MEDIO_PAGO_EFECTIVO = "10"

# Códigos de tributo (cac:TaxScheme/cbc:ID). POR CONFIRMAR con la tabla de tributos del anexo técnico vigente de
# la DIAN (el manual cita la Resolución 000227 de 2025): 01 IVA, 03 ICA, 04 INC; retenciones (WithholdingTaxTotal)
# 05 ReteIVA, 06 ReteRenta (retención en la fuente), 07 ReteICA.
CODIGO_IVA = "01"
CODIGO_ICA = "03"
CODIGO_INC = "04"
CODIGO_RETE_IVA = "05"
CODIGO_RETE_FUENTE = "06"
CODIGO_RETE_ICA = "07"

PREFIJO_NUMERO_PROVISIONAL = "SIN-NUMERO-"
_RE_NUMERO_PROVISIONAL = re.compile(rf"{PREFIJO_NUMERO_PROVISIONAL}[0-9a-f]{{8}}")
MOTIVO_SIN_NUMERO = "Factura sin número. Se asignó un identificador provisional."

# Origen que marca el lector de PDF en Factura.extras["origen"].
ORIGEN_PDF = "pdf-local"
MOTIVO_PDF = (
    "Factura recibida en PDF: el documento no puede validarse contra el anexo técnico de la DIAN. "
    "Requiere revisión del contador."
)


def numero_provisional() -> str:
    """Identificador para una factura cuyo documento no trae número: SIN-NUMERO-xxxxxxxx."""
    return PREFIJO_NUMERO_PROVISIONAL + uuid.uuid4().hex[:8]


@dataclass(frozen=True)
class Tercero:
    nit: str
    nombre: str


@dataclass(frozen=True)
class Impuesto:
    """Un TaxSubtotal (de la factura o de una línea) o un subtotal de una retención (WithholdingTaxTotal)."""

    codigo: str  # 01 IVA, 03 ICA, 04 INC ... (ver CODIGO_*)
    valor: Decimal
    porcentaje: Decimal | None = None
    base: Decimal | None = None  # TaxableAmount


@dataclass(frozen=True)
class AjusteValor:
    """Un cac:AllowanceCharge: descuento (ChargeIndicator false) o cargo (true), de una línea o al pie."""

    es_cargo: bool
    valor: Decimal
    motivo: str = ""  # cbc:AllowanceChargeReason
    codigo_motivo: str = ""  # cbc:AllowanceChargeReasonCode

    @property
    def condicionado(self) -> bool:
        """
        Un descuento condicionado (pronto pago, volumen...) nace cuando se cumple la condición, después de la
        factura. Se reconoce por el texto del motivo; los códigos de motivo de la DIAN están por confirmar.
        """
        texto = normalizar(self.motivo)
        return not self.es_cargo and (
            ("condicionad" in texto and "no condicionad" not in texto) or "pronto pago" in texto
        )


@dataclass(frozen=True)
class LineaFactura:
    id: str
    descripcion: str
    cantidad: Decimal
    valor_linea: Decimal  # LineExtensionAmount: ya neto de los descuentos y con los cargos de la línea
    ajustes: tuple[AjusteValor, ...] = ()  # cac:InvoiceLine/cac:AllowanceCharge
    impuestos: tuple[Impuesto, ...] = ()  # cac:InvoiceLine/cac:TaxTotal/cac:TaxSubtotal

    @property
    def descuento(self) -> Decimal:
        """Descuentos de la línea (ya restados de valor_linea)."""
        return sum((a.valor for a in self.ajustes if not a.es_cargo), Decimal("0"))


@dataclass(frozen=True)
class Factura:
    numero: str
    fecha: date
    tipo_documento: str
    moneda: str
    emisor: Tercero
    adquirente: Tercero
    condicion_pago: CondicionPago
    medio_pago: str | None
    lineas: tuple[LineaFactura, ...]
    impuestos: tuple[Impuesto, ...]
    subtotal_lineas: Decimal  # LegalMonetaryTotal/LineExtensionAmount
    descuento_global: Decimal
    cargos_globales: Decimal
    base_gravable: Decimal  # TaxExclusiveAmount
    total_con_impuestos: Decimal  # TaxInclusiveAmount
    total_a_pagar: Decimal  # PayableAmount
    extras: dict[str, str] = field(default_factory=dict)
    cufe: str | None = None  # cbc:UUID de la factura electrónica DIAN (si viene)
    ajustes_pie: tuple[AjusteValor, ...] = ()  # cac:AllowanceCharge del Invoice (descuentos y cargos al pie)
    retenciones: tuple[Impuesto, ...] = ()  # cac:WithholdingTaxTotal/cac:TaxSubtotal (informadas en la factura)
    redondeo: Decimal = Decimal("0")  # LegalMonetaryTotal/PayableRoundingAmount
    anticipo: Decimal = Decimal("0")  # LegalMonetaryTotal/PrepaidAmount

    @property
    def es_venta(self) -> bool:
        return self.tipo_documento in TIPOS_VENTA

    @property
    def viene_de_pdf(self) -> bool:
        """Un PDF no se puede validar contra el anexo técnico: nunca se aprueba automáticamente."""
        return self.extras.get("origen") == ORIGEN_PDF

    @property
    def tiene_numero_provisional(self) -> bool:
        return _RE_NUMERO_PROVISIONAL.fullmatch(self.numero) is not None
