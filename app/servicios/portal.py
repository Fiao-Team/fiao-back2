"""Consultas del portal del cliente; todas derivan su identidad del token."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.sesion import Sesion
from app.dto.clientes import ClienteResumenDTO
from app.dto.portal import (
    PortalCompraCuotasDTO,
    PortalCuentaDTO,
    PortalCuotaDTO,
    PortalInicioDTO,
    PortalItemCuentaDTO,
    PortalListadoCuentaDTO,
    PortalMovimientoSinCorteDTO,
    PortalPagoDTO,
)
from app.entidades.catalogo import Cliente
from app.entidades.cobro import ListadoPago, Pago
from app.entidades.enums import EstadoCuota, EstadoListado, EstadoTransaccion, ModalidadPago
from app.entidades.venta import PlanPago, Transaccion
from app.excepciones.errores import AccesoDenegado, ErrorNegocio
from app.servicios import clientes as servicio_clientes
from app.servicios.listados import _resumen
from app.servicios.reloj_sistema import RelojSistema
from app.servicios.saldos import saldo_deudor_cliente_a_fecha

CERO = Decimal("0.00")


def _cliente_sesion(db: Session, sesion: Sesion) -> Cliente:
    if sesion.cliente_id is None or sesion.tienda_id is None:
        raise AccesoDenegado("La sesión no tiene un cliente asociado.")
    cliente = db.get(Cliente, sesion.cliente_id)
    if cliente is None or cliente.tienda_id != sesion.tienda_id:
        raise AccesoDenegado("La sesión no tiene un cliente asociado.")
    return cliente


def condiciones(db: Session, sesion: Sesion, reloj: RelojSistema) -> ClienteResumenDTO:
    cliente = _cliente_sesion(db, sesion)
    return servicio_clientes.obtener_cliente(db, sesion, reloj, cliente.cliente_id)


def inicio(db: Session, sesion: Sesion, reloj: RelojSistema) -> PortalInicioDTO:
    cliente = _cliente_sesion(db, sesion)
    hoy = reloj.hoy()
    estado = servicio_clientes.obtener_estado_cuenta(db, sesion, reloj, cliente.cliente_id)
    todos_listados = db.scalars(
        select(ListadoPago)
        .where(
            ListadoPago.cliente_id == cliente.cliente_id,
            ListadoPago.estado != EstadoListado.PAGADO,
        )
        .order_by(ListadoPago.fecha_pago_pactada)
    ).all()
    siguiente = _resumen(todos_listados[0], hoy) if todos_listados else None
    if siguiente is not None:
        monto_proximo = siguiente["total"]
    elif estado.proximo_pago is not None:
        compras_fin_mes = db.scalars(
            select(Transaccion).where(
                Transaccion.cliente_id == cliente.cliente_id,
                Transaccion.modalidad_pago == ModalidadPago.FIN_DE_MES,
                Transaccion.estado_transaccion != EstadoTransaccion.PAGADA,
                Transaccion.estado_transaccion != EstadoTransaccion.ANULADA,
                Transaccion.fecha_vencimiento == estado.proximo_pago,
            )
        ).all()
        cuotas_siguientes = db.scalars(
            select(PlanPago)
            .join(Transaccion)
            .where(
                Transaccion.cliente_id == cliente.cliente_id,
                PlanPago.estado_cuota != EstadoCuota.PAGADA,
                PlanPago.fecha_vencimiento == estado.proximo_pago,
            )
        ).all()
        monto_proximo = sum((compra.monto_total for compra in compras_fin_mes), CERO)
        monto_proximo += sum((cuota.monto_cuota for cuota in cuotas_siguientes), CERO)
        if monto_proximo == CERO:
            monto_proximo = estado.deuda_total
    else:
        monto_proximo = estado.deuda_total
    cuotas = db.scalars(
        select(PlanPago)
        .join(Transaccion)
        .where(Transaccion.cliente_id == cliente.cliente_id)
    ).all()
    usados = estado.deuda_total
    porcentaje = int(usados * 100 / cliente.limite_credito) if cliente.limite_credito > 0 else 0
    return PortalInicioDTO(
        cliente_id=cliente.cliente_id,
        nombres_apellidos=cliente.nombres_apellidos,
        moneda=cliente.moneda,
        deuda_total=estado.deuda_total,
        limite_credito=estado.limite_credito,
        disponible=estado.disponible,
        porcentaje_credito_usado=max(0, min(100, porcentaje)),
        proximo_pago=estado.proximo_pago,
        proximo_pago_monto=monto_proximo,
        dias_atraso=siguiente["dias_atraso"] if siguiente is not None else 0,
        cuotas_pagadas=sum(q.estado_cuota == EstadoCuota.PAGADA for q in cuotas),
        cuotas_total=len(cuotas),
        tienda=cliente.tienda.nombre_comercial,
        direccion_tienda=cliente.tienda.direccion,
        telefono_tienda=cliente.tienda.telefono.strip() if cliente.tienda.telefono else None,
    )


def cuenta(db: Session, sesion: Sesion, reloj: RelojSistema, estado_filtro: str) -> PortalCuentaDTO:
    cliente = _cliente_sesion(db, sesion)
    estado_filtro = estado_filtro.strip().upper()
    if estado_filtro not in {"TODOS", "PENDIENTE", "PAGADO"}:
        raise ErrorNegocio(400, "Estado no válido. Usa TODOS, PENDIENTE o PAGADO.")

    todos_listados = db.scalars(
        select(ListadoPago)
        .where(ListadoPago.cliente_id == cliente.cliente_id)
        .order_by(ListadoPago.fecha_corte.desc())
    ).all()
    hoy = reloj.hoy()
    respuestas: list[PortalListadoCuentaDTO] = []
    transacciones_en_listado: set[int] = set()
    planes_en_listado: set[int] = set()
    for listado in todos_listados:
        for item in listado.items:
            if item.transaccion_id is not None:
                transacciones_en_listado.add(item.transaccion_id)
            if item.plan_id is not None:
                planes_en_listado.add(item.plan_id)

    for listado in todos_listados:
        resumen = _resumen(listado, hoy)
        estado = resumen["estado"]
        if estado_filtro == "PAGADO" and estado != EstadoListado.PAGADO:
            continue
        if estado_filtro == "PENDIENTE" and estado == EstadoListado.PAGADO:
            continue
        items = []
        for item in listado.items:
            items.append(
                PortalItemCuentaDTO(
                    fecha=item.fecha,
                    descripcion=item.descripcion,
                    es_cuota=item.plan_id is not None,
                    monto=item.monto,
                    interes=item.interes,
                    total=item.total,
                    fecha_pago=listado.fecha_pago_pactada,
                )
            )
        respuestas.append(
            PortalListadoCuentaDTO(
                listado_id=listado.listado_id,
                periodo=f"{listado.fecha_corte:%Y-%m}",
                fecha_pago_pactada=listado.fecha_pago_pactada,
                fecha_pago_real=listado.pago.fecha_pago_real if listado.pago else None,
                dias_atraso=resumen["dias_atraso"],
                total=resumen["total"],
                estado=estado,
                items=items,
            )
        )

    pendientes: list[PortalMovimientoSinCorteDTO] = []
    compras = db.scalars(
        select(Transaccion)
        .where(
            Transaccion.cliente_id == cliente.cliente_id,
            Transaccion.estado_transaccion != EstadoTransaccion.PAGADA,
            Transaccion.estado_transaccion != EstadoTransaccion.ANULADA,
        )
        .order_by(Transaccion.fecha_hora_compra.desc())
    ).all()
    for compra in (compras if estado_filtro != "PAGADO" else []):
        nombres = [detalle.producto.nombre for detalle in compra.detalles if detalle.producto]
        descripcion = ", ".join(nombres[:3]) or f"Compra #{compra.transaccion_id}"
        if len(nombres) > 3:
            descripcion += f" (+{len(nombres) - 3} más)"
        if compra.modalidad_pago == ModalidadPago.FIN_DE_MES:
            if compra.transaccion_id in transacciones_en_listado:
                continue
            pendientes.append(
                PortalMovimientoSinCorteDTO(
                    fecha=compra.fecha_hora_compra,
                    descripcion=descripcion,
                    es_cuota=False,
                    monto=compra.monto_capital,
                    interes=compra.monto_total - compra.monto_capital,
                    total=compra.monto_total,
                    fecha_pago=compra.fecha_vencimiento,
                )
            )
            continue
        for cuota in compra.cuotas:
            if cuota.estado_cuota == EstadoCuota.PAGADA or cuota.plan_id in planes_en_listado:
                continue
            pendientes.append(
                PortalMovimientoSinCorteDTO(
                    fecha=compra.fecha_hora_compra,
                    descripcion=f"Cuota {cuota.numero_cuota} · {descripcion}",
                    es_cuota=True,
                    monto=cuota.amortizacion,
                    interes=cuota.interes_compensatorio,
                    total=cuota.monto_cuota,
                    fecha_pago=cuota.fecha_vencimiento,
                )
            )

    return PortalCuentaDTO(
        moneda=cliente.moneda,
        listados=respuestas,
        pendientes_de_corte=pendientes,
    )


def cuotas(db: Session, sesion: Sesion, reloj: RelojSistema) -> list[PortalCompraCuotasDTO]:
    cliente = _cliente_sesion(db, sesion)
    hoy = reloj.hoy()
    compras = db.scalars(
        select(Transaccion)
        .where(
            Transaccion.cliente_id == cliente.cliente_id,
            Transaccion.modalidad_pago == ModalidadPago.EN_MESES,
            Transaccion.estado_transaccion != EstadoTransaccion.ANULADA,
        )
        .order_by(Transaccion.fecha_hora_compra.desc())
    ).all()
    salida = []
    for compra in compras:
        total = len(compra.cuotas)
        pagadas = sum(q.estado_cuota == EstadoCuota.PAGADA for q in compra.cuotas)
        pendientes = [q for q in compra.cuotas if q.estado_cuota != EstadoCuota.PAGADA]
        nombres = [detalle.producto.nombre for detalle in compra.detalles if detalle.producto]
        salida.append(
            PortalCompraCuotasDTO(
                transaccion_id=compra.transaccion_id,
                descripcion=", ".join(nombres[:3]) or f"Compra #{compra.transaccion_id}",
                moneda=cliente.moneda,
                fecha_proxima_cuota=min((q.fecha_vencimiento for q in pendientes), default=None),
                saldo_pendiente=sum((q.monto_cuota for q in pendientes), CERO),
                cuotas_pagadas=pagadas,
                cuotas_total=total,
                porcentaje_pagado=int(pagadas * 100 / total) if total else 0,
                cuotas=[
                    PortalCuotaDTO(
                        plan_id=q.plan_id,
                        numero_cuota=q.numero_cuota,
                        fecha_vencimiento=q.fecha_vencimiento,
                        saldo_inicial=q.saldo_inicial,
                        interes=q.interes_compensatorio,
                        amortizacion=q.amortizacion,
                        monto_cuota=q.monto_cuota,
                        saldo_final=q.saldo_final,
                        estado=(
                            EstadoCuota.PAGADA
                            if q.estado_cuota == EstadoCuota.PAGADA
                            else EstadoCuota.VENCIDA
                            if q.fecha_vencimiento < hoy
                            else EstadoCuota.PENDIENTE
                        ),
                    )
                    for q in compra.cuotas
                ],
            )
        )
    return salida


def pagos(db: Session, sesion: Sesion) -> list[PortalPagoDTO]:
    cliente = _cliente_sesion(db, sesion)
    registros = db.scalars(
        select(Pago)
        .join(ListadoPago)
        .where(ListadoPago.cliente_id == cliente.cliente_id)
        .order_by(Pago.fecha_pago_real.desc())
    ).all()
    return [
        PortalPagoDTO(
            pago_id=pago.pago_id,
            listado_id=pago.listado_id,
            fecha_pago=pago.fecha_pago_real,
            fecha_pago_pactada=pago.listado.fecha_pago_pactada,
            dias_atraso=pago.listado.dias_mora,
            moneda=cliente.moneda,
            total=pago.monto_pagado,
            mora=pago.interes_moratorio_pagado,
            interes=pago.interes_comp_pagado,
            capital=pago.capital_pagado,
            disponible=cliente.limite_credito
            - saldo_deudor_cliente_a_fecha(
                db, cliente.cliente_id, pago.fecha_pago_real.date(), hasta=pago.fecha_pago_real
            ),
        )
        for pago in registros
    ]
