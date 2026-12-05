"""Pagos: PrepararPago, RegistrarPago y GenerarComprobante (pseudocódigo 4.7)."""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calculo.cobro import Atraso, calcular_atraso, imputar_pago
from app.calculo.redondeo import dividir
from app.config.auditoria import registrar_auditoria
from app.dto.pagos import ClientePorCobrar, Comprobante, PreparacionPago, RegistrarPagoEntrada
from app.entidades.catalogo import Cliente
from app.entidades.cobro import ListadoPago, Pago
from app.entidades.enums import EstadoCuota, EstadoListado, EstadoTransaccion
from app.entidades.venta import PlanPago, Transaccion
from app.excepciones.errores import ErrorNegocio
from app.servicios.reloj_sistema import RelojSistema
from app.servicios.saldos import saldo_deudor_cliente, saldo_deudor_cliente_a_fecha
from app.servicios.ventas import _dinero

CERO = Decimal("0.00")
CIEN = Decimal(100)


def _sin_pagar(cliente_id: int):
    return select(ListadoPago).where(
        ListadoPago.cliente_id == cliente_id, ListadoPago.estado != EstadoListado.PAGADO
    )


def _atraso(listado: ListadoPago, fecha: date) -> Atraso:
    return calcular_atraso(
        listado.subtotal,
        dividir(listado.tea_comp_aplicada, CIEN),
        dividir(listado.tea_mora_aplicada, CIEN),
        listado.fecha_pago_pactada,
        fecha,
    )


def _de_la_tienda(cliente: Cliente | None, tienda_id: int) -> Cliente:
    if cliente is None or cliente.tienda_id != tienda_id:
        raise ErrorNegocio(403, "Acceso denegado")
    return cliente


def clientes_por_cobrar(db: Session, tienda_id: int) -> list[ClientePorCobrar]:
    filas = db.execute(
        select(Cliente, func.count(ListadoPago.listado_id))
        .join(ListadoPago, ListadoPago.cliente_id == Cliente.cliente_id)
        .where(Cliente.tienda_id == tienda_id, ListadoPago.estado != EstadoListado.PAGADO)
        .group_by(Cliente.cliente_id)
        .order_by(Cliente.nombres_apellidos)
    ).all()
    return [
        ClientePorCobrar(
            cliente_id=c.cliente_id, nombres_apellidos=c.nombres_apellidos,
            moneda=c.moneda, listados_pendientes=n,
        )
        for c, n in filas
    ]


def preparar_pago(db: Session, tienda_id: int, cliente_id: int, hoy: date) -> PreparacionPago:
    """PrepararPago: se cobra primero el listado más antiguo sin pagar."""
    cliente = _de_la_tienda(db.get(Cliente, cliente_id), tienda_id)
    pendientes = db.scalars(_sin_pagar(cliente_id).order_by(ListadoPago.fecha_pago_pactada)).all()
    if not pendientes:
        raise ErrorNegocio(400, "El cliente no tiene deudas por pagar")

    listado = pendientes[0]
    atraso = _atraso(listado, hoy)
    return PreparacionPago(
        cliente_id=cliente.cliente_id,
        cliente=cliente.nombres_apellidos,
        moneda=cliente.moneda,
        listado_id=listado.listado_id,
        fecha_corte=listado.fecha_corte,
        fecha_pago_pactada=listado.fecha_pago_pactada,
        fecha_pago_efectiva=hoy,
        dias_atraso=atraso.dm,
        capital=sum((i.monto for i in listado.items), CERO),
        interes_compensatorio=sum((i.interes for i in listado.items), CERO),
        interes_comp_atraso=atraso.I_C,
        interes_mora=atraso.M,
        total=listado.subtotal + atraso.I_C + atraso.M,
        otros_listados_pendientes=len(pendientes) - 1,
    )


def _comprobante(db: Session, pago: Pago, recien_pagado: bool = False) -> Comprobante:
    listado = pago.listado
    cliente = listado.cliente
    return Comprobante(
        pago_id=pago.pago_id,
        tienda=cliente.tienda.nombre_comercial,
        cliente=cliente.nombres_apellidos,
        moneda=cliente.moneda,
        fecha_pago=pago.fecha_pago_real,
        listado_id=listado.listado_id,
        fecha_corte=listado.fecha_corte,
        dias_atraso=listado.dias_mora,
        total=pago.monto_pagado,
        mora=pago.interes_moratorio_pagado,
        interes=pago.interes_comp_pagado,
        capital=pago.capital_pagado,
        # Al reimprimir se usa el saldo de ese día, para que no cambie con pagos posteriores.
        disponible=cliente.limite_credito - (
            saldo_deudor_cliente(db, cliente.cliente_id, pago.fecha_pago_real.date())
            if recien_pagado
            else saldo_deudor_cliente_a_fecha(
                db, cliente.cliente_id, pago.fecha_pago_real.date(), hasta=pago.fecha_pago_real
            )
        ),
    )


def registrar_pago(
    db: Session,
    tienda_id: int,
    usuario_id: int,
    datos: RegistrarPagoEntrada,
    reloj: RelojSistema,
    ip: str | None = None,
) -> Comprobante:
    """RegistrarPago: solo pagos completos del listado más antiguo, en una sola transacción."""
    # Bloquea el listado: dos cobros al mismo tiempo no pueden pagarlo dos veces.
    listado = db.get(ListadoPago, datos.listado_id, with_for_update=True)
    cliente = _de_la_tienda(listado.cliente if listado else None, tienda_id)
    if listado.estado == EstadoListado.PAGADO:
        raise ErrorNegocio(400, "Este listado ya fue pagado")
    mas_antiguo = db.scalar(
        _sin_pagar(cliente.cliente_id)
        .where(ListadoPago.fecha_pago_pactada < listado.fecha_pago_pactada)
        .limit(1)
    )
    if mas_antiguo is not None:
        raise ErrorNegocio(400, "Primero debe pagarse el listado más antiguo")

    ahora = reloj.ahora()
    atraso = _atraso(listado, ahora.date())
    total = listado.subtotal + atraso.I_C + atraso.M
    if datos.monto_pagado != total:
        # Un monto mayor o negativo no es un pago parcial: el mensaje debe decir qué se espera.
        motivo = "No se aceptan pagos parciales" if 0 < datos.monto_pagado < total else "Solo se acepta el pago completo"
        raise ErrorNegocio(400, f"{motivo}. El monto debe ser {_dinero(cliente.moneda, total)}")

    # Imputación: mora -> interés compensatorio -> capital.
    imputacion = imputar_pago(
        [i.interes for i in listado.items], [i.monto for i in listado.items], atraso
    )
    pago = Pago(
        listado_id=listado.listado_id,
        fecha_pago_real=ahora,
        monto_pagado=total,
        interes_moratorio_pagado=imputacion.mora,
        interes_comp_pagado=imputacion.interes,
        capital_pagado=imputacion.capital,
    )
    db.add(pago)

    listado.estado = EstadoListado.PAGADO
    listado.dias_mora = atraso.dm
    listado.interes_comp_atraso = atraso.I_C
    listado.interes_mora = atraso.M
    listado.total = total

    for item in listado.items:
        if item.transaccion_id is not None:
            db.get(Transaccion, item.transaccion_id).estado_transaccion = EstadoTransaccion.PAGADA
        else:
            cuota = db.get(PlanPago, item.plan_id)
            cuota.estado_cuota = EstadoCuota.PAGADA
            compra = cuota.transaccion
            # La compra en meses queda pagada con su última cuota.
            if all(c.estado_cuota == EstadoCuota.PAGADA for c in compra.cuotas):
                compra.estado_transaccion = EstadoTransaccion.PAGADA

    db.flush()
    registrar_auditoria(db, usuario_id, "PAGO", "pagos", pago.pago_id, ip)
    db.commit()
    db.refresh(pago)
    return _comprobante(db, pago, recien_pagado=True)


def comprobante(db: Session, tienda_id: int, pago_id: int) -> Comprobante:
    pago = db.get(Pago, pago_id)
    _de_la_tienda(pago.listado.cliente if pago else None, tienda_id)
    return _comprobante(db, pago)
