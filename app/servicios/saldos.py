"""SaldoDeudor (pseudocódigo 4.1) leído de la base de datos.

Solo junta los datos de las compras pendientes del cliente; la fórmula está
en app/calculo/cobro.py (saldo_deudor) y no se repite aquí.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculo.cobro import CompraEnMesesPendiente, saldo_deudor
from app.entidades.catalogo import Cliente
from app.entidades.cobro import DetalleListadoPago, ListadoPago, Pago
from app.entidades.enums import EstadoCuota, EstadoTransaccion, ModalidadPago
from app.entidades.venta import Transaccion


def saldo_deudor_cliente(db: Session, cliente_id: int, fecha: date) -> Decimal:
    """Capital pendiente del cliente a una fecha (sin intereses por devengar)."""
    pendientes = db.scalars(
        select(Transaccion).where(
            Transaccion.cliente_id == cliente_id,
            Transaccion.estado_transaccion == EstadoTransaccion.PENDIENTE,
        )
    ).all()

    fin_de_mes = [t.monto_capital for t in pendientes if t.modalidad_pago == ModalidadPago.FIN_DE_MES]
    en_meses = [
        CompraEnMesesPendiente(
            C=t.monto_capital,
            C_prima=t.deuda_capitalizada,
            fecha_pago=t.fecha_vencimiento,  # fecha de pago de referencia (fin de la gracia)
            amortizaciones_pagadas=[
                c.amortizacion for c in t.cuotas if c.estado_cuota == EstadoCuota.PAGADA
            ],
        )
        for t in pendientes
        if t.modalidad_pago == ModalidadPago.EN_MESES
    ]
    return saldo_deudor(fin_de_mes, en_meses, fecha)


def _componentes_saldo_a_fecha(
    db: Session, cliente_id: int, fecha: date, hasta: datetime | None = None
) -> tuple[list[Transaccion], set[int], set[int]]:
    """Compras y pagos que ya existían al cierre, sin depender de estados actuales.
    Con `hasta` se cuenta solo lo ocurrido hasta ese momento exacto (no todo el día)."""

    def ya_ocurrio(momento: datetime) -> bool:
        return momento <= hasta if hasta is not None else momento.date() <= fecha

    transacciones = [
        transaccion
        for transaccion in db.scalars(
            select(Transaccion).where(Transaccion.cliente_id == cliente_id)
        ).all()
        if ya_ocurrio(transaccion.fecha_hora_compra)
        and transaccion.estado_transaccion != EstadoTransaccion.ANULADA
    ]
    transaccion_ids = {transaccion.transaccion_id for transaccion in transacciones}
    pagos_fin_de_mes: set[int] = set()
    planes_pagados: set[int] = set()
    if not transaccion_ids:
        return transacciones, pagos_fin_de_mes, planes_pagados

    pagos = db.execute(
        select(DetalleListadoPago.transaccion_id, DetalleListadoPago.plan_id, Pago.fecha_pago_real)
        .join(ListadoPago, ListadoPago.listado_id == DetalleListadoPago.listado_id)
        .join(Pago, Pago.listado_id == ListadoPago.listado_id)
        .where(ListadoPago.cliente_id == cliente_id)
    ).all()
    for transaccion_id, plan_id, fecha_pago_real in pagos:
        if not ya_ocurrio(fecha_pago_real):
            continue
        if transaccion_id in transaccion_ids:
            pagos_fin_de_mes.add(transaccion_id)
        if plan_id is not None:
            planes_pagados.add(plan_id)
    return transacciones, pagos_fin_de_mes, planes_pagados


def saldo_deudor_cliente_a_fecha(
    db: Session, cliente_id: int, fecha: date, hasta: datetime | None = None
) -> Decimal:
    """Capital pendiente al cierre, aunque las compras se hayan pagado después."""
    transacciones, pagos_fin_de_mes, planes_pagados = _componentes_saldo_a_fecha(db, cliente_id, fecha, hasta)
    compras_fin_de_mes = [
        transaccion.monto_capital
        for transaccion in transacciones
        if transaccion.modalidad_pago == ModalidadPago.FIN_DE_MES
        and transaccion.transaccion_id not in pagos_fin_de_mes
    ]
    compras_en_meses = [
        CompraEnMesesPendiente(
            C=transaccion.monto_capital,
            C_prima=transaccion.deuda_capitalizada or transaccion.monto_capital,
            fecha_pago=transaccion.fecha_vencimiento,
            amortizaciones_pagadas=[
                cuota.amortizacion for cuota in transaccion.cuotas if cuota.plan_id in planes_pagados
            ],
        )
        for transaccion in transacciones
        if transaccion.modalidad_pago == ModalidadPago.EN_MESES
    ]
    return saldo_deudor(compras_fin_de_mes, compras_en_meses, fecha)


def fechas_pendientes_cliente_a_fecha(db: Session, cliente_id: int, fecha: date) -> list[date]:
    """Fechas de obligaciones que seguían abiertas al cierre del reporte."""
    transacciones, pagos_fin_de_mes, planes_pagados = _componentes_saldo_a_fecha(db, cliente_id, fecha)
    fechas: list[date] = []
    for transaccion in transacciones:
        if transaccion.modalidad_pago == ModalidadPago.FIN_DE_MES:
            if transaccion.transaccion_id not in pagos_fin_de_mes:
                fechas.append(transaccion.fecha_vencimiento)
        else:
            fechas.extend(
                cuota.fecha_vencimiento
                for cuota in transaccion.cuotas
                if cuota.plan_id not in planes_pagados
            )
    return fechas


def disponible_cliente(db: Session, cliente: Cliente, fecha: date) -> Decimal:
    """Crédito disponible = límite - saldo deudor."""
    return cliente.limite_credito - saldo_deudor_cliente(db, cliente.cliente_id, fecha)
