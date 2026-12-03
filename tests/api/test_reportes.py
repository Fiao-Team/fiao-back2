"""Pruebas de aislamiento de los reportes del negocio."""

from datetime import datetime

from tests.api.datos import crear_cliente, crear_tienda, fijar_momento, token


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
