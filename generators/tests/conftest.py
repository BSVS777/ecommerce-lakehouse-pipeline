"""Shared fixtures: a small, fast configuration with distinct dirty counts."""
import pytest

from config import Config

SMALL = dict(
    n_vendedores=12,
    n_vendedores_lentos=3,
    n_compradores=120,
    n_productos=60,
    n_productos_baja_conversion=4,
    n_pedidos=600,
    n_resenas=150,
    window_days=30,
    sessions_per_day=60,
    dirty_monto_invalido=3,
    dirty_correo_invalido=4,
    dirty_canal_inconsistente=5,
    dirty_resena_puntaje_invalido=6,
    dirty_resena_producto_inexistente=2,
    dirty_envio_fechas_invertidas=7,
    dirty_eventos_duplicados=8,
)


@pytest.fixture(scope="session")
def small_config() -> Config:
    return Config(**SMALL)
