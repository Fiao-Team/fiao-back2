"""Fecha del sistema: consultar y cambiar la fecha simulada."""

from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config.auditoria import registrar_auditoria
from app.config.configuracion import get_settings
from app.dto.sistema import CambioFechaResultado, FechaSistema
from app.entidades.cobro import ListadoPago, Pago
from app.entidades.configuracion import ParametrosSistema
from app.entidades.venta import Transaccion
from app.excepciones.errores import ErrorNegocio
from app.servicios.cortes import generar_cortes_pendientes
from app.servicios.reloj_sistema import RelojSistema


def consultar_fecha(reloj: RelojSistema) -> FechaSistema:
    return FechaSistema(
        fecha_real=reloj.ahora_real().date(),
        fecha_simulada=reloj.fecha_simulada(),
        hoy=reloj.hoy(),
    )


def _ultimo_movimiento(db: Session) -> date | None:
    fechas = [
        db.scalar(select(func.max(Transaccion.fecha_hora_compra))),
        db.scalar(select(func.max(ListadoPago.fecha_corte))),
        db.scalar(select(func.max(Pago.fecha_pago_real))),
    ]
    dias = [f.date() if isinstance(f, datetime) else f for f in fechas if f is not None]
    return max(dias, default=None)


def cambiar_fecha_simulada(
    db: Session,
    usuario_id: int,
    reloj: RelojSistema,
    nueva: date | None,
    ip: str | None = None,
) -> CambioFechaResultado:
    """Cambia la fecha simulada (None = fecha real) y genera los cortes pendientes."""
    if not get_settings().fecha_simulada_habilitada:
        raise ErrorNegocio(403, "La fecha simulada no está disponible en esta versión.")
    real = reloj.ahora_real()
    nuevo_hoy = nueva or real.date()

    # No se retrocede: quedarían compras "del futuro".
    ultimo = _ultimo_movimiento(db)
    if ultimo is not None and nuevo_hoy < ultimo:
        raise ErrorNegocio(
            400,
            f"No se puede retroceder: hay movimientos hasta el {ultimo:%d/%m/%Y}. "
            f"Elige esa fecha o una posterior.",
        )

    parametros = db.scalar(select(ParametrosSistema).limit(1))
    if parametros is None:
        parametros = ParametrosSistema(parametro_id=1)
        db.add(parametros)
    anterior = parametros.fecha_simulada

    parametros.fecha_simulada = nueva
    parametros.actualizado_por = usuario_id
    parametros.fecha_actualizacion = func.now()
    db.flush()
    registrar_auditoria(
        db, usuario_id, "CAMBIO_FECHA", "parametros_sistema", parametros.parametro_id, ip,
        datos_anteriores={"fecha_simulada": anterior.isoformat() if anterior else None},
        datos_nuevos={"fecha_simulada": nueva.isoformat() if nueva else None},
    )
    db.commit()

    generados = generar_cortes_pendientes(db, datetime.combine(nuevo_hoy, real.time()))

    return CambioFechaResultado(
        **consultar_fecha(reloj).model_dump(), listados_generados=generados
    )
