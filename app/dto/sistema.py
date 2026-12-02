"""DTO de la fecha del sistema."""

from datetime import date

from pydantic import BaseModel


class FechaSistema(BaseModel):
    fecha_real: date
    fecha_simulada: date | None
    hoy: date  # la que usa el negocio


class CambiarFechaEntrada(BaseModel):
    fecha_simulada: date | None  # None = volver a la fecha real


class CambioFechaResultado(FechaSistema):
    listados_generados: int
