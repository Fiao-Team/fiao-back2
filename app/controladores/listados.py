"""Controlador de listados de pago (Fig. 23 y 24). Solo el administrador del negocio, con SU tienda."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config.db import get_db
from app.config.sesion import Sesion, requiere_rol
from app.dto.listados import ListadoDetalle, ListadosDelPeriodo
from app.entidades.enums import Rol
from app.servicios import listados as servicio
from app.servicios.reloj_sistema import RelojSistema, obtener_reloj

router = APIRouter(prefix="/listados", tags=["listados"])
solo_negocio = requiere_rol(Rol.ADMIN_NEGOCIO)


@router.get("", response_model=ListadosDelPeriodo)
def listar_listados(
    periodo: str | None = None,
    estado: str = "TODOS",
    sesion: Sesion = Depends(solo_negocio),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 23: listados del período (AAAA-MM) filtrados por estado."""
    return servicio.listar_listados(db, sesion.tienda_id, reloj.hoy(), periodo, estado)


@router.get("/{listado_id}", response_model=ListadoDetalle)
def detalle_listado(
    listado_id: int,
    sesion: Sesion = Depends(solo_negocio),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 24: renglones, atraso y total a pagar."""
    return servicio.detalle_listado(db, sesion.tienda_id, listado_id, reloj.hoy())
