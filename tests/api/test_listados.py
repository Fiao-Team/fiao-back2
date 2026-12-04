"""Listados de pago (Fig. 23 y 24) con los Juegos 1 y 2."""

from datetime import datetime
from decimal import Decimal as D

import pytest

from app.entidades.cobro import ListadoPago, Pago
from app.entidades.enums import EstadoListado, Rol
from app.servicios.cortes import generar_cortes_pendientes
from tests.api.datos import crear_rosa, crear_tienda, crear_usuario, fijar_momento, token
from tests.api.test_cortes import cab, carlos_con_compras, item, tienda, vender  # noqa: F401  (fixtures)


@pytest.fixture
def con_listados(client, db, tienda, cab, carlos_con_compras):
    """Juego 1 (Rosa, 15/09) + Juego 2 (Carlos) y los cortes hasta el 01/11."""
    rosa = crear_rosa(db, tienda)
    p = tienda.productos
    vender(client, db, cab, datetime(2026, 9, 15, 10, 0), rosa, [
        item(p["arroz"], 1), item(p["aceite"], 1), item(p["leche"], 2), item(p["licuadora"], 1, "EN_MESES")],
        cuotas=3)
    generar_cortes_pendientes(db, datetime(2026, 11, 1, 8, 0))
    return {"rosa": rosa, "carlos": carlos_con_compras}


def listados(client, cab, **params):
    r = client.get("/listados", params=params, headers=cab)
    assert r.status_code == 200, r.json()
    return r.json()


def de(datos, cliente):
    return next(l for l in datos["listados"] if l["cliente"] == cliente)


def test_juego2_vencido_el_04_10_suma_el_atraso(client, db, cab, con_listados):
    """Fig. 23: el 04/10 Carlos lleva 8 días de atraso -> 293.54 + 1.94 + 0.33 = 295.81."""
    fijar_momento(db, datetime(2026, 10, 4, 10, 0))
    datos = listados(client, cab, periodo="2026-09")

    assert datos["periodo"] == "2026-09"
    assert [l["cliente"] for l in datos["listados"]] == ["Carlos Mendoza", "Rosa Díaz"]
    carlos = de(datos, "Carlos Mendoza")
    assert carlos["estado"] == "VENCIDO"
    assert carlos["cantidad_items"] == 2
    assert (D(carlos["subtotal"]), carlos["dias_atraso"]) == (D("293.54"), 8)
    assert (D(carlos["interes_comp_atraso"]), D(carlos["interes_mora"])) == (D("1.94"), D("0.33"))
    assert D(carlos["total"]) == D("295.81")
    # Rosa (sin pagar todavía) también está vencida, con 1 ítem
    assert de(datos, "Rosa Díaz")["cantidad_items"] == 1


def test_detalle_del_listado_de_carlos(client, db, cab, con_listados):
    """Fig. 24: renglones (C, d, I, S / Ak, 30, Ik, Rk), atraso y TEA aplicadas."""
    fijar_momento(db, datetime(2026, 10, 4, 10, 0))
    listado_id = de(listados(client, cab, periodo="2026-09"), "Carlos Mendoza")["listado_id"]

    d = client.get(f"/listados/{listado_id}", headers=cab).json()
    assert (d["fecha_corte"], d["fecha_pago_pactada"], d["fecha_referencia"]) == (
        "2026-09-20", "2026-09-26", "2026-10-04")
    assert (D(d["tea_comp"]), D(d["tea_mora"])) == (D("34.4888824"), D("5.1161898"))
    compra, cuota = d["items"]
    assert (compra["es_cuota"], D(compra["monto"]), compra["dias"], D(compra["interes"]), D(compra["total"])) == (
        False, D("180.00"), 21, D("3.14"), D("183.14"))
    assert (cuota["es_cuota"], cuota["descripcion"], D(cuota["monto"]), D(cuota["interes"]), D(cuota["total"])) == (
        True, "Cuota 1 de 2 · Licuadora Oster", D("105.08"), D("5.32"), D("110.40"))
    assert D(d["total"]) == D("295.81")


def test_en_la_fecha_de_pago_todavia_no_hay_atraso(client, db, cab, con_listados):
    fijar_momento(db, datetime(2026, 9, 26, 18, 0))
    carlos = de(listados(client, cab, periodo="2026-09"), "Carlos Mendoza")
    assert (carlos["estado"], carlos["dias_atraso"], D(carlos["total"])) == ("PENDIENTE", 0, D("293.54"))


def test_pagado_mide_el_atraso_hasta_el_dia_del_pago(client, db, cab, con_listados):
    """Un listado pagado el 04/10 sigue mostrando 8 días aunque hoy sea 20/10."""
    listado_id = de(listados(client, cab, periodo="2026-09"), "Carlos Mendoza")["listado_id"]
    carlos = db.get(ListadoPago, listado_id)
    carlos.estado = EstadoListado.PAGADO
    db.add(Pago(listado_id=carlos.listado_id, fecha_pago_real=datetime(2026, 10, 4, 11, 0), monto_pagado=D("295.81")))
    db.flush()

    fijar_momento(db, datetime(2026, 10, 20, 10, 0))
    datos = listados(client, cab, periodo="2026-09", estado="PAGADO")
    assert [l["cliente"] for l in datos["listados"]] == ["Carlos Mendoza"]
    pagado = datos["listados"][0]
    assert (pagado["fecha_pago_real"], pagado["dias_atraso"], D(pagado["total"])) == ("2026-10-04", 8, D("295.81"))


def test_filtro_por_estado_y_periodo_por_defecto(client, db, cab, con_listados):
    fijar_momento(db, datetime(2026, 11, 1, 10, 0))
    # Sin período: el mes del último corte (20/10)
    assert listados(client, cab)["periodo"] == "2026-10"
    assert listados(client, cab, periodo="2026-09", estado="PAGADO")["listados"] == []
    assert len(listados(client, cab, periodo="2026-09", estado="vencido")["listados"]) == 2
    assert listados(client, cab, periodo="2026-08")["listados"] == []


@pytest.mark.parametrize("params, mensaje", [
    ({"periodo": "2026-13"}, "Período no válido. Usa el formato AAAA-MM."),
    ({"periodo": "setiembre"}, "Período no válido. Usa el formato AAAA-MM."),
    ({"estado": "ATRASADO"}, "Estado no válido. Usa TODOS, PENDIENTE, VENCIDO o PAGADO."),
])
def test_filtros_no_validos(client, db, cab, params, mensaje):
    r = client.get("/listados", params=params, headers=cab)
    assert (r.status_code, r.json()["detail"]) == (400, mensaje)


def test_otra_tienda_no_ve_los_listados(client, db, cab, con_listados):
    crear_tienda(db, "otra_tienda", "Otra Tienda", "20999999991")
    otra = token(client, "otra_tienda")
    fijar_momento(db, datetime(2026, 10, 4, 10, 0))
    listado_id = de(listados(client, cab, periodo="2026-09"), "Carlos Mendoza")["listado_id"]

    assert listados(client, otra, periodo="2026-09")["listados"] == []
    assert client.get(f"/listados/{listado_id}", headers=otra).status_code == 404


def test_solo_el_administrador_del_negocio(client, db):
    crear_usuario(db, "admin_lis", Rol.ADMIN_SISTEMA)
    assert client.get("/listados", headers=token(client, "admin_lis")).status_code == 403
