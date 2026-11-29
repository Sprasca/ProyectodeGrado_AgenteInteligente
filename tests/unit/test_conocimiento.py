"""Base de conocimiento del PUC (RF03): fragmentos con texto oficial y reglas, huella, indexación periódica."""

import logging
from dataclasses import replace
from pathlib import Path

import pytest
from embeddings_falsos import EmbeddingsFalsos, vector_falso

from agente.application.conocimiento import IndexacionPeriodica
from agente.domain.conocimiento import (
    TextoOficial,
    corresponde_al_decreto,
    cuentas_de_ingreso,
    fragmentos,
    huella,
    items_vigentes,
    nombres_coinciden,
    similitud_coseno,
    texto_fragmento,
    texto_oficial_que_corresponde,
    texto_para_llm,
)
from agente.infrastructure.conocimiento.embeddings import DIMENSIONES, ErrorEmbeddings
from agente.infrastructure.conocimiento.textos_oficiales import cargar_textos_oficiales

RAIZ = Path(__file__).resolve().parents[2]
OFICIAL_4135 = TextoOficial(
    "4135",
    "COMERCIO AL POR MAYOR Y AL POR MENOR",
    "Registra el valor de los ingresos obtenidos por el ente económico en las actividades de compra, venta.",
    "a. Por la cancelación de saldos al cierre del ejercicio.",
    "a. Por el valor de los ingresos por venta\nb. Otro ítem",
    "b Por el valor de los ajustes por inflación.",
)


def test_el_fragmento_lleva_el_texto_oficial_y_las_reglas_activas(catalogo):
    texto = texto_fragmento("4135", catalogo, OFICIAL_4135)
    lineas = texto.splitlines()
    assert lineas[0] == "Cuenta 4135: COMERCIO AL POR MAYOR Y AL POR MENOR."
    assert "Nombre en el catálogo: COMERCIO AL POR MAYOR." in lineas
    assert f"Descripción: {OFICIAL_4135.descripcion}" in lineas
    assert "Dinámica, créditos: a. Por el valor de los ingresos por venta; b. Otro ítem" in lineas
    assert "Dinámica, débitos: a. Por la cancelación de saldos al cierre del ejercicio." in lineas
    assert not any(linea.startswith("Dinámica:") for linea in lineas)  # solo tenía el ajuste por inflación
    (regla,) = [r for r in catalogo.reglas if r.cuenta_ingreso == "4135"]
    assert any(linea.startswith(f"Regla {regla.codigo}: {regla.descripcion}. Palabras clave: ") for linea in lineas)


def test_la_dinamica_indexada_excluye_los_ajustes_por_inflacion():
    # Derogados por el artículo 7 del Decreto 1536 de 2007; un ítem puede seguir en la línea siguiente.
    texto = "\n".join(
        [
            "a Por el valor de los ingresos.",
            "b) Por el valor de los ajustes por inflación,",
            "cuando sea aplicable.",
            "c. Por el valor de los ajustes por menor valor",
            "d Por el valor del ajuste por inflación.",
            "G Por el valor de los ajustes por Inflacion",
        ]
    )
    vigentes = items_vigentes(texto)
    assert vigentes == ["a Por el valor de los ingresos.", "c. Por el valor de los ajustes por menor valor"]


def test_el_csv_conserva_los_ajustes_por_inflacion_pero_el_fragmento_no(catalogo):
    oficiales = cargar_textos_oficiales(RAIZ / "data" / "puc" / "descripciones_puc.csv")
    assert "ajustes por inflación" in oficiales["4135"].dinamica_sin_columna
    assert "inflación" not in texto_fragmento("4135", catalogo, oficiales["4135"]).split("Dinámica", 1)[1]


def test_sin_texto_oficial_solo_el_catalogo_y_las_reglas(catalogo):
    texto = texto_fragmento("1105", catalogo, None)
    assert texto == "Cuenta 1105: CAJA."  # nada inventado


def test_un_fragmento_por_cuenta_y_las_candidatas_de_ingreso(catalogo):
    todos = fragmentos(catalogo, {})
    assert [f.codigo for f in todos] == sorted(c.codigo for c in catalogo.cuentas)
    ingreso = cuentas_de_ingreso(catalogo)
    assert "4135" in ingreso and "1105" not in ingreso and "4175" not in ingreso  # 4175 es DEBITO


def test_la_huella_cambia_con_el_texto_o_el_modelo():
    assert huella("a", "m1") == huella("a", "m1")
    assert huella("a", "m1") != huella("b", "m1")
    assert huella("a", "m1") != huella("a", "m2")


def test_los_textos_oficiales_del_csv(tmp_path):
    oficiales = cargar_textos_oficiales(RAIZ / "data" / "puc" / "descripciones_puc.csv")
    assert oficiales["4135"].nombre_oficial == "COMERCIO AL POR MAYOR Y AL POR MENOR"
    assert "ente económico" in oficiales["4135"].descripcion
    assert oficiales["110505"].descripcion_de_la_cuenta == "1105"  # una subcuenta usa la de su cuenta
    assert cargar_textos_oficiales(tmp_path / "no-existe.csv") == {}


def test_el_generador_falso_es_determinista_y_parecido_por_palabras():
    assert len(vector_falso("venta de mercancía")) == DIMENSIONES
    assert vector_falso("Venta de mercancía") == vector_falso("venta de mercancia")
    parecida = similitud_coseno(vector_falso("venta de mercancía"), vector_falso("mercancía para la venta"))
    distinta = similitud_coseno(vector_falso("venta de mercancía"), vector_falso("hospedaje en hotel"))
    assert parecida > 0.5 > distinta


def test_la_indexacion_periodica_respeta_el_intervalo_y_no_detiene_el_proceso(caplog):
    reloj = [0.0]
    llamadas = []

    def indexar():
        llamadas.append(reloj[0])
        if len(llamadas) == 2:
            raise ErrorEmbeddings("sin modelo")

    tarea = IndexacionPeriodica(indexar, intervalo=60, reloj=lambda: reloj[0])
    assert tarea.revisar() is True
    reloj[0] = 30
    assert tarea.revisar() is False
    reloj[0] = 61
    with caplog.at_level(logging.ERROR, logger="agente.conocimiento"):
        assert tarea.revisar() is True
    assert llamadas == [0.0, 61] and "sin modelo" in caplog.text


def test_el_generador_falso_puede_fallar():
    with pytest.raises(ErrorEmbeddings):
        EmbeddingsFalsos(falla=True).vectores(["x"])


def test_precalentar_carga_el_modelo_una_vez_en_segundo_plano(monkeypatch, caplog):
    from types import SimpleNamespace

    import agente.infrastructure.conocimiento.embeddings as embeddings
    from agente.application.conocimiento import precalentar_en_segundo_plano

    cargas = []

    class Falso:
        def precalentar(self):
            cargas.append(1)

    monkeypatch.setattr(embeddings, "generador_por_defecto", lambda: Falso())
    assert precalentar_en_segundo_plano(SimpleNamespace(precalentar_embeddings=False)) is None
    with caplog.at_level(logging.INFO, logger="agente.conocimiento"):
        hilo = precalentar_en_segundo_plano(SimpleNamespace(precalentar_embeddings=True))
        hilo.join(timeout=5)
    assert cargas == [1] and "Modelo de embeddings listo" in caplog.text


def test_las_pruebas_nunca_precalientan_el_modelo_real():
    from agente.config import get_settings

    assert get_settings().precalentar_embeddings is False


# --- ¿El texto del decreto corresponde a la cuenta del catálogo del experto? ---------------------------------


def _oficiales_del_repositorio():
    return cargar_textos_oficiales(RAIZ / "data" / "puc" / "descripciones_puc.csv")


@pytest.mark.parametrize(
    ("catalogo_", "oficial", "coinciden"),
    [
        ("COMERCIO AL POR MAYOR", "COMERCIO AL POR MAYOR Y AL POR MENOR", True),
        ("MERCADERIAS", "MERCANCIAS NO FABRICADAS POR LA EMPRESA", True),  # mismas 5 primeras letras
        ("SERVICIOS VARIOS", "DIVIDENDOS Y PARTICIPACIONES", False),
        ("Otros productos", "PRODUCTOS EXTRAIDOS Y/O PROCESADOS", False),  # la mitad no basta: debe ser más
        ("Caja", "", False),
    ],
)
def test_comparacion_de_nombres(catalogo_, oficial, coinciden):
    assert nombres_coinciden(catalogo_, oficial) is coinciden


def test_cuentas_cuyo_texto_del_decreto_no_corresponde_al_catalogo_del_experto(catalogo):
    oficiales = _oficiales_del_repositorio()
    con_texto = [c.codigo for c in catalogo.cuentas if c.codigo in oficiales and oficiales[c.codigo].descripcion]
    no_corresponden = [c for c in con_texto if not corresponde_al_decreto(c, catalogo, oficiales)]
    # La lista que revisó el contador (Fase 6B). 1110 corresponde por la excepción de correspondencia_decreto.csv,
    # y con ella sus subcuentas 111006 y 111011; 111005 no, porque su nombre oficial es MONEDA NACIONAL.
    assert sorted(no_corresponden) == sorted(
        ["111005", "143010", "170502", "171004", "171010", "290505", "290510", "4215", "421505", "421508", "530530"]
    )
    assert all(corresponde_al_decreto(c, catalogo, oficiales) for c in ("1110", "111006", "111011", "4135", "1435"))


def test_sin_la_excepcion_1110_no_corresponde_y_arrastra_a_sus_subcuentas(catalogo):
    oficiales = {c: replace(o, corresponde=None) for c, o in _oficiales_del_repositorio().items()}
    assert not any(corresponde_al_decreto(c, catalogo, oficiales) for c in ("1110", "111006", "111011"))


@pytest.mark.parametrize("codigo", ["4215", "421505", "421508", "171004", "530530"])
def test_el_fragmento_de_una_cuenta_que_no_corresponde_lleva_solo_el_catalogo_y_sus_reglas(catalogo, codigo):
    oficiales = _oficiales_del_repositorio()
    (fragmento,) = [f for f in fragmentos(catalogo, oficiales) if f.codigo == codigo]
    nombre = catalogo.obtener(codigo).nombre
    assert fragmento.texto.splitlines()[0] == f"Cuenta {codigo}: {nombre}."
    assert "Descripción" not in fragmento.texto and "Dinámica" not in fragmento.texto
    assert oficiales[codigo].descripcion not in fragmento.texto
    assert texto_para_llm(codigo, catalogo, texto_oficial_que_corresponde(codigo, catalogo, oficiales)) == (
        f"Cuenta {codigo}: {nombre}."
    )


def test_el_fragmento_de_una_cuenta_que_corresponde_conserva_el_texto_del_decreto(catalogo):
    oficiales = _oficiales_del_repositorio()
    (fragmento,) = [f for f in fragmentos(catalogo, oficiales) if f.codigo == "4135"]
    assert fragmento.texto.startswith("Cuenta 4135: COMERCIO AL POR MAYOR Y AL POR MENOR.")
    assert oficiales["4135"].descripcion in fragmento.texto


def test_las_excepciones_se_leen_junto_a_las_descripciones(tmp_path):
    (tmp_path / "descripciones_puc.csv").write_text(
        "codigo,nombre_oficial,descripcion,existe_en_decreto\n1110,BANCOS,Depósitos.,si\n4215,DIVIDENDOS,x,si\n",
        encoding="utf-8",
    )
    (tmp_path / "correspondencia_decreto.csv").write_text(
        "codigo,corresponde,motivo\n1110,si,mismo significado\n4215,no,otro significado\n", encoding="utf-8"
    )
    oficiales = cargar_textos_oficiales(tmp_path / "descripciones_puc.csv")
    assert (oficiales["1110"].corresponde, oficiales["4215"].corresponde) == (True, False)
