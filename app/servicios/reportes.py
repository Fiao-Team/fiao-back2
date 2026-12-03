"""Datos para los reportes del negocio; todos los importes se preparan aquí."""

import re
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculo.cobro import calcular_atraso
from app.calculo.fechas import dias_del_mes
from app.calculo.redondeo import dividir
from app.config.sesion import Sesion
from app.dto.reportes import (
    ClienteCuentaPorCobrarDTO,
    ClienteEnMoraReporteDTO,
    ClientesEnMoraReporteDTO,
    CuentasPorCobrarReporteDTO,
    EstadoCuentaReporteDTO,
    ListadoEstadoCuentaReporteDTO,
    MovimientoEstadoCuentaReporteDTO,
    TotalesMoraMonedaDTO,
    TotalesReporteMonedaDTO,
)
from app.entidades.acceso import Tienda
from app.entidades.catalogo import Cliente
from app.entidades.cobro import ListadoPago
from app.entidades.enums import (
    EstadoCuota,
    EstadoListado,
    EstadoTransaccion,
    ModalidadPago,
    Moneda,
)
from app.entidades.tipos import ACTIVO
from app.entidades.venta import PlanPago, Transaccion
from app.excepciones.errores import ErrorNegocio, NoEncontrado
from app.servicios import clientes as servicio_clientes
from app.servicios import pagos as servicio_pagos
from app.servicios.listados import _resumen
from app.servicios.reloj_sistema import RelojSistema
from app.servicios.saldos import saldo_deudor_cliente

CERO = Decimal("0.00")
CIEN = Decimal("100")
FORMATO_PERIODO = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def _tienda_id(sesion: Sesion) -> int:
    if sesion.tienda_id is None:
        raise ErrorNegocio("El usuario no administra ninguna tienda.")
    return sesion.tienda_id


def _datos_tienda(db: Session, tienda_id: int) -> tuple[str, str | None, str | None, str]:
    tienda = db.get(Tienda, tienda_id)
    if tienda is None:
        raise NoEncontrado("Tienda no encontrada.")
    return (
        tienda.nombre_comercial,
        tienda.direccion,
        tienda.telefono.strip() if tienda.telefono else None,
        tienda.admin.nombres,
    )


def _periodo(periodo: str | None, tienda_id: int, hoy: date, db: Session) -> str:
    if periodo is None:
        ultima_fecha = db.scalar(
            select(ListadoPago.fecha_corte)
            .join(Cliente)
            .where(Cliente.tienda_id == tienda_id)
            .order_by(ListadoPago.fecha_corte.desc())
            .limit(1)
        )
        return f"{(ultima_fecha or hoy):%Y-%m}"
    coincidencia = FORMATO_PERIODO.fullmatch(periodo)
    if coincidencia is None:
        raise ErrorNegocio(400, "Período no válido. Usa el formato AAAA-MM.")
    return periodo


def _rango_periodo(periodo: str) -> tuple[date, date]:
    anio, mes = map(int, periodo.split("-"))
    return date(anio, mes, 1), date(anio, mes, dias_del_mes(anio, mes))


def estado_cuenta_cliente(
    db: Session,
    sesion: Sesion,
    reloj: RelojSistema,
    cliente_id: int,
    periodo_solicitado: str | None,
) -> EstadoCuentaReporteDTO:
    tienda_id = _tienda_id(sesion)
    cliente = db.scalar(
        select(Cliente).where(
            Cliente.cliente_id == cliente_id,
            Cliente.tienda_id == tienda_id,
        )
    )
    if cliente is None:
        raise NoEncontrado(f"Cliente {cliente_id} no encontrado en su tienda.")

    hoy = reloj.hoy()
    periodo = _periodo(periodo_solicitado, tienda_id, hoy, db)
    estado = servicio_clientes.obtener_estado_cuenta(db, sesion, reloj, cliente_id)
    desde, hasta = _rango_periodo(periodo)
    listados_cliente = db.scalars(
        select(ListadoPago)
        .where(
            ListadoPago.cliente_id == cliente_id,
            ListadoPago.fecha_corte.between(desde, hasta),
        )
        .order_by(ListadoPago.fecha_corte, ListadoPago.listado_id)
    ).all()
    listados_reporte: list[ListadoEstadoCuentaReporteDTO] = []
    fecha_cancelacion_por_transaccion: dict[int, date] = {}
    for listado in listados_cliente:
        resumen = _resumen(listado, hoy)
        listados_reporte.append(
            ListadoEstadoCuentaReporteDTO(
                listado_id=listado.listado_id,
                fecha_pago_pactada=listado.fecha_pago_pactada,
                subtotal=listado.subtotal,
                dias_atraso=resumen["dias_atraso"],
                interes_comp_atraso=resumen["interes_comp_atraso"],
                interes_mora=resumen["interes_mora"],
                estado=resumen["estado"],
                fecha_pago_real=resumen["fecha_pago_real"],
            )
        )
        fecha_pago_real = resumen["fecha_pago_real"]
        if fecha_pago_real is None:
            continue
        for item in listado.items:
            transaccion_id = item.transaccion_id
            if transaccion_id is None and item.plan_id is not None:
                plan = db.get(PlanPago, item.plan_id)
                transaccion_id = plan.transaccion_id if plan else None
            if transaccion_id is not None:
                anterior = fecha_cancelacion_por_transaccion.get(transaccion_id)
                fecha_cancelacion_por_transaccion[transaccion_id] = max(anterior or fecha_pago_real, fecha_pago_real)

    movimientos: list[MovimientoEstadoCuentaReporteDTO] = []
    transacciones = db.scalars(
        select(Transaccion)
        .where(
            Transaccion.cliente_id == cliente_id,
            Transaccion.estado_transaccion != EstadoTransaccion.ANULADA,
        )
        .order_by(Transaccion.fecha_hora_compra)
    ).all()
    for transaccion in transacciones:
        fecha_compra = transaccion.fecha_hora_compra.date()
        if not desde <= fecha_compra <= hasta:
            continue
        nombres = [detalle.producto.nombre for detalle in transaccion.detalles if detalle.producto]
        descripcion = ", ".join(nombres[:3]) or f"Compra #{transaccion.transaccion_id}"
        if len(nombres) > 3:
            descripcion += f" (+{len(nombres) - 3} más)"
        movimientos.append(
            MovimientoEstadoCuentaReporteDTO(
                fecha=fecha_compra,
                detalle=descripcion,
                forma_pago="En cuotas" if transaccion.modalidad_pago == ModalidadPago.EN_MESES else "Fin de mes",
                monto=transaccion.monto_capital,
                dias=transaccion.dias_financiamiento_gracia,
                interes=transaccion.monto_total - transaccion.monto_capital,
                total=transaccion.monto_total,
                estado=transaccion.estado_transaccion,
                fecha_cancelacion=(
                    fecha_cancelacion_por_transaccion.get(transaccion.transaccion_id)
                    if transaccion.estado_transaccion == EstadoTransaccion.PAGADA
                    else None
                ),
            )
        )

    try:
        pago_siguiente = servicio_pagos.preparar_pago(db, tienda_id, cliente_id, hoy)
        total_a_pagar = pago_siguiente.total
        fecha_pago = pago_siguiente.fecha_pago_pactada
        capital_a_pagar = pago_siguiente.capital
        interes_a_pagar = pago_siguiente.interes_compensatorio + pago_siguiente.interes_comp_atraso
        mora_a_pagar = pago_siguiente.interes_mora
    except ErrorNegocio:
        cuotas_pendientes = [
            cuota for cuota in estado.cuotas if cuota.estado_cuota != EstadoCuota.PAGADA
        ]
        cuota_siguiente = min(cuotas_pendientes, key=lambda cuota: cuota.fecha_vencimiento) if cuotas_pendientes else None
        if cuota_siguiente is None:
            total_a_pagar = capital_a_pagar = interes_a_pagar = mora_a_pagar = CERO
            fecha_pago = None
        else:
            total_a_pagar = cuota_siguiente.monto_cuota
            capital_a_pagar = cuota_siguiente.amortizacion
            interes_a_pagar = cuota_siguiente.interes_compensatorio
            mora_a_pagar = CERO
            fecha_pago = cuota_siguiente.fecha_vencimiento

    cuotas = estado.cuotas
    nombre_tienda, direccion_tienda, telefono_tienda, representante = _datos_tienda(db, tienda_id)
    return EstadoCuentaReporteDTO(
        periodo=periodo,
        nombre_tienda=nombre_tienda,
        direccion_tienda=direccion_tienda,
        telefono_tienda=telefono_tienda,
        representante=representante,
        cliente=servicio_clientes.obtener_cliente(db, sesion, reloj, cliente_id),
        fecha_pago=fecha_pago,
        total_a_pagar=total_a_pagar,
        capital_a_pagar=capital_a_pagar,
        interes_a_pagar=interes_a_pagar,
        mora_a_pagar=mora_a_pagar,
        movimientos=movimientos,
        listados=listados_reporte,
        cuotas=cuotas,
    )


def cuentas_por_cobrar(
    db: Session,
    sesion: Sesion,
    reloj: RelojSistema,
    periodo_solicitado: str | None,
    moneda: Moneda | None,
) -> CuentasPorCobrarReporteDTO:
    tienda_id = _tienda_id(sesion)
    periodo = _periodo(periodo_solicitado, tienda_id, reloj.hoy(), db)
    clientes = db.scalars(
        select(Cliente)
        .where(Cliente.tienda_id == tienda_id, Cliente.estado == ACTIVO)
        .order_by(Cliente.nombres_apellidos)
    ).all()
    if moneda is not None:
        clientes = [cliente for cliente in clientes if cliente.moneda == moneda]

    fecha_ref = min(_rango_periodo(periodo)[1], reloj.hoy())
    filas: list[ClienteCuentaPorCobrarDTO] = []
    for cliente in clientes:
        capital = saldo_deudor_cliente(db, cliente.cliente_id, fecha_ref)
        interes = mora = CERO
        listado = db.scalar(
            select(ListadoPago)
            .where(
                ListadoPago.cliente_id == cliente.cliente_id,
                ListadoPago.estado != EstadoListado.PAGADO,
            )
            .order_by(ListadoPago.fecha_pago_pactada, ListadoPago.listado_id)
            .limit(1)
        )
        if listado is not None:
            atraso = calcular_atraso(
                listado.subtotal,
                dividir(listado.tea_comp_aplicada, CIEN),
                dividir(listado.tea_mora_aplicada, CIEN),
                listado.fecha_pago_pactada,
                fecha_ref,
            )
            interes = sum((item.interes for item in listado.items), CERO) + atraso.I_C
            mora = atraso.M
            proxima_fecha_pago = listado.fecha_pago_pactada
        else:
            fechas_pendientes: list[date] = []
            fecha_cuota = db.scalar(
                select(PlanPago.fecha_vencimiento)
                .join(Transaccion)
                .where(
                    Transaccion.cliente_id == cliente.cliente_id,
                    Transaccion.estado_transaccion == EstadoTransaccion.PENDIENTE,
                    PlanPago.estado_cuota != EstadoCuota.PAGADA,
                )
                .order_by(PlanPago.fecha_vencimiento)
                .limit(1)
            )
            if fecha_cuota is not None:
                fechas_pendientes.append(fecha_cuota)
            fecha_fin_mes = db.scalar(
                select(Transaccion.fecha_vencimiento)
                .where(
                    Transaccion.cliente_id == cliente.cliente_id,
                    Transaccion.estado_transaccion == EstadoTransaccion.PENDIENTE,
                    Transaccion.modalidad_pago == ModalidadPago.FIN_DE_MES,
                )
                .order_by(Transaccion.fecha_vencimiento)
                .limit(1)
            )
            if fecha_fin_mes is not None:
                fechas_pendientes.append(fecha_fin_mes)
            proxima_fecha_pago = min(fechas_pendientes) if fechas_pendientes else None
        total = capital + interes + mora
        filas.append(
            ClienteCuentaPorCobrarDTO(
                cliente_id=cliente.cliente_id,
                cliente=cliente.nombres_apellidos,
                moneda=cliente.moneda,
                capital_pendiente=capital,
                interes=interes,
                mora=mora,
                total=total,
                proxima_fecha_pago=proxima_fecha_pago,
                situacion=("EN_MORA" if mora > CERO else "CON_DEUDA" if capital > CERO else "AL_DIA"),
            )
        )

    nombre_tienda, direccion_tienda, telefono_tienda, representante = _datos_tienda(db, tienda_id)
    monedas = [moneda] if moneda is not None else sorted({fila.moneda for fila in filas}, key=lambda item: item.value)
    return CuentasPorCobrarReporteDTO(
        periodo=periodo,
        fecha_referencia=fecha_ref,
        moneda=moneda,
        nombre_tienda=nombre_tienda,
        direccion_tienda=direccion_tienda,
        telefono_tienda=telefono_tienda,
        representante=representante,
        clientes=filas,
        totales=[
            TotalesReporteMonedaDTO(
                moneda=mon,
                capital=sum((fila.capital_pendiente for fila in filas if fila.moneda == mon), CERO),
                interes=sum((fila.interes for fila in filas if fila.moneda == mon), CERO),
                mora=sum((fila.mora for fila in filas if fila.moneda == mon), CERO),
                total=sum((fila.total for fila in filas if fila.moneda == mon), CERO),
            )
            for mon in monedas
        ],
    )


def clientes_en_mora(
    db: Session,
    sesion: Sesion,
    reloj: RelojSistema,
    moneda: Moneda | None,
) -> ClientesEnMoraReporteDTO:
    tienda_id = _tienda_id(sesion)
    hoy = reloj.hoy()
    stmt = (
        select(ListadoPago)
        .join(Cliente)
        .where(
            Cliente.tienda_id == tienda_id,
            Cliente.estado == ACTIVO,
            ListadoPago.estado != EstadoListado.PAGADO,
            ListadoPago.fecha_pago_pactada < hoy,
        )
        .order_by(ListadoPago.fecha_pago_pactada)
    )
    if moneda is not None:
        stmt = stmt.where(Cliente.moneda == moneda)
    listados = db.scalars(stmt).all()

    filas: list[ClienteEnMoraReporteDTO] = []
    for listado in listados:
        resumen = _resumen(listado, hoy)
        if resumen["estado"] != EstadoListado.VENCIDO:
            continue
        cliente = listado.cliente
        filas.append(
            ClienteEnMoraReporteDTO(
                listado_id=listado.listado_id,
                cliente_id=cliente.cliente_id,
                cliente=cliente.nombres_apellidos,
                telefono=cliente.telefono.strip(),
                moneda=cliente.moneda,
                fecha_pago_pactada=listado.fecha_pago_pactada,
                dias_atraso=resumen["dias_atraso"],
                monto_vencido=listado.subtotal,
                interes_compensatorio=resumen["interes_comp_atraso"],
                mora=resumen["interes_mora"],
                total=listado.subtotal + resumen["interes_comp_atraso"] + resumen["interes_mora"],
            )
        )
    filas.sort(key=lambda fila: (-fila.dias_atraso, fila.fecha_pago_pactada, fila.cliente, fila.listado_id))

    nombre_tienda, direccion_tienda, telefono_tienda, representante = _datos_tienda(db, tienda_id)
    monedas = [moneda] if moneda is not None else sorted({fila.moneda for fila in filas}, key=lambda item: item.value)
    return ClientesEnMoraReporteDTO(
        moneda=moneda,
        fecha_referencia=hoy,
        nombre_tienda=nombre_tienda,
        direccion_tienda=direccion_tienda,
        telefono_tienda=telefono_tienda,
        representante=representante,
        clientes=filas,
        totales=[
            TotalesMoraMonedaDTO(
                moneda=mon,
                vencido=sum((fila.monto_vencido for fila in filas if fila.moneda == mon), CERO),
                interes_compensatorio=sum((fila.interes_compensatorio for fila in filas if fila.moneda == mon), CERO),
                mora=sum((fila.mora for fila in filas if fila.moneda == mon), CERO),
                total=sum((fila.total for fila in filas if fila.moneda == mon), CERO),
            )
            for mon in monedas
        ],
    )
