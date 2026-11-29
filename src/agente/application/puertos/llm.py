"""Puerto del LLM (RF03): la consulta de las líneas sin regla con sus cuentas candidatas y la respuesta."""

from __future__ import annotations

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
    tokens_prompt: int | None = None  # tokens del mensaje enviado, según Groq
    tokens_respuesta: int | None = None
