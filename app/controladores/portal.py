"""Rutas de autoservicio del cliente. Nunca reciben un identificador de cliente."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.config.db import get_db
from app.config.sesion import Sesion, requiere_rol
from app.dto.clientes import ClienteResumenDTO
from app.dto.portal import PortalCompraCuotasDTO, PortalCuentaDTO, PortalInicioDTO, PortalPagoDTO
from app.entidades.enums import Rol
from app.servicios import portal as servicio
from app.servicios.reloj_sistema import RelojSistema, obtener_reloj

router = APIRouter(prefix="/portal", tags=["portal del cliente"])
solo_cliente = requiere_rol(Rol.CLIENTE)


@router.get("/inicio", response_model=PortalInicioDTO)
def inicio(
    sesion: Sesion = Depends(solo_cliente),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 28: resumen del crédito del cliente autenticado."""
    return servicio.inicio(db, sesion, reloj)


@router.get("/mi-cuenta", response_model=PortalCuentaDTO)
def mi_cuenta(
    estado: str = Query("TODOS", description="TODOS, PENDIENTE o PAGADO"),
    sesion: Sesion = Depends(solo_cliente),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 29 y 30: compras, cuotas y listados del cliente autenticado."""
    return servicio.cuenta(db, sesion, reloj, estado)


@router.get("/mis-cuotas", response_model=list[PortalCompraCuotasDTO])
def mis_cuotas(
    sesion: Sesion = Depends(solo_cliente),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 31: cronogramas y avance de las compras en cuotas propias."""
    return servicio.cuotas(db, sesion, reloj)


@router.get("/mis-pagos", response_model=list[PortalPagoDTO])
def mis_pagos(
    sesion: Sesion = Depends(solo_cliente),
    db: Session = Depends(get_db),
):
    """Fig. 32 y 33: historial de pagos y datos de sus comprobantes."""
    return servicio.pagos(db, sesion)


@router.get("/mis-condiciones", response_model=ClienteResumenDTO)
def mis_condiciones(
    sesion: Sesion = Depends(solo_cliente),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 34: condiciones pactadas para el cliente autenticado."""
    return servicio.condiciones(db, sesion, reloj)
