"""Pruebas de contrato de la cola del LLM (RF03): el trabajador con un Groq falso y un reloj falso.

Las heredan test_cola_llm_memoria.py (unitarias) y test_cola_llm_sql.py (integración, base temporal).
Cada módulo define los fixtures:
- `transacciones`: el repositorio de transacciones (guarda en la cola);
- `cola`: la cola sobre ese repositorio;
- `notificaciones`: el repositorio de notificaciones;
- `usuarios`: {"contador", "auxiliar", "admin"} → id;
- `fijar_llegada`: fijar_llegada(id_, instante) cambia la hora de llegada a la cola (encolada_en), para simular
  una factura que llega a mitad de una pausa con el reloj falso.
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
    def _ayudas(self, transacciones, cola, notificaciones, usuarios, catalogo, fijar_llegada):
        self.repo, self.cola, self.n, self.u, self.catalogo = transacciones, cola, notificaciones, usuarios, catalogo
        self.fijar_llegada = fijar_llegada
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

    def correr_hasta(self, trabajador, instante):
        """Vueltas del trabajador, con el reloj avanzando lo que pide cada espera, sin pasar de `instante`."""
        for _ in range(500):
            if not self.cola.pendientes() or self.ahora >= instante:
                return
            paso = trabajador.paso()
            if not paso.atendida:
                self.ahora = min(self.ahora + timedelta(seconds=paso.espera), instante)

    @pytest.mark.parametrize("configuracion", CONFIGURACION_INVALIDA, ids=["401-clave", "404-modelo"])
    def test_pausa_de_30_minutos_con_10_facturas_salen_juntas_al_vencer(self, configuracion):
        ids = [self.encolar() for _ in range(10)]
        error, _ = configuracion
        groq = GroqFalso(self.catalogo, error)
        trabajador = self.trabajador(groq, PoliticaCola(max_minutos=30, max_intentos=2))
        inicio = self.ahora
        assert not trabajador.paso().atendida  # empieza la pausa
        self.correr_hasta(trabajador, inicio + timedelta(minutes=30) - timedelta(seconds=1))
        assert self.cola.pendientes() == 10  # nadie salió antes de los 30 minutos
        self.ahora = inicio + timedelta(minutes=30)
        assert trabajador.paso().atendida and self.cola.pendientes() == 0  # las 10 en la misma vuelta
        for id_ in ids:
            t = self.repo.obtener(id_)
            assert t.estado is EstadoTransaccion.EN_ALERTA and not t.partidas
            assert any("en pausa 30 minutos" in m and str(error) in m for m in t.motivos_alerta)
        # Un intento por minuto durante la pausa; max_intentos=2 no aplica a la configuración inválida.
        assert 28 <= groq.llamadas <= 31
        # El ADMIN: una sola notificación por causa (la de la pausa), con el conteo de las 10 que salieron.
        admin = self.n.listar(self.u["admin"])
        assert [(x.tipo, x.atendida_en is not None) for x in admin] == [(T.LLM_NO_DISPONIBLE, False)]
        assert admin[0].datos["facturas_sin_sugerencia"] == 10
        assert "10 facturas salieron de la cola sin sugerencia" in admin[0].mensaje
        # El contador y el auxiliar: una TRANSACCION_EN_ALERTA por factura.
        assert self.tipos("contador") == [(T.TRANSACCION_EN_ALERTA, False)] * 10
        assert self.tipos("auxiliar") == [(T.TRANSACCION_EN_ALERTA, False)] * 10

    def test_una_factura_que_llega_a_mitad_de_la_pausa_cuenta_desde_su_llegada(self):
        error = ClaveGroqInvalida("Groq respondió 401.")
        primera = self.encolar()
        trabajador = self.trabajador(GroqFalso(self.catalogo, error), PoliticaCola(max_minutos=30))
        inicio = self.ahora
        assert not trabajador.paso().atendida  # empieza la pausa
        self.correr_hasta(trabajador, inicio + timedelta(minutes=20))
        llega = self.ahora
        tardia = self.encolar()
        self.fijar_llegada(tardia, llega)  # llega a los 20 minutos de pausa

        self.correr_hasta(trabajador, inicio + timedelta(minutes=30))
        assert trabajador.paso().atendida  # a los 30 minutos sale la primera
        assert self.estado(primera) is EstadoTransaccion.EN_ALERTA
        assert self.estado(tardia) is EstadoTransaccion.EN_COLA_LLM
        self.correr_hasta(trabajador, llega + timedelta(minutes=30) - timedelta(seconds=1))
        assert self.estado(tardia) is EstadoTransaccion.EN_COLA_LLM
        self.ahora = llega + timedelta(minutes=30)
        assert trabajador.paso().atendida  # 30 minutos después de su llegada
        t = self.repo.obtener(tardia)
        assert t.estado is EstadoTransaccion.EN_ALERTA and not t.partidas
        assert any("en pausa 30 minutos" in m for m in t.motivos_alerta)
        assert t.duracion_cola_ms == 30 * 60 * 1000
        # La misma notificación de la pausa para el ADMIN: los reintentos de cada minuto no borraron el conteo.
        admin = self.n.listar(self.u["admin"])
        assert len(admin) == 1 and admin[0].datos["facturas_sin_sugerencia"] == 2

    def test_pausa_resuelta_a_los_10_minutos_todas_reciben_sugerencia_sin_gastar_su_limite(self):
        ids = [self.encolar() for _ in range(3)]
        error = ModeloGroqNoDisponible("Groq respondió 404: el modelo modelo-x no existe.", "modelo-x")
        groq = GroqFalso(self.catalogo, *([error] * 10), LimiteGroq("429", espera=25 * 60), "4145")
        trabajador = self.trabajador(groq, PoliticaCola(max_minutos=30))
        inicio = self.ahora
        self.correr_hasta(trabajador, inicio + timedelta(minutes=10))
        assert self.cola.cabeza().pausa_desde is not None and self.cola.pendientes() == 3
        assert trabajador.paso().espera == pytest.approx(25 * 60)  # a los 10 min Groq responde 429: fin de la pausa
        assert self.cola.cabeza().pausa_desde is None
        assert self.tipos("admin") == [(T.LLM_NO_DISPONIBLE, True)]  # la alerta del modelo quedó atendida
        # La pausa no gastó nada: el límite de la cabeza desde su primer intento se corrió los 10 minutos de pausa
        # (vence a los 40, no a los 30), así que espera los 25 minutos del 429; las de atrás no han empezado el suyo.
        assert self.cola.cabeza().primer_intento_en == inicio + timedelta(minutes=10)
        self.correr_hasta(trabajador, inicio + timedelta(minutes=36))
        for id_ in ids:
            assert self.repo.obtener(id_).detalle_lineas[0]["cuenta_ingreso"] == "4145"
        assert self.cola.pendientes() == 0

    # --- errores inesperados ----------------------------------------------------------------------------------

    def test_un_error_inesperado_cuenta_como_intento_y_no_traba_la_cola(self):
        id_ = self.encolar()

        def roto(_item):
            raise RuntimeError("se dañó algo")

        paso = self.trabajador(roto).paso()
        assert not paso.atendida and paso.espera == pytest.approx(2.0)
        cabeza = self.cola.cabeza()
        assert cabeza.transaccion_id == id_ and cabeza.intentos == 1 and "se dañó algo" in cabeza.ultimo_error
