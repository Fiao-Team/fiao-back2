"""Corte: GenerarListado (pseudocódigo 4.6).

En cada fecha de corte se arma el listado de pago del cliente con:
- sus compras a fin de mes que entraron en ese corte, y
- sus cuotas (compras en meses) que vencen en la fecha de pago de ese corte.

Este archivo solo arma y guarda el listado. Quién lo llama y cuándo
(la tarea automática y el cambio de fecha simulada) va aparte.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculo.ciclo import fecha_pago_de_corte
from app.calculo.redondeo import a_porcentaje
from app.config.auditoria import registrar_auditoria
from app.entidades.catalogo import Cliente
from app.entidades.cobro import DetalleListadoPago, ListadoPago
from app.entidades.enums import EstadoCuota, EstadoListado, EstadoTransaccion, ModalidadPago
from app.entidades.venta import PlanPago, Transaccion
from app.servicios.tasas_cliente import tea_comp, tea_mora

CERO = Decimal("0.00")
DIAS_CUOTA = 30  # cada cuota cubre un mes de 30 días (TEM)
LARGO_DESCRIPCION = 100  # detalle_listado_pago.descripcion es VARCHAR(100)


def _descripcion_compra(t: Transaccion) -> str:
    """Productos de la compra, como en el detalle del listado (Fig. 24)."""
    nombres = ", ".join(d.producto.nombre for d in t.detalles) or f"Compra #{t.transaccion_id}"
    if len(nombres) > LARGO_DESCRIPCION:
        nombres = nombres[: LARGO_DESCRIPCION - 3] + "..."
    return nombres


def generar_listado(db: Session, cliente: Cliente, fecha_corte: date) -> ListadoPago | None:
    """GenerarListado(cliente, FechaCorte).

    Devuelve el listado creado, o None si ya existía o si no había nada que cobrar.
    No hace commit: quien lo llama decide cuándo guardar (así el listado y su
    auditoría se guardan juntos o no se guarda ninguno).
    """
    # 1. Nunca se duplica: único (cliente_id, fecha_corte).
    ya_existe = db.scalar(
        select(ListadoPago.listado_id).where(
            ListadoPago.cliente_id == cliente.cliente_id,
            ListadoPago.fecha_corte == fecha_corte,
        )
    )
    if ya_existe is not None:
        return None

    fecha_pago = fecha_pago_de_corte(fecha_corte, cliente.dia_corte, cliente.dia_pago)

    # 2. Compras a fin de mes que entraron en este corte y siguen sin pagar.
    compras = db.scalars(
        select(Transaccion).where(
            Transaccion.cliente_id == cliente.cliente_id,
            Transaccion.modalidad_pago == ModalidadPago.FIN_DE_MES,
            Transaccion.fecha_corte_aplicada == fecha_corte,
            Transaccion.estado_transaccion == EstadoTransaccion.PENDIENTE,
        )
    ).all()

    # 3. Cuotas que vencen en la fecha de pago de este corte y siguen sin pagar.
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

    # 4. Un renglón por compra (C, d, I, S) o por cuota (Ak, 30, Ik, Rk).
    items = [
        DetalleListadoPago(
            transaccion_id=t.transaccion_id,
            fecha=t.fecha_hora_compra.date(),
            descripcion=_descripcion_compra(t),
            monto=t.monto_capital,                       # C
            dias=t.dias_financiamiento_gracia,           # d
            interes=t.monto_total - t.monto_capital,     # I = S - C
            total=t.monto_total,                         # S
        )
        for t in compras
    ] + [
        DetalleListadoPago(
            plan_id=c.plan_id,
            fecha=c.fecha_vencimiento,
            descripcion=f"Cuota {c.numero_cuota} de {c.transaccion.num_cuotas}",
            monto=c.amortizacion,                        # Ak
            dias=DIAS_CUOTA,
            interes=c.interes_compensatorio,             # Ik
            total=c.monto_cuota,                         # Rk
        )
        for c in cuotas
    ]
    items.sort(key=lambda i: i.fecha)

    # 5. P = suma de S de las compras + suma de Rk de las cuotas.
    P = sum((i.total for i in items), CERO)

    listado = ListadoPago(
        cliente_id=cliente.cliente_id,
        fecha_corte=fecha_corte,
        fecha_pago_pactada=fecha_pago,
        subtotal=P,
        # Se guardan las TEA del momento del corte (en %): el atraso se cobra con ellas.
        tea_comp_aplicada=a_porcentaje(tea_comp(cliente)),
        tea_mora_aplicada=a_porcentaje(tea_mora(cliente)),
        total=P,  # al generarse no hay atraso: total = P
        estado=EstadoListado.PENDIENTE,
        items=items,
    )
    db.add(listado)
    db.flush()  # para obtener listado_id

    # Lo hace el sistema, no un usuario: usuario_id = None.
    registrar_auditoria(db, None, "LISTADO", "listados_pago", listado.listado_id)
    return listado
