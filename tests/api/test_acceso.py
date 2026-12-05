"""Inicio de sesión con los 3 roles (pseudocódigo 4.2, Fig. 1)."""

from datetime import time
from decimal import Decimal as D

import bcrypt
import pytest
from fastapi import Depends
from sqlalchemy import select

from app.config.seguridad import hash_password
from app.config.sesion import Sesion, requiere_rol
from app.entidades.enums import Rol
from app.main import app
from app.servicios import acceso as servicio_acceso
from app.entidades.acceso import AuditoriaSistema, Tienda, Usuario
from app.entidades.catalogo import Cliente
from app.entidades.tipos import BAJA

CLAVE = "clave-de-prueba"


# Ruta solo para probar el candado requiere_rol (no existe en la app real).
@app.get("/_prueba/solo-negocio")
def _solo_negocio(sesion: Sesion = Depends(requiere_rol(Rol.ADMIN_NEGOCIO))):
    return {"tienda_id": sesion.tienda_id}


def crear_usuario(db, username, rol, nombres="Prueba"):
    u = Usuario(username=username, password_hash=hash_password(CLAVE), nombres=nombres, rol=rol)
    db.add(u)
    db.flush()
    return u


@pytest.fixture
def datos(db):
    """Admin del sistema, una tienda con su dueño y una clienta."""
    admin = crear_usuario(db, "admin_t", Rol.ADMIN_SISTEMA)
    dueno = crear_usuario(db, "donpepe_t", Rol.ADMIN_NEGOCIO, "José Ramírez")
    tienda = Tienda(admin_usuario_id=dueno.usuario_id, nombre_comercial="Bodega Don Pepe", ruc="20123456789")
    db.add(tienda)
    db.flush()
    u_rosa = crear_usuario(db, "rosa_t", Rol.CLIENTE, "Rosa Díaz")
    rosa = Cliente(
        tienda_id=tienda.tienda_id, usuario_id=u_rosa.usuario_id, dni="72819436",
        nombres_apellidos="Rosa Díaz", telefono="987654321", direccion="Av. Los Olivos 245",
        limite_credito=D("500.00"), plazo_max_meses=6, dia_corte=20, hora_corte=time(23, 59),
        dia_pago=26, tasa_compensatoria=D("30"), tasa_moratoria=D("5"),
    )
    db.add(rosa)
    db.flush()
    return {"admin": admin, "dueno": dueno, "tienda": tienda, "u_rosa": u_rosa, "rosa": rosa}


def login(client, username, password=CLAVE):
    return client.post("/auth/login", json={"username": username, "password": password})


def token(client, username):
    return {"Authorization": f"Bearer {login(client, username).json()['access_token']}"}


# --- Inicio de sesión correcto, uno por rol ---

def test_login_admin_sistema(client, datos):
    r = login(client, "admin_t")
    assert r.status_code == 200
    assert r.json()["rol"] == "ADMIN_SISTEMA"
    assert r.json()["tienda_id"] is None


def test_login_admin_negocio_lleva_su_tienda(client, datos):
    r = login(client, "donpepe_t")
    assert r.status_code == 200
    assert r.json()["rol"] == "ADMIN_NEGOCIO"
    assert r.json()["tienda_id"] == datos["tienda"].tienda_id


def test_login_cliente_lleva_su_cliente(client, datos):
    r = login(client, "rosa_t")
    assert r.status_code == 200
    assert r.json()["cliente_id"] == datos["rosa"].cliente_id
    assert r.json()["tienda_id"] == datos["tienda"].tienda_id


# --- Errores ---

def test_clave_incorrecta(client, datos):
    r = login(client, "rosa_t", "otra-clave")
    assert r.status_code == 401
    assert r.json()["detail"] == "Usuario o contraseña incorrectos"


def test_usuario_inexistente_da_el_mismo_mensaje(client, datos):
    r = login(client, "nadie")
    assert r.status_code == 401
    assert r.json()["detail"] == "Usuario o contraseña incorrectos"


def test_usuario_inexistente_tambien_verifica_la_clave(client, datos, monkeypatch):
    """Exista o no el usuario, se verifica la clave con bcrypt: así la respuesta tarda
    lo mismo y el tiempo no delata qué usuarios existen."""
    hashes_verificados = []
    verificar_original = servicio_acceso.verificar_password

    def espia(clave, password_hash):
        hashes_verificados.append(password_hash)
        return verificar_original(clave, password_hash)

    monkeypatch.setattr(servicio_acceso, "verificar_password", espia)
    assert login(client, "nadie").status_code == 401
    assert login(client, "rosa_t", "otra-clave").status_code == 401
    assert len(hashes_verificados) == 2  # uno por intento
    assert hashes_verificados[0] != datos["u_rosa"].password_hash  # hash ficticio, no el de un usuario


# Claves de más de 72 bytes en UTF-8. Las de ñ y emojis tienen menos de 72
# caracteres pero ocupan más bytes: 37 eñes son 74 bytes y 19 emojis, 76.
CLAVES_DE_MAS_DE_72_BYTES = [
    pytest.param("a" * 73, id="73-letras"),
    pytest.param("ñ" * 37, id="37-enes"),
    pytest.param("🔒" * 19, id="19-emojis"),
]
# Claves de 72 bytes exactos, el máximo que acepta bcrypt.
CLAVES_DE_72_BYTES = [
    pytest.param("b" * 72, id="72-letras"),
    pytest.param("ñ" * 36, id="36-enes"),
    pytest.param("🔒" * 18, id="18-emojis"),
]


@pytest.mark.parametrize("clave", CLAVES_DE_MAS_DE_72_BYTES)
@pytest.mark.parametrize("username", ["rosa_t", "nadie"])
def test_clave_de_mas_de_72_bytes_es_clave_incorrecta(client, datos, username, clave):
    """bcrypt no acepta más de 72 bytes: antes respondía error 500, ahora es una clave incorrecta."""
    r = login(client, username, clave)
    assert (r.status_code, r.json()["detail"]) == (401, "Usuario o contraseña incorrectos")


@pytest.mark.parametrize("clave", CLAVES_DE_72_BYTES)
def test_clave_de_72_bytes_sigue_funcionando(client, db, datos, clave):
    datos["u_rosa"].password_hash = hash_password(clave)
    db.flush()
    assert login(client, "rosa_t", clave).status_code == 200


def test_hash_ficticio_listo_al_iniciar_el_servidor(client, datos, monkeypatch):
    """El hash ficticio se calcula al cargar el módulo y no en el primer intento con un
    usuario inexistente: ese intento hace una sola operación de bcrypt, igual que con
    un usuario que sí existe (antes el primero hacía dos y tardaba más)."""
    assert servicio_acceso._HASH_FICTICIO.startswith("$2")

    operaciones = []
    hashpw_original, checkpw_original = bcrypt.hashpw, bcrypt.checkpw

    def hashpw_espia(*args):
        operaciones.append("hashpw")
        return hashpw_original(*args)

    def checkpw_espia(*args):
        operaciones.append("checkpw")
        return checkpw_original(*args)

    monkeypatch.setattr(bcrypt, "hashpw", hashpw_espia)
    monkeypatch.setattr(bcrypt, "checkpw", checkpw_espia)

    assert login(client, "nadie").status_code == 401
    assert operaciones == ["checkpw"]


def test_tienda_de_baja_bloquea_al_dueno_y_a_sus_clientes(client, db, datos):
    datos["tienda"].estado = BAJA
    db.flush()
    assert login(client, "donpepe_t").status_code == 403
    assert login(client, "rosa_t").status_code == 403


def test_cliente_de_baja_no_puede_entrar(client, db, datos):
    datos["rosa"].estado = BAJA
    db.flush()
    r = login(client, "rosa_t")
    assert (r.status_code, r.json()["detail"]) == (403, "Cuenta inactiva")


def test_baja_bloquea_aunque_ya_tenga_token(client, db, datos):
    cabecera = token(client, "donpepe_t")
    datos["tienda"].estado = BAJA
    db.flush()
    assert client.get("/auth/yo", headers=cabecera).status_code == 403


# --- Auditoría ---

def test_login_queda_en_auditoria(client, db, datos):
    login(client, "rosa_t")
    registro = db.scalar(select(AuditoriaSistema).where(AuditoriaSistema.usuario_id == datos["u_rosa"].usuario_id))
    assert (registro.accion, registro.tabla_afectada) == ("LOGIN", "usuarios")


# --- Sesión y candado por rol ---

def test_sin_token_no_hay_acceso(client, datos):
    assert client.get("/auth/yo").status_code == 401


def test_token_falso_no_sirve(client, datos):
    assert client.get("/auth/yo", headers={"Authorization": "Bearer abc.def.ghi"}).status_code == 401


def test_candado_por_rol(client, datos):
    ok = client.get("/_prueba/solo-negocio", headers=token(client, "donpepe_t"))
    assert ok.status_code == 200
    assert ok.json() == {"tienda_id": datos["tienda"].tienda_id}

    assert client.get("/_prueba/solo-negocio", headers=token(client, "rosa_t")).status_code == 403
    assert client.get("/_prueba/solo-negocio", headers=token(client, "admin_t")).status_code == 403


# --- Cambiar contraseña ---

def cambiar(client, cabecera, actual, nueva):
    return client.post(
        "/auth/cambiar-contrasena",
        json={"password_actual": actual, "password_nueva": nueva},
        headers=cabecera,
    )


def test_cambiar_contrasena_correcto(client, db, datos):
    r = cambiar(client, token(client, "rosa_t"), CLAVE, "nueva-clave-123")
    assert r.status_code == 204
    assert login(client, "rosa_t", "nueva-clave-123").status_code == 200
    assert login(client, "rosa_t", CLAVE).status_code == 401
    registro = db.scalar(select(AuditoriaSistema).where(AuditoriaSistema.accion == "CAMBIO_CLAVE"))
    assert registro.usuario_id == datos["u_rosa"].usuario_id


def test_cambiar_contrasena_actual_incorrecta(client, datos):
    r = cambiar(client, token(client, "donpepe_t"), "no-es-esta", "nueva-clave-123")
    # 400 y no 401: el frontend no debe cerrar la sesión por esto
    assert (r.status_code, r.json()["detail"]) == (400, "La contraseña actual no es correcta")


def test_cambiar_contrasena_con_actual_de_mas_de_72_bytes(client, datos):
    r = cambiar(client, token(client, "donpepe_t"), "a" * 100, "nueva-clave-123")
    assert (r.status_code, r.json()["detail"]) == (400, "La contraseña actual no es correcta")


@pytest.mark.parametrize("nueva", CLAVES_DE_MAS_DE_72_BYTES)
def test_cambiar_contrasena_nueva_de_mas_de_72_bytes(client, datos, nueva):
    """Antes bcrypt lanzaba ValueError y la API respondía 500; ahora es un 400 con su mensaje."""
    r = cambiar(client, token(client, "rosa_t"), CLAVE, nueva)
    assert r.status_code == 400
    assert r.json()["detail"].startswith("La contraseña nueva es demasiado larga: máximo 72 bytes")
    # La clave no cambió
    assert login(client, "rosa_t", CLAVE).status_code == 200


@pytest.mark.parametrize("nueva", CLAVES_DE_72_BYTES)
def test_cambiar_contrasena_nueva_de_72_bytes(client, datos, nueva):
    assert cambiar(client, token(client, "rosa_t"), CLAVE, nueva).status_code == 204
    assert login(client, "rosa_t", nueva).status_code == 200


def test_cambiar_contrasena_muy_corta(client, datos):
    r = cambiar(client, token(client, "admin_t"), CLAVE, "1234567")
    assert r.status_code == 400
    assert "al menos 8" in r.json()["detail"]


def test_cambiar_contrasena_igual_a_la_actual(client, datos):
    r = cambiar(client, token(client, "admin_t"), CLAVE, CLAVE)
    assert r.status_code == 400


def test_cambiar_contrasena_sin_sesion(client, datos):
    assert cambiar(client, {}, CLAVE, "nueva-clave-123").status_code == 401


def test_demasiados_intentos_fallidos_frenan_al_usuario(client, datos):
    for _ in range(servicio_acceso.INTENTOS_MAXIMOS):
        assert login(client, "rosa_t", "otra-clave").status_code == 401
    r = login(client, "ROSA_T")  # aunque ahora la clave sea la correcta
    assert r.status_code == 429
    assert login(client, "donpepe_t").status_code == 200  # los demás usuarios siguen entrando
