"""Modelos de salida para los reportes del administrador del negocio."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.dto.clientes import ClienteResumenDTO, CuotaEstadoCuentaDTO
from app.entidades.enums import EstadoListado, EstadoTransaccion, Moneda


class MovimientoEstadoCuentaReporteDTO(BaseModel):
    fecha: date
    detalle: str
    forma_pago: str
    monto: Decimal
    dias: int
    interes: Decimal
    total: Decimal
    estado: EstadoTransaccion
    fecha_cancelacion: date | None = None


class ListadoEstadoCuentaReporteDTO(BaseModel):
    listado_id: int
    fecha_pago_pactada: date
    subtotal: Decimal
    dias_atraso: int
    interes_comp_atraso: Decimal
    interes_mora: Decimal
    estado: EstadoListado
    fecha_pago_real: date | None = None


class EstadoCuentaReporteDTO(BaseModel):
    periodo: str
    nombre_tienda: str
    direccion_tienda: str | None = None
    telefono_tienda: str | None = None
    representante: str
    cliente: ClienteResumenDTO
    fecha_pago: date | None = None
    total_a_pagar: Decimal
    capital_a_pagar: Decimal
    interes_a_pagar: Decimal
    mora_a_pagar: Decimal
    movimientos: list[MovimientoEstadoCuentaReporteDTO]
    listados: list[ListadoEstadoCuentaReporteDTO]
    cuotas: list[CuotaEstadoCuentaDTO]


class ClienteCuentaPorCobrarDTO(BaseModel):
    cliente_id: int
    cliente: str
    moneda: Moneda
    capital_pendiente: Decimal
    interes: Decimal
    mora: Decimal
    total: Decimal
    proxima_fecha_pago: date | None = None
    situacion: str


class TotalesReporteMonedaDTO(BaseModel):
    moneda: Moneda
    capital: Decimal
    interes: Decimal
    mora: Decimal
    total: Decimal


class CuentasPorCobrarReporteDTO(BaseModel):
    periodo: str
    fecha_referencia: date
    moneda: Moneda | None = None
    nombre_tienda: str
    direccion_tienda: str | None = None
    telefono_tienda: str | None = None
    representante: str
    clientes: list[ClienteCuentaPorCobrarDTO]
    totales: list[TotalesReporteMonedaDTO]


class ClienteEnMoraReporteDTO(BaseModel):
    listado_id: int
    cliente_id: int
    cliente: str
    telefono: str
    moneda: Moneda
    fecha_pago_pactada: date
    dias_atraso: int
    monto_vencido: Decimal
    interes_compensatorio: Decimal
    mora: Decimal
    total: Decimal


class TotalesMoraMonedaDTO(BaseModel):
    moneda: Moneda
    vencido: Decimal
    interes_compensatorio: Decimal
    mora: Decimal
    total: Decimal


class ClientesEnMoraReporteDTO(BaseModel):
    moneda: Moneda | None = None
    fecha_referencia: date
    nombre_tienda: str
    direccion_tienda: str | None = None
    telefono_tienda: str | None = None
    representante: str
    clientes: list[ClienteEnMoraReporteDTO]
    totales: list[TotalesMoraMonedaDTO]
