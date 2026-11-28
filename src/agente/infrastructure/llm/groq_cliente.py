"""Cliente de Groq: elige la cuenta de ingreso de las líneas que ninguna regla reconoce (RF03).

Una sola llamada por factura, con todas sus líneas SIN_REGLA y, para cada una, las cuentas recuperadas de la
base de conocimiento del PUC con su texto. El LLM solo puede elegir entre esas; lo demás se descarta.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from groq import Groq
from pydantic import BaseModel, Field, ValidationError

from ...config import get_settings

LONGITUD_MAXIMA_FRAGMENTO = 700  # caracteres del texto de cada cuenta en el prompt


class ErrorGroq(Exception):
    """Falla de configuración o de comunicación con Groq."""


class SugerenciaCuenta(BaseModel):
    cuenta: str = ""
    confianza: float = Field(default=0, ge=0, le=1)
    justificacion: str = ""


@dataclass(frozen=True)
class Candidata:
    codigo: str
    texto: str
    similitud: float


@dataclass(frozen=True)
class ConsultaLinea:
    id_linea: str
    descripcion: str
    candidatas: tuple[Candidata, ...]


@dataclass(frozen=True)
class RespuestaLLM:
    modelo: str
    sugerencias: dict[str, SugerenciaCuenta]  # por id de línea; falta la línea si la respuesta no fue válida


SISTEMA = (
    "Eres un asistente contable colombiano (Plan Único de Cuentas del Decreto 2650 de 1993, Grupo 2). "
    "Para cada línea facturada de una venta eliges UNA cuenta de ingreso, SOLO entre las candidatas de esa línea, "
    "que vienen con su texto del PUC. Responde SOLO un JSON con la clave lineas: una lista de objetos con id (el de "
    "la línea), cuenta (el código elegido), confianza (de 0 a 1) y justificacion (una frase). Si ninguna candidata "
    "aplica, cuenta vacía y confianza 0."
)


def prompt_usuario(consultas: Sequence[ConsultaLinea]) -> str:
    bloques = []
    for consulta in consultas:
        candidatas = "\n".join(
            f"- {c.codigo}: {c.texto[:LONGITUD_MAXIMA_FRAGMENTO]}".replace("\n", " ") for c in consulta.candidatas
        )
        bloques.append(f"Línea {consulta.id_linea}: {consulta.descripcion}\nCandidatas:\n{candidatas}")
    return "\n\n".join(bloques)


def leer_respuesta(datos: dict, consultas: Sequence[ConsultaLinea]) -> dict[str, SugerenciaCuenta]:
    """Las sugerencias válidas por línea. Una línea que no está en la consulta o con JSON inválido se ignora."""
    ids = {c.id_linea for c in consultas}
    sugerencias: dict[str, SugerenciaCuenta] = {}
    for item in datos.get("lineas", []) if isinstance(datos, dict) else []:
        if not isinstance(item, dict) or str(item.get("id")) not in ids:
            continue
        try:
            sugerencias[str(item["id"])] = SugerenciaCuenta.model_validate(
                {k: item[k] for k in ("cuenta", "confianza", "justificacion") if k in item}
            )
        except ValidationError:
            continue
    return sugerencias


def sugerir_cuentas(consultas: Sequence[ConsultaLinea]) -> RespuestaLLM:
    """Una llamada a Groq para todas las líneas. ErrorGroq si falta la clave o falla la comunicación."""
    s = get_settings()
    if not s.groq_api_key:
        raise ErrorGroq("Falta GROQ_API_KEY en el archivo .env")
    try:
        respuesta = Groq(api_key=s.groq_api_key, timeout=s.groq_timeout).chat.completions.create(
            model=s.groq_modelo,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SISTEMA},
                {"role": "user", "content": prompt_usuario(consultas)},
            ],
        )
        datos = json.loads(respuesta.choices[0].message.content)
    except Exception as exc:  # red, cuota, tiempo agotado, JSON inválido, etc.
        raise ErrorGroq(f"Falla al consultar Groq: {exc}") from exc
    return RespuestaLLM(s.groq_modelo, leer_respuesta(datos, consultas))
