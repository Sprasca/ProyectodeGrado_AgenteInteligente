"""Cómo se escriben los números en los textos que lee una persona: motivos, mensajes, correos y la interfaz web.

- Pesos con separador de miles y sin decimales si no los hay: $ 1.190.000 (o $ 1.190.000,50).
- Confianza, similitud y umbrales con coma decimal y dos decimales: 0,59 (no 0.5853).

Solo para el texto: los datos estructurados (campos de las notificaciones, respuestas de la API, el XML y la base)
guardan los números sin formato.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

CENTAVO = Decimal("0.01")


def miles(entero: int) -> str:
    """1190000 → '1.190.000'."""
    return f"{entero:,}".replace(",", ".")


def a_decimal(valor: Any) -> Decimal | None:
    """
    El valor como Decimal, o None si falta o no es un número. Los datos guardados de fases anteriores pueden no
    traer un campo (por ejemplo, la confianza de una línea): se escribe vacío.
    """
    if valor is None or isinstance(valor, bool) or not isinstance(valor, (int, float, Decimal, str)):
        return None
    try:
        numero = Decimal(str(valor).strip())
    except InvalidOperation:
        return None
    return numero if numero.is_finite() else None


def pesos(valor: Any) -> str:
    """Decimal('1190000') → '$ 1.190.000'; Decimal('1190000.5') → '$ 1.190.000,50'; sin valor → ''."""
    cifra = a_decimal(valor)
    if cifra is None:
        return ""
    numero = cifra.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    signo = "-" if numero < 0 else ""
    entero, centavos = divmod(abs(numero) * 100, 100)
    texto = f"{signo}$ {miles(int(entero))}"
    return f"{texto},{int(centavos):02d}" if centavos else texto


def cifra(valor: Any) -> str:
    """Confianza, similitud o umbral con dos decimales y coma: 0.5853 → '0,59'; 1 → '1,00'; sin valor → ''."""
    numero = a_decimal(valor)
    if numero is None:
        return ""
    redondeado = numero.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    signo = "-" if redondeado < 0 else ""
    entero, centesimas = divmod(abs(redondeado) * 100, 100)
    return f"{signo}{miles(int(entero))},{int(centesimas):02d}"
