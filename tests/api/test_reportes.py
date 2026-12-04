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


def test_exportar_a_excel_con_numeros_y_sin_formulas(client, db, tienda, cab):
    """El .xlsx trae importes numéricos con formato y un texto con "=" no se vuelve fórmula."""
    from io import BytesIO

    from openpyxl import load_workbook

    from app.entidades.catalogo import Producto
    from app.entidades.enums import FormaVentaProducto, Moneda
    from tests.api.datos import crear_carlos

    carlos = crear_carlos(db, tienda)
    raro = Producto(tienda_id=tienda.tienda_id, nombre="=1+2", moneda=Moneda.PEN, precio_contado=D("10.00"),
                    precio_lista=D("10.00"), forma_venta_credito=FormaVentaProducto.FIN_DE_MES)
    db.add(raro)
    db.flush()
    p = tienda.productos
    vender(client, db, cab, datetime(2026, 9, 5, 9, 0), carlos, [
        item(p["arroz"], 3), item(p["aceite"], 5), item(p["azucar"], 5), item(p["leche"], 4), item(p["fideos"], 2)])
    vender(client, db, cab, datetime(2026, 9, 10, 9, 0), carlos, [item(raro, 1)])
    generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0))
    fijar_momento(db, datetime(2026, 10, 4, 10, 0))

    r = client.get("/reportes/cuentas-por-cobrar?periodo=2026-09&formato=xlsx", headers=cab)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml")
    assert 'filename="fiao-cuentas-por-cobrar-2026-09.xlsx"' in r.headers["content-disposition"]
    hoja = load_workbook(BytesIO(r.content)).active
    filas = [[c.value for c in fila] for fila in hoja.iter_rows(min_row=5)]
    carlos_fila = next(f for f in filas if f[0] == "Carlos Mendoza")
    assert carlos_fila[1] == "PEN"
    assert all(isinstance(v, (int, float)) for v in carlos_fila[2:6])  # números, no texto
    assert D(str(carlos_fila[2])) == D("190.00")  # 180.00 + 10.00 de capital al 30/09
    assert any(f[0] == "Total general PEN" for f in filas)
    assert hoja.cell(row=6, column=3).number_format == "#,##0.00"

    estado = client.get(f"/reportes/estado-cuenta?cliente_id={carlos.cliente_id}&periodo=2026-09&formato=xlsx",
                        headers=cab)
    hoja = load_workbook(BytesIO(estado.content)).active
    celdas = [c for fila in hoja.iter_rows() for c in fila if c.value == "=1+2"]
    assert celdas and all(c.data_type == "s" for c in celdas)  # texto, no fórmula

    mora = client.get("/reportes/clientes-en-mora?formato=xlsx", headers=cab)
    assert mora.status_code == 200 and mora.content[:2] == b"PK"  # un .xlsx es un zip
