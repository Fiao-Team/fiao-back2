"""Corte (pseudocódigo 4.6) con los Juegos 1 y 2: ventas por POST /ventas y luego el corte."""

from datetime import date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import func, select

from app.entidades.acceso import AuditoriaSistema
from app.entidades.cobro import ListadoPago
from app.entidades.enums import EstadoListado, ModalidadPago
from app.entidades.tipos import BAJA
from app.servicios.cortes import generar_cortes_pendientes, generar_listado
from tests.api.datos import crear_carlos, crear_productos, crear_rosa, crear_tienda, fijar_momento, token

FIN = ModalidadPago.FIN_DE_MES.value
MESES = ModalidadPago.EN_MESES.value


@pytest.fixture
def tienda(db):
    t = crear_tienda(db, "donpepe_c", "Bodega Don Pepe", "20123456781")
    t.productos = crear_productos(db, t)
    return t


@pytest.fixture
def cab(client, tienda):
    return token(client, "donpepe_c")


def item(producto, cantidad, modalidad=FIN):
    return {"producto_id": producto.producto_id, "cantidad": str(cantidad), "modalidad": modalidad}


def vender(client, db, cab, momento, cliente, items, cuotas=None):
    fijar_momento(db, momento)
    datos = {"cliente_id": cliente.cliente_id, "items": items}
    if cuotas:
        datos["cuotas"] = cuotas
    r = client.post("/ventas", json=datos, headers=cab)
    assert r.status_code == 201, r.json()


@pytest.fixture
def carlos_con_compras(client, db, tienda, cab):
    """Juego 2: licuadora en 2 cuotas (10/08), abarrotes (05/09) y 60.00 el 22/09."""
    carlos = crear_carlos(db, tienda)
    p = tienda.productos
    vender(client, db, cab, datetime(2026, 8, 10, 11, 0), carlos, [item(p["licuadora"], 1, MESES)], cuotas=2)
    vender(client, db, cab, datetime(2026, 9, 5, 9, 0), carlos, [
        item(p["arroz"], 3), item(p["aceite"], 5), item(p["azucar"], 5), item(p["leche"], 4), item(p["fideos"], 2)])
    vender(client, db, cab, datetime(2026, 9, 22, 18, 0), carlos, [item(p["detergente"], 2), item(p["gaseosa"], 3)])
    return carlos


def test_juego2_listado_del_corte_20_09(db, carlos_con_compras):
    """Listado del 20/09: abarrotes (S = 183.14) + cuota 1 de la licuadora (110.40) -> P = 293.54."""
    listado = generar_listado(db, carlos_con_compras, date(2026, 9, 20))

    assert listado is not None
    assert listado.fecha_pago_pactada == date(2026, 9, 26)
    assert listado.subtotal == D("293.54")
    assert listado.total == D("293.54")
    assert listado.estado == EstadoListado.PENDIENTE
    # TEA del Juego 2 (nominal 30 % y 5 % con capitalización mensual)
    assert listado.tea_comp_aplicada == D("34.4888824")
    assert listado.tea_mora_aplicada == D("5.1161898")

    compra, cuota = listado.items  # ordenados por fecha: compra 05/09, cuota 26/09
    assert (compra.fecha, compra.monto, compra.dias, compra.interes, compra.total) == (
        date(2026, 9, 5), D("180.00"), 21, D("3.14"), D("183.14"))
    assert compra.transaccion_id is not None and compra.plan_id is None
    assert (cuota.fecha, cuota.descripcion, cuota.dias, cuota.total) == (
        date(2026, 9, 26), "Cuota 1 de 2 · Licuadora Oster", 30, D("110.40"))
    assert cuota.monto + cuota.interes == cuota.total  # Ak + Ik = Rk
    assert cuota.plan_id is not None and cuota.transaccion_id is None

    # Lo audita el sistema (sin usuario)
    log = db.scalar(select(AuditoriaSistema).where(
        AuditoriaSistema.accion == "LISTADO", AuditoriaSistema.registro_id == listado.listado_id))
    assert log is not None
    assert (log.usuario_id, log.tabla_afectada) == (None, "listados_pago")


def test_juego2_compra_posterior_al_corte_va_al_siguiente_listado(db, carlos_con_compras):
    """La compra del 22/09 (S = 61.70) entra en el corte del 20/10, junto con la cuota 2 (110.39)."""
    generar_listado(db, carlos_con_compras, date(2026, 9, 20))
    listado = generar_listado(db, carlos_con_compras, date(2026, 10, 20))

    assert listado.fecha_pago_pactada == date(2026, 10, 26)
    assert [i.total for i in listado.items] == [D("61.70"), D("110.39")]
    assert listado.items[0].dias == 34
    assert listado.items[1].descripcion == "Cuota 2 de 2 · Licuadora Oster"
    assert listado.subtotal == D("172.09")


def test_no_se_duplica_el_listado(db, carlos_con_compras):
    primero = generar_listado(db, carlos_con_compras, date(2026, 9, 20))
    assert primero is not None
    assert generar_listado(db, carlos_con_compras, date(2026, 9, 20)) is None

    cantidad = db.scalar(select(func.count()).select_from(ListadoPago).where(
        ListadoPago.cliente_id == carlos_con_compras.cliente_id))
    assert cantidad == 1


def test_sin_compras_ni_cuotas_no_hay_listado(db, carlos_con_compras):
    """El 20/08 la licuadora está en su gracia (primera cuota el 26/09)."""
    assert generar_listado(db, carlos_con_compras, date(2026, 8, 20)) is None
    # Tampoco después de la última cuota
    assert generar_listado(db, carlos_con_compras, date(2026, 11, 20)) is None


def test_juego1_rosa_fin_de_mes_y_cuotas_en_listados_distintos(client, db, tienda, cab):
    """Juego 1: abarrotes (45.36) al corte del 20/09; cuota 1 (73.71) al del 20/10."""
    rosa = crear_rosa(db, tienda)
    p = tienda.productos
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [
        item(p["arroz"], 1), item(p["aceite"], 1), item(p["leche"], 2), item(p["licuadora"], 1, MESES)],
        cuotas=3)

    septiembre = generar_listado(db, rosa, date(2026, 9, 20))
    assert septiembre.subtotal == D("45.36")
    assert len(septiembre.items) == 1
    assert "Arroz" in septiembre.items[0].descripcion

    octubre = generar_listado(db, rosa, date(2026, 10, 20))
    assert octubre.fecha_pago_pactada == date(2026, 10, 26)
    assert [i.descripcion for i in octubre.items] == ["Cuota 1 de 3 · Licuadora Oster"]
    assert octubre.subtotal == D("73.71")


def test_cada_listado_solo_tiene_compras_de_su_cliente(client, db, tienda, cab, carlos_con_compras):
    rosa = crear_rosa(db, tienda)
    p = tienda.productos
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [item(p["arroz"], 1)])

    carlos = generar_listado(db, carlos_con_compras, date(2026, 9, 20))
    assert carlos.subtotal == D("293.54")  # no incluye la compra de Rosa
    assert all(i.listado_id == carlos.listado_id for i in carlos.items)


# ---------------- Cortes pendientes ----------------

def listados_de(db, cliente):
    return db.scalars(select(ListadoPago.fecha_corte).where(
        ListadoPago.cliente_id == cliente.cliente_id).order_by(ListadoPago.fecha_corte)).all()


def test_el_corte_se_genera_un_minuto_despues_de_la_hora_de_corte(db, carlos_con_compras):
    """A las 23:59 del 20/09 aún puede entrar una compra: se genera a las 00:00."""
    assert generar_cortes_pendientes(db, datetime(2026, 9, 20, 23, 59, 40)) == 0
    assert listados_de(db, carlos_con_compras) == []

    assert generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0)) == 1
    assert listados_de(db, carlos_con_compras) == [date(2026, 9, 20)]
    assert generar_cortes_pendientes(db, datetime(2026, 10, 20, 23, 59)) == 0


def test_se_ponen_al_dia_los_cortes_atrasados_sin_duplicar(db, carlos_con_compras):
    """Al saltar al 01/11 se generan el 20/09 y el 20/10, sin duplicar."""
    assert generar_cortes_pendientes(db, datetime(2026, 11, 1, 8, 0)) == 2
    assert listados_de(db, carlos_con_compras) == [date(2026, 9, 20), date(2026, 10, 20)]
    assert generar_cortes_pendientes(db, datetime(2026, 11, 1, 8, 5)) == 0


def test_cliente_de_baja_no_genera_cortes(db, carlos_con_compras):
    carlos_con_compras.estado = BAJA
    db.flush()
    assert generar_cortes_pendientes(db, datetime(2026, 11, 1, 8, 0)) == 0
