"""Cliente de Groq con un cliente falso: errores tipificados, espera del 429, tokens y sin reintentos del SDK.
Nunca llama a Groq."""

from types import SimpleNamespace

import httpx
import pytest
from groq import APITimeoutError, AuthenticationError, RateLimitError

from agente.config import get_settings
from agente.infrastructure.llm import groq_cliente as modulo
from agente.infrastructure.llm.groq_cliente import (
    Candidata,
    ClaveGroqInvalida,
    ConsultaLinea,
    ErrorGroq,
    LimiteGroq,
    espera_indicada,
    sugerir_cuentas,
)

CONSULTAS = [ConsultaLinea("1", "Servicio de grúa", (Candidata("4145", "Cuenta 4145: TRANSPORTE.", 0.5),))]
SOLICITUD = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


def _respuesta(estado: int, cabeceras: dict | None = None) -> httpx.Response:
    return httpx.Response(estado, headers=cabeceras or {}, request=SOLICITUD)


def _limite(cabeceras=None, mensaje="Rate limit reached"):
    return RateLimitError(mensaje, response=_respuesta(429, cabeceras), body=None)


class ClienteFalso:
    def __init__(self, error=None, contenido='{"lineas": [{"id": "1", "cuenta": "4145", "confianza": 0.9}]}'):
        self.error = error
        self.contenido = contenido
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **_):
        if self.error is not None:
            raise self.error
        mensaje = SimpleNamespace(content=self.contenido)
        uso = SimpleNamespace(prompt_tokens=812, completion_tokens=40)
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje)], usage=uso)


@pytest.fixture(autouse=True)
def clave(monkeypatch):
    monkeypatch.setattr(get_settings(), "groq_api_key", "clave-falsa-de-prueba")


def _sugerir(cliente):
    return sugerir_cuentas(CONSULTAS, crear_cliente=lambda _clave, _timeout: cliente)


def test_respuesta_con_sugerencias_y_tokens():
    r = _sugerir(ClienteFalso())
    assert r.sugerencias["1"].cuenta == "4145"
    assert (r.tokens_prompt, r.tokens_respuesta) == (812, 40)


def test_429_con_retry_after():
    with pytest.raises(LimiteGroq) as exc:
        _sugerir(ClienteFalso(_limite({"retry-after": "7"})))
    assert exc.value.espera == 7.0 and "429" in str(exc.value)


def test_429_sin_cabecera_usa_la_espera_del_mensaje():
    error = _limite(mensaje="Rate limit reached ... Please try again in 690ms. Need more tokens?")
    with pytest.raises(LimiteGroq) as exc:
        _sugerir(ClienteFalso(error))
    assert exc.value.espera == pytest.approx(0.69)


def test_429_sin_espera_indicada():
    with pytest.raises(LimiteGroq) as exc:
        _sugerir(ClienteFalso(_limite()))
    assert exc.value.espera is None


@pytest.mark.parametrize(
    ("mensaje", "espera"), [("try again in 1m30.5s", 90.5), ("try again in 2s", 2.0), ("sin indicación", None)]
)
def test_espera_indicada_en_el_mensaje(mensaje, espera):
    assert espera_indicada(Exception(mensaje)) == espera


def test_401_es_clave_invalida_y_no_muestra_la_clave():
    error = AuthenticationError("Invalid API Key", response=_respuesta(401), body=None)
    with pytest.raises(ClaveGroqInvalida) as exc:
        _sugerir(ClienteFalso(error))
    assert "clave-falsa-de-prueba" not in str(exc.value)


def test_otras_fallas_son_error_groq():
    with pytest.raises(ErrorGroq) as exc:
        _sugerir(ClienteFalso(APITimeoutError(request=SOLICITUD)))
    assert not isinstance(exc.value, (LimiteGroq, ClaveGroqInvalida))


def test_el_sdk_no_reintenta():
    cliente = modulo._cliente_groq("clave-falsa-de-prueba", 5)
    assert cliente.max_retries == 0


def test_el_modelo_por_defecto_es_el_de_env_example(monkeypatch, tmp_path):
    from pathlib import Path

    from agente.config import Settings

    monkeypatch.chdir(tmp_path)  # sin .env
    monkeypatch.delenv("GROQ_MODELO", raising=False)
    ejemplo = (Path(__file__).resolve().parents[2] / ".env.example").read_text(encoding="utf-8")
    (linea,) = [x for x in ejemplo.splitlines() if x.startswith("GROQ_MODELO=")]
    assert Settings().groq_modelo == linea.split("=", 1)[1] == "openai/gpt-oss-20b"


def test_404_model_not_found_es_modelo_no_disponible_con_el_modelo_configurado(monkeypatch):
    from groq import NotFoundError

    from agente.infrastructure.llm.groq_cliente import ConfiguracionGroqInvalida, ModeloGroqNoDisponible

    monkeypatch.setattr(get_settings(), "groq_modelo", "modelo-inexistente")
    cuerpo = {"error": {"message": "The model does not exist", "code": "model_not_found"}}
    error = NotFoundError("Error code: 404", response=_respuesta(404), body=cuerpo)
    with pytest.raises(ModeloGroqNoDisponible) as exc:
        _sugerir(ClienteFalso(error))
    assert isinstance(exc.value, ConfiguracionGroqInvalida) and exc.value.modelo == "modelo-inexistente"
    assert "modelo-inexistente" in str(exc.value) and "404" in str(exc.value)


def test_otro_404_es_una_falla_comun():
    from groq import NotFoundError

    from agente.infrastructure.llm.groq_cliente import ConfiguracionGroqInvalida

    error = NotFoundError("Error code: 404 - ruta", response=_respuesta(404), body={"error": {"code": "otro"}})
    with pytest.raises(ErrorGroq) as exc:
        _sugerir(ClienteFalso(error))
    assert not isinstance(exc.value, ConfiguracionGroqInvalida)
