"""Modelos Pydantic (DTOs) para la gestión de clientes, límites de crédito y estado de cuenta (Fig. 9 a 12)."""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.entidades.enums import (
    CapitalizacionDias,
    EstadoCuota,
    EstadoTransaccion,
    ModalidadPago,
    Moneda,
    PeriodoDias,
    TipoTasa,
)


class ClienteResumenDTO(BaseModel):
    """Fila de la lista de clientes de la tienda (Fig. 9) y vista detalle."""

    cliente_id: int
    dni: str
    nombres_apellidos: str
    telefono: str
    direccion: str
    username: str | None = None
    email: str | None = None

    moneda: Moneda
    limite_credito: Decimal
    saldo_deudor: Decimal
    disponible: Decimal
    plazo_max_meses: int

    dia_corte: int
    hora_corte: time
    dia_pago: int

    tipo_tasa_comp: TipoTasa
    tasa_compensatoria: Decimal
    periodo_tasa_comp: PeriodoDias
    capitalizacion_comp: CapitalizacionDias | None = None
    tea_comp_porcentaje: Decimal

    tipo_tasa_mora: TipoTasa
    tasa_moratoria: Decimal
    periodo_tasa_mora: PeriodoDias
    capitalizacion_mora: CapitalizacionDias | None = None
    tea_mora_porcentaje: Decimal

    estado: int
    situacion: str  # AL_DIA | CON_DEUDA | EN_MORA | INACTIVO


class MovimientoEstadoCuentaDTO(BaseModel):
    """Pestaña Movimientos del modal 'Estado de cuenta'."""

    transaccion_id: int
    fecha_hora_compra: datetime
    descripcion: str
    modalidad_pago: ModalidadPago
    num_cuotas: int | None = None
    monto_capital: Decimal
    monto_total: Decimal
    fecha_vencimiento: date
    estado: EstadoTransaccion


class CuotaEstadoCuentaDTO(BaseModel):
    """Pestaña Cuotas del modal 'Estado de cuenta'."""

    plan_id: int
    transaccion_id: int
    numero_cuota: int
    fecha_vencimiento: date
    saldo_inicial: Decimal
    interes_compensatorio: Decimal
    amortizacion: Decimal
    monto_cuota: Decimal
    saldo_final: Decimal
    estado_cuota: EstadoCuota


class PagoEstadoCuentaDTO(BaseModel):
    """Pestaña Pagos del modal 'Estado de cuenta'."""

    pago_id: int
    listado_id: int
    fecha_pago_real: datetime
    monto_pagado: Decimal
    interes_moratorio_pagado: Decimal
    interes_comp_pagado: Decimal
    capital_pagado: Decimal


class EstadoCuentaClienteDTO(BaseModel):
    """Modal 'Estado de cuenta' del cliente (resumen + Movimientos, Cuotas y Pagos)."""

    cliente_id: int
    nombres_apellidos: str
    dni: str
    moneda: Moneda
    deuda_total: Decimal
    limite_credito: Decimal
    disponible: Decimal
    proximo_pago: date | None = None
    situacion: str
    movimientos: list[MovimientoEstadoCuentaDTO]
    cuotas: list[CuotaEstadoCuentaDTO]
    pagos: list[PagoEstadoCuentaDTO]


# Mismos límites que las columnas: montos decimal(12,2) y tasas decimal(10,7).
Monto = Annotated[Decimal, Field(max_digits=12, decimal_places=2)]
TasaPorcentaje = Annotated[Decimal, Field(max_digits=10, decimal_places=7)]
PlazoMeses = Annotated[int, Field(le=120, description="Plazo máximo en meses (hasta 120)")]
# Quita los espacios de los extremos antes de medir el largo.
Nombre = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)]
Direccion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
Correo = Annotated[str, StringConstraints(strip_whitespace=True, max_length=100, pattern=r"^([^\s@]+@[^\s@]+\.[^\s@]+)?$")]


class VistaPreviaTasasEntradaDTO(BaseModel):
    """Datos para previsualizar las TEA calculadas y contrastarlas con los topes BCRP (Fig. 10-11)."""

    moneda: Moneda = Field(default=Moneda.PEN)

    tipo_tasa_comp: TipoTasa = Field(default=TipoTasa.EFECTIVA)
    tasa_compensatoria: TasaPorcentaje
    periodo_tasa_comp: PeriodoDias = Field(default=PeriodoDias.ANUAL)
    capitalizacion_comp: CapitalizacionDias | None = None

    tipo_tasa_mora: TipoTasa = Field(default=TipoTasa.EFECTIVA)
    tasa_moratoria: TasaPorcentaje
    periodo_tasa_mora: PeriodoDias = Field(default=PeriodoDias.ANUAL)
    capitalizacion_mora: CapitalizacionDias | None = None


class VistaPreviaTasasRespuestaDTO(BaseModel):
    """Resultado de la vista previa de TEA frente a las tasas máximas del BCRP."""

    moneda: Moneda
    tea_comp_porcentaje: Decimal
    tea_mora_porcentaje: Decimal
    tasa_max_comp_bcrp: Decimal
    tasa_max_mora_bcrp: Decimal
    cumple_bcrp: bool


class RegistrarClienteDTO(BaseModel):
    """Datos para registrar un cliente y sus condiciones de crédito (Fig. 10 y 11)."""

    dni: str = Field(..., description="DNI de 8 dígitos numéricos")
    nombres_apellidos: Nombre
    telefono: str = Field(..., description="Teléfono de 9 dígitos numéricos")
    direccion: Direccion

    moneda: Moneda = Field(default=Moneda.PEN)
    limite_credito: Monto
    plazo_max_meses: PlazoMeses = 6

    dia_corte: int
    hora_corte: time = Field(default=time(23, 59))
    dia_pago: int

    tipo_tasa_comp: TipoTasa = Field(default=TipoTasa.EFECTIVA)
    tasa_compensatoria: TasaPorcentaje
    periodo_tasa_comp: PeriodoDias = Field(default=PeriodoDias.ANUAL)
    capitalizacion_comp: CapitalizacionDias | None = None

    tipo_tasa_mora: TipoTasa = Field(default=TipoTasa.EFECTIVA)
    tasa_moratoria: TasaPorcentaje
    periodo_tasa_mora: PeriodoDias = Field(default=PeriodoDias.ANUAL)
    capitalizacion_mora: CapitalizacionDias | None = None

    # Cuenta de acceso para el portal del cliente
    username: str = Field(..., min_length=3, max_length=20)
    password: str = Field(..., description="Contraseña inicial (mínimo 8 caracteres)")
    email: Correo | None = None


class ActualizarClienteDTO(BaseModel):
    """Datos para editar información de contacto y condiciones de crédito de un cliente."""

    dni: str = Field(..., description="DNI de 8 dígitos numéricos")
    nombres_apellidos: Nombre
    telefono: str = Field(..., description="Teléfono de 9 dígitos numéricos")
    direccion: Direccion
    email: Correo | None = None

    moneda: Moneda = Field(default=Moneda.PEN)
    limite_credito: Monto
    plazo_max_meses: PlazoMeses

    dia_corte: int
    hora_corte: time = Field(default=time(23, 59))
    dia_pago: int

    tipo_tasa_comp: TipoTasa = Field(default=TipoTasa.EFECTIVA)
    tasa_compensatoria: TasaPorcentaje
    periodo_tasa_comp: PeriodoDias = Field(default=PeriodoDias.ANUAL)
    capitalizacion_comp: CapitalizacionDias | None = None

    tipo_tasa_mora: TipoTasa = Field(default=TipoTasa.EFECTIVA)
    tasa_moratoria: TasaPorcentaje
    periodo_tasa_mora: PeriodoDias = Field(default=PeriodoDias.ANUAL)
    capitalizacion_mora: CapitalizacionDias | None = None
