"""Listados de pago: ListarListados y DetalleListado (pseudocódigo 4.6, Fig. 23 y 24)."""

import re
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.calculo.cobro import calcular_atraso, estado_listado
from app.calculo.fechas import dias_del_mes
from app.calculo.redondeo import dividir
from app.dto.listados import ItemListado, ListadoDetalle, ListadoResumen, ListadosDelPeriodo
from app.entidades.catalogo import Cliente
from app.entidades.cobro import ListadoPago
from app.entidades.enums import EstadoListado
from app.excepciones.errores import ErrorNegocio, NoEncontrado

CIEN = Decimal(100)
FORMATO_PERIODO = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
ESTADOS = {"TODOS", *(e.value for e in EstadoListado)}


def _resumen(listado: ListadoPago, hoy: date) -> dict:
    pagado = listado.estado == EstadoListado.PAGADO
    fecha_pago_real = listado.pago.fecha_pago_real.date() if pagado and listado.pago else None
    # Pagado: el atraso se mide hasta el día del pago; si no, hasta hoy.
    fecha_ref = fecha_pago_real or hoy
    atraso = calcular_atraso(
        listado.subtotal,
        dividir(listado.tea_comp_aplicada, CIEN),
        dividir(listado.tea_mora_aplicada, CIEN),
        listado.fecha_pago_pactada,
        fecha_ref,
    )
    return dict(
        listado_id=listado.listado_id,
        cliente_id=listado.cliente_id,
        cliente=listado.cliente.nombres_apellidos,
        moneda=listado.cliente.moneda,
        fecha_corte=listado.fecha_corte,
        fecha_pago_pactada=listado.fecha_pago_pactada,
        cantidad_items=len(listado.items),
        subtotal=listado.subtotal,
        dias_atraso=atraso.dm,
        interes_comp_atraso=atraso.I_C,
        interes_mora=atraso.M,
        total=listado.subtotal + atraso.I_C + atraso.M,
        estado=estado_listado(pagado, listado.fecha_pago_pactada, hoy),
        fecha_pago_real=fecha_pago_real,
        fecha_referencia=fecha_ref,
    )


def _de_la_tienda(tienda_id: int):
    return select(ListadoPago).join(Cliente).where(Cliente.tienda_id == tienda_id)


def listar_listados(
    db: Session, tienda_id: int, hoy: date, periodo: str | None, estado: str = "TODOS"
) -> ListadosDelPeriodo:
    """ListarListados. Sin período: el mes del último corte de la tienda."""
    estado = estado.upper()
    if estado not in ESTADOS:
        raise ErrorNegocio(400, "Estado no válido. Usa TODOS, PENDIENTE, VENCIDO o PAGADO.")

    if periodo is None:
        ultimo = db.scalar(
            select(func.max(ListadoPago.fecha_corte)).join(Cliente).where(Cliente.tienda_id == tienda_id)
        )
        periodo = f"{(ultimo or hoy):%Y-%m}"
    coincide = FORMATO_PERIODO.match(periodo)
    if not coincide:
        raise ErrorNegocio(400, "Período no válido. Usa el formato AAAA-MM.")
    anio, mes = int(coincide[1]), int(coincide[2])

    listados = db.scalars(
        _de_la_tienda(tienda_id)
        .where(ListadoPago.fecha_corte.between(date(anio, mes, 1), date(anio, mes, dias_del_mes(anio, mes))))
        .order_by(ListadoPago.fecha_corte.desc(), Cliente.nombres_apellidos)
    ).all()

    resumenes = [ListadoResumen(**_resumen(l, hoy)) for l in listados]
    if estado != "TODOS":
        resumenes = [r for r in resumenes if r.estado.value == estado]
    return ListadosDelPeriodo(periodo=periodo, listados=resumenes)


def detalle_listado(db: Session, tienda_id: int, listado_id: int, hoy: date) -> ListadoDetalle:
    """DetalleListado. Un listado de otra tienda responde como si no existiera."""
    listado = db.scalar(_de_la_tienda(tienda_id).where(ListadoPago.listado_id == listado_id))
    if listado is None:
        raise NoEncontrado("Listado no encontrado.")

    return ListadoDetalle(
        **_resumen(listado, hoy),
        tea_comp=listado.tea_comp_aplicada,
        tea_mora=listado.tea_mora_aplicada,
        items=[
            ItemListado(
                fecha=i.fecha,
                descripcion=i.descripcion,
                es_cuota=i.plan_id is not None,
                monto=i.monto,
                dias=i.dias,
                interes=i.interes,
                total=i.total,
            )
            for i in listado.items
        ],
    )
