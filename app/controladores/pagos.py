"""Controlador de pagos (Fig. 20 a 22). Solo el administrador del negocio, con SU tienda."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config.db import get_db
from app.config.sesion import Sesion, requiere_rol
from app.dto.pagos import ClientePorCobrar, Comprobante, PreparacionPago, RegistrarPagoEntrada
from app.entidades.enums import Rol
from app.servicios import pagos as servicio
from app.servicios.reloj_sistema import RelojSistema, obtener_reloj

router = APIRouter(prefix="/pagos", tags=["pagos"])
solo_negocio = requiere_rol(Rol.ADMIN_NEGOCIO)


@router.get("/clientes", response_model=list[ClientePorCobrar])
def clientes_por_cobrar(sesion: Sesion = Depends(solo_negocio), db: Session = Depends(get_db)):
    """Clientes con listados sin pagar (para elegir a quién cobrar)."""
    return servicio.clientes_por_cobrar(db, sesion.tienda_id)


@router.get("/preparar/{cliente_id}", response_model=PreparacionPago)
def preparar_pago(
    cliente_id: int,
    sesion: Sesion = Depends(solo_negocio),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 20 y 21: total a hoy del listado más antiguo."""
    return servicio.preparar_pago(db, sesion.tienda_id, cliente_id, reloj.hoy())


@router.post("", response_model=Comprobante, status_code=201)
def registrar_pago(
    datos: RegistrarPagoEntrada,
    request: Request,
    sesion: Sesion = Depends(solo_negocio),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Registra el pago completo y devuelve el comprobante (Fig. 22)."""
    ip = request.client.host if request.client else None
    return servicio.registrar_pago(db, sesion.tienda_id, sesion.usuario_id, datos, reloj, ip)


@router.get("/{pago_id}", response_model=Comprobante)
def comprobante(pago_id: int, sesion: Sesion = Depends(solo_negocio), db: Session = Depends(get_db)):
    """Vuelve a mostrar el comprobante de un pago."""
    return servicio.comprobante(db, sesion.tienda_id, pago_id)
