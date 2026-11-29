"""Clasificación inteligente (RF03) con contexto inyectado: base de conocimiento en memoria con embeddings
falsos y un LLM falso. Nunca se descarga el modelo ni se llama a Groq."""

from decimal import Decimal

import pytest
from embeddings_falsos import EmbeddingsFalsos
from fabricas import factura

import agente.application.clasificar_con_nlp as modulo
from agente.domain.conocimiento import TextoOficial
from agente.domain.enums import EstadoLinea, EstadoTransaccion
from agente.infrastructure.conocimiento.memoria import BaseConocimientoMemoria
from agente.infrastructure.llm.groq_cliente import ErrorGroq, RespuestaLLM, SugerenciaCuenta

UMBRAL = Decimal("0.80")
SIN_REGLA = "Servicio de grúa para vehículos varados"  # ninguna palabra clave de las reglas
AMBIGUA = "Alquiler de transporte"  # empata 4145 y 4155
OFICIALES = {
    "4145": TextoOficial(
        "4145", "TRANSPORTE, ALMACENAMIENTO Y COMUNICACIONES", "Servicio de transporte de vehículos.", "", ""
    ),
    "4140": TextoOficial("4140", "HOTELES Y RESTAURANTES", "Hotelería y restaurantes.", "", ""),
}


class LLMFalso:
    def __init__(self, respuesta=None, error=None):
        self.respuesta = respuesta or {}
        self.error = error
        self.consultas = []

    def __call__(self, consultas):
        self.consultas.append(list(consultas))
        if self.error is not None:
            raise self.error
        return RespuestaLLM("llm/falso", {k: SugerenciaCuenta(**v) for k, v in self.respuesta.items()})


@pytest.fixture
def contexto(catalogo):
    def crear(
        llm,
        *,
        similitud_minima=0.0,
        falla_embeddings=False,
        tope=Decimal("0.90"),
        k=3,
        automatica=False,
        oficiales=None,
    ):
        oficiales = OFICIALES if oficiales is None else oficiales
        generador = EmbeddingsFalsos(falla=falla_embeddings)
        base = BaseConocimientoMemoria(catalogo, oficiales, EmbeddingsFalsos())
        return modulo.ContextoNLP(
            generador,
            base,
            llm,
            k=k,
            similitud_minima=similitud_minima,
            tope=tope,
            aprobacion_automatica=automatica,
            oficiales=oficiales,
        )

    return crear


def _clasificar(catalogo, contexto, descripciones):
    return modulo.clasificar_hibrido(factura(descripciones=descripciones), catalogo, UMBRAL, contexto=contexto)


def test_la_linea_sin_regla_la_decide_el_llm_entre_las_recuperadas(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.95, "justificacion": "transporte de vehículos"}})
    r = _clasificar(catalogo, contexto(llm), (SIN_REGLA,))

    ((consulta,),) = llm.consultas  # una sola llamada, con la única línea sin regla
    assert consulta.descripcion == SIN_REGLA and len(consulta.candidatas) == 3
    similitudes = [c.similitud for c in consulta.candidatas]
    assert similitudes == sorted(similitudes, reverse=True)  # de la más a la menos parecida
    assert "4145" in [c.codigo for c in consulta.candidatas]
    linea = r.lineas[0]
    assert (linea.estado, linea.cuenta_ingreso) == (EstadoLinea.CLASIFICADA_LLM, "4145")
    assert linea.confianza == Decimal("0.900")
    assert r.confianza == Decimal("0.900")  # min(0,95, tope 0,90): nunca 1 como una regla única
    # Sin LLM_APROBACION_AUTOMATICA, la sugerencia espera al contador aunque la confianza supere el umbral.
    assert r.estado is EstadoTransaccion.EN_ALERTA and r.asiento is not None  # el contador ve la propuesta
    assert r.motivos_alerta == (
        f"Línea 1: sugerencia del agente pendiente de validación del contador (cuenta 4145 para «{SIN_REGLA}»).",
    )
    assert not any(regla.startswith("R-NLP") for regla in r.reglas_aplicadas)  # ya no hay reglas sintéticas
    evidencia = linea.evidencia
    assert evidencia["resultado"] == "sugerida" and evidencia["confianza_linea"] == "0.900"
    assert evidencia["motivo"] == modulo.MOTIVO_VALIDACION and evidencia["aprobacion_automatica"] is False
    assert "similitud_minima" not in evidencia  # sin aprobación automática no hay compuerta
    assert evidencia["llm"] == {"cuenta": "4145", "confianza": 0.95, "justificacion": "transporte de vehículos"}
    assert evidencia["modelo_llm"] == "llm/falso" and evidencia["modelo_embeddings"] == "falso/bolsa-de-palabras"
    (elegida,) = [f for f in evidencia["fragmentos"] if f["cuenta"] == "4145"]
    assert elegida["texto"].startswith("Cuenta 4145: TRANSPORTE, ALMACENAMIENTO")
    assert evidencia["similitud_cuenta_elegida"] == elegida["similitud"]


def test_una_sola_llamada_por_factura_con_todas_las_lineas_sin_regla(catalogo, contexto):
    llm = LLMFalso({})
    _clasificar(catalogo, contexto(llm), (SIN_REGLA, "Venta de mercancía", "Cabaña de montaña sin desayuno"))
    (consultas,) = llm.consultas
    assert [c.id_linea for c in consultas] == ["1", "3"]  # la línea 2 la reconoce una regla


def test_con_aprobacion_automatica_la_sugerencia_puede_aprobarse_sola(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.95}})
    r = _clasificar(catalogo, contexto(llm, automatica=True), (SIN_REGLA,))
    assert r.lineas[0].estado is EstadoLinea.CLASIFICADA_LLM and r.confianza == Decimal("0.900")
    assert r.estado is EstadoTransaccion.APROBADA_AUTOMATICA and r.motivos_alerta == ()
    evidencia = r.lineas[0].evidencia
    assert evidencia["resultado"] == "clasificada" and evidencia["similitud_minima"] == 0.0
    assert "motivo" not in evidencia


def test_sin_aprobacion_automatica_no_hay_compuerta_pero_se_guarda_la_similitud(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.99}})
    r = _clasificar(catalogo, contexto(llm, similitud_minima=0.99), (SIN_REGLA,))
    linea = r.lineas[0]
    assert (linea.estado, linea.cuenta_ingreso) == (EstadoLinea.CLASIFICADA_LLM, "4145")
    assert r.estado is EstadoTransaccion.EN_ALERTA
    assert linea.evidencia["similitud_cuenta_elegida"] < 0.99


def test_confianza_baja_del_llm_queda_en_alerta_con_la_sugerencia(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.4}})
    r = _clasificar(catalogo, contexto(llm, automatica=True), (SIN_REGLA,))
    assert r.lineas[0].estado is EstadoLinea.CLASIFICADA_LLM and r.confianza == Decimal("0.400")
    assert r.estado is EstadoTransaccion.EN_ALERTA and r.asiento is not None  # el contador ve la propuesta
    assert any("por debajo del umbral" in m for m in r.motivos_alerta)


def test_una_cuenta_fuera_de_las_recuperadas_se_descarta(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4135", "confianza": 0.99}})  # 4135 no está entre las 2 recuperadas
    r = _clasificar(catalogo, contexto(llm, k=2), (SIN_REGLA,))
    linea = r.lineas[0]
    assert (linea.estado, linea.cuenta_ingreso, linea.confianza) == (EstadoLinea.SIN_REGLA, None, Decimal("0"))
    assert linea.evidencia["resultado"] == "no clasificada"
    assert "no está entre las recuperadas" in r.motivos_alerta[0] and r.estado is EstadoTransaccion.EN_ALERTA


def test_con_aprobacion_automatica_la_similitud_minima_es_una_compuerta(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.99}})
    r = _clasificar(catalogo, contexto(llm, similitud_minima=0.99, automatica=True), (SIN_REGLA,))
    assert r.lineas[0].estado is EstadoLinea.SIN_REGLA
    assert "por debajo de SIMILITUD_MINIMA 0.99" in r.motivos_alerta[0]


@pytest.mark.parametrize(
    ("llm", "falla_embeddings", "motivo"),
    [
        (LLMFalso(error=ErrorGroq("sin red")), False, "No se pudo consultar el LLM: sin red"),
        (LLMFalso({}), False, "El LLM no propuso una cuenta."),
        (LLMFalso({"1": {"cuenta": "", "confianza": 0}}), False, "El LLM no propuso una cuenta."),
        (LLMFalso({}), True, "No se pudo consultar la base de conocimiento del PUC"),
    ],
)
def test_fallas_del_llm_o_de_los_embeddings_dejan_la_linea_en_alerta_con_el_motivo(
    catalogo, contexto, llm, falla_embeddings, motivo
):
    r = _clasificar(catalogo, contexto(llm, falla_embeddings=falla_embeddings), (SIN_REGLA,))
    assert r.estado is EstadoTransaccion.EN_ALERTA and r.lineas[0].estado is EstadoLinea.SIN_REGLA
    assert r.motivos_alerta[0].startswith(f"Línea 1: ninguna regla coincide con «{SIN_REGLA}». {motivo}")
    if falla_embeddings:
        assert llm.consultas == []  # sin candidatas no se consulta el LLM


def test_base_de_conocimiento_vacia(catalogo):
    r = modulo.clasificar_hibrido(factura(descripciones=(SIN_REGLA,)), catalogo, UMBRAL)  # contexto de conftest
    assert "no tiene cuentas de ingreso indexadas" in r.motivos_alerta[0]


def test_lineas_ambiguas_y_con_regla_no_van_al_llm(catalogo, contexto):
    llm = LLMFalso({})
    r = _clasificar(catalogo, contexto(llm), (AMBIGUA, "Venta de mercancía"))
    assert llm.consultas == [] and r.lineas[0].estado is EstadoLinea.AMBIGUA
    assert r.lineas[1].confianza == Decimal("1") and r.lineas[1].evidencia is None


def test_sin_nlp_no_se_consulta_nada(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.99}})
    f = factura(descripciones=(SIN_REGLA,))
    r = modulo.clasificar_hibrido(f, catalogo, UMBRAL, usar_nlp=False, contexto=contexto(llm))
    assert llm.consultas == [] and r.estado is EstadoTransaccion.EN_ALERTA


def test_la_confianza_de_la_factura_promedia_las_lineas(catalogo, contexto):
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.7}})
    r = _clasificar(catalogo, contexto(llm), (SIN_REGLA, "Venta de mercancía"))
    assert r.confianza == Decimal("0.850")  # (0,70 + 1) / 2


def test_llm_aprobacion_automatica_en_la_configuracion(monkeypatch, tmp_path):
    from agente.config import Settings

    monkeypatch.chdir(tmp_path)  # sin .env
    monkeypatch.delenv("LLM_APROBACION_AUTOMATICA", raising=False)
    assert Settings().llm_aprobacion_automatica is False  # por defecto, el contador valida
    monkeypatch.setenv("LLM_APROBACION_AUTOMATICA", "True")
    assert Settings().llm_aprobacion_automatica is True
    monkeypatch.setenv("LLM_APROBACION_AUTOMATICA", "quizas")
    with pytest.raises(ValueError, match="LLM_APROBACION_AUTOMATICA"):
        Settings()


def test_con_relanzar_llm_el_error_de_groq_se_propaga(catalogo, contexto):
    from agente.infrastructure.llm.groq_cliente import LimiteGroq

    llm = LLMFalso(error=LimiteGroq("429", espera=3.0))
    with pytest.raises(LimiteGroq):
        modulo.clasificar_hibrido(
            factura(descripciones=(SIN_REGLA,)), catalogo, UMBRAL, contexto=contexto(llm), relanzar_llm=True
        )


def test_los_tokens_del_mensaje_quedan_en_la_evidencia(catalogo, contexto):
    class ConTokens(LLMFalso):
        def __call__(self, consultas):
            r = super().__call__(consultas)
            return RespuestaLLM(r.modelo, r.sugerencias, tokens_prompt=640)

    r = _clasificar(catalogo, contexto(ConTokens({"1": {"cuenta": "4145", "confianza": 0.9}})), (SIN_REGLA,))
    assert r.lineas[0].evidencia["tokens_prompt"] == 640


def test_al_llm_solo_va_codigo_nombre_y_descripcion_y_la_evidencia_guarda_el_fragmento(catalogo, contexto):
    oficial = TextoOficial(
        "4145",
        "TRANSPORTE, ALMACENAMIENTO Y COMUNICACIONES",
        "Servicio de transporte de vehículos.",
        "a. Por la cancelación de saldos al cierre del ejercicio.",
        "a Por el valor de los ingresos por transporte.",
    )
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.9}})
    r = _clasificar(catalogo, contexto(llm, k=9, oficiales={"4145": oficial}), (SIN_REGLA,))
    ((consulta,),) = llm.consultas
    (candidata,) = [c for c in consulta.candidatas if c.codigo == "4145"]
    assert candidata.texto == (
        "Cuenta 4145: TRANSPORTE, ALMACENAMIENTO Y COMUNICACIONES. Descripción: Servicio de transporte de vehículos."
    )
    otra = next(c for c in consulta.candidatas if c.codigo != "4145")  # sin texto oficial: solo el nombre
    assert otra.texto == f"Cuenta {otra.codigo}: {catalogo.obtener(otra.codigo).nombre}."
    (fragmento,) = [f for f in r.lineas[0].evidencia["fragmentos"] if f["cuenta"] == "4145"]
    assert "Dinámica, créditos: a Por el valor de los ingresos por transporte." in fragmento["texto"]
    assert "Regla " in fragmento["texto"] or "Dinámica" in fragmento["texto"]


def test_al_llm_no_va_el_texto_del_decreto_de_una_cuenta_que_no_le_corresponde(catalogo, contexto):
    # 4215 es "SERVICIOS VARIOS" en el catálogo del experto y "DIVIDENDOS Y PARTICIPACIONES" en el decreto.
    oficial = TextoOficial("4215", "DIVIDENDOS Y PARTICIPACIONES", "Registra los dividendos recibidos.", "", "")
    llm = LLMFalso({"1": {"cuenta": "4145", "confianza": 0.9}})
    r = _clasificar(catalogo, contexto(llm, k=9, oficiales={"4215": oficial}), (SIN_REGLA,))
    ((consulta,),) = llm.consultas
    (candidata,) = [c for c in consulta.candidatas if c.codigo == "4215"]
    assert candidata.texto == "Cuenta 4215: SERVICIOS VARIOS."
    (fragmento,) = [f for f in r.lineas[0].evidencia["fragmentos"] if f["cuenta"] == "4215"]
    assert "DIVIDENDOS" not in fragmento["texto"] and "dividendos" not in fragmento["texto"]
