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
