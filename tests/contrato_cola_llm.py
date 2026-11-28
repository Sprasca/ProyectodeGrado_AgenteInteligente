"""Pruebas de contrato de la cola del LLM (RF03): el trabajador con un Groq falso y un reloj falso.

Las heredan test_cola_llm_memoria.py (unitarias) y test_cola_llm_sql.py (integración, base temporal).
Cada módulo define los fixtures:
- `transacciones`: el repositorio de transacciones (guarda en la cola);
- `cola`: la cola sobre ese repositorio;
- `notificaciones`: el repositorio de notificaciones;
- `usuarios`: {"contador", "auxiliar", "admin"} → id.
Nunca se llama a Groq ni se carga el modelo de embeddings.
"""

import itertools
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from embeddings_falsos import EmbeddingsFalsos
from fabricas import xml_factura

import agente.application.clasificar_con_nlp as nlp
from agente.application.cola_llm import TrabajadorColaLLM, atender_item
from agente.domain.cola_llm import PoliticaCola
from agente.domain.documento import DocumentoOriginal
from agente.domain.enums import EstadoLinea, EstadoTransaccion, TipoDocumento, TipoEvento, TipoNotificacion
from agente.infrastructure.conocimiento.memoria import BaseConocimientoMemoria
from agente.infrastructure.dian.documentos import leer_documento
from agente.infrastructure.llm.groq_cliente import (
    ClaveGroqInvalida,
    ErrorGroq,
    LimiteGroq,
    ModeloGroqNoDisponible,
    RespuestaLLM,
    SugerenciaCuenta,
)

SIN_REGLA = "Servicio de grúa para vehículos varados"
T = TipoNotificacion
# (error, lo que debe decir la notificación al ADMIN)
CONFIGURACION_INVALIDA = [
    (ClaveGroqInvalida("Groq respondió 401: GROQ_API_KEY inválida o revocada."), "GROQ_API_KEY"),
    (
        ModeloGroqNoDisponible(
            "Groq respondió 404: el modelo modelo-x no existe o la cuenta no tiene acceso a él.", "modelo-x"
        ),
        "modelo-x, GROQ_MODELO",
    ),
]
_numeros = itertools.count(1)


class GroqFalso:
    """Cada llamada consume el siguiente paso del guion: una excepción o el código de la cuenta sugerida."""

    def __init__(self, catalogo, *guion):
        self.catalogo = catalogo
        self.guion = list(guion)
        self.llamadas = 0

    def __call__(self, item):
        self.llamadas += 1
        paso = self.guion.pop(0) if len(self.guion) > 1 else self.guion[0]

        def llm(consultas):
            if isinstance(paso, Exception):
                raise paso
            sugerencia = SugerenciaCuenta(cuenta=paso, confianza=0.9, justificacion="prueba")
            return RespuestaLLM("llm/falso", {c.id_linea: sugerencia for c in consultas})

        base = BaseConocimientoMemoria(self.catalogo, {}, EmbeddingsFalsos())
        contexto = nlp.ContextoNLP(EmbeddingsFalsos(), base, llm, k=len(self.catalogo.cuentas))
        factura = leer_documento(item.contenido, item.tipo)
        return nlp.clasificar_hibrido(factura, self.catalogo, Decimal("0.80"), contexto=contexto, relanzar_llm=True)


class ContratoColaLLM:
    @pytest.fixture(autouse=True)
    def _ayudas(self, transacciones, cola, notificaciones, usuarios, catalogo):
        self.repo, self.cola, self.n, self.u, self.catalogo = transacciones, cola, notificaciones, usuarios, catalogo
        self.ahora = datetime.now(UTC) + timedelta(seconds=1)  # después de encolar

    def encolar(self, descripcion=SIN_REGLA):
        numero = f"FV-COLA-{next(_numeros)}-{datetime.now(UTC).timestamp():.0f}"
        contenido = xml_factura(numero, descripcion=descripcion)
        f = leer_documento(contenido, TipoDocumento.XML)
        resultado = nlp.clasificar_hibrido(f, self.catalogo, Decimal("0.80"), diferir_llm=True)
        assert resultado.estado is EstadoTransaccion.EN_COLA_LLM
        documento = DocumentoOriginal.recibido(f"{numero}.xml", TipoDocumento.XML, contenido)
        return self.repo.guardar(resultado, documento=documento)

    def trabajador(self, groq, politica=None):
        politica = politica or PoliticaCola()

        def atender(item, ahora):
            return atender_item(item, ahora, politica, clasificar=groq, al_rechazar_clave=lambda: None)

        return TrabajadorColaLLM(self.cola, politica, atender, reloj=lambda: self.ahora)

    def avanzar(self, segundos):
        self.ahora += timedelta(seconds=segundos)

    def tipos(self, usuario):
        return [(x.tipo, x.atendida_en is not None) for x in self.n.listar(self.u[usuario])]

    def estado(self, id_):
        return self.repo.obtener(id_).estado

    # --- flujo normal ---------------------------------------------------------------------------------------

    def test_atiende_en_orden_de_llegada_y_notifica_solo_al_salir_de_la_cola(self):
        primera, segunda = self.encolar(), self.encolar()
        trabajador = self.trabajador(GroqFalso(self.catalogo, "4145"))
        assert self.tipos("contador") == [] and self.tipos("auxiliar") == []  # en cola: sin notificación

        assert trabajador.paso().atendida
        assert (self.estado(primera), self.estado(segunda)) == (
            EstadoTransaccion.EN_ALERTA,
            EstadoTransaccion.EN_COLA_LLM,
        )
        t = self.repo.obtener(primera)
        (linea,) = t.detalle_lineas
        assert (linea["estado"], linea["cuenta_ingreso"]) == (EstadoLinea.CLASIFICADA_LLM.value, "4145")
        assert any("pendiente de validación del contador" in m for m in t.motivos_alerta)
        assert t.partidas and t.duracion_cola_ms is not None and t.duracion_clasificacion_ms is not None
        clasificada = [e for e in self.repo.eventos(primera) if e.tipo is TipoEvento.CLASIFICADA]
        assert len(clasificada) == 1 and clasificada[0].despues["cola_llm"]["intentos"] == 0
        assert self.tipos("contador") == [(T.TRANSACCION_EN_ALERTA, False)]

        assert trabajador.paso().atendida and self.estado(segunda) is EstadoTransaccion.EN_ALERTA
        assert self.cola.pendientes() == 0
        assert not trabajador.paso().atendida  # vacía

    # --- esperas ----------------------------------------------------------------------------------------------

    def test_429_espera_lo_que_indica_groq_y_la_cabeza_frena_la_cola(self):
        primera, segunda = self.encolar(), self.encolar()
        groq = GroqFalso(self.catalogo, LimiteGroq("429", espera=7.0), "4145")
        trabajador = self.trabajador(groq)

        paso = trabajador.paso()
        assert not paso.atendida and paso.espera == pytest.approx(7.0)
        assert self.cola.cabeza().intentos == 1 and "429" in self.cola.cabeza().ultimo_error
        self.avanzar(3)
        assert trabajador.paso().espera == pytest.approx(4.0) and groq.llamadas == 1  # no consulta antes de tiempo
        assert self.estado(segunda) is EstadoTransaccion.EN_COLA_LLM  # la segunda no se adelanta
        self.avanzar(4)
        assert trabajador.paso().atendida and self.estado(primera) is EstadoTransaccion.EN_ALERTA
        assert self.repo.obtener(primera).detalle_lineas[0]["cuenta_ingreso"] == "4145"

    def test_sin_espera_indicada_la_espera_crece(self):
        self.encolar()
        trabajador = self.trabajador(GroqFalso(self.catalogo, LimiteGroq("429"), ErrorGroq("tiempo agotado"), "4145"))
        assert trabajador.paso().espera == pytest.approx(2.0)
        self.avanzar(2)
        assert trabajador.paso().espera == pytest.approx(4.0)
        self.avanzar(4)
        assert trabajador.paso().atendida

    # --- límites ----------------------------------------------------------------------------------------------

    def test_al_agotar_los_intentos_sale_sin_sugerencia_y_avisa_al_admin(self):
        id_ = self.encolar()
        trabajador = self.trabajador(
            GroqFalso(self.catalogo, ErrorGroq("Falla al consultar Groq: 503")), PoliticaCola(max_intentos=3)
        )
        for _ in range(3):
            paso = trabajador.paso()
            self.avanzar(paso.espera)
        t = self.repo.obtener(id_)
        assert t.estado is EstadoTransaccion.EN_ALERTA and not t.partidas
        assert t.detalle_lineas[0]["estado"] == EstadoLinea.SIN_REGLA.value
        assert any("tras 3 intentos fallidos" in m and "503" in m for m in t.motivos_alerta)
        assert self.tipos("admin") == [(T.LLM_NO_DISPONIBLE, False)]
        assert self.tipos("contador") == [(T.TRANSACCION_EN_ALERTA, False)]
        assert self.cola.pendientes() == 0

    def test_los_minutos_corren_desde_el_primer_intento_y_al_superarlos_sale_sin_volver_a_consultar(self):
        id_ = self.encolar()
        groq = GroqFalso(self.catalogo, LimiteGroq("429", espera=40 * 60), "4145")  # Groq pide esperar 40 min
        trabajador = self.trabajador(groq)
        self.avanzar(20 * 60)  # 20 minutos esperando el turno: no gastan el límite
        paso = trabajador.paso()  # primer intento: 429
        assert not paso.atendida and paso.espera == pytest.approx(30 * 60)  # despierta en su límite, no a los 40
        assert self.cola.cabeza().primer_intento_en == self.ahora
        self.avanzar(29 * 60)
        assert not trabajador.paso().atendida and self.estado(id_) is EstadoTransaccion.EN_COLA_LLM
        self.avanzar(60)
        assert trabajador.paso().atendida and groq.llamadas == 1  # vencida: no vuelve a consultar
        t = self.repo.obtener(id_)
        assert t.estado is EstadoTransaccion.EN_ALERTA and not t.partidas
        assert any("en 30 minutos desde su primer intento" in m and "429" in m for m in t.motivos_alerta)
        assert t.duracion_cola_ms >= 50 * 60 * 1000
        assert self.tipos("admin") == [(T.LLM_NO_DISPONIBLE, False)]

    def test_en_una_cola_larga_esperar_el_turno_no_gasta_el_limite(self):
        """La última factura espera más de COLA_LLM_MAX_MINUTOS antes de su primer intento y recibe sugerencia."""
        ids = [self.encolar() for _ in range(6)]
        trabajador = self.trabajador(GroqFalso(self.catalogo, "4145"), PoliticaCola(max_minutos=30))
        for _ in ids:
            assert trabajador.paso().atendida
            self.avanzar(10 * 60)  # cada factura le cuesta 10 minutos a la cola (esperas de Groq)
        ultima = self.repo.obtener(ids[-1])
        assert ultima.duracion_cola_ms >= 50 * 60 * 1000  # esperó 50 minutos su turno, más que el límite
        for id_ in ids:
            t = self.repo.obtener(id_)
            assert t.estado is EstadoTransaccion.EN_ALERTA and t.detalle_lineas[0]["cuenta_ingreso"] == "4145"
        assert self.tipos("admin") == []  # ninguna salió sin sugerencia

    # --- configuración inválida: clave (401) o modelo inexistente (404) ----------------------------------------

    @pytest.mark.parametrize("configuracion", CONFIGURACION_INVALIDA, ids=["401-clave", "404-modelo"])
    def test_configuracion_invalida_pausa_la_cola_avisa_de_inmediato_y_al_arreglarla_todas_reciben_sugerencia(
        self, configuracion
    ):
        primera, segunda = self.encolar(), self.encolar()
        error, en_el_mensaje = configuracion
        groq = GroqFalso(self.catalogo, error, error, "4145")
        trabajador = self.trabajador(groq)

        paso = trabajador.paso()
        assert not paso.atendida and paso.espera == pytest.approx(60.0)
        assert self.tipos("admin") == [(T.LLM_NO_DISPONIBLE, False)]  # de inmediato
        (aviso,) = self.n.listar(self.u["admin"])
        assert en_el_mensaje in aviso.mensaje
        assert self.cola.cabeza().intentos == 0  # no cuenta como intento
        self.avanzar(30)
        assert not trabajador.paso().atendida and groq.llamadas == 1  # pausa: nadie se adelanta
        self.avanzar(30)
        assert not trabajador.paso().atendida and groq.llamadas == 2
        assert self.tipos("admin") == [(T.LLM_NO_DISPONIBLE, False)]  # sigue una sola
        self.avanzar(60)
        assert trabajador.paso().atendida and trabajador.paso().atendida  # la clave ya sirve
        for id_ in (primera, segunda):
            assert self.repo.obtener(id_).detalle_lineas[0]["cuenta_ingreso"] == "4145"  # con sugerencia
        assert self.tipos("admin") == [(T.LLM_NO_DISPONIBLE, True)]  # atendida sola

    @pytest.mark.parametrize("configuracion", CONFIGURACION_INVALIDA, ids=["401-clave", "404-modelo"])
    def test_configuracion_sin_arreglo_cada_factura_sale_sin_sugerencia_al_superar_los_minutos(self, configuracion):
        primera, segunda = self.encolar(), self.encolar()
        error, _ = configuracion
        groq = GroqFalso(self.catalogo, error)
        trabajador = self.trabajador(groq, PoliticaCola(max_minutos=30, max_intentos=2))
        for _ in range(200):
            if not self.cola.pendientes():
                break
            paso = trabajador.paso()
            if not paso.atendida:
                self.avanzar(paso.espera)
        for id_ in (primera, segunda):
            t = self.repo.obtener(id_)
            assert t.estado is EstadoTransaccion.EN_ALERTA and not t.partidas
            assert any("en 30 minutos desde su primer intento" in m and str(error) in m for m in t.motivos_alerta)
        # Cada una tuvo sus 30 minutos desde su primer intento (la segunda empezó cuando salió la primera), con un
        # intento por minuto; max_intentos=2 no aplica a la configuración inválida.
        assert 55 <= groq.llamadas <= 62
        admin = self.tipos("admin")
        assert admin.count((T.LLM_NO_DISPONIBLE, False)) == 3  # la de configuración y una por factura sin sugerencia

    # --- errores inesperados ----------------------------------------------------------------------------------

    def test_un_error_inesperado_cuenta_como_intento_y_no_traba_la_cola(self):
        id_ = self.encolar()

        def roto(_item):
            raise RuntimeError("se dañó algo")

        paso = self.trabajador(roto).paso()
        assert not paso.atendida and paso.espera == pytest.approx(2.0)
        cabeza = self.cola.cabeza()
        assert cabeza.transaccion_id == id_ and cabeza.intentos == 1 and "se dañó algo" in cabeza.ultimo_error
