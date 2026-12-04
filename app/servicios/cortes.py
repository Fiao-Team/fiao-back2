"""Corte: GenerarListado y cortes pendientes (pseudocódigo 4.6)."""

import logging
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.calculo.ciclo import corte_de_fecha_pago, fecha_pago_de_corte
from app.calculo.redondeo import a_porcentaje
from app.config.auditoria import registrar_auditoria
from app.entidades.catalogo import Cliente
from app.entidades.cobro import DetalleListadoPago, ListadoPago
from app.entidades.enums import EstadoCuota, EstadoListado, EstadoTransaccion, ModalidadPago
from app.entidades.tipos import ACTIVO
from app.entidades.venta import PlanPago, Transaccion
from app.servicios.tasas_cliente import tea_comp, tea_mora

log = logging.getLogger(__name__)

CERO = Decimal("0.00")
DIAS_CUOTA = 30
LARGO_DESCRIPCION = 100


def _cortar(texto: str) -> str:
    return texto if len(texto) <= LARGO_DESCRIPCION else texto[: LARGO_DESCRIPCION - 3] + "..."


def _productos(t: Transaccion) -> str:
    return ", ".join(d.producto.nombre for d in t.detalles) or f"Compra #{t.transaccion_id}"


def _descripcion_cuota(c: PlanPago) -> str:
    return _cortar(f"Cuota {c.numero_cuota} de {c.transaccion.num_cuotas} · {_productos(c.transaccion)}")


def generar_listado(db: Session, cliente: Cliente, fecha_corte: date) -> ListadoPago | None:
    """GenerarListado. None si ya existía o no hay nada que cobrar. No hace commit."""
    ya_existe = db.scalar(
        select(ListadoPago.listado_id).where(
            ListadoPago.cliente_id == cliente.cliente_id,
            ListadoPago.fecha_corte == fecha_corte,
        )
    )
    if ya_existe is not None:
        return None

    fecha_pago = fecha_pago_de_corte(fecha_corte, cliente.dia_corte, cliente.dia_pago)

    compras = db.scalars(
        select(Transaccion).where(
            Transaccion.cliente_id == cliente.cliente_id,
            Transaccion.modalidad_pago == ModalidadPago.FIN_DE_MES,
            Transaccion.fecha_corte_aplicada == fecha_corte,
            Transaccion.estado_transaccion == EstadoTransaccion.PENDIENTE,
        )
    ).all()

    cuotas = db.scalars(
        select(PlanPago)
        .join(Transaccion)
        .where(
            Transaccion.cliente_id == cliente.cliente_id,
            PlanPago.fecha_vencimiento == fecha_pago,
            PlanPago.estado_cuota == EstadoCuota.PENDIENTE,
        )
    ).all()

    if not compras and not cuotas:
        return None

    # Renglones de la Fig. 24: compra (C, d, I, S) o cuota (Ak, 30, Ik, Rk).
    items = [
        DetalleListadoPago(
            transaccion_id=t.transaccion_id,
            fecha=t.fecha_hora_compra.date(),
            descripcion=_cortar(_productos(t)),
            monto=t.monto_capital,
            dias=t.dias_financiamiento_gracia,
            interes=t.monto_total - t.monto_capital,
            total=t.monto_total,
        )
        for t in compras
    ] + [
        DetalleListadoPago(
            plan_id=c.plan_id,
            fecha=c.fecha_vencimiento,
            descripcion=_descripcion_cuota(c),
            monto=c.amortizacion,
            dias=DIAS_CUOTA,
            interes=c.interes_compensatorio,
            total=c.monto_cuota,
        )
        for c in cuotas
    ]
    items.sort(key=lambda i: i.fecha)

    P = sum((i.total for i in items), CERO)

    listado = ListadoPago(
        cliente_id=cliente.cliente_id,
        fecha_corte=fecha_corte,
        fecha_pago_pactada=fecha_pago,
        subtotal=P,
        # Se guardan las TEA de hoy: el atraso se cobrará con ellas.
        tea_comp_aplicada=a_porcentaje(tea_comp(cliente)),
        tea_mora_aplicada=a_porcentaje(tea_mora(cliente)),
        total=P,
        estado=EstadoListado.PENDIENTE,
        items=items,
    )
    db.add(listado)
    db.flush()

    registrar_auditoria(db, None, "LISTADO", "listados_pago", listado.listado_id)  # None = el sistema
    return listado


def _cortes_con_algo_que_cobrar(db: Session, cliente: Cliente) -> set[date]:
    """Cortes con compras o cuotas pendientes (así no se recorre día por día)."""
    cortes = set(
        db.scalars(
            select(Transaccion.fecha_corte_aplicada).where(
                Transaccion.cliente_id == cliente.cliente_id,
                Transaccion.modalidad_pago == ModalidadPago.FIN_DE_MES,
                Transaccion.estado_transaccion == EstadoTransaccion.PENDIENTE,
            )
        )
    )
    vencimientos = db.scalars(
        select(PlanPago.fecha_vencimiento)
        .join(Transaccion)
        .where(
            Transaccion.cliente_id == cliente.cliente_id,
            PlanPago.estado_cuota == EstadoCuota.PENDIENTE,
        )
    )
    for vencimiento in set(vencimientos):
        corte = corte_de_fecha_pago(vencimiento, cliente.dia_corte, cliente.dia_pago)
        if corte is not None:
            cortes.add(corte)
    return cortes


def generar_cortes_pendientes(db: Session, ahora: datetime) -> int:
    """EjecutarCorteDiario. Genera los cortes que ya pasaron y devuelve cuántos."""
    ahora = ahora.replace(second=0, microsecond=0)
    generados = 0

    clientes = db.scalars(
        select(Cliente).where(Cliente.estado == ACTIVO).order_by(Cliente.cliente_id)
    ).all()
    for cliente in clientes:
        try:
            for corte in sorted(_cortes_con_algo_que_cobrar(db, cliente)):
                # Un minuto después del corte: una compra a la hora exacta aún entra en él.
                if ahora <= datetime.combine(corte, cliente.hora_corte):
                    break
                if generar_listado(db, cliente, corte) is not None:
                    generados += 1
            db.commit()  # por cliente: si falla uno, los demás se guardan
        except IntegrityError:
            db.rollback()  # otro proceso generó el mismo listado a la vez
            log.warning("Listado duplicado para el cliente %s; se omite", cliente.cliente_id)
    return generados
