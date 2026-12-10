# Agente inteligente para automatizar el registro de ventas bajo el PUC

Proyecto de grado, Ingeniería de Sistemas, Universidad de Cartagena.

El agente recibe la factura electrónica de venta (XML UBL de la DIAN), la interpreta, propone el asiento contable bajo el PUC del Grupo 2 y deja en alerta lo que no clasifica con suficiente confianza.

## Estado: Fase 8 (calidad y despliegue: Docker y prueba de carga) En Pruebas

| Componente | Estado |
|---|---|
| Dominio: partida doble, catálogo PUC, motor de reglas | Listo, con pruebas |
| Emparejamiento por palabra completa, puntaje y detección de líneas ambiguas | Listo, con pruebas |
| Parser UBL 2.1 (Invoice y AttachedDocument, con CUFE) | Listo, con pruebas |
| Lector de PDF con texto embebido (heurísticas locales) | Listo, con pruebas |
| PostgreSQL + pgvector, migraciones y carga del catálogo | Listo |
| Catálogo y reglas administrados por el contador desde la API, con historial (RF09) | Listo, con pruebas unitarias y de integración |
| Persistencia de transacciones (guardar, listar, aprobar, corregir, rechazar) | Listo, con pruebas unitarias y de integración |
| Usuarios con roles, autenticación OAuth2 + JWT y permisos por rol | Listo, con pruebas unitarias y de integración |
| Trazabilidad de cada transacción (eventos con usuario y motivo) y documento original con SHA-256 | Listo, con pruebas unitarias y de integración |
| Recepción automática desde `DIRECTORIO_ENTRADA` con watchdog (RF01) | Listo, con pruebas unitarias y de integración |
| Caso de uso `clasificar_hibrido` (reglas + Groq para líneas sin regla) | Listo, con pruebas |
| Cola del LLM (`EN_COLA_LLM`): un trabajador en orden de llegada, esperas de Groq, pausa por clave inválida, límites por factura | Listo, con pruebas unitarias y de integración |
| API HTTP (FastAPI) | Listo, con pruebas |
| Clasificación inteligente (RF03): base de conocimiento del PUC con el texto oficial del Decreto 2650, embeddings locales y pgvector, LLM entre las cuentas recuperadas, evidencia, confianza y tiempos | Listo, con pruebas unitarias y de integración; calibración provisional |
| Reporte diario: horario de la jornada, reportes parciales y de cierre, cierre programado (RF06), exportación a XML validado con XSD (RF07), anulación | Listo, con pruebas unitarias y de integración |
| Notificaciones (RF04): bandeja por usuario, contables y técnicas, atención automática o a mano, correo opcional con reintentos | Listo, con pruebas unitarias y de integración |
| Interfaz web por rol (Jinja2 y htmx) en `/web`: alertas y revisión en tres pasos, factura legible, cuadre en pantalla, jornada, carga de facturas, reportes, auditoría (RF08), reglas, horario, usuarios y bandeja (ver *Interfaz web*) | Listo, con pruebas |
| Arquitectura limpia: puertos de la aplicación, raíz de composición, API por routers, vigilante como adaptador de entrada y reglas de dependencia verificadas con import-linter (ver *Arquitectura*) | Listo, con las mismas pruebas de antes |
| Prueba de carga (`scripts/prueba_carga.py`): N facturas a la vez por la API y la carpeta, con un LLM falso o Groq real, sobre una base temporal (ver *Prueba de carga*) | Listo, con pruebas unitarias y de integración; medida |
| Despliegue con Docker: una imagen para la API, el vigilante y la migración, `docker-compose.yml` con la base, la migración, la API (con healthcheck) y el vigilante, y la carpeta de facturas montada (ver *Instalación con Docker en Windows*) | Listo, verificado desde cero; la imagen se construye en el CI |
| Asiento de la venta (CU-06): descuentos, varias tarifas de IVA por bienes y servicios, INC, retenciones, redondeo y cuadre de la factura | Listo, con pruebas unitarias y de integración; decisiones del contador pendientes |

> El catálogo de `data/puc/` es una **semilla** de cuentas de ingresos por ventas, **definida por el experto contable** del proyecto. **No corresponde en su totalidad al Decreto 2650 de 1993**: varias cuentas no existen en el decreto y otras existen con otro significado (ver *Catálogo del experto contable y Decreto 2650*). Por decisión del equipo se mantiene como lo definió el experto; alinearlo con el decreto queda como posible trabajo futuro. Las facturas de `tests/fixtures/` son sintéticas, no documentos reales. La carpeta de facturas almacena documentos sintéticos y reales que se usan como ejemplo para las pruebas.

## Arquitectura

Arquitectura limpia (manual, 2.3.5 *Mantenibilidad*: "las reglas contables (dominio) deben estar desacopladas de la orquestación del flujo"). Las dependencias apuntan siempre hacia adentro:

```text
          ┌───────────────────────────────────────────────────────────────┐
          │ interfaces/          API REST (routers), vigilante, web       │  adaptadores de ENTRADA
          │ scripts/             sembrar, indexar, recibir_facturas...    │
          └──────────────┬──────────────────────────────┬─────────────────┘
                         │ usa                          │ pide los adaptadores
                         ▼                              ▼
          ┌──────────────────────────────┐   ┌────────────────────────────┐
          │ application/                 │   │ composicion.py             │  raíz de composición:
          │  casos de uso                │◄──┤  crea los adaptadores y    │  el ÚNICO que conoce
          │  puertos/ (interfaces)       │   │  los registra              │  la infraestructura
          │  dependencias.py (registro)  │   └─────────────┬──────────────┘
          └──────────────┬───────────────┘                 │ crea
                         │ usa                             ▼
                         ▼                   ┌────────────────────────────┐
          ┌──────────────────────────────┐   │ infrastructure/            │  adaptadores de SALIDA:
          │ domain/                      │◄──┤  PostgreSQL, pgvector,     │  implementan los puertos
          │  reglas contables, PUC,      │   │  Groq, fastembed, DIAN,    │
          │  asiento, notificaciones...  │   │  SMTP, XML del ERP         │
          └──────────────────────────────┘   └────────────────────────────┘
```

**Regla de dependencia** (la verifica `uv run lint-imports` con los contratos de `pyproject.toml`, también en el CI después de ruff; cuentan también las importaciones dentro de funciones):

| Capa | Puede importar | No puede importar |
|---|---|---|
| `domain/` | solo la biblioteca estándar | ninguna otra capa del proyecto, ni `config` |
| `application/` (con `puertos/`) | `domain/`, `config` | `infrastructure/`, `interfaces/`, `composicion`, `api/` |
| `infrastructure/` | `domain/`, `application/` (sus puertos), `config` | `interfaces/`, `composicion`, `api/` |
| `interfaces/` y `api/` | `application/`, `domain/`, `config`, `composicion` | `infrastructure/` (solo llegan a ella a través de `composicion`) |
| `composicion.py` | todas | — |
| `config.py` | nada del proyecto | ninguna capa |

**Excepciones:** ninguna. Si alguna regla no se pudiera cumplir todavía, se declara en `pyproject.toml` con su razón (`ignore_imports`), nunca escondida.

**Qué va en cada carpeta** (`src/agente/`):

- `domain/`: las reglas del negocio, sin E/S ni frameworks: catálogo PUC, emparejamiento por reglas, asiento y su cuadre, estados de las transacciones y reportes, notificaciones (quién las recibe y con qué texto), jornada, cola del LLM (sus límites). No nombra a ningún proveedor (por ejemplo, Groq): el adaptador del LLM informa su nombre y sus variables, y los mensajes los reciben como datos.
- `application/`: los casos de uso (clasificar y registrar una factura, la cola del LLM, recepción, reportes y exportación, cierre programado, correo, indexación, y resolver, buscar (RF08) y consultar transacciones, catálogo, usuarios, horario y bandeja). Reciben sus dependencias por parámetro o en el constructor. `application/permisos.py`: qué puede hacer cada rol (`Permiso` y `PERMISOS_POR_ROL`), compartido por la API y la web.
  - `application/puertos/`: las interfaces (`Protocol`) que la aplicación necesita del exterior: repositorios, embeddings y base de conocimiento, LLM, lectura de documentos, correo, generador del XML, cola persistente; y sus errores (`RepositorioNoDisponibleError`, `ErrorLLM`, `ErrorEmbeddings`...).
  - `application/dependencias.py`: lo que un caso de uso usa **cuando quien lo llama no se lo pasa** (el catálogo, el lector de documentos, el contexto del LLM...). Lo registra `composicion.py` al importarse; si nadie lo registró, el caso de uso falla con `ComposicionPendienteError` y un mensaje claro.
- `infrastructure/`: los adaptadores de salida que implementan los puertos: `db/` (PostgreSQL y pgvector con SQLAlchemy), `conocimiento/` (fastembed y el texto del Decreto 2650), `llm/` (Groq), `dian/` (XML UBL y PDF), `erp/` (XML del reporte y su XSD), `notificaciones/` (SMTP), `seguridad/` (Argon2id).
- `interfaces/`: los adaptadores de entrada.
  - `interfaces/api/`: la API REST. `app.py` (la aplicación, su ciclo de vida, CORS), `rutas/` (un router por tema: autenticación, facturas, transacciones, catálogo, reportes y jornada, notificaciones, usuarios), `esquemas.py` (entrada y salida), `dependencias.py`, `autenticacion.py` (JWT), `permisos.py` (qué permiso exige cada ruta) y `errores.py` (código HTTP de cada error, en una tabla que también usa la web).
  - `interfaces/web/`: la interfaz web (ver *Interfaz web*). `app.py` (la subaplicación montada en `/web`, sus cabeceras de seguridad), `sesion.py` (cookie, renovación, inactividad y CSRF), `permisos.py` (qué permiso exige cada pantalla y el menú de cada rol), `formato.py` (pesos, fechas de Colombia y textos en español), `errores.py`, `rutas/` (un router por pantalla), `plantillas/` (Jinja2) y `estatico/` (htmx 2.0.4, `app.js`, `pesos.js` y los estilos).
  - `interfaces/vigilante/`: el proceso de recepción automática (`proceso.py`) y su vigilante de la carpeta (`vigilante.py`), con el cierre programado, la indexación, el correo y el trabajador de la cola.
- `composicion.py`: la raíz de composición, el único módulo que crea adaptadores concretos (repositorios SQL, Groq, fastembed, SMTP...) y los conecta con los casos de uso. La usan la API, el vigilante y los scripts.
- `config.py`: la configuración (`.env` y variables de entorno). No importa nada del proyecto. La aplicación la lee para sus valores por defecto (umbral de confianza, límites de la cola...); la composición, para construir los adaptadores; el dominio nunca. Es lo más simple que respeta la regla: pasar cada valor por parámetro desde la composición cambiaría las firmas de todos los casos de uso sin ganar aislamiento, porque `config` no tiene dependencias.
- `api/main.py`: **módulo de compatibilidad**. Solo reexporta `app` para que siga funcionando `uv run uvicorn agente.api.main:app --reload` (también sirve `agente.interfaces.api.app:app`).

**Cómo agregar una funcionalidad nueva** (por ejemplo, un endpoint o una pantalla):

1. Si hay una regla de negocio nueva, va en `domain/`, con sus pruebas unitarias, sin E/S.
2. El caso de uso va en `application/`: recibe lo que necesita del exterior por parámetro, tipado con un puerto de `application/puertos/`. Si el puerto no existe, se agrega allí (un `Protocol` y sus errores).
3. El adaptador que implementa un puerto nuevo va en `infrastructure/`, con una prueba de integración. Si hace falta, se agrega a las pruebas de contrato que comparten la versión en memoria (`tests/*_memoria.py`) y la de PostgreSQL.
4. Se conecta en `composicion.py`: es el único lugar que lo construye.
5. El endpoint (o la pantalla) va en `interfaces/`: valida la entrada, llama al caso de uso con las dependencias de `interfaces/api/dependencias.py` y presenta el resultado, sin lógica de negocio. Toda ruta nueva se agrega a la matriz de `interfaces/api/permisos.py` (o, si es una pantalla, a la de `interfaces/web/permisos.py`), con sus pruebas de 401 y 403 (en la web, redirección al inicio de sesión y 403).
6. `uv run ruff check .`, `uv run lint-imports`, `uv run pytest` y `uv run pytest -m integracion`.

## Requisitos
Hay dos formas de correrlo, cada una para una cosa:
- **Modo de desarrollo: el modo de trabajo del equipo del proyecto.** Python 3.12, [uv](https://docs.astral.sh/uv/) y Docker solo para PostgreSQL con pgvector; la API y el vigilante corren con `uv run` en la máquina. Ver *Puesta en marcha*. Es el mismo de siempre: Docker no lo reemplaza.
- **Docker: la vía de instalación en otro equipo** (por ejemplo, el de la empresa), sin instalar Python. Solo Docker Desktop. Ver *Instalación con Docker en Windows*.

Las dos usan la misma base (el servicio `db` y su volumen): **no las corra al mismo tiempo**. Las dos usan el puerto 8000 y habría dos vigilantes moviendo los mismos archivos.

## Puesta en marcha
```bash
cp .env.example .env
# Defina JWT_SECRETO en .env (obligatorio, al menos 32 caracteres):
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
uv sync
docker compose up -d db
uv run alembic upgrade head                          # crea el esquema (migraciones 0001 a 0017)
uv run python scripts/sembrar_puc.py --sincronizar   # carga la semilla, retira cuentas y reglas obsoletas e indexa (RF03)
```
La primera indexación descarga el modelo de embeddings (unos 0,22 GB) a `.cache/fastembed/`, fuera de git. Si no se
pudo (sin internet), la siembra queda hecha igual y basta con `uv run python scripts/indexar_puc.py` después.

`docker compose up -d db` levanta **solo la base**, como siempre: la API, el vigilante y la migración de Docker solo
arrancan con `docker compose up` sin nombrar un servicio. La base escucha solo en este equipo (`127.0.0.1:5432`).

## Instalación con Docker en Windows
Es la vía para instalar el agente en **otro equipo** (por ejemplo, el computador de la empresa) sin instalar Python. El
trabajo diario del proyecto sigue en el modo de desarrollo (*Puesta en marcha*). Todo corre dentro de Docker: la base de
datos, la API con la interfaz web y el vigilante de la carpeta de facturas. Los pasos con comandos se escriben en
**PowerShell** (menú Inicio → escriba *PowerShell* → Enter).

**1. Instalar Docker Desktop.**
1. Descárguelo de https://www.docker.com/products/docker-desktop/ (botón *Download for Windows*) e instálelo con las
   opciones que trae marcadas (usa WSL 2). Si lo pide, reinicie el computador.
2. Abra Docker Desktop y espere a que abajo a la izquierda diga **Engine running**. La primera vez puede pedir aceptar
   los términos; no hace falta crear una cuenta.
3. En *Settings → General*, deje marcado **Start Docker Desktop when you sign in to your computer**, para que el agente
   arranque solo al encender el equipo.

**2. Descargar el proyecto.** En GitHub, botón verde **Code → Download ZIP**. Descomprímalo en una carpeta fija, por
ejemplo `C:\AgenteContable` (que adentro estén `docker-compose.yml`, `Dockerfile` y `.env.example`).

**3. Crear la carpeta de las facturas**, la que llenará el sistema de facturación electrónica. Por ejemplo
`C:\FacturasAgente`. Adentro, el agente crea `recibidos` y `no_recibidos`.

**4. Crear el archivo de configuración `.env`.**
1. En PowerShell, vaya a la carpeta del proyecto y copie el ejemplo:
   ```powershell
   cd C:\AgenteContable
   Copy-Item .env.example .env
   notepad .env
   ```
2. En el Bloc de notas, cambie estas líneas y guarde:
   - `JWT_SECRETO=` seguido de un texto largo y aleatorio. Genérelo con este comando en PowerShell y pegue lo que
     imprime (sin espacios):
     ```powershell
     $b = New-Object byte[] 48; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b)
     ```
   - `GROQ_API_KEY=` seguido de la clave de Groq (https://console.groq.com/keys). Sin ella, las facturas que ninguna
     regla clasifica quedan en alerta sin sugerencia.
   - Al final, en `# CARPETA_FACTURAS=...`, borre el `#` y ponga la carpeta del paso 3 con `/`:
     `CARPETA_FACTURAS=C:/FacturasAgente`.
   - Opcional, **antes del primer arranque**: quite el `#` de `POSTGRES_PASSWORD=` y ponga una contraseña para la base. Cambiarla después
     no cambia la de una base ya creada. Las demás variables pueden quedar como vienen (ver *Configuración*).
   - Si los usuarios abrirán la interfaz desde **otros computadores** de la oficina por `http://` (no `localhost`),
     ponga `SESION_WEB_COOKIE_SEGURA=false`; si no, el navegador no guarda la sesión.

   El archivo `.env` tiene las claves: **nunca lo comparta ni lo suba a internet**. No entra en la imagen de Docker.

**5. Arrancar.** En PowerShell, en la carpeta del proyecto:
```powershell
docker compose up -d
```
La primera vez construye la imagen (unos minutos y unos 0,7 GB de descarga, incluido el modelo de embeddings), crea la
base, la migra, carga el catálogo PUC y lo indexa. Luego arrancan la API y el vigilante. Para ver que todo está bien:
```powershell
docker compose ps
```
`db` y `api` deben decir **healthy**, `vigilante` **Up** y `migrar` **Exited (0)**: terminó su trabajo. Si `api` no
llega a *healthy*, vea el paso 9.

**6. Crear el primer usuario** (un ADMIN, que luego crea los demás desde la interfaz web). Pide la contraseña dos
veces y no la muestra:
```powershell
docker compose run --rm api python scripts/crear_usuario.py admin --nombre-completo "Nombre Apellido" --rol ADMIN
```

**7. Abrir la interfaz:** http://localhost:8000/web en el navegador. Desde otro computador de la red:
`http://<nombre o IP de este equipo>:8000/web` (puede que haya que permitir el puerto 8000 en el firewall de Windows).

**8. La carpeta que vigila el agente.** Dentro de Docker, la carpeta del paso 3 se llama **`/facturas`**: la API y el
vigilante no ven las rutas de Windows (`C:\...`). Por eso `RAIZ_CARPETAS_VIGILADAS` y `DIRECTORIO_ENTRADA` valen
`/facturas` (los fija `docker-compose.yml`; lo que diga el `.env` para ellas no aplica en Docker). En *Cargar facturas*,
el explorador muestra `/facturas` y sus subcarpetas: el auxiliar puede elegir una de ellas, por ejemplo
`/facturas/sede_norte`, que en Windows es `C:\FacturasAgente\sede_norte`. Para vigilar otra carpeta del equipo, cambie
`CARPETA_FACTURAS` en el `.env` y vuelva a ejecutar `docker compose up -d`. Una factura copiada a la carpeta se recibe
en unos segundos: en Docker Desktop sobre Windows, una carpeta de Windows montada en el contenedor no entrega los
eventos del sistema de archivos que usa el vigilante, así que `docker-compose.yml` activa `VIGILANTE_SONDEO` en el
servicio `vigilante`: revisa la carpeta por sondeo cada 2 s (`VIGILANTE_SONDEO_SEGUNDOS`, que se puede cambiar en el
`.env`).

> **La misma carpeta en los dos modos.** La carpeta elegida se guarda relativa a la raíz: `sede_norte` es
> `/facturas/sede_norte` en Docker y `C:\FacturasAgente\sede_norte` en el modo de desarrollo si allí
> `RAIZ_CARPETAS_VIGILADAS=C:/FacturasAgente`. Para que los dos vean lo mismo, la raíz del modo de desarrollo debe ser la
> misma carpeta que `CARPETA_FACTURAS`. Una carpeta elegida antes de la migración 0016 con una ruta de Windows que no
> esté dentro de la raíz se ignora con un ERROR en el registro: basta con volver a elegirla en *Cargar facturas*.

**9. Uso diario.**
| Para | Comando (en la carpeta del proyecto) |
|---|---|
| Ver el estado | `docker compose ps` |
| Ver los registros de la API o del vigilante | `docker compose logs -f api` o `docker compose logs -f vigilante` (Ctrl+C para salir) |
| Detener el agente | `docker compose stop` |
| Volver a arrancarlo | `docker compose up -d` |
| Actualizar a una versión nueva | Reemplace los archivos del proyecto (conserve el `.env`) y ejecute `docker compose up -d`: reconstruye la imagen y migra la base |
| Copia de seguridad de la base | `docker compose exec db pg_dump -U agente -Fc agente > respaldo.dump` (guárdela fuera del proyecto: puede tener datos reales) |

`docker compose down` borra los contenedores pero **conserva la base**. **`docker compose down -v` borra también la
base de datos con todas las transacciones**: no lo use salvo que quiera empezar de cero.

**Puertos.** Si el 8000 o el 5432 ya están ocupados, agregue al `.env` `PUERTO_API=8080` o `PUERTO_DB=5433`.

**Qué hay en la imagen** ([Dockerfile](Dockerfile)): `python:3.12-slim`, las dependencias instaladas con uv desde
`uv.lock` (sin las de desarrollo), el código, las migraciones, los scripts, `data/puc` y el modelo de embeddings, que
se descarga al construir para que el sistema arranque sin internet. Corre con un usuario sin privilegios (`agente`).
Ocupa unos 715 MB (366 MB comprimida). [.dockerignore](.dockerignore) es la lista de lo que entra: nunca `.env`,
copias de la base, `entrada/`, `datos_reales/`, `docs/` ni la copia descargada del Decreto 2650. Los servicios de
[docker-compose.yml](docker-compose.yml):

| Servicio | Qué hace | Arranca cuando |
|---|---|---|
| `db` | PostgreSQL 16 con pgvector (volumen `pgdata`) | Siempre |
| `migrar` | `alembic upgrade head` y `scripts/sembrar_puc.py --sincronizar` (que indexa la base de conocimiento), y termina | La base está sana |
| `api` | API, interfaz web y trabajador de la cola del LLM. Healthcheck: `GET /salud` cada 30 s | La base está sana y `migrar` terminó bien |
| `vigilante` | Recepción automática (RF01), cierre diario (RF06) y trabajador de la cola del LLM | Igual que `api` |

`api` y `vigilante` se reinician solos si fallan o si se reinicia el equipo. Dentro de Docker, `DATABASE_URL` apunta al
servicio `db` aunque el `.env` diga `localhost` (el `.env` sirve igual para los dos modos).

### Configuración (`.env`)
| Variable | Para qué sirve |
|---|---|
| `DATABASE_URL` | Conexión a PostgreSQL (modo de desarrollo; en Docker la arma `docker-compose.yml` con el servicio `db`) |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Usuario, contraseña y base del servicio `db` de Docker (`agente` por defecto). Si los cambia, cambie también `DATABASE_URL` para el modo de desarrollo |
| `CARPETA_FACTURAS` | Solo Docker: carpeta del equipo que se monta en `/facturas` en la API y el vigilante (por defecto, `./entrada`) |
| `PUERTO_API`, `PUERTO_DB` | Solo Docker: puertos del equipo para la API (8000) y la base (5432) |
| `JWT_SECRETO` | Firma de los tokens. **Obligatorio**: sin él (o con menos de 32 caracteres) la API no arranca |
| `JWT_MINUTOS` | Vigencia del token, en minutos (60 por defecto) |
| `FUENTE_CATALOGO` | `bd` (por defecto) o `csv` (ver abajo) |
| `CORS_ORIGENES` | Orígenes del navegador que pueden llamar la API, separados por comas. **Vacío por defecto**: ninguno. No acepta `*` |
| `SESION_WEB_INACTIVIDAD_MIN` | Minutos sin uso tras los que se cierra la sesión de la interfaz web (30). Cada acción del usuario la renueva; la actualización automática no |
| `WEB_ACTUALIZACION_SEGUNDOS` | Cada cuántos segundos se actualizan solas las pantallas que lo hacen (15). No acepta menos de 15 |
| `SESION_WEB_COOKIE_SEGURA` | `true` (por defecto): la cookie de la sesión web solo viaja por https (o a `localhost`). `false` solo para servir la web por http fuera de `localhost` en desarrollo |
| `DIRECTORIO_FACTURAS` | Carpeta que procesa `/carpeta/procesar` si no se indica otra. En `.env.example`, `./entrada`: una carpeta local fuera de git (solo se versiona `entrada/.gitkeep`). `facturas/` guarda solo los ejemplos de las pruebas |
| `DIRECTORIO_ENTRADA` | Directorio que vigila la recepción automática (RF01) mientras no se elija otra carpeta en la interfaz web. `/carpeta/procesar` solo acepta carpetas dentro de él (por defecto, `DIRECTORIO_FACTURAS`); una ruta fuera, incluso con `..`, responde **403** |
| `RAIZ_CARPETAS_VIGILADAS` | Dentro de qué carpeta se puede elegir, en la interfaz web, la carpeta que vigila la recepción automática (por defecto, `DIRECTORIO_ENTRADA`: solo sus subcarpetas). Como el vigilante mueve los archivos de la carpeta que vigila, no se puede elegir cualquiera del servidor; para vigilar, por ejemplo, una carpeta compartida, póngala aquí o una que la contenga |
| `DIRECTORIO_RECIBIDOS`, `DIRECTORIO_NO_RECIBIDOS` | Adónde mueve la recepción automática los archivos procesados y los que fallan (por defecto, `recibidos/` y `no_recibidos/` dentro de `DIRECTORIO_ENTRADA`) |
| `RECEPCION_REINTENTOS`, `RECEPCION_ESPERA_INICIAL` | Reintentos ante una causa temporal (3) y espera antes del primero, en segundos (1); la espera se duplica en cada reintento |
| `RECEPCION_ESPERA_ESTABILIDAD` | Segundos que un archivo debe dejar de cambiar para considerar terminada su copia (1) |
| `VIGILANTE_SONDEO`, `VIGILANTE_SONDEO_SEGUNDOS` | `false` (por defecto): el vigilante se entera de los archivos nuevos por los eventos del sistema de archivos (watchdog). `true`: usa el observador por sondeo de watchdog (`PollingObserver`), que revisa la carpeta cada `VIGILANTE_SONDEO_SEGUNDOS` (2). Hace falta en Docker Desktop sobre Windows, que no entrega al contenedor los eventos de una carpeta de Windows montada; `docker-compose.yml` lo activa en el servicio `vigilante` |
| `SMTP_HOST`, `SMTP_PUERTO`, `SMTP_USUARIO`, `SMTP_CONTRASENA`, `SMTP_REMITENTE`, `SMTP_SEGURIDAD` | Correo de las notificaciones, **opcional**. Solo se activa con `SMTP_HOST` y `SMTP_REMITENTE`; sin ellos, solo la bandeja y ningún error. `SMTP_SEGURIDAD`: `starttls` (por defecto), `ssl` o `ninguna` |
| `CORREO_INTENTOS`, `CORREO_ESPERA_INICIAL` | Intentos por correo (3) y espera antes del segundo, en segundos (60); la espera se duplica en cada intento |
| `TAMANO_MAXIMO_DOCUMENTO_MB` | Tamaño máximo de un documento de factura, en MB (10). En la API, uno mayor responde **413** |
| `UMBRAL_CONFIANZA`, `GROQ_API_KEY`, `GROQ_MODELO`, `GROQ_TIMEOUT` | Clasificación y LLM (Groq). `GROQ_MODELO` por defecto: `openai/gpt-oss-20b` (ver *Modelo predeterminado*); `GROQ_TIMEOUT`: segundos de espera máxima de cada llamada (10) |
| `COLA_LLM_MAX_MINUTOS`, `COLA_LLM_MAX_INTENTOS`, `COLA_LLM_TRABAJADOR` | Cola del LLM: minutos máximos (30) **desde el primer intento** de cada factura (esperar el turno no cuenta) o, durante una pausa por clave o modelo inválidos, **desde el inicio de la pausa** (o la llegada, si fue después), para toda la cola a la vez; y fallos máximos por 429 o fallas transitorias (10) antes de que la factura salga sin sugerencia. `COLA_LLM_TRABAJADOR=true` corre el trabajador en la API y en el vigilante. Ver *Cola del LLM* |
| `EMBEDDINGS_MODELO`, `EMBEDDINGS_CACHE` | Modelo de embeddings local (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`) y carpeta donde se descarga (`.cache/fastembed`) |
| `RAG_K`, `TOPE_CONFIANZA_LLM` | Cuentas recuperadas por línea (10) y tope de la confianza de una línea decidida por el LLM (0,90). Ver *Clasificación inteligente* |
| `LLM_APROBACION_AUTOMATICA`, `SIMILITUD_MINIMA` | `false` (por defecto): toda sugerencia del LLM queda en alerta para que la valide el contador. Con `true`, una línea del LLM puede aprobarse sola si la cuenta elegida tiene al menos `SIMILITUD_MINIMA` de similitud (0,45). Ver *Política de validación* |
| `METODO_CONFIANZA` | Confianza de la factura: `lineas` (promedio de sus líneas, por defecto) o `valor` (ponderado por el valor de cada línea) |
| `RETENCIONES_EN_CREDITO` | Retenciones informadas en una factura **a crédito**: `al_recaudo` (por defecto: el cliente queda por el total y se registran al recaudo, fuera de este flujo) o `registrar` (al facturar). En contado siempre se registran. Decisión del contador. Ver *Asiento de la venta* |
| `PRECALENTAR_EMBEDDINGS` | Cargar el modelo al arrancar la API y el vigilante (`true`) |
| `DESCRIPCIONES_PUC` | Texto oficial del PUC (`data/puc/descripciones_puc.csv`) |

### De dónde sale el catálogo: `FUENTE_CATALOGO`
| Valor | Catálogo con el que se clasifica |
|---|---|
| `bd` (por defecto) | Cuentas y reglas **activas** de PostgreSQL, que el contador administra desde la API (ver *Catálogo y reglas*). Si la base no responde, o está vacía, la API responde **503**. Si una regla activa es inválida, el 503 la nombra |
| `csv` | Los CSV de `data/puc/`. Lo usan las pruebas unitarias; la demo web siempre lee los CSV |

El catálogo queda en caché y se invalida en cuanto la API crea una cuenta o crea, edita, activa o desactiva una regla: la siguiente clasificación ya usa el cambio, sin reiniciar. Los cambios hechos **fuera** de la API (otro proceso, `sembrar_puc.py` o SQL directo) solo se ven al reiniciarla.

### `scripts/sembrar_puc.py`
`data/puc/` es solo la **semilla** inicial; con `FUENTE_CATALOGO=bd` la fuente de verdad es la base.

```bash
uv run python scripts/sembrar_puc.py                # inserta solo las cuentas y reglas que no existan
uv run python scripts/sembrar_puc.py --sincronizar  # además, desactiva las cuentas y reglas "csv" que ya no están en los CSV
uv run python scripts/sembrar_puc.py --forzar       # sobrescribe las existentes con lo de los CSV
uv run python scripts/sembrar_puc.py --sin-indexar  # sin vectorizar la base de conocimiento (no descarga el modelo)
```
- Sin opciones **no sobrescribe nada**: lo que el contador editó en la base se conserva. Al terminar informa cuántas filas insertó y cuántas omitió.
- Cada cuenta y cada regla tiene un **origen**: `csv` (la insertó este script) o `contador` (la creó el contador por la API).
- `--sincronizar`:
  - **cuentas:** desactiva (no borra) las de origen `csv` que ya no están en `cuentas_ventas.csv` y reactiva las que vuelvan a estar. Una cuenta inactiva se sigue viendo en las transacciones que ya la usan, pero ninguna transacción nueva, regla, fragmento de la base de conocimiento ni corrección del contador la usa, y `GET /catalogo/cuentas` no la lista (crearla de nuevo por la API responde 409 y explica cómo reactivarla). `cuenta_iva()` y las demás cuentas que el agente resuelve solo eligen cuentas activas;
  - **reglas:** desactiva las **activas** de origen `csv` cuyo código ya no está en `reglas_ingreso.csv` y las activas de cualquier origen cuya cuenta quedó inactiva, con `DESACTIVAR` en el historial (usuario `scripts/sembrar_puc.py`).

  Informa qué desactivó y qué reactivó. **Nunca toca las cuentas ni las reglas de origen `contador`**, salvo una regla suya cuya cuenta quedó inactiva, y no borra nada. Ejecútelo cada vez que se quite una cuenta o una regla de los CSV. Después de la migración 0014, en una base existente: `uv run alembic upgrade head` y `uv run python scripts/sembrar_puc.py --sincronizar` (en la base de desarrollo desactivó 241004 y 4490, de versiones anteriores del CSV).
- `--forzar` reemplaza nombre y naturaleza de las cuentas, y cuenta, palabras clave y descripción de las reglas, con lo de los CSV (también informa cuántas sobrescribió). **Pierde las ediciones del contador**. No cambia si una regla está activa o no.
- Cada regla insertada o sobrescrita queda en el historial con el usuario `scripts/sembrar_puc.py`.

Si una partida usa una cuenta que no está en la base, guardar o corregir la transacción responde **409**: `La cuenta X no está en la base de datos. Ejecute scripts/sembrar_puc.py.`

### Cuentas por rol: `data/puc/roles_cuentas.csv`
El agente usa algunas cuentas por su **rol** (la del INC, la de descuentos en venta de servicios…). Con
`data/puc/roles_cuentas.csv` (columnas `rol,cuenta`) el contador asigna o cambia la cuenta de un rol **sin tocar
código**:

```csv
rol,cuenta
inc,241010
descuentos_ventas_servicios,417510
```

- Si un rol está en el CSV, se usa esa cuenta, que debe existir y estar activa en el catálogo. Si no está, el rol se
  resuelve como siempre (por código preferido o por nombre: caja, bancos, clientes, IVA, `descuentos_ventas` 4175,
  retenciones…).
- Roles que **solo** tienen cuenta si el CSV se la asigna: `descuentos_ventas_servicios`, `redondeo`, `cargos_pie`,
  `anticipos_clientes` y `tributo_<código>`, la cuenta de un tributo de la tabla de la DIAN sin rol propio
  (`tributo_34` IBUA, `tributo_35` ICUI, …; el IVA, el INC y las retenciones tienen sus roles). Mientras un rol no
  tenga cuenta, la factura que lo necesita queda `EN_ALERTA` sin asiento y el motivo dice la línea exacta que hay que
  agregar, por ejemplo `tributo_34,<cuenta>`.
- Hoy: `inc` → 241010 y `descuentos_ventas_servicios` → 417510. IBUA, ICUI, redondeo, cargos al pie y anticipos no
  tienen cuenta: los decide el contador.
- Un rol desconocido, una fila repetida o incompleta, o una cuenta que no existe (o está inactiva) es un error claro
  que nombra la línea: `sembrar_puc.py` termina sin guardar nada, y la API y el vigilante **no arrancan** con ese
  mensaje. Si la base no responde, el arranque sigue como siempre (la API responde 503 hasta que vuelva).
- La API y el vigilante leen el CSV al cargar el catálogo (con `FUENTE_CATALOGO=bd` o `csv`). Después de cambiarlo:
  `uv run python scripts/sembrar_puc.py --sincronizar` (si la cuenta nueva también se agregó a `cuentas_ventas.csv`,
  la siembra y valida los roles contra la base) y reiniciar la API y el vigilante. En Docker, `docker compose up -d`
  hace las dos cosas.

### Diagnóstico de cobertura: `scripts/diagnostico_facturas.py`
Dice qué impide que cada factura de una carpeta termine con un asiento propuesto, **sin escribir en la base**:

```bash
uv run python scripts/diagnostico_facturas.py datos_reales/
uv run python scripts/diagnostico_facturas.py tests/fixtures facturas
```

Pasa cada XML (también los de un `.zip`) por la clasificación con las reglas (sin LLM) y por el armado del asiento.
A las líneas sin regla les asigna una cuenta **provisional**, marcada así en el reporte (4135 si la descripción
parece un bien; 4145 si parece transporte o comunicaciones; 4170 si parece otro servicio, una suscripción o
entretenimiento), para ver los bloqueos del asiento que quedan detrás de «ninguna regla coincide». Imprime el número,
el emisor, el estado, los motivos y las partidas de cada factura, y al final los motivos agrupados por tipo, con su
conteo, y las descripciones sin regla. No imprime datos del adquirente.

## Clasificación inteligente (RF03)
1. **Reglas primero.** Una línea con una sola regla ganadora queda `CLASIFICADA` con confianza 1. Una línea `AMBIGUA` (empate entre cuentas) queda para el contador.
2. **Base de conocimiento (RAG) para las líneas `SIN_REGLA`.** Sus descripciones se vectorizan en un lote y, con pgvector, se recuperan las `RAG_K` cuentas de ingreso (clase 4, naturaleza CRÉDITO) más parecidas.
3. **Una sola llamada al LLM por factura**, con todas sus líneas sin regla y, para cada una, sus cuentas recuperadas con su texto. El LLM solo puede elegir entre esas: una cuenta fuera de las recuperadas se descarta.
4. **Validación del contador.** Con `LLM_APROBACION_AUTOMATICA=false` (por defecto), la línea queda `CLASIFICADA_LLM` con la cuenta sugerida, pero la factura va a `EN_ALERTA` con el motivo "Línea N: sugerencia del agente pendiente de validación del contador (cuenta C para «…»)". El asiento propuesto, la sugerencia y la evidencia quedan listos para que el contador apruebe o corrija. Solo con `true` se aplica la compuerta de similitud: si la similitud de la cuenta elegida es menor que `SIMILITUD_MINIMA`, la línea no se clasifica; si no, la línea puede aprobarse sola. La similitud se calcula y se guarda en la evidencia en los dos casos. Ver *Política de validación*.
5. **Confianza.** La de una línea decidida por el LLM es `min(confianza que reporta Groq, TOPE_CONFIANZA_LLM)`: nunca 1, como una regla única. La de la factura, según `METODO_CONFIANZA`: `lineas` (por defecto) es el promedio de sus líneas, que con solo reglas es la proporción de líneas clasificadas, el método original; `valor` pondera cada línea por su valor (**pendiente de confirmar**). Por debajo de `UMBRAL_CONFIANZA` la factura queda en alerta.
6. **Si fallan los embeddings o el LLM**, la línea queda en alerta con el motivo ("No se pudo consultar el LLM: …", "No se pudo consultar la base de conocimiento del PUC: …"). La clasificación nunca falla por eso.

### Cola del LLM
Groq limita los tokens por minuto (el plan gratuito, 8.000), así que una tanda de facturas no puede consultarse de una vez. Para que **todas** reciban la sugerencia del LLM aunque tarden más, las que lo necesitan pasan por una cola guardada en la base:

1. **Recepción** (API o carpeta, el mismo `guardar_documento`). Las reglas se aplican de inmediato. Si ninguna línea queda `SIN_REGLA`, el flujo es el de siempre. Si alguna la necesita, la transacción se guarda en **`EN_COLA_LLM`** con el documento original, el detalle de las reglas y el evento `RECIBIDA`, y entra a la tabla `cola_llm` en orden de llegada (columna `orden`), todo en una sola transacción de la base. **No hay notificación** mientras está en la cola. `POST /facturas/clasificar` responde enseguida con `estado: EN_COLA_LLM` y el `id`. Con `guardar=false` (vista previa) la consulta sigue siendo síncrona. En la cola, la transacción no se aprueba, corrige ni rechaza (409).
2. **Trabajador.** Un hilo en la **API** y otro en el **vigilante** (`scripts/recibir_facturas.py`). **Basta que uno de los dos procesos esté corriendo para que la cola avance**; se recomienda dejar siempre el vigilante, que ya es el proceso permanente de la recepción y del cierre. Si corren los dos, en cada vuelta `pg_try_advisory_xact_lock` deja trabajar a uno solo (nunca dos llamadas a Groq en paralelo) y `SELECT … FOR UPDATE SKIP LOCKED` sobre la cabeza de la cola impide que dos procesen la misma factura (`src/agente/infrastructure/db/cola_llm.py`). Groq se consulta dentro de esa transacción (como mucho `GROQ_TIMEOUT`), y el resultado, el evento `CLASIFICADA`, las notificaciones y el borrado de la fila quedan en el mismo COMMIT. Si el proceso se reinicia, la cola sigue donde iba.
3. **Esperas**, decididas por la cola (el SDK de Groq no reintenta: `max_retries=0`). Con **429**, espera lo que indica Groq (cabecera `retry-after` o el "try again in…" del mensaje); si no lo indica, una espera creciente (2, 4, 8… s, hasta 60). Las fallas transitorias (red, tiempo agotado, 5xx) usan la espera creciente. La cola es estricta: mientras la cabeza espera, todas esperan, porque el límite es de la cuenta.
4. **Configuración inválida: clave (401) o modelo inexistente (404 `model_not_found`).** No se reintenta como un fallo: la cola completa queda **en pausa**, se crea **de inmediato** la notificación técnica `LLM_NO_DISPONIBLE` para el ADMIN (una sola mientras dure; la del modelo dice cuál está configurado en `GROQ_MODELO`) y se vuelve a probar cada 60 s releyendo el `.env`, así que una clave o un modelo arreglados se toman sin reiniciar. Estos intentos no cuentan para `COLA_LLM_MAX_INTENTOS`. Si se arregla (Groq responde, aunque sea con un 429), la pausa termina, la cola continúa, todas las facturas reciben su sugerencia, la pausa no les gastó nada de su límite desde el primer intento (a la que ya lo había empezado se le corre lo que duró la pausa) y la notificación queda atendida sola. Otro 404 (no de modelo) es una falla transitoria.
5. **Límites por factura.** `COLA_LLM_MAX_MINUTOS` (30) depende de la clase de espera. **Esperar el turno** (la cola avanza, o Groq pide esperar con un 429) **no gasta el límite**: se cuenta desde el primer intento de esa factura (`cola_llm.primer_intento_en`). Así, en una carga grande (con el plan gratuito, unas 11 facturas por minuto: 400 facturas tardan unos 36 minutos), las últimas no salen sin sugerencia solo por esperar. **Una pausa por configuración sí lo gasta, para todas las facturas en cola a la vez**: el límite de cada una se cuenta desde el momento más reciente entre el inicio de la pausa y su llegada a la cola (`cola_llm.pausa_desde`), y en cada vuelta el trabajador lo revisa para toda la cola, no solo para la cabeza. Las que estaban en cola al empezar la pausa salen **juntas** a los 30 minutos; una que llega a los 20 minutos de pausa sale 30 minutos después de su llegada. Ninguna espera más de `COLA_LLM_MAX_MINUTOS` por una falla de configuración. Al vencer, o al acumular `COLA_LLM_MAX_INTENTOS` (10) fallos por 429 o fallas transitorias, la factura sale de la cola **en alerta sin sugerencia**, con el motivo ("…la cola estuvo en pausa 30 minutos por la configuración de Groq…", "…tras N intentos fallidos…" o "…en 30 minutos desde su primer intento en la cola"), Para el ADMIN, una sola notificación por causa: las que salen por la pausa no crean una cada una, sino que actualizan la `LLM_NO_DISPONIBLE` de la pausa con el número de facturas que salieron sin sugerencia ("Hasta ahora 10 facturas salieron de la cola sin sugerencia por esta pausa"); la que sale por sus propios límites (tiempo desde su primer intento o intentos) crea la suya. El contador y el auxiliar sí reciben una `TRANSACCION_EN_ALERTA` por factura.
6. **Al salir de la cola** sigue el flujo normal: con `LLM_APROBACION_AUTOMATICA=false` queda `EN_ALERTA` con la sugerencia y la evidencia, y **recién entonces** se notifica al contador y al auxiliar.
7. **Jornada y cierre.** Una transacción `EN_COLA_LLM` bloquea la consolidación igual que una alerta, con el mensaje "N facturas en clasificación" (409 con `en_clasificacion`); no se notifica al contador, porque no tiene nada que resolver. `GET /reportes/jornada` muestra `en_clasificacion`. El cierre programado espera a que la cola de esa jornada se vacíe y entonces hace su **único** intento: no es un reintento, es esperar a que termine la clasificación. **Con cargas grandes el cierre espera más, pero siempre termina**: mientras Groq responde, la cola avanza y cada factura sale como mucho `COLA_LLM_MAX_MINUTOS` después de su primer intento; con una clave o un modelo inválidos, todas salen como mucho `COLA_LLM_MAX_MINUTOS` después del inicio de la pausa (o de su llegada).
8. **Tiempos.** `duracion_cola_ms` es la espera en la cola, hasta el intento que la clasificó; `duracion_clasificacion_ms` es solo el procesamiento de ese intento (leer, reglas, embeddings y LLM), y a ese tiempo se aplica el **WARNING** de 3 s. **Con cargas grandes, el tiempo total de una factura incluye la espera en la cola, que depende del plan de Groq: el plan gratuito no sostiene cientos de facturas diarias sin espera** (ver la medición de 30 facturas juntas).

**Evidencia (RF05 paso 4, RF08).** Cada línea que pasó por la base de conocimiento guarda en `detalle_lineas[].evidencia` los fragmentos consultados con su similitud, la cuenta elegida, la confianza y la justificación del LLM, la confianza de la línea y los modelos usados. Se ve en `GET /transacciones/{id}`, queda en el evento `CLASIFICADA` y, resumida, en la notificación de la transacción en alerta (`datos.evidencia` y "Sugerencia del agente: …" en el mensaje).

**Tiempo (menos de 3 s, p. 32 del manual).** Es el tiempo de **procesamiento**, sin la espera en la cola del LLM. Se mide desde que el documento está leído, antes de interpretar el XML o el PDF, hasta la clasificación propuesta, y aparte el tiempo del LLM y el de los embeddings (vectorizar y buscar). Queda en `duracion_clasificacion_ms`, `duracion_llm_ms` y `duracion_embeddings_ms` de la transacción y en el evento `CLASIFICADA`; si supera 3 s queda un **WARNING** en el log `agente.clasificacion`. **Fuera de la medición:** la espera hasta que termina la copia en la carpeta de entrada (`RECEPCION_ESPERA_ESTABILIDAD`), la subida HTTP y el guardado en la base. El modelo de embeddings se carga una vez por proceso y se precalienta al arrancar la API y el vigilante (unos 3,6 s), para que la primera factura no pague la carga.

**Base de conocimiento.** Un fragmento por cuenta del catálogo (`fragmento_puc`), con el código, el nombre oficial, la descripción y la dinámica oficiales del Decreto 2650 (`data/puc/descripciones_puc.csv`), el nombre en el catálogo y las descripciones y palabras clave de sus reglas activas. Nada se redacta. **Solo si el texto del decreto corresponde a la cuenta del catálogo del experto**; si no, el fragmento y lo que recibe el LLM llevan solo `Cuenta X: <nombre del catálogo>` y sus reglas (ver *Catálogo del experto contable y Decreto 2650*). De la dinámica se excluyen los ítems sobre ajustes por inflación, porque el artículo 7 del Decreto 1536 de 2007 los derogó (nota de vigencia del CSV); el CSV conserva el texto completo y solo cambia lo que se indexa. Su vector (384 dimensiones, fastembed con ONNX, sin PyTorch) se recalcula cuando cambia el texto, las reglas o el modelo: con `scripts/indexar_puc.py`, al sembrar y cada minuto en `scripts/recibir_facturas.py`.

**Texto oficial del Decreto 2650 de 1993.** `uv run python scripts/extraer_puc_oficial.py` descarga la página del [gestor normativo de la CREG](https://gestornormativo.creg.gov.co/gestor/entorno/docs/decreto_2650_1993.htm) y sus notas de vigencia, guarda una copia en `data/puc/fuente_oficial/` (fuera de git; `--sin-internet` la reutiliza) y extrae, palabra por palabra, el nombre oficial, la descripción y la dinámica de las cuentas de `cuentas_ventas.csv` más 2408 y 1355. La página declara UTF-8 pero viene en Windows-1252 con entidades HTML. Una subcuenta usa la descripción de su cuenta de 4 dígitos (`descripcion_de_la_cuenta`, con su nombre oficial en `nombre_de_la_cuenta`). Los ítems de la dinámica que ocupan las dos columnas de la tabla no se pueden asignar con certeza a débitos o créditos: quedan en `dinamica_sin_columna`. Las notas de vigencia y las modificaciones por decretos posteriores (Decreto 2894 de 1994, Decreto 2116 de 1996, Decreto 95 de 1997, Decreto 1536 de 2007, que derogó los ajustes por inflación) quedan en `notas_vigencia`.

**Política de validación: `LLM_APROBACION_AUTOMATICA=false`.** Toda línea decidida por el LLM va al contador. La razón es la calibración de abajo: con el catálogo actual la similitud no discrimina, porque la de la cuenta correcta (mediana 0,20) y la de la mejor cuenta equivocada (mediana 0,21) se superponen, así que una compuerta en `SIMILITUD_MINIMA` filtraría casi al azar. La aprobación automática de una línea del LLM se habilita solo después de medir con facturas reales que sus sugerencias coinciden con el contador en al menos el **80 %**, que es la prueba de aceptación de la Fase 8. Entonces hay que recalibrar `SIMILITUD_MINIMA` con esas mismas facturas.

**Calibración (`scripts/medir_clasificacion.py`, 28 de noviembre de 2026). Es provisional.**
- **Facturas usadas:** las 3 XML de prueba (`facturas/factura_comercio_contado.xml` y las de `tests/fixtures/`, todas clasificadas por regla) y 11 facturas **sintéticas** generadas desde `facturas/factura_comercio_contado.xml`, con descripciones que ninguna regla reconoce y una cuenta esperada que es un criterio provisional (por ejemplo, "Servicio de grúa para vehículos varados" → 4145, "Corte de cabello y manicure" → 4170). La lista está en el script. **Las 11 líneas se escribieron para la prueba y son una muestra pequeña: verifican que el flujo funciona, no estiman la precisión.** La precisión se mide en la Fase 8, con facturas reales y la coincidencia con el contador.
- **Modelos:** embeddings `paraphrase-multilingual-MiniLM-L12-v2` y LLM `openai/gpt-oss-20b` en Groq (plan gratuito), con `RAG_K=10` y la dinámica sin los ajustes por inflación. Al LLM se le envía, de cada cuenta recuperada, solo el código, el nombre oficial y la descripción; la dinámica sigue en la evidencia. **Tokens del mensaje** (los que reporta Groq, las mismas 11 líneas): 1.427 en promedio con el fragmento completo y 867 con el texto reducido, un 39 % menos, con los mismos 10 aciertos.
- **Resultados por línea sintética** (similitud coseno; posición de la cuenta esperada entre las 10 recuperadas):

  | Descripción | Esperada | Similitud de la esperada (posición) | Mejor equivocada (cuenta) | Groq eligió |
  |---|---|---|---|---|
  | Servicio de grúa para vehículos varados | 4145 | 0,50 (1.ª) | 0,37 (4170) | 4145 |
  | Encomienda nacional de paquetes | 4145 | 0,34 (7.ª) | 0,45 (4170) | 4145 |
  | Venta de electrodomésticos y muebles para el hogar | 4135 | 0,15 (3.ª) | 0,20 (4170) | 4135 |
  | Venta de cemento y varillas de construcción | 4135 | 0,13 (7.ª) | 0,21 (4155) | 4135 |
  | Venta de calzado deportivo | 4135 | 0,19 (2.ª) | 0,21 (449002) | 4135 |
  | Cena de gala para cien invitados | 4140 | 0,20 (3.ª) | 0,24 (4490) | 4140 |
  | Desayuno buffet para huéspedes del hotel | 4140 | 0,39 (1.ª) | 0,13 (4215) | 4140 |
  | Arrendamiento de bodega por un mes | 4155 | 0,20 (5.ª) | 0,26 (4490) | **4490** (similitud 0,26)¹ |
  | Asistencia técnica en contabilidad tributaria | 4155 | 0,44 (5.ª) | 0,61 (421505) | 4155 |
  | Corte de cabello y manicure | 4170 | 0,07 (5.ª) | 0,17 (4490) | 4170 |
  | Lavado de alfombras y cortinas | 4170 | 0,21 (2.ª) | 0,21 (4135) | 4170 |

  ¹ 4490 "Arriendos" existía en la base local de desarrollo (de una versión anterior del CSV), como 241004. Desde la Fase 6B, `--sincronizar` las desactiva y ya no se recuperan. Para arrendamientos el contador debe decidir entre 4155 y 449002.

  La cuenta esperada quedó primera por similitud en 2 de 11 líneas y entre las 10 recuperadas en las 11. Similitud de la esperada: mediana 0,20 (de 0,07 a 0,50); de la mejor equivocada: mediana 0,21 (hasta 0,61). **Groq acertó 10 de 11**, casi siempre con la cuenta esperada lejos del primer puesto por similitud: quien discrimina es el LLM, no la similitud.
- **Con `SIMILITUD_MINIMA = 0,45`** (el valor que quedaría si se habilita la aprobación automática), solo 1 de los 10 aciertos de Groq pasaría la compuerta; el error (0,26) quedaría bloqueado.
- **Tiempos con Groq real, una factura a la vez** (`--pausa 20`, para no tocar el límite de tokens por minuto, con el fragmento completo): total de 0,90 s en promedio y 2,23 s como máximo en las 14 facturas; el LLM, 1,11 s en promedio y 2,18 s como máximo; los embeddings, de 7 a 54 ms; las facturas por regla, de 0 a 41 ms. Ninguna pasó de 3 s. La carga del modelo de embeddings, una vez por proceso, tomó de 2,4 a 3,6 s.
- **30 facturas juntas en la cola** (`--cola 30`, sobre una base temporal; las 11 descripciones sintéticas en ciclo, con el texto reducido):

  | | `openai/gpt-oss-20b` | `openai/gpt-oss-120b` |
  |---|---|---|
  | Cola vacía en | **164 s** | 188 s |
  | Respuestas 429 (cada una, una espera de la cola) | **21** | 23 |
  | Procesamiento por factura, promedio / máximo | **1,03 s / 1,52 s** | 1,37 s / 2,05 s |
  | LLM por llamada, promedio / máximo | **1,01 s / 1,51 s** | 1,35 s / 2,00 s |
  | Tiempo en cola, promedio / máximo | 62 s / 163 s | 76 s / 187 s |
  | Aciertos en las 30 facturas | **27** | 23 (7 sin cuenta propuesta) |
  | Aciertos en las 11 líneas (primera aparición) | **10** | 8 |

  Las 30 recibieron su clasificación; ninguna salió sin sugerencia por los límites, y ningún procesamiento pasó de 3 s. Lo que crece con la carga es la espera en la cola: con el plan gratuito, unas 11 facturas con LLM por minuto con el texto reducido.
- **`llama-3.3-70b-versatile`** (el valor por defecto anterior del código) **no se pudo medir**: Groq responde 404 `model_not_found` (la cuenta no tiene acceso o el modelo ya no se ofrece; no aparece en la lista de modelos de la cuenta). En esa simulación, antes de tratar el 404 como configuración inválida, las 30 facturas esperaron los 30 minutos y salieron sin sugerencia; ahora la cola se pausa y avisa al ADMIN de inmediato.
- **Modelo predeterminado: `openai/gpt-oss-20b`** (el mismo en `src/agente/config.py` y en `.env.example`). Entre los dos que se pudieron medir, es el más rápido, el que recibió menos 429 y el que más acertó. Con 11 líneas sintéticas la diferencia de aciertos no basta para comparar la precisión; la decisión se apoya en el tiempo y en los 429, y se revisa en la Fase 8 con facturas reales. El cambio a este modelo vino del commit `748232e` (17 de noviembre de 2026), que lo puso en `.env.example` sin cambiar el valor por defecto del código; ahora coinciden.
- **`RAG_K = 10`:** con 5, la cuenta correcta no llegó al LLM en 2 de 11 líneas. Con 10 se envían todas las cuentas de ingreso del catálogo actual (9 en el CSV; 10 en la base local, que además tiene 4490); hay que bajarlo cuando el catálogo crezca.
- **Hay que recalibrar** con facturas reales y cuentas esperadas validadas por el contador, y medir la coincidencia del LLM con el contador antes de habilitar `LLM_APROBACION_AUTOMATICA`.

## Asiento de la venta (CU-06, Fase 6B)

El agente arma el asiento con las cuentas del **catálogo del experto contable** (`data/puc/cuentas_ventas.csv`), según sus nombres. El manual pide el asiento por tipo de venta ("contado, crédito, con IVA, con descuento, etc.", CU-06, Tabla 6) y que quede balanceado (Tabla 8: "Ningún desbalance permitido"), pero no detalla descuentos, tarifas, INC, retenciones ni redondeo: esas reglas son las aprobadas con el equipo y están marcadas como decisiones del contador.

**Cuadre de la factura.** Antes de armar el asiento se comprueba, con los valores tal como los informa la factura (sin recalcular impuestos ni redondear), que:

- las líneas sumen el subtotal (`LineExtensionAmount`);
- los tributos de las líneas sumen los de la factura, por código;
- subtotal + impuestos − descuentos al pie + cargos al pie − anticipos + redondeo = total a pagar (`PayableAmount`).

Si algo no cuadra, la factura va a `EN_ALERTA` **sin asiento**, con la diferencia exacta en el motivo. Nunca se ajusta en silencio. Las retenciones (`WithholdingTaxTotal`) son informativas: no restan del `PayableAmount`.

| Caso | Asiento | Por qué |
|---|---|---|
| Base | Débito: caja (`1105`), bancos (`1110`) o clientes (`1306` bienes, `1308` servicios) por el total a pagar. Crédito: el ingreso de cada línea en su cuenta | Como antes de la Fase 6B |
| Descuento comercial en una línea de **bienes** | Ingreso **bruto** (valor de la línea + descuento) y débito a **4175** por el descuento | 4175 es la cuenta del experto para "Devoluciones, rebajas y descuentos en venta de bienes": el ingreso bruto y el descuento quedan visibles |
| Descuento en una línea de **servicios** | Ingreso **bruto** y débito a la cuenta del rol `descuentos_ventas_servicios` (**417510**). Si el rol no tiene cuenta: ingreso **neto** | 417510 "Devoluciones, rebajas y descuentos en venta de servicios", como 4175 para bienes |
| Descuento comercial **al pie** | Solo bienes: débito a 4175. Solo servicios: débito a 417510. Bienes y servicios: se reparte entre 4175 y 417510 en proporción al ingreso de cada tipo, redondeado a la precisión del descuento; el último tramo (servicios) absorbe el redondeo, así que el total es exacto. Con servicios y sin cuenta para el rol: `EN_ALERTA` sin asiento | Ídem |
| Descuento **repetido al pie** | Si la factura trae descuento al pie y el valor de cada línea con IVA menos su descuento coincide con la base de su IVA (tolerancia de 1 peso) y la suma de los descuentos de línea es igual al descuento al pie, el emisor informó el valor **antes** del descuento y repitió el descuento al pie: el ingreso va bruto, el descuento se cuenta **una sola vez** y el asiento lleva un aviso (`EN_ALERTA` con el asiento propuesto). Una línea sin IVA no es evidencia ni a favor ni en contra. Si los valores no coinciden con ninguna de las dos lecturas (o no hay cómo distinguirlas): `EN_ALERTA` sin asiento | Lo hacen algunos emisores (almacenes de cadena). Contarlo dos veces inflaría el ingreso y el descuento |
| Descuento **condicionado** (pronto pago, volumen) | `EN_ALERTA` con el asiento propuesto | Nace cuando se cumple la condición (530530, 530535), no en la factura. Se reconoce por el motivo (`AllowanceChargeReason`) |
| IVA | Crédito a **24100501** (venta de bienes) o **24100502** (venta de servicios) según la cuenta de ingreso de la línea (4120 y 4135 son bienes; el resto, servicios), **una partida por tarifa** (19 %, 5 %…). Las líneas exentas (0 %) o excluidas (sin IVA) no generan partida; su tarifa queda en el detalle de la línea | Subcuentas del experto en lugar de 241005 |
| IVA sin detalle por línea | Si todas las líneas son del mismo tipo, el IVA de la factura va a esa subcuenta. Si hay bienes y servicios: `EN_ALERTA` sin asiento | No se puede separar |
| INC | Crédito a la cuenta del rol `inc` (**241010**, en `roles_cuentas.csv`) | 241010 "Impuesto nacional al consumo" se agregó al catálogo: el Decreto 2650 (1993) es anterior al INC |
| Otro tributo (IBUA `34`, ICUI `35`, …) | Crédito a la cuenta del rol `tributo_<código>`. Mientras el rol no tenga cuenta: `EN_ALERTA` sin asiento, con la línea que hay que agregar en `roles_cuentas.csv` | Decisión del contador |
| Retenciones informadas | Débito a **170502** (retención en la fuente), **171004** (IVA retenido) y **171010** (ICA retenido); el cobro, por el total menos las retenciones. En contado, siempre; a crédito, según `RETENCIONES_EN_CREDITO` | En contado el dinero llega neto |
| Cargo al pie, anticipo (`PrepaidAmount`) o redondeo (`PayableRoundingAmount`) | Cargo: crédito a la cuenta del rol `cargos_pie`. Anticipo: débito a la del rol `anticipos_clientes` (el cliente ya lo pagó). Redondeo: a la del rol `redondeo`, al crédito si suma al total y al débito si resta. Mientras el rol no tenga cuenta: `EN_ALERTA` sin asiento, con la línea que hay que agregar | Decisión del contador |
| Otra retención | `EN_ALERTA` sin asiento, con el motivo | El catálogo no tiene cuenta |
| Devoluciones (notas crédito) | **Fuera de este flujo**: una nota crédito es un `CreditNote`, que no se recibe | Para una fase posterior (4175, 24100507, 24100508) |

**Códigos de la DIAN por confirmar** con la tabla de tributos del anexo técnico vigente (el manual cita la Resolución 000227 de 2025): tributos `01` IVA, `03` ICA, `04` INC; retenciones `05` ReteIVA, `06` ReteRenta, `07` ReteICA. Están en `src/agente/domain/factura.py` (`CODIGO_*`). La regla de cuadre del `PayableAmount` también está por confirmar con el anexo.

**Facturas de prueba** (sintéticas, en `tests/fixtures/fase6b/`, con la estructura de `factura_comercio_contado.xml`):

| Factura | Caso | Asiento (D = débito, C = crédito) | Estado |
|---|---|---|---|
| `a_descuento_linea.xml` | Descuento por línea, bienes, contado en efectivo | D 1105 107.100; D 4175 10.000; C 4135 100.000; C 24100501 17.100 | Aprobada |
| `b_descuento_pie.xml` | Descuento al pie, bienes, crédito | D 1306 233.000; D 4175 5.000; C 4135 200.000; C 24100501 38.000 | Aprobada |
| `c_iva_tarifas.xml` | IVA 19 % y 5 % y una línea exenta, transferencia | D 1110 379.000; C 4135 350.000; C 24100501 19.000 (19 %); C 24100501 10.000 (5 %) | Aprobada |
| `d_servicios_iva.xml` | Servicios con IVA, crédito | D 1308 595.000; C 4145 500.000; C 24100502 95.000 | Aprobada |
| `e_inc.xml` | INC 8 % en un restaurante, efectivo | D 1105 108.000; C 4140 100.000; C 241010 8.000 | Aprobada |
| `f_retenciones_contado.xml` | Retenciones de renta, IVA e ICA, contado | D 1110 1.111.840; D 170502 40.000; D 171004 28.500; D 171010 9.660; C 4155 1.000.000; C 24100502 190.000 | Aprobada |
| `g_retenciones_credito.xml` | Las mismas retenciones, crédito | `al_recaudo`: D 1308 1.190.000; C 4155 1.000.000; C 24100502 190.000. `registrar`: como F, con 1308 por 1.111.840 | Aprobada |
| `h_redondeo.xml` | Redondeo de 4 pesos, efectivo | Sin asiento: el rol `redondeo` no tiene cuenta | En alerta |

**Decisiones del contador:**

1. **Descuento comercial:** 4175 (bienes) y 417510 (servicios) con el ingreso bruto (implementado) o ingreso neto.
2. **Cuenta para el INC:** 241010 "Impuesto nacional al consumo" (CREDITO), agregada a `cuentas_ventas.csv` y asignada al rol `inc`.
3. **Retenciones a crédito:** al recaudo (`RETENCIONES_EN_CREDITO=al_recaudo`, por defecto) o al facturar (`registrar`).
4. **Cuentas para el IBUA (`tributo_34`), el ICUI (`tributo_35`), otros tributos, el redondeo, los cargos al pie y los anticipos** (roles sin cuenta en `roles_cuentas.csv`). Hoy van a alerta con la línea que hay que agregar.
5. **111005 "Cuenta corriente":** si conserva el texto del decreto (hoy no, porque su nombre oficial es MONEDA NACIONAL).

## Recepción automática de facturas (RF01)
El sistema de facturación deja las facturas validadas por la DIAN en `DIRECTORIO_ENTRADA`; el agente las detecta y las procesa sin intervención humana.

**Qué carpeta se vigila.** El auxiliar la elige en la interfaz web (*Cargar facturas*, con un explorador de carpetas) o con `PUT /recepcion/carpeta`, siempre dentro de `RAIZ_CARPETAS_VIGILADAS` y nunca la de recibidos o no recibidos. Se guarda en la base (tabla `carpeta_vigilada`, con quién la eligió y cuándo) **relativa a `RAIZ_CARPETAS_VIGILADAS`** (vacía si es la raíz misma): cada proceso la ubica con su propia raíz, así que la misma base sirve en la instalación con Docker (raíz `/facturas`) y en el modo de desarrollo (una carpeta de Windows). `GET /recepcion/carpeta` devuelve `ruta` (absoluta, como la ve el servidor) y `relativa` (lo que se guarda). El vigilante la vuelve a leer en cada revisión: cambia de carpeta en unos segundos, sin reiniciarse, y recibe lo que ya estaba en la nueva. Los archivos procesados siguen yendo a `DIRECTORIO_RECIBIDOS` y `DIRECTORIO_NO_RECIBIDOS`. Sin ninguna elegida se vigila `DIRECTORIO_ENTRADA`. Si la guardada deja de estar permitida (por ejemplo, porque cambió la raíz), el vigilante deja un ERROR y vuelve a `DIRECTORIO_ENTRADA`; si la base no responde, sigue con la que tenía. Las guardadas antes de la migración 0016 eran absolutas: la 0016 convierte a relativas las que quedan dentro de la raíz del entorno donde corre, y una absoluta que quede fuera de la raíz de un proceso (o que sea de otro sistema, como `C:/...` dentro del contenedor) se ignora con el mismo ERROR hasta que se elija otra carpeta.

```bash
uv run python scripts/recibir_facturas.py            # vigila la carpeta hasta Ctrl+C
uv run python scripts/recibir_facturas.py --una-vez  # procesa lo que ya esté en la carpeta, vacía la cola del LLM y termina
uv run python scripts/recibir_facturas.py --sin-nlp  # clasifica solo con reglas (sin consultar a Groq)
```

Por cada archivo `.xml` o `.pdf` nuevo en el primer nivel de la carpeta:
1. **Espera a que termine la copia**: el tamaño y la fecha del archivo deben dejar de cambiar (`RECEPCION_ESPERA_ESTABILIDAD`).
2. **Valida** que sea un documento completo y legible:
   - XML bien formado, con raíz `Invoice` (o `AttachedDocument` con el `Invoice` embebido) y con `cbc:ID`, `cbc:IssueDate` y al menos una `cac:InvoiceLine`;
   - PDF que empiece con `%PDF-`, termine con `%%EOF` y se pueda abrir;
   - en ambos casos, que no esté vacío ni supere `TAMANO_MAXIMO_DOCUMENTO_MB`.
3. **Lo procesa con el mismo flujo de la carga por la API**: clasificación híbrida y persistencia, con el documento original, sus eventos `RECIBIDA` (canal `carpeta`, **sin usuario**) y `CLASIFICADA`, y el rechazo de duplicados por número, CUFE o SHA-256.
4. **Lo mueve** a `recibidos/` o, si falla, a `no_recibidos/` junto con `<archivo>.motivo.json` (fecha, motivo, tipo de error e intentos; en un duplicado, además, `id_transaccion_existente`: la transacción original). Cada fallo deja además un registro de nivel **ERROR** en el log y una **notificación** (ver *Notificaciones*): técnica para el ADMIN o, si es una factura duplicada, contable para el auxiliar. Nunca sobrescribe: si el nombre ya existe, agrega la fecha y la hora.

**Reintentos:** solo ante una causa temporal, es decir, un archivo que aún se copia, está vacío o está bloqueado, o una base de datos que no responde. Se hacen `RECEPCION_REINTENTOS` intentos más, con espera creciente (1, 2, 4… s); agotados, el archivo va a `no_recibidos/`. Un documento inválido, duplicado o demasiado grande va directo a `no_recibidos/`.

**SHA-256 ya registrado:** si en `recibidos/` ya hay un archivo con ese mismo SHA-256, la factura ya se recibió y esta es otra copia: es un duplicado y va a `no_recibidos/` con su `.motivo.json` y un **ERROR** (copiar dos veces el mismo archivo deja uno en cada carpeta). Si no lo hay y la transacción entró por el canal `carpeta` con el mismo nombre de archivo, es una factura que quedó registrada pero no se alcanzó a mover (p. ej. el proceso se detuvo entre el registro y el movimiento): va a `recibidos/` con un **WARNING** y sin crear otra transacción. Cualquier otro SHA-256 repetido (p. ej. registrado por la API) es un duplicado.

**Interrupciones:** cada pocos segundos el vigilante comprueba que la carpeta exista y sea accesible. Si no lo es, deja un ERROR y una notificación técnica para el ADMIN, que queda atendida sola cuando la carpeta vuelve; la recepción se reanuda. Al arrancar o al reanudar procesa los archivos que llegaron mientras tanto, del más antiguo al más reciente.

Una factura recibida en **PDF siempre queda `EN_ALERTA`**, en los dos canales (API y carpeta): un PDF no puede validarse contra el anexo técnico de la DIAN, así que nunca se aprueba automáticamente.

**Decisión pendiente con el contador:** exigir el CUFE (`cbc:UUID`) en la validación. Hoy no se exige porque las facturas de prueba no lo traen.

## Usuarios y acceso

### Crear el primer usuario
El primer usuario se crea por consola; la contraseña se pide dos veces, sin mostrarla en pantalla (al menos 8 caracteres). Cree un **ADMIN**, que luego crea a los demás con `POST /usuarios`:
```bash
uv run python scripts/crear_usuario.py admin --nombre-completo "Administradora del sistema" --rol ADMIN
```
Las contraseñas se guardan con Argon2id; el hash nunca sale en las respuestas de la API. El sistema no permite quedarse sin ningún ADMIN activo.

### Obtener el token
```bash
uv run uvicorn agente.api.main:app --reload

curl -X POST http://127.0.0.1:8000/auth/token -d "username=admin" -d "password=<contraseña>"
# → {"access_token": "eyJ...", "token_type": "bearer", "expires_in": 3600}

curl http://127.0.0.1:8000/usuarios -H "Authorization: Bearer eyJ..."
```
En http://127.0.0.1:8000/docs el botón **Authorize** pide usuario y contraseña y envía el token en cada llamada.

Todas las rutas exigen el token, excepto `GET /salud` y `POST /auth/token`. **`GET /salud` es una excepción a propósito**: la usa el healthcheck del contenedor de la API (ver *Instalación con Docker*), que no tiene sesión; responde solo `{"estado": "ok"}` si la base responde a `SELECT 1`, o **503** con `{"estado": "no disponible"}`, sin detalles del error. Sin token, con un token vencido o inválido, o de un usuario inactivo → **401**. Con un rol sin permiso → **403**. El rol se lee de la base en cada petición: desactivar un usuario o cambiarle el rol tiene efecto inmediato.

### Permisos por rol
Qué puede hacer cada rol está en un solo lugar, compartido por la API y la interfaz web: [src/agente/application/permisos.py](src/agente/application/permisos.py). Qué permiso exige cada ruta: [src/agente/interfaces/api/permisos.py](src/agente/interfaces/api/permisos.py) y, para las pantallas, [src/agente/interfaces/web/permisos.py](src/agente/interfaces/web/permisos.py).

| Acción | CONTADOR | AUXILIAR | ADMIN |
|---|:---:|:---:|:---:|
| Cargar facturas (`POST /facturas/clasificar`, `POST /carpeta/procesar`) y elegir la carpeta vigilada (`PUT /recepcion/carpeta`) | | ✓ | |
| Consultar transacciones, eventos, documentos, cuentas y reglas (todos los `GET` de esas rutas) | ✓ | ✓ | |
| Aprobar, corregir y rechazar transacciones | ✓ | | |
| Crear cuentas; crear, editar, activar y desactivar reglas | ✓ | | |
| Consolidar reportes parciales y de cierre (`POST /reportes/consolidar`) | ✓ | ✓ | |
| Consultar reportes, la jornada y el horario, y descargar el XML exportado (todos los `GET /reportes...`) | ✓ | ✓ | |
| Exportar (autorizar) y anular reportes | ✓ | | |
| Cambiar el horario de la jornada (`PUT /reportes/horario`) | ✓ | | |
| Usuarios: `GET`, `POST` y `PUT /usuarios` (crear, desactivar, cambiar rol y correo) | | | ✓ |
| Notificaciones: ver, contar y marcar como leídas **las propias** (`/notificaciones...`) | ✓ | ✓ | ✓ |
| Atender a mano **las propias** que no se resuelven solas (`POST /notificaciones/{id}/atender`) | ✓ | ✓ | ✓ |
| Comprobar que la API y la base responden (`GET /salud`). **Excepción: sin sesión**, para el healthcheck del contenedor; no devuelve datos | Sin token | Sin token | Sin token |

## Interfaz web
La misma aplicación sirve la interfaz web en **http://127.0.0.1:8000/web/** con el comando de siempre (`uv run uvicorn agente.api.main:app --reload`); `/` lleva allí. Se entra con el mismo usuario y contraseña de la API y cada rol ve sus pantallas. Usa los mismos casos de uso que la API, con las mismas reglas y los mismos permisos; las pantallas solo presentan.

| Pantalla | CONTADOR | AUXILIAR | ADMIN |
|---|:---:|:---:|:---:|
| **Alertas**: las transacciones en alerta con fecha, valor, adquirente y motivo; se actualiza sola. En la barra lateral, junto a *Alertas*, cuántas hay (`GET /web/alertas/cantidad`, solo el contador; se actualiza cada `WEB_ACTUALIZACION_SEGUNDOS` sin renovar la sesión) | ✓ | | |
| **Revisión** (el detalle de una transacción): el motivo arriba, la **factura legible** (número, fecha, emisor, adquirente con NIT, líneas con descuento y tarifa, impuestos, retenciones y total, con el enlace para descargar el archivo original; nunca el XML crudo), la clasificación de cada línea con su evidencia (regla, cuentas del PUC consultadas, justificación del modelo), el asiento, la trazabilidad y las acciones: **aprobar**, **corregir** sobre el asiento propuesto ya cargado o **rechazar** con motivo | ✓ (con acciones) | ✓ (solo lectura) | |
| **Jornada**: lo que lleva la jornada en curso y la última terminada, y consolidar el parcial o el cierre; se actualiza sola | ✓ | ✓ | |
| **Cargar facturas**: varias a la vez, con el resultado de cada archivo (mismo flujo que `POST /facturas/clasificar`), y **la carpeta que vigila la recepción automática**: un explorador de las carpetas dentro de `RAIZ_CARPETAS_VIGILADAS` para elegirla, con su historial | | ✓ | |
| **Transacciones del día** y la **cola del modelo de lenguaje**; se actualiza sola | ✓ | ✓ | |
| **Reportes**: totales por cuenta y subcuenta, historial, autorizar y exportar, anular y descargar el XML | ✓ | ✓ (consultar y descargar) | |
| **Auditoría** (RF08): por rango de fechas, jornada, estado, cuenta PUC y NIT del adquirente | ✓ | ✓ | |
| **Reglas y cuentas** (RF09): crear, editar, activar y desactivar reglas con las **advertencias de conflicto antes de guardar**; crear cuentas | ✓ | ✓ (consultar) | |
| **Horario** de la jornada y su historial | ✓ | | |
| **Usuarios** | | | ✓ |
| **Notificaciones** (las técnicas, para el ADMIN) y el contador de no leídas de la barra lateral, que se actualiza solo | ✓ | ✓ | ✓ |

**Resolver una alerta en tres pasos** (manual, 2.3.7): 1) abrir *Alertas*; 2) elegir la transacción: el motivo y la evidencia se ven sin más exploración; 3) aprobar, o corregir y guardar. Lo verifica `test_aprobar_una_alerta_en_tres_pasos`.

**Corregir el asiento**: mientras el contador edita las partidas, la pantalla muestra la suma de débitos y de créditos y avisa si no cuadran; el botón de guardar se habilita solo si cuadran. El servidor valida igual que la API (partida doble, cuentas del catálogo, motivo de al menos 10 caracteres). Los valores se escriben en pesos colombianos: `1.190.000` o `1.190.000,50` (la coma es decimal; sin coma, un punto seguido de tres dígitos separa miles). La misma regla está en `formato.py` y en `estatico/pesos.js`; `tests/unit/test_web_pesos_js.py` comprueba con Node.js que coinciden (sin Node, se omite).

**Formato**: valores en pesos con separador de miles (`$ 1.190.000`), fechas y horas en hora de Colombia (`29/11/2026 14:05`) y todo el texto en español, incluidos los estados (`En alerta`, no `EN_ALERTA`) y los mensajes de error.

**Texto que lee una persona** (motivos de alerta, mensajes de notificación, correos y la web): los montos en pesos (`$ 1.190.000`) y la confianza, la similitud y los umbrales con coma y dos decimales (`0,59`, no `0.5853`), con `domain/texto.py`, que la web reutiliza. Los datos estructurados (los campos `datos` de las notificaciones, las respuestas de la API, el XML y la base) guardan los números sin formato. La sugerencia del agente lleva el código y el nombre de la cuenta (`421505 · Servicio de transporte`): el nombre sale del fragmento del PUC recuperado, porque la cuenta sugerida siempre es una de las recuperadas. En la bandeja, la notificación de una transacción en alerta se muestra por partes (factura, venta, motivo y sugerencia del agente) desde sus datos; las notificaciones anteriores conservan su mensaje original en la base.

**Diseño** (Fase 7C): el sistema de diseño de la maqueta aprobada, `docs/diseno/maqueta_revision.html`, aplicado a todas las pantallas sin cambiar su comportamiento.
- `estatico/estilos.css`, por secciones: los tokens en `:root` (azul marino en la barra lateral, azul oscuro en títulos y botón principal, fondo gris frío, tarjetas blancas con borde de 12 px y sombra suave, campos gris claro con borde de 8 px y los colores de estado), la base, la estructura, los componentes y los ajustes por pantalla. Todo en clases: la política de contenido no deja estilos en línea. Sin fuentes, íconos ni librerías de internet: la pila de fuentes del sistema.
- `plantillas/_componentes.html`, las macros que repiten las pantallas: `encabezado`, `tarjeta` (cabecera con título y acciones, cuerpo) y `pie` (los botones a la derecha), `chip_estado`, `datos` y `dato` (filas de etiqueta y valor), `tabla_asiento` (débito y crédito en columnas separadas con números de ancho fijo, fila de totales y barra de cuadre) y `vacio`. Los botones son clases fijas: principal (sin clase), `secundario` y `peligro`.
- Barra lateral fija con el menú por secciones (Operación, Reportes, Configuración) en el orden de `MENU` y las notificaciones al pie; barra superior con la ruta de navegación y el usuario con su rol.
- Los estados son chips con el mismo color en todas las pantallas: verde aprobado o exportado, ámbar en alerta, rojo rechazado, anulado o error, azul informativo o en proceso.
- Contraste de texto AA de WCAG y diseño para pantallas desde 1280 px de ancho (debajo de 860 px el menú pasa arriba).

**Sesión y seguridad**:
- El token JWT de la API va en una cookie `HttpOnly`, `SameSite=Lax`, `Secure` (ver `SESION_WEB_COOKIE_SEGURA`) y solo para `/web`, con audiencia `web`: no sirve como token de la API, ni el de la API como sesión web.
- La sesión se cierra tras `SESION_WEB_INACTIVIDAD_MIN` minutos sin uso. Cada acción del usuario la renueva si sigue activo en la base (desactivarlo la corta); la actualización automática no la renueva. Mientras el usuario escribe en un formulario, la página la renueva. Si aun así vence, lo escrito en los formularios largos (corrección, rechazo, reglas, anulación) se guarda en la pestaña y se recupera al volver a entrar, en la misma pantalla.
- Todo `POST` exige el token CSRF de la sesión (cabecera `X-CSRF-Token`, que htmx envía siempre, o el campo `csrf` del formulario); sin él → **403** y no se hace nada.
- Sin sesión, toda pantalla lleva al inicio de sesión (el equivalente del 401) y, después de entrar, de vuelta a la pantalla pedida; un rol sin permiso recibe **403**.
- Política de contenido estricta (solo recursos propios, sin scripts en línea ni `eval`), `X-Frame-Options: DENY` y `Cache-Control: no-store` en las pantallas. htmx 2.0.4 se sirve desde `estatico/` (sin CDN).
- La actualización automática se hace cada `WEB_ACTUALIZACION_SEGUNDOS` (15) y solo con la pestaña visible.

## API
Documentación interactiva en http://127.0.0.1:8000/docs.

| Método y ruta | Descripción |
|---|---|
| `GET /salud` | Comprobación de vida (sin token): `{"estado": "ok"}` si la base responde a `SELECT 1`; si no, **503** sin detalles. La usa el healthcheck del contenedor |
| `POST /auth/token` | Inicio de sesión (OAuth2 con contraseña): devuelve el token JWT |
| `POST /facturas/clasificar?usar_nlp=true&guardar=true` | Clasifica un `.xml` o `.pdf`. Con `guardar=true` lo registra con el **documento original** (canal `api`) y devuelve su `id`. Número, **CUFE** o archivo (**SHA-256**) repetido → **409**; más grande que `TAMANO_MAXIMO_DOCUMENTO_MB` → **413**; cuenta no sembrada → **409**; base caída → **503**. Una factura sin número recibe `SIN-NUMERO-xxxxxxxx` y queda `EN_ALERTA` |
| `POST /carpeta/procesar` | Clasifica los archivos de una carpeta dentro de `DIRECTORIO_ENTRADA` (no guarda). Con `recursivo=true` omite `recibidos/` y `no_recibidos/` |
| `GET /recepcion/carpeta` | La carpeta que vigila la recepción automática (`ruta`, quién la eligió y cuándo; sin ninguna elegida, `DIRECTORIO_ENTRADA`) y la `raiz` dentro de la que se puede elegir |
| `GET /recepcion/carpeta/historial` | Todas las carpetas elegidas, de la más reciente a la más antigua |
| `PUT /recepcion/carpeta` | `{"ruta": "proveedor/2026"}` (relativa a `RAIZ_CARPETAS_VIGILADAS`, o absoluta dentro de ella). Solo el auxiliar. Que no existe, fuera de la raíz o la de recibidos o no recibidos → **422**. El vigilante la toma en su próxima revisión |
| `GET /transacciones?estado=EN_ALERTA` | Lista transacciones. Filtros opcionales y acumulativos (RF08): `estado`, `desde` y `hasta` (fecha de la factura, inclusive), `fecha_jornada`, `cuenta` (código PUC o su comienzo, en alguna partida del asiento) y `adquirente` (NIT o una parte). Rango al revés o cuenta que no es un código PUC → **422** |
| `GET /transacciones/{id}` | Transacción con sus partidas, CUFE, detalle por línea y, si fue corregida, `asiento_propuesto` y `corregido_en` |
| `GET /transacciones/{id}/eventos` | Trazabilidad: quién hizo qué, cuándo y por qué. Una transacción sin eventos (RF08 situación 2) responde la lista vacía con el encabezado `X-Trazabilidad: inconsistente`, el detalle web muestra el aviso y se alerta al ADMIN (`TRANSACCION_SIN_TRAZABILIDAD`, una sola abierta por transacción; migración 0017) |
| `GET /transacciones/{id}/documento` | El archivo original tal como se recibió; su SHA-256 va en la cabecera `X-Contenido-SHA256` |
| `POST /transacciones/{id}/aprobar` | Aprueba una transacción `EN_ALERTA` con asiento propuesto. Cuerpo opcional: `{"motivo": "..."}` |
| `POST /transacciones/{id}/corregir` | Reemplaza las partidas: `{"partidas": [{"cuenta": "1105", "naturaleza": "DEBITO", "valor": 119000}, ...], "motivo": "..."}` |
| `POST /transacciones/{id}/rechazar` | `EN_ALERTA` o `APROBADA_AUTOMATICA` → `RECHAZADA` (estado final): `{"motivo": "..."}` |
| `GET /usuarios`, `POST /usuarios`, `PUT /usuarios/{id}` | Administración de usuarios (ADMIN). `POST` acepta `email` (opcional); `PUT` acepta `rol`, `activo`, `nombre_completo` y `email` (`""` lo quita) |

Corregir y rechazar exigen un **motivo de al menos 10 caracteres** (si no, **422**). Una transacción `RECHAZADA` no admite más acciones (**409**). Una transacción con **reporte vigente** (`reporte_id`) no se puede corregir ni rechazar (**409**); si su reporte está `CONSOLIDADO`, se libera anulándolo.

### Trazabilidad
Cada acción sobre una transacción deja un evento en `evento_transaccion`, en la **misma transacción de base de datos** que el cambio (o queda todo, o no queda nada):

| Evento | Cuándo | Usuario |
|---|---|---|
| `RECIBIDA` | Al guardar la factura (canal `api` o `carpeta`; nombre, tamaño y SHA-256 del archivo) | Quien la cargó; ninguno en la recepción automática |
| `CLASIFICADA` | Al guardar (estado, confianza, reglas y partidas propuestas) | Ninguno: automático |
| `APROBADA`, `CORREGIDA`, `RECHAZADA` | Acciones del contador, con el motivo y el antes/después | El contador |
| `CONSOLIDADA` | Al incluirla en un reporte diario (id, tipo y número del reporte y fecha de la jornada) | Quien consolidó; ninguno en el cierre programado |
| `EXPORTADA` | Al exportar su reporte (además, archivo y SHA-256) | El contador que exportó |
| `LIBERADA` | Al anular su reporte, con el motivo | El contador |

Los eventos y el documento original no se borran en cascada con la transacción. Los cambios de reglas quedan en `historial_regla` con el usuario autenticado.

### Reporte de transacciones diarias (RF06 y RF07)
| Método y ruta | Descripción |
|---|---|
| `POST /reportes/consolidar` | Crea un reporte (**201**). Cuerpo opcional `{"tipo": "PARCIAL" \| "CIERRE", "fecha_jornada": "AAAA-MM-DD"}`; sin cuerpo, un `PARCIAL` de la jornada en curso. Alertas en la jornada → **409** con `pendientes`; jornada ya cerrada, límite de parciales, cierre antes de la hora de cierre o nada que consolidar → **409**; débitos ≠ créditos → **500** |
| `GET /reportes/jornada?fecha=AAAA-MM-DD` | Estado de la jornada (por defecto, la en curso): horario, corte del cierre, reportes y parciales vigentes, si tiene cierre, alertas pendientes, transacciones aprobadas sin reporte, `puede_consolidar_parcial`, `puede_cerrar`, `puede_consolidar` y los `motivos` cuando no. Para habilitar los botones de la interfaz |
| `GET /reportes/horario` | Horario vigente (`hora_apertura`, `hora_cierre`, quién lo fijó y cuándo) |
| `GET /reportes/horario/historial` | Todos los horarios, del más reciente al más antiguo |
| `PUT /reportes/horario` | Solo el contador: `{"hora_apertura": "08:00", "hora_cierre": "18:00"}`. Apertura no anterior al cierre o formato distinto de `HH:MM` → **422**; un cambio que movería la jornada en curso → **409** |
| `GET /reportes?estado=CONSOLIDADO&fecha_jornada=AAAA-MM-DD` | Lista los reportes, del más reciente al más antiguo, con filtros opcionales |
| `GET /reportes/{id}` | Tipo, número en la jornada, totales por código registrado (`movimientos`), subtotales por cuenta de 4 dígitos, número de transacciones, valor total y la lista de transacciones |
| `GET /reportes/{id}/eventos` | Cambios de estado: quién (`null` si fue el cierre programado), cuándo y por qué |
| `POST /reportes/{id}/exportar` | El contador autoriza y en el mismo paso se genera el XML, se valida contra el XSD y el reporte pasa a `EXPORTADO`, con autor, fecha y hora y SHA-256. Ya exportado o anulado → **409**; falla la generación o la validación → **500** y el reporte sigue `CONSOLIDADO` |
| `GET /reportes/{id}/xml` | Descarga el XML exportado para cargarlo en el ERP (SHA-256 en `X-Contenido-SHA256`); sin exportar → **404** |
| `POST /reportes/{id}/anular` | `CONSOLIDADO` → `ANULADO` con `{"motivo": "..."}` (mínimo 10 caracteres). Libera sus transacciones. Un `EXPORTADO` nunca se anula (**409**) |

**Horario y jornada.** El contador define la hora de apertura y la de cierre; se guardan en la base (`horario_jornada`, inicial 08:00 a 18:00), con quién las cambió y cuándo. Todo va en hora de Colombia (`America/Bogota`). Una transacción pertenece a la jornada del día si se recibe **antes** de la `HORA_CIERRE` de ese día; a esa hora o después, a la del día siguiente. La jornada se guarda en cada transacción al recibirla (`fecha_jornada`): cambiar el horario no mueve lo ya recibido, y un cambio que movería la jornada en curso se rechaza. La hora de apertura es informativa: no cambia a qué jornada pertenece nada.

**Tipos de reporte y límite de 5 por jornada.**
- **Parcial**: a mano (auxiliar o contador), durante el día. Toma las transacciones aprobadas sin reporte de la jornada en curso recibidas hasta ese momento. Nunca está vacío.
- **Cierre**: corte siempre a la `HORA_CIERRE` de su jornada, aunque se genere más tarde; lo recibido después de esa hora no entra porque pertenece a la jornada siguiente. Solo se hace cuando esa hora ya pasó. Puede quedar sin transacciones propias si los parciales ya las tomaron todas (así queda cerrada la jornada); si la jornada no tiene transacciones aprobadas ni parciales, no hay nada que cerrar.
- Como máximo **4 parciales vigentes** por jornada; el quinto cupo es del **cierre**, de modo que el límite nunca impide cerrar el día. Solo hay **un cierre vigente** por jornada y, después de él, la jornada no admite más reportes salvo que ese cierre se anule. Los `ANULADOS` no cuentan.
- Cada reporte tiene un `tipo` y un `numero` consecutivo dentro de la jornada (cuenta también los anulados y no se reutiliza).
- La base impone el límite y el cierre único, no solo el código: cada reporte ocupa un `cupo` (1 a 4 los parciales, 5 el cierre) que no se repite entre los vigentes de una jornada (índices únicos parciales `uq_reporte_diario_cupo_vigente` y `uq_reporte_diario_cierre_vigente`).
- Un parcial no se anula mientras la jornada tenga un cierre vigente: anule primero el cierre (si no se ha exportado).

**Qué entra en el reporte.** Las transacciones `APROBADA_AUTOMATICA`, `APROBADA_CONTADOR` y `CORREGIDA_CONTADOR` de la jornada que aún no tengan reporte; las `RECHAZADAS` no entran. Una transacción `EN_ALERTA` de la jornada **bloquea** cualquier consolidación de esa jornada (**409** con el número pendiente). Cada transacción queda ligada a un solo reporte vigente.

**Agrupación.** Por el código registrado en cada partida (cuenta de 4 dígitos o subcuenta de 6), con subtotales por cuenta de 4 dígitos. La suma de débitos debe ser igual a la de créditos; si no, la consolidación se aborta (error de integridad).

**Estados.** `CONSOLIDADO` → `EXPORTADO` (final) o `CONSOLIDADO` → `ANULADO` (final). Cada cambio queda en `evento_reporte` con el usuario y la fecha y hora; el vínculo entre reporte y transacciones queda en `reporte_transaccion`, que no se borra. El XML se guarda en la base (`reporte_diario.archivo_xml`), y generarlo, validarlo y marcar el reporte como `EXPORTADO` (con los eventos) ocurre en **una sola transacción de base de datos**.

**Cierre programado, sin reintentos.** `scripts/recibir_facturas.py` (el mismo proceso del vigilante) hace **un solo intento** de generar el reporte de cierre a la `HORA_CIERRE` guardada en la base, sin usuario y con corte a esa hora. Si el proceso no corría a esa hora, hace el mismo intento al arrancar, con el corte original. Si la jornada queda **sin reporte de cierre** (alertas sin resolver, descuadre u otro error), registra la notificación técnica `JORNADA_SIN_CIERRE` para el ADMIN ("la jornada no tiene reporte de cierre", con el número de alertas pendientes) y un **ERROR** en el log; no vuelve a intentar, ni al reiniciar el proceso. La alerta se registra siempre que la jornada haya recibido alguna transacción sin contar las `RECHAZADAS`, también si todas están en alerta (no hay aprobadas, pero sí trabajo pendiente para el contador); solo una jornada que no recibió ninguna queda sin cierre y sin alerta. El auxiliar o el contador generan después el cierre a mano, y la notificación queda atendida sola. Con `--sin-cierre` no cierra, y `--una-vez` nunca cierra.

**Avisos.** Lo que el manual pide notificar es una notificación (ver *Notificaciones*): el reporte disponible, el bloqueo por alertas, el descuadre y la exportación fallida. Además queda en el log `agente.reportes`: **WARNING** con el número de alertas pendientes, **ERROR** ("ALERTA TÉCNICA") ante un descuadre o una exportación fallida, **INFO** cuando no hay nada que consolidar.

#### Ampliaciones respecto al manual
- **Reportes parciales.** El manual habla de un consolidado al cierre del día; los parciales (hasta 4 por jornada) permiten adelantar la exportación durante el día.
- **Estado `ANULADO`.** El manual solo define Consolidado y Exportado. Anular permite corregir una transacción ya consolidada: solo se anula un `CONSOLIDADO`, con motivo obligatorio, y sus transacciones quedan libres (`reporte_id` nulo, evento `LIBERADA`). El reporte anulado conserva su lista de transacciones y sus totales.
- **Estructura del XML.** El manual pide un XML "con la estructura que admite el sistema contable", pero no la define. Esta es una estructura **propia y versionada** (`version="1.0"`, espacio de nombres `urn:agente-inteligente:reporte-diario:1.0`), generada en [src/agente/infrastructure/erp/xml_reporte.py](src/agente/infrastructure/erp/xml_reporte.py) y descrita por el esquema [reporte_diario_v1.0.xsd](src/agente/infrastructure/erp/esquemas/reporte_diario_v1.0.xsd). El esquema vive dentro del paquete porque el sistema lo usa al exportar. Cada XML se valida contra él antes de marcar el reporte como `EXPORTADO` (con lxml, sin entidades externas ni red); si no cumple, se aplica la anomalía 4: el reporte sigue `CONSOLIDADO` y queda un ERROR en el log. Un cambio de estructura exige una versión nueva del esquema, sin modificar la 1.0:
  - `Encabezado`: id, tipo de reporte (`PARCIAL` o `CIERRE`) y su número en la jornada, fecha de la jornada, corte, número de transacciones, valor total, total débito y crédito, moneda (COP), quién autorizó y cuándo (hora de Colombia);
  - `Movimientos`: un movimiento por código registrado, con débito y crédito;
  - `Subtotales`: uno por cuenta de 4 dígitos;
  - `Detalle`: respaldo por transacción, con comprobante (número de factura), fecha, **NIT del tercero** (el adquirente de la factura), valor total y sus partidas (cuenta, descripción, débito y crédito).

#### Decisiones pendientes con el contador
- **Tercero en los totales.** Hoy los totales van por código y el NIT del tercero solo aparece en el detalle de respaldo. Falta saber si el ERP exige el tercero en cada movimiento, es decir, totales por cuenta y NIT.
- **Agrupación.** ¿Le sirve agrupar por el código registrado con subtotales por cuenta de 4 dígitos?
- **Cierre sin transacciones propias.** Hoy, si los parciales ya tomaron todas las transacciones, el cierre se crea vacío (0 transacciones) para marcar la jornada como cerrada, y también hay que exportarlo. Si la jornada no recibió ninguna transacción (sin contar las `RECHAZADAS`), no se crea cierre ni alerta. Confirmar ambos casos.
- **Hora de apertura.** Hoy es solo informativa: se guarda y se muestra, pero no cambia a qué jornada pertenece una transacción ni impide consolidar antes de esa hora. Confirmar si debe tener algún efecto.
- **Jornadas en desorden.** Cada jornada se cierra y se exporta por separado. Si una jornada anterior está bloqueada por alertas, las siguientes pueden cerrarse y exportarse antes que ella, y el ERP recibiría los reportes fuera de orden. Confirmar si el ERP lo admite o si una jornada debe esperar a que la anterior tenga cierre.
- **Reintento del cierre.** El cierre programado no reintenta: si no pudo cerrar, el auxiliar o el contador cierran a mano. Confirmar que no necesita un segundo intento automático.
- **Qué es RN07.** El manual la cita en RF06 pero no la define.

#### Decisiones pendientes (Fases 6A y 6B, clasificación inteligente y catálogo)
- **Catálogo del experto contable y Decreto 2650.** El catálogo (`data/puc/cuentas_ventas.csv`) proviene del experto contable del proyecto y **no corresponde en su totalidad al Decreto 2650** (según `data/puc/descripciones_puc.csv`). **Decisión del equipo (Fase 6B):** se mantiene como lo definió el experto; no se cambian ni se renombran cuentas para alinearlas con el decreto. La alineación queda como posible trabajo futuro.

  | Código | Nombre en `cuentas_ventas.csv` | Nombre oficial en el decreto | Situación |
  |---|---|---|---|
  | 111006 | Cuenta de ahorro | — | No existe en el decreto |
  | 111011 | Depósitos en el exterior | — | No existe en el decreto |
  | 1306 | VENTA DE BIENES | — | No existe en el decreto |
  | 130606 | Nacionales | — | No existe en el decreto |
  | 130607 | Del exterior | — | No existe en el decreto |
  | 1308 | PRESTACIÓN DE SERVICIOS | — | No existe en el decreto |
  | 130806 | Nacionales | — | No existe en el decreto |
  | 130807 | Del exterior | — | No existe en el decreto |
  | 143505 | Mercancías no fabricadas por la empresa | — | No existe en el decreto |
  | 170502 | Retención en la fuente | — | No existe en el decreto |
  | 171010 | Impuesto industria y comercio retenido | — | No existe en el decreto |
  | 24051010 | Autorretenciones | — | No existe en el decreto |
  | 241005 | Impuesto al valor agregado | — | No existe en el decreto |
  | 24100501 | Venta de bienes | — | No existe en el decreto |
  | 24100502 | Venta de servicios | — | No existe en el decreto |
  | 24100507 | Devoluciones en venta de bienes (DB) | — | No existe en el decreto |
  | 24100508 | Devoluciones en venta de servicios (DB) | — | No existe en el decreto |
  | 290505 | De clientes | — | No existe en el decreto |
  | 290510 | Sobre contratos | — | No existe en el decreto |
  | 241010 | Impuesto nacional al consumo | — | No existe en el decreto |
  | 417505 | Descuento obtenido condicionado al volumen (probable) | — | No existe en el decreto |
  | 417510 | Devoluciones, rebajas y descuentos en venta de servicios | — | No existe en el decreto |
  | 421508 | Alquiler maquinaria y equipo | — | No existe en el decreto |
  | 449002 | Arriendos | — | No existe en el decreto |
  | 510802 | Industria y comercio | — | No existe en el decreto |
  | 111005 | Cuenta corriente | MONEDA NACIONAL | Existe con otro significado |
  | 143010 | Otros productos | PRODUCTOS EXTRAIDOS Y/O PROCESADOS | Existe con otro significado |
  | 171004 | Impuesto a las ventas retenido | ORGANIZACION Y PREOPERATIVOS | Existe con otro significado |
  | 4215 | SERVICIOS VARIOS | DIVIDENDOS Y PARTICIPACIONES | Existe con otro significado |
  | 421505 | Servicio de transporte | DE SOCIEDADES ANONIMAS Y/O ASIMILADAS | Existe con otro significado |
  | 530530 | Descuentos concedidos por pronto pago no planeados | GASTOS EN NEGOCIACION CERTIFICADOS DE CAMBIO | Existe con otro significado |
  | 1110 | DEPOSITO EN INSTITUCIONES FINANCIERAS Y COOPERATIVAS | BANCOS | Existe; el nombre difiere |
  | 1435 | MERCADERIAS | MERCANCIAS NO FABRICADAS POR LA EMPRESA | Existe; el nombre difiere |
  | 4135 | COMERCIO AL POR MAYOR | COMERCIO AL POR MAYOR Y AL POR MENOR | Existe; el nombre difiere |
  | 4175 | DEVOLUCIONES, REBAJAS Y DESCUENTOS EN VENTA DE BIENES | DEVOLUCIONES EN VENTAS (DB) | Existe; el nombre difiere |
  | 530535 | Descuentos concedidos condicionados al volumen no planeados | DESCUENTOS COMERCIALES CONDICIONADOS | Existe; el nombre difiere |

  En total, 25 códigos no existen en el decreto y 6 existen con otro significado. Las demás cuentas del catálogo existen con el mismo nombre, salvo tildes, comas o abreviaturas.

  **Consecuencia en la base de conocimiento.** Una cuenta usa el texto del decreto solo si corresponde a la cuenta del catálogo (`corresponde_al_decreto`):

  1. una excepción de `data/puc/correspondencia_decreto.csv` decide (hoy: 1110 corresponde, porque "Depósito en instituciones financieras y cooperativas" y BANCOS significan lo mismo);
  2. si el código existe en el decreto, su nombre del catálogo y el oficial deben compartir **más de la mitad** de las palabras significativas del nombre más corto (comparadas por sus 5 primeras letras);
  3. si la descripción es de su cuenta de 4 dígitos, esa cuenta también debe corresponder (si no está en el catálogo, se compara el nombre de la subcuenta con el de esa cuenta).

  **No usan el texto del decreto** (11, revisadas con el contador): 111005, 143010, 170502, 171004, 171010, 290505, 290510, 4215, 421505, 421508 y 530530. Su fragmento lleva solo `Cuenta X: <nombre del catálogo>` y sus reglas. La evidencia de las transacciones nuevas ya no muestra, por ejemplo, "Dividendos y participaciones" para 4215; la de las transacciones anteriores conserva lo que se consultó entonces.
- **`METODO_CONFIANZA`** (`lineas` o `valor`): por confirmar.
- **Cuentas esperadas de la calibración:** que el contador las valide o las reemplace por facturas reales.
- **Calidad de la recuperación:** con los datos actuales la similitud no separa bien. Evaluar un modelo de embeddings más grande o fragmentos más cortos antes de habilitar `LLM_APROBACION_AUTOMATICA`.

### Notificaciones (RF04)
| Método y ruta | Descripción |
|---|---|
| `GET /notificaciones?no_leidas=true&no_atendidas=true` | Las del usuario autenticado, de la más reciente a la más antigua, con filtros opcionales |
| `GET /notificaciones/no-leidas/total` | `{"no_leidas": n}` |
| `POST /notificaciones/{id}/leer` | Marca leída su copia. De otro usuario o inexistente → **404** |
| `POST /notificaciones/leer-todas` | `{"marcadas": n}` |
| `POST /notificaciones/{id}/atender` | Atención a mano, solo de las que no se resuelven solas. Las que se resuelven solas → **409** (se atienden resolviendo su causa); una copia informativa → **409**; ya atendida → **409**; de otro usuario → **404** |

**Qué se notifica, a quién y cómo se atiende.**

| Tipo | Clase | Para | Origen en el manual | Se atiende |
|---|---|---|---|---|
| `TRANSACCION_EN_ALERTA` | Contable | Contador (para resolver) y auxiliar (informativa) | RF04 (p. 25), RN05 (p. 7) | Sola, al aprobar, corregir o rechazar la transacción |
| `CONSOLIDACION_BLOQUEADA` | Contable | Contador | RF06 1.a (p. 27) | Sola, al no quedar alertas en la jornada o al consolidar un reporte de ella |
| `REPORTE_DISPONIBLE` | Contable | Contador y auxiliar | RF06 paso 8 (p. 27) | Sola, al exportar o anular el reporte |
| `FACTURA_DUPLICADA` | Contable | Auxiliar | Decisión: un documento enviado dos veces | A mano |
| `DESCUADRE` | Técnica | ADMIN | RF06 3.a (p. 27) | A mano |
| `EXPORTACION_FALLIDA` | Técnica | ADMIN | RF07 anomalía 4 (p. 28) | Sola, al exportar o anular el reporte |
| `JORNADA_SIN_CIERRE` | Técnica | ADMIN | Cierre programado (Fase 4) | Sola, al generarse el cierre |
| `ARCHIVO_NO_RECIBIDO` | Técnica | ADMIN | RF01 1.a y 2.a (p. 23) | A mano |
| `DIRECTORIO_NO_DISPONIBLE` | Técnica | ADMIN | RF01 3.a (p. 23) | Sola, cuando el directorio vuelve |
| `ERROR_RECEPCION` | Técnica | ADMIN | Error inesperado al recibir un archivo | A mano |
| `CORREO_NO_ENVIADO` | Técnica | ADMIN | RF04 anomalía 2 (p. 25) | A mano |
| `TRANSACCION_SIN_TRAZABILIDAD` | Técnica | ADMIN | RF08 situación 2 (p. 29) | A mano |

- **Transacción en alerta para dos roles.** RF04 (p. 25) pide notificar "al contador con el número de la factura, la descripción de la venta y el motivo de la alerta", y RN05 (p. 7) dice que el agente "alerta al auxiliar contable". Se cumplen los dos: para el contador es una notificación para resolver; para el auxiliar es **informativa** (`informativa: true`), la ve pero no puede atenderla ni resolver la transacción (RN06: solo el contador la resuelve).
- **Bandeja por usuario.** Cada causa es una notificación; cada usuario activo del rol destinatario tiene su copia, con su propio estado de leída o no leída. "Atendida" es de la causa: la ven atendida todos sus destinatarios. Cada usuario solo ve las suyas.
- **Una sola por causa.** Mientras una causa esté abierta no se crea otra igual: se actualiza la existente (por ejemplo, el número de pendientes de un bloqueo) y vuelve a quedar sin leer. Lo impone la base con el índice único parcial `uq_notificacion_causa_abierta` (tipo y clave, entre las no atendidas); una copia por usuario, con la llave primaria de `notificacion_usuario`.
- **Nunca se pierde.** La notificación se guarda en la **misma transacción de base de datos** que el hecho que la causa (la transacción en alerta, el reporte) o que la resuelve (la aprobación, la exportación). Las causas que son fallas (bloqueo, descuadre, exportación fallida, archivo no recibido) se guardan en su propia transacción, porque la de negocio se revierte. Si la base no responde, no se puede guardar: queda el **ERROR** en el log.
- **Destinatarios.** Los usuarios activos del rol al crearse la notificación. Si no hay ninguno, la causa se guarda igual y queda un WARNING.
- **Correo, opcional.** Solo con `SMTP_HOST` y `SMTP_REMITENTE`, y para los usuarios con `email`. Cada envío se registra en `envio_correo` (PENDIENTE, ENVIADA o FALLIDA, intentos y último error) y lo envía `scripts/recibir_facturas.py` en su revisión periódica: hasta `CORREO_INTENTOS` (3) con espera creciente. Si fallan todos queda FALLIDA, la notificación **sigue en la bandeja** (con `correo: "FALLIDA"`) y el ADMIN recibe `CORREO_NO_ENVIADO` (solo en la bandeja, sin correo). Si solo corre la API y no `recibir_facturas.py`, los correos quedan pendientes. Las pruebas usan un servidor SMTP falso (aiosmtpd): nunca envían correos reales.
- **`alerta_tecnica` (Fase 4).** La migración 0011 pasó sus filas a notificaciones `JORNADA_SIN_CIERRE` para los ADMIN activos y eliminó la tabla.

#### Decisión pendiente con el contador
- **Responsable de mantenimiento.** El manual pide las alertas técnicas para el "responsable de mantenimiento" (RF06 3.a) pero no lo define. Hoy es el rol **ADMIN**. Confirmarlo.

### Catálogo y reglas (RF09)
El contador administra cuentas y reglas sin tocar código. Cada creación, edición, activación o desactivación de una regla queda en `historial_regla` (acción, antes, después, usuario y fecha).

| Método y ruta | Descripción |
|---|---|
| `GET /catalogo/cuentas` | Lista las cuentas |
| `POST /catalogo/cuentas` | Crea una cuenta: `{"codigo": "4199", "nombre": "Otros ingresos", "naturaleza": "CREDITO"}`. **201**; código repetido → **409**; datos inválidos → **422**. No hay borrado de cuentas |
| `GET /reglas?activa=true\|false` | Lista las reglas (con su `origen`), con filtro opcional |
| `GET /reglas/{codigo}` | Una regla (**404** si no existe) |
| `POST /reglas?confirmar=false` | Crea una regla (origen `contador`): `{"codigo": "R-4140-CAFE", "cuenta_ingreso": "4140", "palabras_clave": ["cafe", "tinto"], "descripcion": "..."}` (**201**) |
| `PUT /reglas/{codigo}?confirmar=false` | Reemplaza cuenta, palabras clave y descripción. El código no se puede cambiar (**422** si el cuerpo trae otro) |
| `POST /reglas/{codigo}/activar` y `/desactivar` | Cambia el estado. Las reglas inactivas no se usan para clasificar |
| `GET /reglas/{codigo}/historial` | Cambios de la regla, del más antiguo al más reciente |

Al crear o editar una regla:
- Las palabras clave se guardan normalizadas (minúsculas, sin tildes) y sin repetidos.
- **422** con la lista `errores` si el código está vacío o repetido, no hay palabras clave, o la cuenta no existe o no es de clase 4 con naturaleza CREDITO.
- **409** con la lista `advertencias` si alguna palabra clave ya está en **otra regla activa que apunta a una cuenta distinta** (y con cuál choca). En ese caso **no se guarda**; para guardarla de todas formas repita la solicitud con `confirmar=true`, y las advertencias quedan en el historial.

## Prueba de carga (Fase 8)
El manual pide (2.3.4, p. 32) clasificar cada transacción en **menos de 3 s**, "medido desde la recepción de la
factura hasta la emisión de la clasificación propuesta", y soportar el volumen diario de una MiPyme del Grupo 2
("decenas a cientos de transacciones/día") sin pasar de ese umbral. [scripts/prueba_carga.py](scripts/prueba_carga.py)
envía N facturas **a la vez**, la mitad por la API y la otra mitad copiándolas a la carpeta vigilada, y mide:

- **Procesamiento** (`duracion_clasificacion_ms`): el criterio de 3 s que ya aplica el sistema (ver *Clasificación
  inteligente*, Tiempo): de la factura leída a la clasificación propuesta, sin la espera en la cola del LLM.
- **Tiempo en cola** (`duracion_cola_ms`): lo que esperó una factura con LLM su turno en la cola.
- **Punta a punta**: desde el envío (la subida HTTP o el archivo en la carpeta) hasta el evento `CLASIFICADA`. Incluye
  la subida, la espera de estabilidad de la carpeta (`RECEPCION_ESPERA_ESTABILIDAD`, 1 s), la recepción, que procesa
  los archivos de la carpeta de a uno, y la cola del LLM.
- **Facturas por minuto**: las clasificadas, entre el primer envío y la última clasificación; los **errores** (HTTP,
  archivos en `no_recibidos/`, facturas sin registrar o sin clasificar) y las que salieron de la cola sin sugerencia.

Corre sobre una **base temporal** (como `medir_clasificacion.py --cola`), migrada, sembrada e indexada con el modelo de
embeddings real, que se borra al terminar: la base de trabajo no se toca. Dentro del mismo proceso arranca la API real
(uvicorn en un puerto libre), el vigilante real sobre una carpeta temporal y un trabajador de la cola del LLM, todo a
través de la composición. Las facturas se generan desde `facturas/factura_comercio_contado.xml`, todas distintas
(número, adquirente, valor e IVA, descripción): las de "solo reglas" llevan una palabra clave de una regla activa; las
del LLM, una descripción que ninguna regla reconoce. Dos modos de LLM:

- **Falso** (`--llm falso`, por defecto): responde la cuenta más parecida de las recuperadas después de `--latencia`
  segundos (1,1 s por defecto: el promedio medido con Groq en la Fase 6A). Mide la capacidad del sistema sin el límite
  del proveedor.
- **Groq real** (`--llm groq`): mide el sistema completo con el plan actual. Gasta tokens de `GROQ_API_KEY`.

```bash
uv run python scripts/prueba_carga.py --n 100 --fraccion-llm 0              # solo reglas
uv run python scripts/prueba_carga.py --n 100 --fraccion-llm 0.3            # mezcladas, LLM falso de 1,1 s
uv run python scripts/prueba_carga.py --n 300 --fraccion-llm 0.3
uv run python scripts/prueba_carga.py --n 100 --fraccion-llm 0.3 --llm groq # Groq real
```
Requisitos: la base levantada (`docker compose up -d db`), las dependencias de desarrollo (`uv sync`: usa httpx), el
modelo de embeddings descargado (`.cache/fastembed`) y,
para `--llm groq`, `GROQ_API_KEY`. Las pruebas automáticas del script (`tests/unit/test_prueba_carga.py` y
`tests/integracion/test_prueba_carga.py`) usan embeddings falsos y el LLM falso: nunca descargan el modelo ni llaman a
Groq.

### Resultados (30 de noviembre de 2026)
En el equipo de desarrollo (Windows 11, la base en Docker Desktop, la API y el vigilante con `uv run`), con
`RECEPCION_ESPERA_ESTABILIDAD=1`, el vigilante revisando cada 5 s y la mitad de las facturas por cada canal. **Qué
escenario se midió con qué modo:**

| Escenario | Modo del LLM | Clasificadas | Facturas por minuto | Errores | Procesamiento: promedio / p95 / máximo | Más de 3 s (procesamiento) | Punta a punta: promedio / p95 / máximo | Más de 3 s (punta a punta) |
|---|---|---:|---:|---:|---|---:|---|---:|
| 100 solo reglas | Ninguno (no consulta al LLM: vale para los dos modos) | 100 de 100 | 112 | 0 | 0,28 / 0,71 / 0,91 s | 0 | 14,69 / 48,33 / 53,57 s | 49 |
| 100 mezcladas (30 % con LLM) | LLM falso de 1,1 s | 100 de 100 | 111 | 0 | 0,45 / 1,16 / 1,17 s | 0 | 17,07 / 50,45 / 54,02 s | 64 |
| 300 mezcladas (30 % con LLM) | LLM falso de 1,1 s | 300 de 300 | 113 | 0 | 0,39 / 1,15 / 1,23 s | 0 | 47,60 / 144,36 / 159,88 s | 203 |
| 100 mezcladas (30 % con LLM) | Groq real (`openai/gpt-oss-20b`, plan gratuito) | 100 de 100 | 36 | 0 | 0,49 / 1,55 / 2,13 s | 0 | 30,18 / 129,93 / 164,49 s | 64 |

El escenario de 300 mezcladas no se corrió con Groq real: no aporta información nueva (el plan gratuito atiende unas
11 facturas con LLM por minuto, Fase 6A) y gasta el límite diario de tokens de la clave.

Por canal y por tipo de factura (punta a punta, promedio / máximo):

| Escenario | Por la API | Por la carpeta | Solo reglas | Con LLM | Tiempo en cola del LLM (promedio / máximo) |
|---|---|---|---|---|---|
| 100 solo reglas | 1,56 / 1,82 s | 27,82 / 53,57 s | 14,69 / 53,57 s | - | - |
| 100 mezcladas, LLM falso | 4,35 / 20,21 s | 29,79 / 54,02 s | 13,72 / 54,02 s | 24,88 / 53,93 s | 6,92 / 17,73 s |
| 300 mezcladas, LLM falso | 10,42 / 55,66 s | 84,77 / 159,88 s | 40,28 / 156,78 s | 64,68 / 159,88 s | 19,98 / 51,47 s |
| 100 mezcladas, Groq real | 6,59 / 54,70 s | 53,76 / 164,49 s | 14,54 / 51,99 s | 66,65 / 164,49 s | 51,12 / 108,90 s |

**Lectura.**
- **El procesamiento cumple los 3 s en todos los escenarios**, también con 300 facturas a la vez y con Groq real
  (máximo 2,13 s). Es el criterio que ya implementaba el sistema: sin la espera en la cola.
- **El volumen de una MiPyme del Grupo 2 se atiende sin errores**: 300 facturas a la vez (más que un día típico, que
  llega repartido) quedaron clasificadas en 2 min 40 s, ninguna se perdió ni salió de la cola por sus límites. Con
  Groq real, 1 de las 30 facturas con LLM quedó en alerta sin sugerencia (no por la cola: en el log no hubo avisos de
  la cola; el informe del script ahora dice el motivo de cada una).
- **De punta a punta, con todas llegando en el mismo instante, sí se pasa de 3 s.** Por la API, las facturas solo con
  reglas tardan 1,8 s como máximo; lo que espera es la cola del LLM (en orden de llegada, una consulta a la vez) y,
  sobre todo, **la carpeta: la recepción espera `RECEPCION_ESPERA_ESTABILIDAD` (1 s) por cada archivo antes de leerlo
  y los procesa de a uno, así que recibe como máximo un archivo por segundo** (50 archivos juntos: el último, a los
  53 s). Con Groq real, además, la cola avanza al ritmo del plan (24 respuestas 429 reintentadas en la corrida).

**Capacidad medida del canal de carpeta: un archivo por segundo, unas 3.600 facturas por hora.** Es la espera de
estabilidad (`RECEPCION_ESPERA_ESTABILIDAD`, 1 s por archivo, de a uno): protege contra procesar un archivo copiado a
medias (RF01) y se mantiene a propósito. Está muy por encima del volumen del manual ("decenas a cientos de
transacciones/día"): solo se nota cuando decenas de archivos llegan en el mismo instante, como en esta prueba, y
entonces el último espera tantos segundos como archivos tenga delante. Por la API no hay esa espera.

## Facturas reales (`datos_reales/`)
La carpeta `datos_reales/`, en la raíz del proyecto, guarda las **facturas reales** de la prueba de aceptación con el
contador (que por ahora se hace a mano). **Nunca se suben al repositorio, porque es público**: tienen NIT, nombres y
valores de clientes reales. `.gitignore` la excluye entera menos `datos_reales/.gitkeep` (para que exista al clonar), y
`.dockerignore` la deja fuera de la imagen. Antes de un commit, `git status` no debe mostrar nada dentro de ella; si
alguna vez aparece, no la agregue. Las facturas de `tests/fixtures/` y `facturas/` siguen siendo las de las pruebas.

## Pruebas
```bash
uv run pytest                    # unitarias: no requieren red, Groq, el modelo de embeddings ni PostgreSQL
uv run pytest -m integracion     # integración contra PostgreSQL real (DATABASE_URL)
```
`tests/conftest.py` importa `agente.composicion`, igual que la API y el vigilante, para que los casos de uso tengan sus dependencias por defecto. Las pruebas unitarias fijan `FUENTE_CATALOGO=csv` y su propio `JWT_SECRETO`, y usan usuarios de prueba en memoria (uno por rol). **Ninguna prueba descarga el modelo de embeddings ni llama a Groq, ni arranca el trabajador de la cola por su cuenta** (`COLA_LLM_TRABAJADOR=false`; las de la cola usan un Groq falso y un reloj falso, y las de PostgreSQL ponen a competir dos trabajadores): `tests/conftest.py` reemplaza el contexto de la clasificación inteligente (embeddings falsos y deterministas, un LLM que falla) y el generador por defecto (falla si algo intenta usar el modelo real). Las pruebas que necesitan otro contexto lo inyectan. Las de integración necesitan la base levantada, migrada y sembrada (ver *Puesta en marcha*); si no hay conexión se saltan con un aviso. Crean sus propios usuarios, reglas, cuentas y transacciones con códigos únicos y los borran al terminar. Las de reportes y migraciones crean una **base temporal** en el mismo servidor (`agente_prueba_...`) y la eliminan al terminar: una consolidación toma todas las transacciones aprobadas sin reporte, así que no pueden correr sobre la base de quien las ejecuta. Por eso el usuario de `DATABASE_URL` necesita permiso para crear bases de datos.

## Integración continua
Cada push y pull request ejecuta [.github/workflows/pruebas.yml](.github/workflows/pruebas.yml) en GitHub Actions. El job levanta un servicio PostgreSQL (`pgvector/pgvector:pg16`, usuario, contraseña y base `agente`), define `DATABASE_URL` y un `JWT_SECRETO` de prueba, y corre: `uv sync`, `uv run ruff check .`, `uv run lint-imports` (reglas de dependencia), `uv run pytest`, `uv run alembic upgrade head`, `uv run python scripts/sembrar_puc.py --sin-indexar` (el CI nunca descarga el modelo de embeddings) y `uv run pytest -m integracion`. Un segundo job, en paralelo, **construye la imagen del Dockerfile** sin publicarla y comprueba que la aplicación se importa dentro de ella; la construye con `DESCARGAR_MODELO=false`, porque el CI nunca descarga el modelo de embeddings (la imagen completa se verifica construyéndola en un equipo). Un cambio en `data/puc/` que deje el catálogo inconsistente (códigos repetidos o reglas que apunten a cuentas que no son de ingreso) hace fallar el job.

## Demo de Pyodide (retirada)
La demo que corría solo el motor de reglas en el navegador (`docs/index.html`, `docs/agente_demo.zip`, `docs/ejemplo.xml` y `scripts/empaquetar_demo.py`) se retiró en la Fase 7B: no representaba al sistema y su modo con la API ya no funcionaba. La reemplaza la *Interfaz web*. Sigue en el historial de git.
