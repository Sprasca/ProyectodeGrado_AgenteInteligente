import os
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]

# De dónde sale el catálogo con el que se clasifica: la base de datos (lo que administra
# el contador) o los CSV de data/puc (pruebas unitarias y demo sin base de datos).
FUENTES_CATALOGO = ("bd", "csv")

# La interfaz web no se actualiza sola más seguido que esto (segundos).
MINIMO_ACTUALIZACION_WEB = 15


def _segundos(valor: str, nombre: str) -> float:
    try:
        segundos = float(valor)
    except ValueError:
        segundos = -1.0
    if segundos < 0:
        raise ValueError(f"{nombre} debe ser un número de segundos mayor o igual a 0, no {valor!r}.")
    return segundos


def _entero_positivo(valor: str, nombre: str) -> int:
    if not valor.strip().isdigit() or int(valor) <= 0:
        raise ValueError(f"{nombre} debe ser un número entero positivo, no {valor!r}.")
    return int(valor)


def _fraccion(valor: str, nombre: str) -> float:
    try:
        numero = float(valor)
    except ValueError:
        numero = -1.0
    if not 0 <= numero <= 1:
        raise ValueError(f"{nombre} debe ser un número entre 0 y 1, no {valor!r}.")
    return numero


def _booleano(valor: str, nombre: str) -> bool:
    normalizado = valor.strip().lower()
    if normalizado in ("true", "1", "si", "sí", "yes"):
        return True
    if normalizado in ("false", "0", "no"):
        return False
    raise ValueError(f"{nombre} debe ser true o false, no {valor!r}.")


class Settings:
    def __init__(self) -> None:
        valores_env: dict[str, str] = {}
        archivo_env = Path(".env")
        if archivo_env.is_file():
            for linea in archivo_env.read_text(encoding="utf-8").splitlines():
                linea = linea.strip()
                if linea and not linea.startswith("#") and "=" in linea:
                    clave, valor = linea.split("=", 1)
                    valores_env[clave.strip().upper()] = valor.strip().strip("\"'")

        def obtener(nombre: str, predeterminado: str) -> str:
            return os.environ.get(nombre, valores_env.get(nombre, predeterminado))

        self.database_url = obtener("DATABASE_URL", "postgresql+psycopg://agente:agente@localhost:5432/agente")
        self.umbral_confianza = Decimal(obtener("UMBRAL_CONFIANZA", "0.80"))
        self.directorio_puc = Path(obtener("DIRECTORIO_PUC", str(RAIZ / "data" / "puc")))
        self.groq_api_key = obtener("GROQ_API_KEY", "")
        # El mismo de .env.example: el que se midió (ver README, Modelo predeterminado).
        self.groq_modelo = obtener("GROQ_MODELO", "openai/gpt-oss-20b")
        self.directorio_facturas = Path(obtener("DIRECTORIO_FACTURAS", str(RAIZ / "facturas")))
        self.fuente_catalogo = obtener("FUENTE_CATALOGO", "bd").strip().lower()
        if self.fuente_catalogo not in FUENTES_CATALOGO:
            raise ValueError(f"FUENTE_CATALOGO debe ser 'bd' o 'csv', no {self.fuente_catalogo!r}.")
        # Firma de los tokens JWT. Sin él la API no arranca (ver agente.api.autenticacion).
        self.jwt_secreto = obtener("JWT_SECRETO", "").strip()
        minutos = obtener("JWT_MINUTOS", "60").strip()
        if not minutos.isdigit() or int(minutos) <= 0:
            raise ValueError(f"JWT_MINUTOS debe ser un número entero positivo, no {minutos!r}.")
        self.jwt_minutos = int(minutos)
        # Orígenes (navegador) que pueden llamar la API, separados por comas. Vacío: ninguno.
        self.cors_origenes = [o.strip().rstrip("/") for o in obtener("CORS_ORIGENES", "").split(",") if o.strip()]
        if "*" in self.cors_origenes:
            raise ValueError("CORS_ORIGENES no acepta '*': liste los orígenes permitidos, separados por comas.")
        # Interfaz web (/web): la sesión se cierra tras SESION_WEB_INACTIVIDAD_MIN minutos sin uso (cada acción del
        # usuario la renueva; la actualización automática no). SESION_WEB_COOKIE_SEGURA=false solo para servir la web
        # por http fuera de localhost (desarrollo): la cookie viaja entonces sin cifrar.
        self.sesion_web_inactividad_min = _entero_positivo(
            obtener("SESION_WEB_INACTIVIDAD_MIN", "30"), "SESION_WEB_INACTIVIDAD_MIN"
        )
        self.sesion_web_cookie_segura = _booleano(
            obtener("SESION_WEB_COOKIE_SEGURA", "true"), "SESION_WEB_COOKIE_SEGURA"
        )
        # Cada cuántos segundos se actualizan solas las pantallas que lo hacen (contador de no leídas, transacciones
        # del día, alertas, jornada). Nunca más seguido que cada 15 s.
        self.web_actualizacion_segundos = _entero_positivo(
            obtener("WEB_ACTUALIZACION_SEGUNDOS", "15"), "WEB_ACTUALIZACION_SEGUNDOS"
        )
        if self.web_actualizacion_segundos < MINIMO_ACTUALIZACION_WEB:
            raise ValueError(
                f"WEB_ACTUALIZACION_SEGUNDOS debe ser de al menos {MINIMO_ACTUALIZACION_WEB} segundos, "
                f"no {self.web_actualizacion_segundos}."
            )
        # /carpeta/procesar solo lee carpetas dentro de este directorio.
        self.directorio_entrada = Path(obtener("DIRECTORIO_ENTRADA", str(self.directorio_facturas)))
        # Tamaño máximo de un documento de factura (carga por la API y recepción automática).
        tamano = obtener("TAMANO_MAXIMO_DOCUMENTO_MB", "10").strip()
        if not tamano.isdigit() or int(tamano) <= 0:
            raise ValueError(f"TAMANO_MAXIMO_DOCUMENTO_MB debe ser un número entero positivo, no {tamano!r}.")
        self.tamano_maximo_documento_mb = int(tamano)
        # Recepción automática (RF01): adónde van los archivos procesados y los que fallan.
        self.directorio_recibidos = Path(obtener("DIRECTORIO_RECIBIDOS", str(self.directorio_entrada / "recibidos")))
        self.directorio_no_recibidos = Path(
            obtener("DIRECTORIO_NO_RECIBIDOS", str(self.directorio_entrada / "no_recibidos"))
        )
        # Recepción automática: la carpeta vigilada se elige en la interfaz web (se guarda en la base), siempre dentro
        # de esta raíz. Sin una elegida, se vigila DIRECTORIO_ENTRADA.
        self.raiz_carpetas_vigiladas = Path(obtener("RAIZ_CARPETAS_VIGILADAS", str(self.directorio_entrada)))
        reintentos = obtener("RECEPCION_REINTENTOS", "3").strip()
        if not reintentos.isdigit():
            raise ValueError(f"RECEPCION_REINTENTOS debe ser un número entero mayor o igual a 0, no {reintentos!r}.")
        self.recepcion_reintentos = int(reintentos)
        self.recepcion_espera_inicial = _segundos(obtener("RECEPCION_ESPERA_INICIAL", "1"), "RECEPCION_ESPERA_INICIAL")
        self.recepcion_espera_estabilidad = _segundos(
            obtener("RECEPCION_ESPERA_ESTABILIDAD", "1"), "RECEPCION_ESPERA_ESTABILIDAD"
        )
        # Docker Desktop en Windows no entrega al contenedor los eventos del sistema de archivos de una carpeta de
        # Windows montada: con VIGILANTE_SONDEO=true el vigilante usa el observador por sondeo de watchdog, que
        # revisa la carpeta cada VIGILANTE_SONDEO_SEGUNDOS. Falso por defecto: el modo de desarrollo usa los eventos.
        self.vigilante_sondeo = _booleano(obtener("VIGILANTE_SONDEO", "false"), "VIGILANTE_SONDEO")
        self.vigilante_sondeo_segundos = _segundos(
            obtener("VIGILANTE_SONDEO_SEGUNDOS", "2"), "VIGILANTE_SONDEO_SEGUNDOS"
        )
        if self.vigilante_sondeo_segundos <= 0:
            raise ValueError("VIGILANTE_SONDEO_SEGUNDOS debe ser un número de segundos mayor que 0.")

        # Clasificación inteligente (RF03): base de conocimiento del PUC con embeddings locales (pgvector).
        self.embeddings_modelo = obtener(
            "EMBEDDINGS_MODELO", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
        ).strip()
        self.embeddings_cache = Path(obtener("EMBEDDINGS_CACHE", str(RAIZ / ".cache" / "fastembed")))
        self.descripciones_puc = Path(
            obtener("DESCRIPCIONES_PUC", str(self.directorio_puc / "descripciones_puc.csv"))
        )
        # Cuentas recuperadas por línea y tope de la confianza de una línea decidida por el LLM:
        # min(confianza de Groq, tope). RAG_K=10 cubre las 9 cuentas de ingreso del catálogo actual (ver README).
        # LLM_APROBACION_AUTOMATICA=false (por defecto): toda sugerencia del LLM queda EN_ALERTA para que la
        # valide el contador. Solo con true puede aprobarse sola, y entonces la cuenta elegida debe tener al menos
        # SIMILITUD_MINIMA de similitud (compuerta). Habilitarla solo cuando, medido con facturas reales, el LLM
        # coincida con el contador en el 80 % (prueba de aceptación de la Fase 8): hoy la similitud no discrimina.
        self.llm_aprobacion_automatica = _booleano(
            obtener("LLM_APROBACION_AUTOMATICA", "false"), "LLM_APROBACION_AUTOMATICA"
        )
        self.rag_k = _entero_positivo(obtener("RAG_K", "10"), "RAG_K")
        self.similitud_minima = _fraccion(obtener("SIMILITUD_MINIMA", "0.45"), "SIMILITUD_MINIMA")
        self.tope_confianza_llm = Decimal(str(_fraccion(obtener("TOPE_CONFIANZA_LLM", "0.90"), "TOPE_CONFIANZA_LLM")))
        self.groq_timeout = _segundos(obtener("GROQ_TIMEOUT", "10"), "GROQ_TIMEOUT")
        # Cola del LLM: una factura sale sin sugerencia (EN_ALERTA, aviso al ADMIN) si pasan COLA_LLM_MAX_MINUTOS
        # desde su primer intento (esperar el turno no cuenta) o acumula COLA_LLM_MAX_INTENTOS fallos (429 y fallas
        # transitorias).
        self.cola_llm_max_minutos = _entero_positivo(obtener("COLA_LLM_MAX_MINUTOS", "30"), "COLA_LLM_MAX_MINUTOS")
        self.cola_llm_max_intentos = _entero_positivo(obtener("COLA_LLM_MAX_INTENTOS", "10"), "COLA_LLM_MAX_INTENTOS")
        # Trabajador de la cola en la API y en el vigilante (las pruebas lo desactivan).
        self.cola_llm_trabajador = _booleano(obtener("COLA_LLM_TRABAJADOR", "true"), "COLA_LLM_TRABAJADOR")
        # Cargar el modelo de embeddings al arrancar la API y el vigilante (las pruebas lo desactivan).
        precalentar = obtener("PRECALENTAR_EMBEDDINGS", "true").strip().lower()
        self.precalentar_embeddings = precalentar not in ("false", "0", "no")
        # Confianza de la factura: "lineas" (promedio de las líneas, el método original) o "valor" (ponderado por
        # el valor de cada línea). Pendiente de confirmar cuál se usa.
        self.metodo_confianza = obtener("METODO_CONFIANZA", "lineas").strip().lower()
        if self.metodo_confianza not in ("lineas", "valor"):
            raise ValueError(f"METODO_CONFIANZA debe ser 'lineas' o 'valor', no {self.metodo_confianza!r}.")
        # Retenciones informadas en una factura a CRÉDITO (decisión del contador): "al_recaudo" (por defecto) no
        # las registra al facturar (el cliente queda por el total; se registran al recaudo, fuera de este flujo);
        # "registrar" las registra al facturar. En contado siempre se registran: el dinero llega neto.
        self.retenciones_en_credito = obtener("RETENCIONES_EN_CREDITO", "al_recaudo").strip().lower()
        if self.retenciones_en_credito not in ("al_recaudo", "registrar"):
            raise ValueError(
                f"RETENCIONES_EN_CREDITO debe ser 'al_recaudo' o 'registrar', no {self.retenciones_en_credito!r}."
            )
        # Notificaciones por correo (RF04), canal OPCIONAL: solo con SMTP_HOST y SMTP_REMITENTE. Sin ellas,
        # solo la bandeja de la aplicación, sin errores.
        self.smtp_host = obtener("SMTP_HOST", "").strip()
        puerto = obtener("SMTP_PUERTO", "587").strip()
        if not puerto.isdigit() or not 0 < int(puerto) < 65536:
            raise ValueError(f"SMTP_PUERTO debe ser un número de puerto, no {puerto!r}.")
        self.smtp_puerto = int(puerto)
        self.smtp_usuario = obtener("SMTP_USUARIO", "").strip()
        self.smtp_contrasena = obtener("SMTP_CONTRASENA", "")
        self.smtp_remitente = obtener("SMTP_REMITENTE", "").strip()
        self.smtp_seguridad = obtener("SMTP_SEGURIDAD", "starttls").strip().lower()
        if self.smtp_seguridad not in ("starttls", "ssl", "ninguna"):
            raise ValueError(f"SMTP_SEGURIDAD debe ser starttls, ssl o ninguna, no {self.smtp_seguridad!r}.")
        intentos = obtener("CORREO_INTENTOS", "3").strip()
        if not intentos.isdigit() or int(intentos) <= 0:
            raise ValueError(f"CORREO_INTENTOS debe ser un número entero positivo, no {intentos!r}.")
        self.correo_intentos = int(intentos)
        self.correo_espera_inicial = _segundos(obtener("CORREO_ESPERA_INICIAL", "60"), "CORREO_ESPERA_INICIAL")

    @property
    def correo_activo(self) -> bool:
        return bool(self.smtp_host and self.smtp_remitente)

    @property
    def tamano_maximo_documento(self) -> int:
        """En bytes."""
        return self.tamano_maximo_documento_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
