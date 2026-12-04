"""Exporta los reportes a Excel (.xlsx). Solo da formato: los importes ya vienen calculados."""

from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.worksheet.worksheet import Worksheet

from app.dto.reportes import ClientesEnMoraReporteDTO, CuentasPorCobrarReporteDTO, EstadoCuentaReporteDTO

FORMATO_MONTO = "#,##0.00"
FORMATO_FECHA = "DD/MM/YYYY"
NEGRITA = Font(bold=True)
ETIQUETAS = {
    "EN_MORA": "En mora", "CON_DEUDA": "Con deuda", "AL_DIA": "Al día", "VENCIDO": "Vencido",
    "PENDIENTE": "Pendiente", "PAGADA": "Pagada", "PAGADO": "Pagado", "ANULADA": "Anulada",
}


class _Hoja:
    """Escribe fila por fila con el tipo correcto de cada celda."""

    def __init__(self, ws: Worksheet):
        self.ws = ws
        self.fila = 1

    def escribir(self, *valores, negrita: bool = False) -> None:
        for columna, valor in enumerate(valores, start=1):
            celda = self.ws.cell(row=self.fila, column=columna)
            if isinstance(valor, Decimal):
                celda.value = valor
                celda.number_format = FORMATO_MONTO
            elif isinstance(valor, date):
                celda.value = valor
                celda.number_format = FORMATO_FECHA
            elif isinstance(valor, int):
                celda.value = valor
            elif valor is not None:
                celda.value = str(valor)
                celda.data_type = "s"  # un texto que empieza con "=" no debe volverse fórmula
            if negrita:
                celda.font = NEGRITA
        self.fila += 1

    def vacia(self) -> None:
        self.fila += 1

    def anchos(self, *anchos: int) -> None:
        for columna, ancho in enumerate(anchos, start=1):
            self.ws.column_dimensions[self.ws.cell(row=1, column=columna).column_letter].width = ancho


def _encabezado(h: _Hoja, titulo: str, tienda: str, detalle: str) -> None:
    h.escribir(tienda, negrita=True)
    h.escribir(titulo, negrita=True)
    h.escribir(detalle)
    h.vacia()


def _guardar(libro: Workbook) -> bytes:
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()


def estado_cuenta(d: EstadoCuentaReporteDTO) -> bytes:
    libro = Workbook()
    h = _Hoja(libro.active)
    h.ws.title = "Estado de cuenta"
    c = d.cliente
    _encabezado(h, "Estado de cuenta por cliente", d.nombre_tienda, f"Período {d.periodo}")
    h.escribir("Cliente", c.nombres_apellidos)
    h.escribir("DNI", c.dni)
    h.escribir("Moneda", c.moneda.value)
    h.escribir("Límite", c.limite_credito)
    h.escribir("Usado", c.saldo_deudor)
    h.escribir("Disponible", c.disponible)
    h.vacia()

    h.escribir("Movimientos del período", negrita=True)
    h.escribir("Fecha", "Detalle", "Forma de pago", "Monto", "Días", "Interés", "Total", "Estado",
               "Fecha de cancelación", negrita=True)
    for m in d.movimientos:
        h.escribir(m.fecha, m.detalle, m.forma_pago, m.monto, m.dias, m.interes, m.total,
                   ETIQUETAS.get(m.estado.value, m.estado.value), m.fecha_cancelacion)
    h.vacia()

    h.escribir("Listados de pago del período", negrita=True)
    h.escribir("Fecha pactada", "Capital", "Días de atraso", "Interés compensatorio", "Mora", "Estado",
               "Fecha de pago", negrita=True)
    for l in d.listados:
        h.escribir(l.fecha_pago_pactada, l.subtotal, l.dias_atraso, l.interes_comp_atraso, l.interes_mora,
                   ETIQUETAS.get(l.estado.value, l.estado.value), l.fecha_pago_real)
    h.vacia()

    h.escribir("Cuotas", negrita=True)
    h.escribir("Cuota", "Vencimiento", "Saldo inicial", "Interés", "Amortización", "Cuota", "Saldo final",
               "Estado", negrita=True)
    for q in d.cuotas:
        h.escribir(q.numero_cuota, q.fecha_vencimiento, q.saldo_inicial, q.interes_compensatorio,
                   q.amortizacion, q.monto_cuota, q.saldo_final, ETIQUETAS.get(q.estado_cuota.value, q.estado_cuota.value))
    h.vacia()

    h.escribir("Próximo pago", "Fecha", "Capital", "Interés", "Mora", "Total", negrita=True)
    h.escribir("", d.fecha_pago, d.capital_a_pagar, d.interes_a_pagar, d.mora_a_pagar, d.total_a_pagar)
    h.anchos(22, 40, 16, 14, 14, 16, 14, 14, 20)
    return _guardar(libro)


def cuentas_por_cobrar(d: CuentasPorCobrarReporteDTO) -> bytes:
    libro = Workbook()
    h = _Hoja(libro.active)
    h.ws.title = "Cuentas por cobrar"
    _encabezado(h, "Cuentas por cobrar", d.nombre_tienda,
                f"Período {d.periodo} · saldo al {d.fecha_referencia:%d/%m/%Y}")
    h.escribir("Cliente", "Moneda", "Capital pendiente", "Interés", "Mora", "Total", "Próxima fecha de pago",
               "Estado", negrita=True)
    for c in d.clientes:
        h.escribir(c.cliente, c.moneda.value, c.capital_pendiente, c.interes, c.mora, c.total,
                   c.proxima_fecha_pago, ETIQUETAS.get(c.situacion, c.situacion))
    h.vacia()
    # Soles y dólares nunca se suman: un total por moneda.
    for t in d.totales:
        h.escribir(f"Total general {t.moneda.value}", t.moneda.value, t.capital, t.interes, t.mora, t.total,
                   negrita=True)
    h.anchos(28, 10, 18, 14, 12, 14, 22, 14)
    return _guardar(libro)


def clientes_en_mora(d: ClientesEnMoraReporteDTO) -> bytes:
    libro = Workbook()
    h = _Hoja(libro.active)
    h.ws.title = "Clientes en mora"
    _encabezado(h, "Clientes en mora", d.nombre_tienda, f"Al {d.fecha_referencia:%d/%m/%Y}")
    h.escribir("Cliente", "Teléfono", "Moneda", "Fecha de pago pactada", "Días de atraso", "Monto vencido",
               "Interés compensatorio", "Mora", "Total", negrita=True)
    for c in d.clientes:
        h.escribir(c.cliente, c.telefono, c.moneda.value, c.fecha_pago_pactada, c.dias_atraso, c.monto_vencido,
                   c.interes_compensatorio, c.mora, c.total)
    h.vacia()
    for t in d.totales:
        h.escribir(f"Total general {t.moneda.value}", "", t.moneda.value, None, None, t.vencido,
                   t.interes_compensatorio, t.mora, t.total, negrita=True)
    h.anchos(28, 14, 10, 20, 14, 16, 20, 12, 14)
    return _guardar(libro)
