"""Controlador de la fecha del sistema (solo el administrador del sistema)."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config.db import get_db
from app.config.sesion import Sesion, requiere_rol
from app.dto.sistema import CambiarFechaEntrada, CambioFechaResultado, FechaSistema
from app.entidades.enums import Rol
from app.servicios import sistema as servicio
from app.servicios.reloj_sistema import RelojSistema, obtener_reloj

router = APIRouter(prefix="/sistema", tags=["sistema"])
solo_admin_sistema = requiere_rol(Rol.ADMIN_SISTEMA)


@router.get("/fecha", response_model=FechaSistema)
def consultar_fecha(
    _: Sesion = Depends(solo_admin_sistema),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    return servicio.consultar_fecha(reloj)


@router.put("/fecha-simulada", response_model=CambioFechaResultado)
def cambiar_fecha_simulada(
    datos: CambiarFechaEntrada,
    request: Request,
    sesion: Sesion = Depends(solo_admin_sistema),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    ip = request.client.host if request.client else None
    return servicio.cambiar_fecha_simulada(db, sesion.usuario_id, reloj, datos.fecha_simulada, ip)
