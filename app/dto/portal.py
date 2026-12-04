"""Modelos de salida del portal del cliente autenticado."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from app.entidades.enums import EstadoCuota, EstadoListado, Moneda


class PortalInicioDTO(BaseModel):
    cliente_id: int
    nombres_apellidos: str
    moneda: Moneda
    deuda_total: Decimal
    limite_credito: Decimal
    disponible: Decimal
    porcentaje_credito_usado: int
    proximo_pago: date | None = None
    proximo_pago_monto: Decimal
    dias_atraso: int = 0  # del listado más antiguo sin pagar (4.9)
    cuotas_pagadas: int
    cuotas_total: int
    tienda: str
    direccion_tienda: str | None = None
    telefono_tienda: str | None = None


class PortalItemCuentaDTO(BaseModel):
    fecha: date
    descripcion: str
    es_cuota: bool
    monto: Decimal
    interes: Decimal
    total: Decimal
    fecha_pago: date


class PortalListadoCuentaDTO(BaseModel):
    listado_id: int
    periodo: str
    fecha_pago_pactada: date
    fecha_pago_real: datetime | None = None
    dias_atraso: int
    total: Decimal
    estado: EstadoListado
    items: list[PortalItemCuentaDTO]


class PortalMovimientoSinCorteDTO(BaseModel):
    fecha: datetime
    descripcion: str
    es_cuota: bool
    monto: Decimal
    interes: Decimal
    total: Decimal
    fecha_pago: date


class PortalCuentaDTO(BaseModel):
    moneda: Moneda
    listados: list[PortalListadoCuentaDTO]
    pendientes_de_corte: list[PortalMovimientoSinCorteDTO]


class PortalCuotaDTO(BaseModel):
    plan_id: int
    numero_cuota: int
    fecha_vencimiento: date
    saldo_inicial: Decimal
    interes: Decimal
    amortizacion: Decimal
    monto_cuota: Decimal
    saldo_final: Decimal
    estado: EstadoCuota


class PortalCompraCuotasDTO(BaseModel):
    transaccion_id: int
    descripcion: str
    moneda: Moneda
    fecha_proxima_cuota: date | None = None
    saldo_pendiente: Decimal
    cuotas_pagadas: int
    cuotas_total: int
    porcentaje_pagado: int
    cuotas: list[PortalCuotaDTO]


class PortalPagoDTO(BaseModel):
    pago_id: int
    listado_id: int
    fecha_pago: datetime
    fecha_pago_pactada: date
    dias_atraso: int
    moneda: Moneda
    total: Decimal
    mora: Decimal
    interes: Decimal
    capital: Decimal
    disponible: Decimal  # nuevo disponible a la fecha del pago (GenerarComprobante)
