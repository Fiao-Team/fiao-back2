"""Pruebas de privacidad del portal del cliente."""

from datetime import datetime

from app.entidades.enums import ModalidadPago, Rol
from tests.api.datos import crear_cliente, crear_productos, crear_tienda, crear_usuario, fijar_momento, token


def vincular_usuario_cliente(db, tienda, username: str, dni: str, nombre: str):
    cliente = crear_cliente(db, tienda, dni, nombre)
    usuario = crear_usuario(db, username, Rol.CLIENTE, nombre)
    cliente.usuario_id = usuario.usuario_id
    db.flush()
    return cliente

def test_portal_ignora_ids_enviados_por_el_navegador_y_aisla_las_compras(client, db):
    tienda = crear_tienda(db, "portal_propietario", "Bodega Portal", "20123456783")
    productos = crear_productos(db, tienda)
    cliente_a = vincular_usuario_cliente(db, tienda, "portal_a", "72819437", "Cliente A")
    cliente_b = vincular_usuario_cliente(db, tienda, "portal_b", "41928654", "Cliente B")

    fijar_momento(db, datetime(2026, 9, 15, 10, 0))
    venta = client.post(
        "/ventas",
        headers=token(client, "portal_propietario"),
        json={
            "cliente_id": cliente_b.cliente_id,
            "items": [{
                "producto_id": productos["arroz"].producto_id,
                "cantidad": "1",
                "modalidad": ModalidadPago.FIN_DE_MES.value,
            }],
        },
    )
    assert venta.status_code == 201, venta.json()

    inicio_a = client.get(
        f"/portal/inicio?cliente_id={cliente_b.cliente_id}",
        headers=token(client, "portal_a"),
    )
    inicio_b = client.get("/portal/inicio", headers=token(client, "portal_b"))
    assert inicio_a.status_code == inicio_b.status_code == 200
    assert inicio_a.json()["cliente_id"] == cliente_a.cliente_id
    assert inicio_b.json()["cliente_id"] == cliente_b.cliente_id

    cuenta_a = client.get("/portal/mi-cuenta", headers=token(client, "portal_a"))
    cuenta_b = client.get(
        f"/portal/mi-cuenta?cliente_id={cliente_a.cliente_id}",
        headers=token(client, "portal_b"),
    )
    assert cuenta_a.status_code == cuenta_b.status_code == 200
    assert cuenta_a.json()["pendientes_de_corte"] == []
    assert len(cuenta_b.json()["pendientes_de_corte"]) == 1
    assert "Arroz Costeño" in cuenta_b.json()["pendientes_de_corte"][0]["descripcion"]


def test_inicio_avisa_los_dias_de_atraso(client, db):
    """InicioCliente (4.9): si el próximo pago venció, se informan los días de atraso."""
    from app.servicios.cortes import generar_cortes_pendientes

    tienda = crear_tienda(db, "portal_atraso", "Bodega Atraso", "20123456784")
    productos = crear_productos(db, tienda)
    cliente = vincular_usuario_cliente(db, tienda, "portal_c", "72819438", "Cliente C")
    fijar_momento(db, datetime(2026, 9, 15, 10, 0))
    venta = client.post("/ventas", headers=token(client, "portal_atraso"), json={
        "cliente_id": cliente.cliente_id,
        "items": [{"producto_id": productos["arroz"].producto_id, "cantidad": "1",
                   "modalidad": ModalidadPago.FIN_DE_MES.value}],
    })
    assert venta.status_code == 201, venta.json()
    generar_cortes_pendientes(db, datetime(2026, 9, 21, 0, 0))

    fijar_momento(db, datetime(2026, 9, 26, 10, 0))
    al_dia = client.get("/portal/inicio", headers=token(client, "portal_c")).json()
    assert (al_dia["proximo_pago"], al_dia["dias_atraso"]) == ("2026-09-26", 0)

    fijar_momento(db, datetime(2026, 10, 4, 10, 0))
    atrasado = client.get("/portal/inicio", headers=token(client, "portal_c")).json()
    assert (atrasado["proximo_pago"], atrasado["dias_atraso"]) == ("2026-09-26", 8)

    # El comprobante del portal (Fig. 33) muestra el nuevo disponible, como el del negocio
    dueno = token(client, "portal_atraso")
    listado_id = client.get(f"/pagos/preparar/{cliente.cliente_id}", headers=dueno).json()["listado_id"]
    pago = client.post("/pagos", headers=dueno, json={"listado_id": listado_id, "monto_pagado": atrasado["proximo_pago_monto"]})
    assert pago.status_code == 201, pago.json()
    mis_pagos = client.get("/portal/mis-pagos", headers=token(client, "portal_c")).json()
    assert [p["disponible"] for p in mis_pagos] == ["500.00"]
