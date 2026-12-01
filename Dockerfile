# Una sola imagen para la API (comando por defecto), el vigilante y la migración (docker-compose.yml cambia el
# comando). Dos etapas: la primera instala con uv desde uv.lock y descarga el modelo de embeddings; la segunda
# copia solo el entorno, el código y el modelo, sin uv ni cachés. Ninguna clave entra en la imagen: todo llega
# por el .env (env_file en docker-compose.yml). Lo que se copia lo limita .dockerignore.

ARG PYTHON=python:3.12-slim

# --- construcción -------------------------------------------------------------------------------------------------
FROM ${PYTHON} AS construccion

COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /bin/uv

# El Python de la imagen (el mismo de la etapa final), bytecode compilado y archivos copiados (no enlaces).
ENV UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Primero solo las dependencias (cambian poco): esta capa se reutiliza mientras uv.lock no cambie.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project

# Luego el proyecto, instalado como en desarrollo (editable): config.RAIZ sigue siendo /app y de ahí se leen
# data/puc y migrations.
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

# El modelo de embeddings, para que el sistema arranque sin descargarlo. El CI construye con
# DESCARGAR_MODELO=false (las pruebas automáticas nunca lo descargan).
ARG DESCARGAR_MODELO=true
ENV EMBEDDINGS_CACHE=/app/.cache/fastembed
RUN mkdir -p "$EMBEDDINGS_CACHE" && \
    if [ "$DESCARGAR_MODELO" = "true" ]; then \
        /app/.venv/bin/python -c "from agente.infrastructure.conocimiento.embeddings import generador_por_defecto as g; g().precalentar()"; \
    fi

# --- imagen final ---------------------------------------------------------------------------------------------------
FROM ${PYTHON}

# Usuario sin privilegios de administrador (UID 1000: el mismo que suele tener la carpeta montada en Linux).
RUN groupadd --gid 1000 agente && useradd --uid 1000 --gid agente --no-create-home --shell /usr/sbin/nologin agente

WORKDIR /app

COPY --from=construccion --chown=agente:agente /app/.venv ./.venv
COPY --from=construccion --chown=agente:agente /app/.cache ./.cache
COPY --chown=agente:agente pyproject.toml uv.lock alembic.ini ./
COPY --chown=agente:agente src ./src
COPY --chown=agente:agente migrations ./migrations
COPY --chown=agente:agente scripts ./scripts
COPY --chown=agente:agente data ./data

# La carpeta de facturas se monta en /facturas (docker-compose.yml); sin montaje, queda vacía y es del usuario.
RUN mkdir -p /facturas && chown agente:agente /facturas

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    EMBEDDINGS_CACHE=/app/.cache/fastembed

USER agente

EXPOSE 8000

# GET /salud responde 200 solo si la base responde (SELECT 1). La imagen no trae curl: se usa Python.
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/salud', timeout=8).status == 200 else 1)"]

CMD ["uvicorn", "agente.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
