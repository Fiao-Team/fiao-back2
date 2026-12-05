"""Servicio de acceso (pseudocódigo 4.2): la lógica del inicio de sesión y
del cambio de contraseña. No sabe nada de HTTP; si algo falla, lanza ErrorNegocio."""

import secrets
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.auditoria import registrar_auditoria
from app.config.configuracion import get_settings
from app.config.seguridad import (
    MAX_BYTES_CLAVE,
    clave_demasiado_larga,
    crear_token,
    hash_password,
    verificar_password,
)
from app.config.sesion import motivo_cuenta_inactiva, sesion_de
from app.dto.acceso import LoginSalida
from app.entidades.acceso import Usuario
from app.excepciones.errores import ErrorNegocio

LARGO_MINIMO_CLAVE = 8  # igual que en RegistrarTienda (pseudocódigo 4.3)

# Freno a quien prueba claves una tras otra: tras 5 fallos seguidos con el mismo
# usuario, ese usuario espera 5 minutos. Se guarda en memoria del servidor.
INTENTOS_MAXIMOS = 5
ESPERA_SEGUNDOS = 300
_fallos_por_usuario: dict[str, list[float]] = {}


def _fallos_recientes(username: str) -> list[float]:
    ahora = time.monotonic()
    recientes = [t for t in _fallos_por_usuario.get(username, []) if ahora - t < ESPERA_SEGUNDOS]
    _fallos_por_usuario[username] = recientes
    return recientes


# Hash de una clave aleatoria que nadie conoce. Se calcula al cargar este módulo,
# es decir al iniciar el servidor, y no en el primer intento con un usuario que no
# existe: si no, ese intento haría dos operaciones de bcrypt y tardaría más.
_HASH_FICTICIO = hash_password(secrets.token_urlsafe(16))


def iniciar_sesion(db: Session, username: str, password: str, ip: str | None) -> LoginSalida:
    """IniciarSesion: verifica usuario y contraseña, registra el LOGIN y entrega el token."""
    clave_intentos = username.strip().lower()
    if len(_fallos_recientes(clave_intentos)) >= INTENTOS_MAXIMOS:
        raise ErrorNegocio(429, "Demasiados intentos fallidos. Espera unos minutos e inténtalo de nuevo.")

    usuario = db.scalar(select(Usuario).where(Usuario.username == username))

    # Mismo mensaje si el usuario no existe o la clave está mal:
    # así no se revela qué usuarios existen. Si el usuario no existe, igual se
    # verifica la clave contra un hash ficticio para que la respuesta tarde lo
    # mismo (sin esto, el tiempo de respuesta delataba qué usuarios existen).
    hash_guardado = usuario.password_hash if usuario is not None else _HASH_FICTICIO
    clave_correcta = verificar_password(password, hash_guardado)
    if usuario is None or not clave_correcta:
        _fallos_recientes(clave_intentos).append(time.monotonic())
        raise ErrorNegocio(401, "Usuario o contraseña incorrectos")
    _fallos_por_usuario.pop(clave_intentos, None)

    motivo = motivo_cuenta_inactiva(usuario)
    if motivo:
        raise ErrorNegocio(403, motivo)

    sesion = sesion_de(usuario)
    registrar_auditoria(db, usuario.usuario_id, "LOGIN", "usuarios", usuario.usuario_id, ip)
    db.commit()

    return LoginSalida(
        access_token=crear_token(sesion.usuario_id, sesion.rol.value, sesion.tienda_id, sesion.cliente_id),
        rol=sesion.rol,
        nombres=usuario.nombres,
        tienda_id=sesion.tienda_id,
        cliente_id=sesion.cliente_id,
        fecha_simulada_habilitada=get_settings().fecha_simulada_habilitada,
    )


def cambiar_contrasena(
    db: Session, usuario_id: int, actual: str, nueva: str, ip: str | None
) -> None:
    """Cambia la contraseña del usuario que inició sesión (cualquier rol).

    Los errores usan 400 y no 401: un 401 haría que el frontend cierre la sesión.
    """
    usuario = db.get(Usuario, usuario_id)

    if not verificar_password(actual, usuario.password_hash):
        raise ErrorNegocio(400, "La contraseña actual no es correcta")
    if len(nueva) < LARGO_MINIMO_CLAVE:
        raise ErrorNegocio(400, f"La contraseña nueva debe tener al menos {LARGO_MINIMO_CLAVE} caracteres")
    if clave_demasiado_larga(nueva):
        raise ErrorNegocio(
            400,
            f"La contraseña nueva es demasiado larga: máximo {MAX_BYTES_CLAVE} bytes "
            "(la ñ y las tildes cuentan como 2 y los emojis como 4)",
        )
    if nueva == actual:
        raise ErrorNegocio(400, "La contraseña nueva debe ser distinta de la actual")

    usuario.password_hash = hash_password(nueva)
    # No se guardan las contraseñas (ni sus hashes) en la auditoría, solo que hubo un cambio.
    registrar_auditoria(db, usuario.usuario_id, "CAMBIO_CLAVE", "usuarios", usuario.usuario_id, ip)
    db.commit()
