"""DTO de pagos (Fig. 20, 21 y 22). Montos con 2 decimales."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from app.entidades.enums import Moneda


class ClientePorCobrar(BaseModel):
    cliente_id: int
    nombres_apellidos: str
    moneda: Moneda
    listados_pendientes: int


class PreparacionPago(BaseModel):
    """PrepararPago: el listado más antiguo sin pagar y su total a hoy."""

    cliente_id: int
    cliente: str
    moneda: Moneda
    listado_id: int
    fecha_corte: date
    fecha_pago_pactada: date
    fecha_pago_efectiva: date   # hoy, según RelojSistema
    dias_atraso: int
    capital: Decimal            # C de las compras + Ak de las cuotas
    interes_compensatorio: Decimal  # I de las compras + Ik de las cuotas
    interes_comp_atraso: Decimal    # I_C
    interes_mora: Decimal           # M
    total: Decimal
    otros_listados_pendientes: int


class RegistrarPagoEntrada(BaseModel):
    listado_id: int
    monto_pagado: Decimal


class Comprobante(BaseModel):
    """GenerarComprobante (Fig. 22). La imputación va en orden: mora, interés, capital."""

    pago_id: int
    tienda: str
    cliente: str
    moneda: Moneda
    fecha_pago: datetime
    listado_id: int
    fecha_corte: date
    dias_atraso: int
    total: Decimal
    mora: Decimal
    interes: Decimal   # compensatorio del período + por atraso
    capital: Decimal
    disponible: Decimal  # nuevo disponible = límite - saldo deudor a la fecha del pago
