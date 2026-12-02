"""Corte automático: tarea programada cada minuto (como @Scheduled de Spring)."""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from app.config.configuracion import get_settings
from app.config.db import SessionLocal
from app.servicios.cortes import generar_cortes_pendientes
from app.servicios.reloj_sistema import RelojSistema

log = logging.getLogger(__name__)


def revisar_cortes() -> None:
    try:
        with SessionLocal() as db:  # sesión propia: no viene de una petición HTTP
            generados = generar_cortes_pendientes(db, RelojSistema(db).ahora())
            if generados:
                log.info("Corte automático: %s listado(s) generado(s)", generados)
    except Exception:
        log.exception("Error en el corte automático")  # se reintenta al minuto siguiente


def iniciar_corte_automatico() -> BackgroundScheduler:
    zona = ZoneInfo(get_settings().zona_horaria)
    tarea = BackgroundScheduler(timezone=zona)
    tarea.add_job(
        revisar_cortes,
        "interval",
        minutes=1,
        next_run_time=datetime.now(zona),  # también al encender
        max_instances=1,
        coalesce=True,
    )
    tarea.start()
    return tarea
