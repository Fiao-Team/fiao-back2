"""Reportes del administrador del negocio, limitados a su tienda."""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.config.db import get_db
from app.config.sesion import Sesion, requiere_rol
from app.dto.reportes import (
    ClientesEnMoraReporteDTO,
    CuentasPorCobrarReporteDTO,
    EstadoCuentaReporteDTO,
)
from app.entidades.enums import Moneda, Rol
from app.servicios import reportes as servicio
from app.servicios import reportes_excel
from app.servicios.reloj_sistema import RelojSistema, obtener_reloj

router = APIRouter(prefix="/reportes", tags=["reportes"])
solo_negocio = requiere_rol(Rol.ADMIN_NEGOCIO)
Formato = Literal["json", "xlsx"]
TIPO_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _xlsx(contenido: bytes, nombre: str) -> Response:
    return Response(contenido, media_type=TIPO_XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{nombre}.xlsx"'})


@router.get("/estado-cuenta", response_model=EstadoCuentaReporteDTO)
def estado_cuenta_cliente(
    cliente_id: int,
    periodo: str | None = Query(None, description="Mes del reporte con formato AAAA-MM"),
    formato: Formato = "json",
    sesion: Sesion = Depends(solo_negocio),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 25: movimientos del cliente del negocio para un mes."""
    datos = servicio.estado_cuenta_cliente(db, sesion, reloj, cliente_id, periodo)
    if formato == "xlsx":
        return _xlsx(reportes_excel.estado_cuenta(datos), f"fiao-estado-cuenta-{datos.periodo}")
    return datos


@router.get("/cuentas-por-cobrar", response_model=CuentasPorCobrarReporteDTO)
def cuentas_por_cobrar(
    periodo: str | None = Query(None, description="Mes del reporte con formato AAAA-MM"),
    moneda: Moneda | None = None,
    formato: Formato = "json",
    sesion: Sesion = Depends(solo_negocio),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 26: deuda pendiente agrupada por cliente en el período."""
    datos = servicio.cuentas_por_cobrar(db, sesion, reloj, periodo, moneda)
    if formato == "xlsx":
        return _xlsx(reportes_excel.cuentas_por_cobrar(datos), f"fiao-cuentas-por-cobrar-{datos.periodo}")
    return datos


@router.get("/clientes-en-mora", response_model=ClientesEnMoraReporteDTO)
def clientes_en_mora(
    moneda: Moneda | None = None,
    formato: Formato = "json",
    sesion: Sesion = Depends(solo_negocio),
    db: Session = Depends(get_db),
    reloj: RelojSistema = Depends(obtener_reloj),
):
    """Fig. 27: clientes con listados vencidos y recargos a la fecha del sistema."""
    datos = servicio.clientes_en_mora(db, sesion, reloj, moneda)
    if formato == "xlsx":
        return _xlsx(reportes_excel.clientes_en_mora(datos), f"fiao-clientes-en-mora-{datos.fecha_referencia}")
    return datos
