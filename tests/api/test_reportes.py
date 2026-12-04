"""Pruebas de aislamiento de los reportes del negocio."""

from datetime import datetime
from decimal import Decimal as D

from app.servicios.cortes import generar_cortes_pendientes
from tests.api.datos import crear_cliente, crear_rosa, crear_tienda, fijar_momento, token
from tests.api.test_cortes import cab, item, tienda, vender  # noqa: F401 (fixtures and sale helpers)


def test_reporte_solo_incluye_clientes_de_la_tienda_del_token(client, db):
    tienda = crear_tienda(db, "reportes_propietario", "Bodega Norte", "20123456781")
    cliente_propio = crear_cliente(db, tienda, "72819436", "Cliente propio")

    otra_tienda = crear_tienda(db, "reportes_otra", "Bodega Sur", "20123456782")
    cliente_ajeno = crear_cliente(db, otra_tienda, "41928653", "Cliente ajeno")

    fijar_momento(db, datetime(2026, 9, 15, 10, 0))
    respuesta = client.get(
        "/reportes/cuentas-por-cobrar?periodo=2026-09",
        headers=token(client, "reportes_propietario"),
    )

    assert respuesta.status_code == 200, respuesta.json()
    ids = {fila["cliente_id"] for fila in respuesta.json()["clientes"]}
    assert cliente_propio.cliente_id in ids
    assert cliente_ajeno.cliente_id not in ids

    ajeno = client.get(
        f"/reportes/estado-cuenta?cliente_id={cliente_ajeno.cliente_id}&periodo=2026-09",
        headers=token(client, "reportes_propietario"),
    )
    assert ajeno.status_code == 404


def test_cuentas_por_cobrar_reconstruye_la_deuda_al_cierre(client, db, tienda, cab):
    """Una compra pagada en octubre seguía pendiente al cerrar septiembre."""
    rosa = crear_rosa(db, tienda)
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [item(tienda.productos["arroz"], 1)])
    generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0))

    fijar_momento(db, datetime(2026, 10, 4, 11, 0))
    preparacion = client.get(f"/pagos/preparar/{rosa.cliente_id}", headers=cab)
    assert preparacion.status_code == 200, preparacion.json()
    pago = client.post(
        "/pagos",
        json={"listado_id": preparacion.json()["listado_id"], "monto_pagado": preparacion.json()["total"]},
        headers=cab,
    )
    assert pago.status_code == 201, pago.json()

    reporte = client.get("/reportes/cuentas-por-cobrar?periodo=2026-09", headers=cab)
    assert reporte.status_code == 200, reporte.json()
    fila = next(f for f in reporte.json()["clientes"] if f["cliente_id"] == rosa.cliente_id)
    assert reporte.json()["fecha_referencia"] == "2026-09-30"
    assert D(fila["capital_pendiente"]) == D("24.00")

    estado = client.get(
        f"/reportes/estado-cuenta?cliente_id={rosa.cliente_id}&periodo=2026-09",
        headers=cab,
    )
    assert estado.status_code == 200, estado.json()
    movimiento = next(m for m in estado.json()["movimientos"] if m["monto"] == "24.00")
    assert movimiento["fecha_cancelacion"] == "2026-10-04"


def test_cuentas_por_cobrar_excluye_compras_posteriores_al_cierre(client, db, tienda, cab):
    rosa = crear_rosa(db, tienda)
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [item(tienda.productos["arroz"], 1)])
    vender(client, db, cab, datetime(2026, 10, 3, 10, 0), rosa, [item(tienda.productos["aceite"], 1)])

    fijar_momento(db, datetime(2026, 10, 4, 11, 0))
    reporte = client.get("/reportes/cuentas-por-cobrar?periodo=2026-09", headers=cab)
    assert reporte.status_code == 200, reporte.json()
    fila = next(f for f in reporte.json()["clientes"] if f["cliente_id"] == rosa.cliente_id)
    assert D(fila["capital_pendiente"]) == D("24.00")
