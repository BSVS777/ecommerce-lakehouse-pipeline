"""Single source of truth for the group seed and every generator size.

The group seed is the sum of the two team members' student IDs. Every value
can be overridden with an upper-case environment variable of the same name
(e.g. SEED, N_PEDIDOS, DIRTY_MONTO_INVALIDO).
"""
from __future__ import annotations

import os
import random
from dataclasses import dataclass, fields
from datetime import date
from typing import Mapping

STUDENT_IDS = (208540405, 208690460)
GROUP_SEED = sum(STUDENT_IDS)  # 417230865


@dataclass(frozen=True)
class Config:
    seed: int = GROUP_SEED
    # Fixed "today" so datasets do not drift with the wall clock.
    reference_date: date = date(2026, 11, 30)
    window_days: int = 90

    # Entity sizes.
    n_categorias: int = 10
    n_vendedores: int = 50
    n_vendedores_lentos: int = 5
    n_compradores: int = 2000
    n_productos: int = 500
    n_productos_baja_conversion: int = 8  # "high views, low sales" products
    n_pedidos: int = 8000
    n_resenas: int = 3000

    # Clickstream volume (sessions per simulated day).
    sessions_per_day: int = 600

    # Controlled dirty data, consumed later by the quality rules.
    dirty_monto_invalido: int = 5
    dirty_correo_invalido: int = 10
    dirty_canal_inconsistente: int = 20
    dirty_resena_puntaje_invalido: int = 6
    dirty_resena_producto_inexistente: int = 4
    dirty_envio_fechas_invertidas: int = 6
    dirty_eventos_duplicados: int = 50

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Config":
        env = os.environ if env is None else env
        overrides = {}
        for field in fields(cls):
            raw = env.get(field.name.upper())
            if raw is None or raw == "":
                continue
            overrides[field.name] = date.fromisoformat(raw) if field.type in ("date", date) else int(raw)
        return cls(**overrides)


def rng_for(cfg: Config, stream: str) -> random.Random:
    """Independent, reproducible RNG per named stream (no global randomness)."""
    return random.Random(f"{cfg.seed}:{stream}")
