"""Puerto del LLM (RF03): la consulta de las líneas sin regla con sus cuentas candidatas y la respuesta."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field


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
    tokens_prompt: int | None = None  # tokens del mensaje enviado, según el proveedor
    tokens_respuesta: int | None = None


SugeridorLLM = Callable[[Sequence[ConsultaLinea]], RespuestaLLM]


class ErrorLLM(Exception):
    """Falla de configuración o de comunicación con el LLM."""


class LimiteLLM(ErrorLLM):
    """429: se superó el límite de uso. espera: segundos que indica el proveedor (None si no lo indica)."""

    def __init__(self, mensaje: str, espera: float | None = None) -> None:
        super().__init__(mensaje)
        self.espera = espera


class ConfiguracionLLMInvalida(ErrorLLM):
    """
    La configuración del LLM no sirve (clave o modelo): no se arregla reintentando, hay que corregir el .env.
    El adaptador dice quién es el proveedor y qué variables de configuración corregir (para los mensajes).
    """

    proveedor: str = ""
    variable_clave: str = ""
    variable_modelo: str = ""


class ClaveLLMInvalida(ConfiguracionLLMInvalida):
    """401: la clave del proveedor es inválida o fue revocada."""


class ModeloLLMNoDisponible(ConfiguracionLLMInvalida):
    """404 model_not_found: el modelo configurado no existe o la cuenta no tiene acceso a él."""

    def __init__(self, mensaje: str, modelo: str) -> None:
        super().__init__(mensaje)
        self.modelo = modelo

