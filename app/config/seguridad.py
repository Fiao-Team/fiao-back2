"""Contraseñas: se guardan solo como hash (bcrypt), nunca en texto.

bcrypt agrega una "sal" aleatoria, así que dos usuarios con la misma
contraseña tienen hashes distintos. Para verificar no se "descifra" el hash:
se vuelve a calcular con la clave ingresada y se compara.
"""

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.config.configuracion import get_settings

_ALGORITMO = "HS256"
MAX_BYTES_CLAVE = 72  # bcrypt no acepta claves más largas


def clave_demasiado_larga(clave: str) -> bool:
    """True si la clave ocupa más de 72 bytes en UTF-8, el máximo que acepta bcrypt.

    Se cuentan bytes y no caracteres: la ñ y las vocales con tilde ocupan 2 bytes
    y un emoji ocupa 4, así que 37 eñes ya son 74 bytes.
    """
    return len(clave.encode("utf-8")) > MAX_BYTES_CLAVE


def hash_password(clave: str) -> str:
    """Devuelve el hash de la contraseña (60 caracteres, cabe en varchar(64))."""
    return bcrypt.hashpw(clave.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verificar_password(clave: str, password_hash: str) -> bool:
    """True si la contraseña ingresada corresponde al hash guardado.

    bcrypt solo acepta hasta 72 bytes y desde la versión 5 lanza ValueError con una
    clave más larga. Como con bcrypt 5 nunca se pudo guardar una clave así, una
    clave más larga no coincide con ningún hash: se responde False en vez de fallar.
    """
    if clave_demasiado_larga(clave):
        return False
    return bcrypt.checkpw(clave.encode("utf-8"), password_hash.encode("utf-8"))


# ---------- Tokens de sesión (JWT) ----------
# El token es un texto firmado con JWT_SECRET que el frontend envía en cada
# petición. Si alguien lo modifica, la firma deja de coincidir y se rechaza.


def crear_token(usuario_id: int, rol: str, tienda_id: int | None, cliente_id: int | None) -> str:
    """Crea el token que se entrega al iniciar sesión."""
    s = get_settings()
    datos = {
        "sub": str(usuario_id),
        "rol": rol,
        "tienda_id": tienda_id,
        "cliente_id": cliente_id,
        "exp": datetime.now(UTC) + timedelta(minutes=s.jwt_minutos_expiracion),
    }
    return jwt.encode(datos, s.jwt_secret, algorithm=_ALGORITMO)


def leer_token(token: str) -> dict:
    """Devuelve los datos del token. Lanza jwt.InvalidTokenError si es falso o venció."""
    return jwt.decode(token, get_settings().jwt_secret, algorithms=[_ALGORITMO])
