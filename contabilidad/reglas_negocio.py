from datetime import date
import calendar
import holidays
from .models import PeriodoContable

FESTIVOS_CO = holidays.Colombia()


def calcular_tasa_aprobacion(total_cargas: int, cargas_aprobadas: int) -> int:
    """Calcula el porcentaje de cargas aprobadas para el tablero operativo."""
    if total_cargas <= 0:
        return 0
    return min(100, max(0, round(cargas_aprobadas * 100 / total_cargas)))

def validar_reglas_carga(fecha_emision: date, fecha_actual: date = None) -> dict:
    if fecha_actual is None:
        fecha_actual = date.today()

    # RN05: No facturas futuras
    if fecha_emision > fecha_actual:
        return {"valido": False, "requiere_excepcion": False, "mensaje": "RN05: La fecha de emisión no puede ser posterior al día actual."}

    # RN01: Solo días hábiles en Colombia
    if fecha_actual.weekday() >= 5 or fecha_actual in FESTIVOS_CO:
        return {"valido": False, "requiere_excepcion": False, "mensaje": "RN01: Las cargas regulares solo se permiten en días hábiles."}

    # RN03 y RN04: Cierre mensual (último día del mes y día 1)
    ultimo_dia = calendar.monthrange(fecha_actual.year, fecha_actual.month)[1]
    if fecha_actual.day == ultimo_dia or fecha_actual.day == 1:
        return {"valido": False, "requiere_excepcion": True, "mensaje": "RN03: Ventana de cierre mensual (días 31 y 1). El ciclo abre el día 2."}

    # RN02 y RN06: Mes vigente
    if fecha_emision.year != fecha_actual.year or fecha_emision.month != fecha_actual.month:
        return {"valido": False, "requiere_excepcion": True, "mensaje": "RN02: Factura fuera del periodo mensual activo. Solicite carga extemporánea."}

    return {"valido": True, "requiere_excepcion": False, "mensaje": "OK"}

def obtener_o_crear_periodo(fecha_emision: date):
    periodo, _ = PeriodoContable.objects.get_or_create(
        anio=fecha_emision.year,
        mes=fecha_emision.month,
        defaults={
            'fecha_inicio': date(fecha_emision.year, fecha_emision.month, 1),
            'fecha_fin': date(fecha_emision.year, fecha_emision.month, calendar.monthrange(fecha_emision.year, fecha_emision.month)[1]),
            'estado': 'ABIERTO'
        }
    )
    return periodo
