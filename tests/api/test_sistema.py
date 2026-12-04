"""Fecha del sistema: consultar y cambiar la fecha simulada."""

from datetime import datetime

import pytest
from sqlalchemy import select

from app.config.configuracion import get_settings
from app.entidades.acceso import AuditoriaSistema
from app.entidades.configuracion import ParametrosSistema
from app.entidades.enums import Rol
from tests.api.datos import CLAVE, crear_usuario, fijar_momento, token
from tests.api.test_cortes import cab, carlos_con_compras, tienda  # noqa: F401  (fixtures)

RUTA = "/sistema/fecha-simulada"


@pytest.fixture
def admin(client, db):
    crear_usuario(db, "admin_fecha", Rol.ADMIN_SISTEMA, "Administrador")
    return token(client, "admin_fecha")


def test_solo_el_administrador_del_sistema(client, db, cab):
    assert client.get("/sistema/fecha", headers=cab).status_code == 403
    assert client.put(RUTA, json={"fecha_simulada": "2026-10-01"}, headers=cab).status_code == 403
    assert client.get("/sistema/fecha").status_code == 401


def test_consultar_sin_fecha_simulada(client, db, admin):
    fijar_momento(db, datetime(2026, 9, 22, 18, 0))
    r = client.get("/sistema/fecha", headers=admin)
    assert r.json() == {"fecha_real": "2026-09-22", "fecha_simulada": None, "hoy": "2026-09-22"}


def test_adelantar_la_fecha_genera_los_cortes_y_se_audita(client, db, admin, carlos_con_compras):
    fijar_momento(db, datetime(2026, 9, 22, 18, 0))  # fecha real de la prueba

    r = client.put(RUTA, json={"fecha_simulada": "2026-11-01"}, headers=admin)
    assert r.status_code == 200, r.json()
    assert r.json() == {
        "fecha_real": "2026-09-22",
        "fecha_simulada": "2026-11-01",
        "hoy": "2026-11-01",
        "listados_generados": 2,  # cortes del 20/09 y del 20/10
    }

    log = db.scalar(select(AuditoriaSistema).where(AuditoriaSistema.accion == "CAMBIO_FECHA"))
    assert log.datos_anteriores == {"fecha_simulada": None}
    assert log.datos_nuevos == {"fecha_simulada": "2026-11-01"}

    # Volver a aplicar la misma fecha no duplica nada
    r = client.put(RUTA, json={"fecha_simulada": "2026-11-01"}, headers=admin)
    assert r.json()["listados_generados"] == 0


def test_no_se_puede_retroceder_antes_del_ultimo_movimiento(client, db, admin, carlos_con_compras):
    """La última compra de Carlos es del 22/09."""
    fijar_momento(db, datetime(2026, 9, 22, 18, 0))
    r = client.put(RUTA, json={"fecha_simulada": "2026-09-15"}, headers=admin)
    assert r.status_code == 400
    assert r.json()["detail"] == (
        "No se puede retroceder: hay movimientos hasta el 22/09/2026. Elige esa fecha o una posterior."
    )
    # La misma fecha del último movimiento sí se permite
    assert client.put(RUTA, json={"fecha_simulada": "2026-09-22"}, headers=admin).status_code == 200


def test_volver_a_la_fecha_real(client, db, admin, carlos_con_compras):
    fijar_momento(db, datetime(2026, 12, 2, 10, 0))  # fecha real después de las compras
    client.put(RUTA, json={"fecha_simulada": "2026-10-01"}, headers=admin)

    r = client.put(RUTA, json={"fecha_simulada": None}, headers=admin)
    assert r.status_code == 200
    assert (r.json()["fecha_simulada"], r.json()["hoy"]) == (None, "2026-12-02")
    assert r.json()["listados_generados"] == 1  # el corte del 20/10 ya pasó en la fecha real


def test_login_avisa_si_la_fecha_simulada_esta_disponible(client, db, admin, monkeypatch):
    def login():
        return client.post("/auth/login", json={"username": "admin_fecha", "password": CLAVE}).json()

    assert login()["fecha_simulada_habilitada"] is True
    monkeypatch.setattr(get_settings(), "fecha_simulada_habilitada", False)
    assert login()["fecha_simulada_habilitada"] is False


def test_apagada_no_se_puede_cambiar_la_fecha(client, db, admin, monkeypatch):
    """Versión oficial: la ruta se rechaza aunque se llame a mano y no se toca la base."""
    fijar_momento(db, datetime(2026, 12, 2, 10, 0))
    monkeypatch.setattr(get_settings(), "fecha_simulada_habilitada", False)

    r = client.put(RUTA, json={"fecha_simulada": "2026-12-20"}, headers=admin)
    assert r.status_code == 403
    assert r.json()["detail"] == "La fecha simulada no está disponible en esta versión."
    assert db.scalar(select(ParametrosSistema.fecha_simulada)) is None
    assert db.scalar(select(AuditoriaSistema).where(AuditoriaSistema.accion == "CAMBIO_FECHA")) is None

    consulta = client.get("/sistema/fecha", headers=admin).json()
    assert (consulta["fecha_simulada"], consulta["hoy"]) == (None, "2026-12-02")
