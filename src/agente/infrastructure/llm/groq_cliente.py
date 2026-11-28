"""Cliente de Groq: elige la cuenta de ingreso de las líneas que ninguna regla reconoce (RF03).

Una sola llamada por factura, con todas sus líneas SIN_REGLA y, para cada una, las cuentas recuperadas de la
base de conocimiento del PUC con su texto. El LLM solo puede elegir entre esas; lo demás se descarta.

Sin reintentos del SDK (max_retries=0): las esperas las decide la cola del LLM. Los errores se distinguen:
LimiteGroq (429, con la espera que indica Groq si la indica), los errores de configuración (ClaveGroqInvalida,
401; ModeloGroqNoDisponible, 404 model_not_found) y ErrorGroq (lo demás: red, tiempo agotado, 5xx, JSON
inválido). Ningún mensaje incluye la clave.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from groq import AuthenticationError, Groq, NotFoundError, RateLimitError
from pydantic import BaseModel, Field, ValidationError

from ...config import get_settings

LONGITUD_MAXIMA_FRAGMENTO = 700  # caracteres del texto de cada cuenta en el prompt (código, nombre y descripción)


class ErrorGroq(Exception):
    """Falla de configuración o de comunicación con Groq."""


class LimiteGroq(ErrorGroq):
    """429: se superó el límite de Groq. espera: segundos que indica Groq (None si no lo indica)."""

    def __init__(self, mensaje: str, espera: float | None = None) -> None:
        super().__init__(mensaje)
        self.espera = espera


class ConfiguracionGroqInvalida(ErrorGroq):
    """La configuración de Groq no sirve (clave o modelo): no se arregla reintentando, hay que corregir el .env."""


class ClaveGroqInvalida(ConfiguracionGroqInvalida):
    """401: GROQ_API_KEY inválida o revocada."""


class ModeloGroqNoDisponible(ConfiguracionGroqInvalida):
    """404 model_not_found: GROQ_MODELO no existe o la cuenta no tiene acceso a él."""

    def __init__(self, mensaje: str, modelo: str) -> None:
        super().__init__(mensaje)
        self.modelo = modelo


def _modelo_no_encontrado(exc: NotFoundError) -> bool:
    cuerpo = exc.body if isinstance(exc.body, dict) else {}
    error = cuerpo.get("error", cuerpo)
    codigo = error.get("code") if isinstance(error, dict) else None
    return codigo == "model_not_found" or "model_not_found" in str(exc)


_EN_EL_MENSAJE = re.compile(r"try again in\s+(?:(\d+)m)?(\d+(?:\.\d+)?)(ms|s)", re.IGNORECASE)


def espera_indicada(exc: Exception) -> float | None:
    """
    Segundos que pide Groq antes de reintentar: la cabecera retry-after o, si no viene, el "try again in …" del
    mensaje del 429. None si no indica ninguno.
    """
    respuesta = getattr(exc, "response", None)
    cabeceras = getattr(respuesta, "headers", None) or {}
    valor = cabeceras.get("retry-after")
    if valor:
        try:
            return max(0.0, float(valor))
        except ValueError:
            pass
    if coincidencia := _EN_EL_MENSAJE.search(str(exc)):
        minutos, cantidad, unidad = coincidencia.groups()
        segundos = float(cantidad) / (1000 if unidad.lower() == "ms" else 1)
        return segundos + 60 * int(minutos or 0)
    return None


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
    tokens_prompt: int | None = None  # tokens del mensaje enviado, según Groq
    tokens_respuesta: int | None = None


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


def _cliente_groq(api_key: str, timeout: float) -> Any:
    # max_retries=0: el SDK no reintenta (por defecto reintenta 2 veces, esperando por su cuenta).
    return Groq(api_key=api_key, timeout=timeout, max_retries=0)


def sugerir_cuentas(
    consultas: Sequence[ConsultaLinea], crear_cliente: Callable[[str, float], Any] = _cliente_groq
) -> RespuestaLLM:
    """
    Una llamada a Groq para todas las líneas. LimiteGroq (429), ClaveGroqInvalida (401), ModeloGroqNoDisponible
    (404 model_not_found) o ErrorGroq (falta la clave o falla la comunicación).
    """
    s = get_settings()
    if not s.groq_api_key:
        raise ErrorGroq("Falta GROQ_API_KEY en el archivo .env")
    try:
        respuesta = crear_cliente(s.groq_api_key, s.groq_timeout).chat.completions.create(
            model=s.groq_modelo,
            temperature=0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SISTEMA},
                {"role": "user", "content": prompt_usuario(consultas)},
            ],
        )
        datos = json.loads(respuesta.choices[0].message.content)
    except RateLimitError as exc:
        espera = espera_indicada(exc)
        indicada = f" Groq pide esperar {espera:.1f} s." if espera is not None else ""
        raise LimiteGroq(f"Groq respondió 429 (límite de uso).{indicada}", espera) from exc
    except AuthenticationError as exc:
        raise ClaveGroqInvalida("Groq respondió 401: GROQ_API_KEY inválida o revocada.") from exc
    except NotFoundError as exc:
        if _modelo_no_encontrado(exc):
            mensaje = f"Groq respondió 404: el modelo {s.groq_modelo} no existe o la cuenta no tiene acceso a él."
            raise ModeloGroqNoDisponible(mensaje, s.groq_modelo) from exc
        raise ErrorGroq(f"Falla al consultar Groq: {exc}") from exc
    except Exception as exc:  # red, tiempo agotado, 5xx, JSON inválido, etc.
        raise ErrorGroq(f"Falla al consultar Groq: {exc}") from exc
    uso = getattr(respuesta, "usage", None)
    return RespuestaLLM(
        s.groq_modelo,
        leer_respuesta(datos, consultas),
        getattr(uso, "prompt_tokens", None),
        getattr(uso, "completion_tokens", None),
    )
