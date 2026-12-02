"""DTO de listados de pago (Fig. 23 y 24). Tasas en %, montos con 2 decimales."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.entidades.enums import EstadoListado, Moneda


class ListadoResumen(BaseModel):
    listado_id: int
    cliente_id: int
    cliente: str
    moneda: Moneda
    fecha_corte: date
    fecha_pago_pactada: date
    cantidad_items: int
    subtotal: Decimal              # P
    dias_atraso: int
    interes_comp_atraso: Decimal   # I_C
    interes_mora: Decimal          # M
    total: Decimal                 # P + I_C + M
    estado: EstadoListado
    fecha_pago_real: date | None


class ListadosDelPeriodo(BaseModel):
    periodo: str  # AAAA-MM
    listados: list[ListadoResumen]


class ItemListado(BaseModel):
    fecha: date
    descripcion: str
    es_cuota: bool
    monto: Decimal     # C o Ak
    dias: int          # d o 30
    interes: Decimal   # I o Ik
    total: Decimal     # S o Rk


class ListadoDetalle(ListadoResumen):
    fecha_referencia: date  # el atraso se calcula hasta esta fecha (hoy o la del pago)
    tea_comp: Decimal
    tea_mora: Decimal
    items: list[ItemListado]
