"""Base de conocimiento del PUC en PostgreSQL + pgvector, sobre una base temporal, con embeddings falsos."""

import pytest
from embeddings_falsos import EmbeddingsFalsos, vector_falso
from sqlalchemy import select, text

from agente.domain.conocimiento import TextoOficial, cuentas_de_ingreso
from agente.infrastructure.db.conocimiento import RepositorioConocimientoSQL
from agente.infrastructure.db.models import FragmentoPUCModel
from agente.infrastructure.db.repositorio import cargar_catalogo

pytestmark = pytest.mark.integracion

OFICIALES = {
    "4135": TextoOficial("4135", "COMERCIO AL POR MAYOR Y AL POR MENOR", "Venta de mercancías y productos.", "", ""),
    "4140": TextoOficial("4140", "HOTELES Y RESTAURANTES", "Hotelería y servicios de restaurantes.", "", ""),
}


@pytest.fixture
def base(bd_sembrada):
    generador = EmbeddingsFalsos()
    return RepositorioConocimientoSQL(bd_sembrada, generador.modelo), generador, bd_sembrada


def test_indexa_un_fragmento_por_cuenta_y_luego_solo_lo_que_cambia(base):
    repo, generador, fabrica = base
    primero = repo.indexar(generador, OFICIALES)
    with fabrica() as sesion:
        total = len(cargar_catalogo(sesion).cuentas)
        fila = sesion.get(FragmentoPUCModel, "4135")
    assert (len(primero.vectorizados), primero.al_dia) == (total, 0)
    assert fila.texto.startswith("Cuenta 4135: COMERCIO AL POR MAYOR Y AL POR MENOR.")
    assert fila.modelo == generador.modelo
    assert len(fila.embedding) == 384

    assert repo.indexar(generador, OFICIALES).vectorizados == ()  # nada cambió
    # Cambia una regla activa de 4140 (lo que edita el contador): solo ese fragmento se vuelve a vectorizar.
    with fabrica() as sesion, sesion.begin():
        sesion.execute(text("UPDATE regla_clasificacion SET descripcion = 'Otra' WHERE cuenta_codigo = '4140'"))
    assert repo.indexar(generador, OFICIALES).vectorizados == ("4140",)
    # Cambia el modelo: todo se vuelve a vectorizar.
    otro = EmbeddingsFalsos(modelo="falso/otro")
    assert len(repo.indexar(otro, OFICIALES).vectorizados) == total


def test_busca_por_similitud_solo_entre_las_cuentas_pedidas_y_del_mismo_modelo(base):
    repo, generador, fabrica = base
    repo.indexar(generador, OFICIALES)
    with fabrica() as sesion:
        ingreso = cuentas_de_ingreso(cargar_catalogo(sesion))
    encontrados = repo.buscar(vector_falso("restaurantes y hotelería"), 3, ingreso)
    assert encontrados[0].codigo == "4140"
    assert [f.similitud for f in encontrados] == sorted((f.similitud for f in encontrados), reverse=True)
    assert all(f.codigo in ingreso for f in encontrados) and len(encontrados) == 3
    assert -1 <= encontrados[-1].similitud <= encontrados[0].similitud <= 1
    assert repo.buscar(vector_falso("x"), 3, []) == []
    # Vectores de otro modelo no se mezclan.
    assert RepositorioConocimientoSQL(fabrica, "otro/modelo").buscar(vector_falso("hotel"), 3, ingreso) == []


def test_la_columna_embedding_de_las_reglas_ya_no_existe(base):
    _, _, fabrica = base
    with fabrica() as sesion:
        columnas = sesion.execute(
            text("SELECT column_name FROM information_schema.columns WHERE table_name = 'regla_clasificacion'")
        ).scalars().all()
        assert "embedding" not in columnas
        assert sesion.scalars(select(FragmentoPUCModel)).all() == []


def test_clasificacion_con_rag_sobre_postgresql_y_evidencia_guardada(base, catalogo):
    """La búsqueda real de pgvector alimenta al LLM falso; la evidencia queda guardada y en el evento."""
    from decimal import Decimal

    from fabricas import factura

    import agente.application.clasificar_con_nlp as modulo
    from agente.domain.enums import TipoEvento
    from agente.infrastructure.db.transacciones import RepositorioSQL
    from agente.infrastructure.llm.groq_cliente import RespuestaLLM, SugerenciaCuenta

    repo, generador, fabrica = base
    repo.indexar(generador, OFICIALES)
    vistas = []

    def llm(consultas):
        (consulta,) = consultas
        vistas.extend(consulta.candidatas)
        return RespuestaLLM("llm/falso", {consulta.id_linea: SugerenciaCuenta(cuenta="4140", confianza=0.85)})

    contexto = modulo.ContextoNLP(generador, repo, llm, k=5, similitud_minima=0.0)
    f = factura("FV-RAG-1", ("Servicio de hotelería corporativa",))  # ninguna regla la reconoce
    resultado = modulo.clasificar_hibrido(f, catalogo, Decimal("0.80"), contexto=contexto)
    assert "4140" in [c.codigo for c in vistas]  # pgvector la recuperó entre las 5 más parecidas

    transacciones = RepositorioSQL(fabrica, catalogo)
    id_ = transacciones.guardar(resultado)
    (linea,) = transacciones.obtener(id_).detalle_lineas
    assert (linea["estado"], linea["cuenta_ingreso"], linea["confianza"]) == ("CLASIFICADA_LLM", "4140", "0.850")
    assert [f["cuenta"] for f in linea["evidencia"]["fragmentos"]] == [c.codigo for c in vistas]
    clasificada = next(e for e in transacciones.eventos(id_) if e.tipo is TipoEvento.CLASIFICADA)
    assert clasificada.despues["evidencia"][0]["llm"]["cuenta"] == "4140"
    guardada = transacciones.obtener(id_)
    assert guardada.duracion_clasificacion_ms == resultado.tiempos.total_ms  # columnas de la 0012
    assert (guardada.duracion_llm_ms, guardada.duracion_embeddings_ms) == (
        resultado.tiempos.llm_ms,
        resultado.tiempos.embeddings_ms,
    )


def test_una_cuenta_inactiva_pierde_su_fragmento_y_ninguna_busqueda_la_devuelve(base):
    repo, generador, fabrica = base
    repo.indexar(generador, OFICIALES)
    with fabrica() as sesion, sesion.begin():
        sesion.execute(text("UPDATE cuenta_puc SET activa = false WHERE codigo = '4140'"))
        sesion.execute(text("UPDATE regla_clasificacion SET activa = false WHERE cuenta_codigo = '4140'"))
    repo.indexar(generador, OFICIALES)
    with fabrica() as sesion:
        assert sesion.get(FragmentoPUCModel, "4140") is None
        ingreso = cuentas_de_ingreso(cargar_catalogo(sesion))
    assert "4140" not in ingreso
    assert all(f.codigo != "4140" for f in repo.buscar(vector_falso("restaurantes y hotelería"), 9, ingreso))
