"""Pagos (pseudocódigo 4.7, Fig. 20 a 22) con los Juegos 1 y 2, de la venta al pago."""

from datetime import datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.entidades.acceso import AuditoriaSistema
from app.entidades.cobro import ListadoPago
from app.entidades.enums import EstadoCuota, EstadoListado, EstadoTransaccion, ModalidadPago
from app.entidades.venta import Transaccion
from app.servicios.cortes import generar_cortes_pendientes
from tests.api.datos import crear_rosa, crear_tienda, fijar_momento, token
from tests.api.test_cortes import cab, carlos_con_compras, item, tienda, vender  # noqa: F401  (fixtures)


def preparar(client, cab, cliente):
    return client.get(f"/pagos/preparar/{cliente.cliente_id}", headers=cab)


def pagar(client, cab, listado_id, monto):
    return client.post("/pagos", json={"listado_id": listado_id, "monto_pagado": monto}, headers=cab)


def disponible(client, cab, cliente):
    return D(client.get(f"/ventas/clientes/{cliente.cliente_id}", headers=cab).json()["disponible"])


@pytest.fixture
def carlos(db, carlos_con_compras):
    generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0))  # listado del 20/09
    return carlos_con_compras


def test_juego1_rosa_paga_a_tiempo(client, db, tienda, cab):
    """Fig. 20: Rosa paga 45.36 el 26/09, sin atraso; su disponible pasa de 245.00 a 288.31."""
    rosa = crear_rosa(db, tienda)
    p = tienda.productos
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [
        item(p["arroz"], 1), item(p["aceite"], 1), item(p["leche"], 2), item(p["licuadora"], 1, "EN_MESES")],
        cuotas=3)
    assert disponible(client, cab, rosa) == D("245.00")  # el 15/09, después de comprar
    generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0))

    fijar_momento(db, datetime(2026, 9, 26, 10, 0))
    prep = preparar(client, cab, rosa).json()
    assert (prep["dias_atraso"], D(prep["capital"]), D(prep["interes_compensatorio"])) == (0, D("45.00"), D("0.36"))
    assert (D(prep["interes_comp_atraso"]), D(prep["interes_mora"]), D(prep["total"])) == (D("0.00"), D("0.00"), D("45.36"))

    r = pagar(client, cab, prep["listado_id"], "45.36")
    assert r.status_code == 201, r.json()
    assert (D(r.json()["mora"]), D(r.json()["interes"]), D(r.json()["capital"])) == (D("0.00"), D("0.36"), D("45.00"))
    assert disponible(client, cab, rosa) == D("288.31")
    assert D(r.json()["disponible"]) == D("288.31")  # GenerarComprobante: nuevo disponible


def test_juego2_carlos_pago_incompleto_y_pago_con_8_dias_de_atraso(client, db, cab, carlos):
    """Fig. 21 y 22: el 04/10 debe 295.81; 290.00 se rechaza; el pago completo se imputa
    0.33 (mora) / 10.40 (interés) / 285.08 (capital) y el disponible queda en 532.30."""
    fijar_momento(db, datetime(2026, 10, 4, 11, 0))
    prep = preparar(client, cab, carlos).json()
    assert (prep["fecha_pago_pactada"], prep["fecha_pago_efectiva"], prep["dias_atraso"]) == (
        "2026-09-26", "2026-10-04", 8)
    assert (D(prep["capital"]), D(prep["interes_compensatorio"])) == (D("285.08"), D("8.46"))
    assert (D(prep["interes_comp_atraso"]), D(prep["interes_mora"]), D(prep["total"])) == (
        D("1.94"), D("0.33"), D("295.81"))

    r = pagar(client, cab, prep["listado_id"], "290.00")
    assert (r.status_code, r.json()["detail"]) == (
        400, "No se aceptan pagos parciales. El monto debe ser S/ 295.81")
    # Pagar de más tampoco
    assert pagar(client, cab, prep["listado_id"], "300.00").status_code == 400

    r = pagar(client, cab, prep["listado_id"], "295.81")
    assert r.status_code == 201, r.json()
    c = r.json()
    assert (c["tienda"], c["cliente"], c["fecha_corte"], c["dias_atraso"]) == (
        "Bodega Don Pepe", "Carlos Mendoza", "2026-09-20", 8)
    assert (D(c["mora"]), D(c["interes"]), D(c["capital"]), D(c["total"])) == (
        D("0.33"), D("10.40"), D("285.08"), D("295.81"))
    assert disponible(client, cab, carlos) == D("532.30")

    # Quedan pagados el listado, la compra a fin de mes y la cuota 1; la licuadora sigue pendiente
    listado = db.get(ListadoPago, prep["listado_id"])
    assert (listado.estado, listado.dias_mora, listado.total) == (EstadoListado.PAGADO, 8, D("295.81"))
    compras = {t.modalidad_pago: t for t in db.scalars(select(Transaccion).where(
        Transaccion.cliente_id == carlos.cliente_id, Transaccion.fecha_corte_aplicada == listado.fecha_corte))}
    licuadora = db.scalar(select(Transaccion).where(
        Transaccion.cliente_id == carlos.cliente_id, Transaccion.modalidad_pago == ModalidadPago.EN_MESES))
    assert compras[ModalidadPago.FIN_DE_MES].estado_transaccion == EstadoTransaccion.PAGADA
    assert [q.estado_cuota for q in licuadora.cuotas] == [EstadoCuota.PAGADA, EstadoCuota.PENDIENTE]
    assert licuadora.estado_transaccion == EstadoTransaccion.PENDIENTE

    log = db.scalar(select(AuditoriaSistema).where(AuditoriaSistema.accion == "PAGO"))
    assert (log.tabla_afectada, log.registro_id) == ("pagos", c["pago_id"])

    # El comprobante se puede volver a ver; pagar otra vez no
    assert client.get(f"/pagos/{c['pago_id']}", headers=cab).json() == c
    assert pagar(client, cab, prep["listado_id"], "295.81").json()["detail"] == "Este listado ya fue pagado"


def test_dos_listados_pendientes_se_paga_primero_el_mas_antiguo(client, db, cab, carlos):
    """Al 01/11 Carlos debe los cortes del 20/09 y del 20/10. Al pagar los dos, la licuadora
    queda pagada y su deuda vuelve a 0 (disponible 700.00)."""
    generar_cortes_pendientes(db, datetime(2026, 11, 1, 8, 0))
    fijar_momento(db, datetime(2026, 11, 1, 10, 0))
    prep = preparar(client, cab, carlos).json()
    assert (prep["fecha_corte"], prep["otros_listados_pendientes"]) == ("2026-09-20", 1)

    octubre = db.scalar(select(ListadoPago).where(
        ListadoPago.cliente_id == carlos.cliente_id, ListadoPago.fecha_corte == datetime(2026, 10, 20).date()))
    assert pagar(client, cab, octubre.listado_id, "1.00").json()["detail"] == (
        "Primero debe pagarse el listado más antiguo")

    primero = pagar(client, cab, prep["listado_id"], prep["total"]).json()
    assert D(primero["disponible"]) == D("532.30")
    fijar_momento(db, datetime(2026, 11, 2, 10, 0))  # el segundo pago, otro día
    segundo = preparar(client, cab, carlos).json()
    assert (segundo["listado_id"], segundo["otros_listados_pendientes"]) == (octubre.listado_id, 0)
    assert pagar(client, cab, segundo["listado_id"], segundo["total"]).status_code == 201

    licuadora = db.scalar(select(Transaccion).where(
        Transaccion.cliente_id == carlos.cliente_id, Transaccion.modalidad_pago == ModalidadPago.EN_MESES))
    assert licuadora.estado_transaccion == EstadoTransaccion.PAGADA
    assert disponible(client, cab, carlos) == D("700.00")
    assert preparar(client, cab, carlos).json()["detail"] == "El cliente no tiene deudas por pagar"
    # Reimpreso después del segundo pago, el primer comprobante sigue con su disponible de ese día
    assert D(client.get(f"/pagos/{primero['pago_id']}", headers=cab).json()["disponible"]) == D("532.30")


def test_clientes_por_cobrar(client, db, tienda, cab, carlos):
    crear_rosa(db, tienda)  # sin compras: no aparece
    r = client.get("/pagos/clientes", headers=cab).json()
    assert r == [{"cliente_id": carlos.cliente_id, "nombres_apellidos": "Carlos Mendoza",
                  "moneda": "PEN", "listados_pendientes": 1}]


def test_otra_tienda_no_puede_cobrar_ni_ver(client, db, cab, carlos):
    crear_tienda(db, "otra_pago", "Otra Tienda", "20999999992")
    otra = token(client, "otra_pago")
    fijar_momento(db, datetime(2026, 10, 4, 11, 0))
    listado_id = preparar(client, cab, carlos).json()["listado_id"]

    assert preparar(client, otra, carlos).status_code == 403
    assert pagar(client, otra, listado_id, "295.81").status_code == 403
    assert client.get("/pagos/clientes", headers=otra).json() == []
    assert pagar(client, cab, 999999, "1.00").status_code == 403


def test_pago_mayor_al_total_explica_que_se_espera_el_monto_exacto(client, db, tienda, cab):
    rosa = crear_rosa(db, tienda)
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [item(tienda.productos["arroz"], 1)])
    generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0))
    fijar_momento(db, datetime(2026, 9, 26, 10, 0))
    prep = preparar(client, cab, rosa).json()
    r = pagar(client, cab, prep["listado_id"], str(D(prep["total"]) + D("5")))
    assert r.status_code == 400
    assert r.json()["detail"] == f"Solo se acepta el pago completo. El monto debe ser S/ {prep['total']}"


def test_comprobante_reimpreso_no_cambia_con_una_venta_posterior_del_mismo_dia(client, db, tienda, cab):
    """El disponible del comprobante es el del momento del pago, aunque ese mismo día haya otra compra."""
    rosa = crear_rosa(db, tienda)
    p = tienda.productos
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [item(p["arroz"], 1)])
    generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0))
    fijar_momento(db, datetime(2026, 9, 26, 10, 0))
    prep = preparar(client, cab, rosa).json()
    pago = pagar(client, cab, prep["listado_id"], prep["total"]).json()

    vender(client, db, cab, datetime(2026, 9, 26, 12, 0), rosa, [item(p["aceite"], 1)])
    reimpreso = client.get(f"/pagos/{pago['pago_id']}", headers=cab).json()
    assert D(reimpreso["disponible"]) == D(pago["disponible"])
