import os

import pytest  # type: ignore[reportMissingImports]

import agente.composicion  # noqa: F401  (registra las dependencias de la aplicación, como la API y el vigilante)
from agente.config import get_settings
from agente.domain.enums import Rol
from agente.domain.puc import CatalogoPUC

# Las pruebas unitarias clasifican con los CSV de data/puc: no requieren PostgreSQL.
# La prueba de integración de punta a punta cambia a "bd" de forma explícita.
os.environ["FUENTE_CATALOGO"] = "csv"
# Configuración de seguridad solo para pruebas (no depende del .env de cada quien).
os.environ["JWT_SECRETO"] = "secreto-solo-para-pruebas-0123456789-abcdefghijklmnop"
os.environ["JWT_MINUTOS"] = "60"
os.environ["CORS_ORIGENES"] = "http://permitido.test"
# El cliente de pruebas habla http: sin esto no enviaría la cookie de sesión de la web (Secure).
os.environ["SESION_WEB_COOKIE_SEGURA"] = "false"
# Nunca cargar (ni descargar) el modelo de embeddings real en las pruebas.
os.environ["PRECALENTAR_EMBEDDINGS"] = "false"
os.environ["COLA_LLM_TRABAJADOR"] = "false"  # ninguna prueba arranca el trabajador de la cola por su cuenta
get_settings.cache_clear()


@pytest.fixture(autouse=True)
def sin_modelo_ni_groq_reales(monkeypatch):
    """
    Ninguna prueba descarga el modelo de embeddings ni llama a Groq: el contexto por defecto de la
    clasificación inteligente usa embeddings falsos, una base de conocimiento vacía y un LLM que falla.
    Las pruebas que necesitan otro contexto lo pasan explícitamente (clasificar_hibrido(..., contexto=...)).
    """
    from embeddings_falsos import EmbeddingsFalsos

    import agente.application.clasificar_con_nlp as modulo
    from agente.infrastructure.llm.groq_cliente import ErrorGroq

    class BaseVacia:
        def buscar(self, vector, k, cuentas):
            return []

    def sin_llm(_consultas):
        raise ErrorGroq("el LLM está deshabilitado en las pruebas")

    contexto = modulo.ContextoNLP(generador=EmbeddingsFalsos(), base=BaseVacia(), sugeridor=sin_llm)
    monkeypatch.setattr(modulo, "contexto_por_defecto", lambda: contexto)


@pytest.fixture
def catalogo() -> CatalogoPUC:
    return CatalogoPUC.desde_csv(get_settings().directorio_puc)


@pytest.fixture
def usuarios_api():
    """Instala en la API los tres usuarios de prueba (CONTADOR, AUXILIAR, ADMIN) en memoria."""
    from autenticacion_pruebas import usuarios_de_prueba

    from agente.api.main import app
    from agente.interfaces.api.autenticacion import get_repositorio_usuarios

    repo = usuarios_de_prueba()
    app.dependency_overrides[get_repositorio_usuarios] = lambda: repo
    yield repo
    app.dependency_overrides.pop(get_repositorio_usuarios, None)


@pytest.fixture
def como():
    """como(Rol.CONTADOR) → encabezados con el token de ese rol."""
    from autenticacion_pruebas import encabezados

    return encabezados


# Atajos para las pruebas existentes de la API.
CONTADOR, AUXILIAR, ADMIN = Rol.CONTADOR, Rol.AUXILIAR, Rol.ADMIN


@pytest.fixture(autouse=True)
def sin_modelo_de_embeddings_real(monkeypatch):
    """
    Ninguna prueba carga ni descarga el modelo de embeddings real: si algo pide el generador por defecto
    (indexar, precalentar, clasificar), recibe uno que falla con un mensaje claro.
    """
    import agente.infrastructure.conocimiento.embeddings as embeddings

    class Prohibido:
        modelo = "prohibido-en-las-pruebas"

        def vectores(self, textos):
            raise embeddings.ErrorEmbeddings("el modelo de embeddings real está prohibido en las pruebas")

        def precalentar(self):
            self.vectores(["x"])

    monkeypatch.setattr(embeddings, "generador_por_defecto", lambda: Prohibido())

