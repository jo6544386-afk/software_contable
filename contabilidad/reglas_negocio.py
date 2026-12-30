from datetime import date
import calendar
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import holidays
from django.db.models import Sum
from .models import PeriodoContable, ConceptoGasto, Consumo, AnticipoDeposito
from .motor_impuestos import (
    TARIFAS_IMPUESTOS,
    TIPOS_RETENCION,
    calcular_impuestos_legalizacion,
)
from .numeros import parse_decimal

FESTIVOS_CO = holidays.Colombia()

CONCEPTOS_GASTO_ESTANDAR = (
    ('DOTACION', 'Dotación'),
    ('OTRO', 'Otro'),
)


def asegurar_conceptos_gasto_estandar():
    """Garantiza que los conceptos transversales existan y estén disponibles."""
    for cuenta, nombre in CONCEPTOS_GASTO_ESTANDAR:
        ConceptoGasto.objects.get_or_create(
            cuenta_helisa=cuenta,
            defaults={'nombre': nombre, 'activo': True},
        )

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

    # Validación de ventana mensual configurada por el administrador en Periodos contables.
    try:
        periodo_cfg = PeriodoContable.objects.filter(
            anio=fecha_emision.year, mes=fecha_emision.month
        ).first()
    except Exception:
        periodo_cfg = None
    if periodo_cfg is not None:
        if periodo_cfg.estado != 'ABIERTO':
            return {
                "valido": False,
                "requiere_excepcion": True,
                "mensaje": f"El mes {periodo_cfg.anio}-{periodo_cfg.mes:02d} ({periodo_cfg.estado}) no está habilitado para carga regular. Solicite carga extemporánea.",
            }
        if not (periodo_cfg.fecha_inicio <= fecha_actual <= periodo_cfg.fecha_fin):
            return {
                "valido": False,
                "requiere_excepcion": True,
                "mensaje": (
                    f"Fuera de la fecha de carga habilitada para {periodo_cfg.anio}-{periodo_cfg.mes:02d} "
                    f"({periodo_cfg.fecha_inicio.strftime('%d/%m/%Y')} – {periodo_cfg.fecha_fin.strftime('%d/%m/%Y')}). "
                    "Solicite carga extemporánea."
                ),
            }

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


def calcular_resumen_anticipo(usuario, fecha_referencia: date = None) -> dict:
    """Calcula el saldo en efectivo del mes anterior y el total de anticipo recibido.

    - saldo_efectivo_anterior: depósitos activos en meses anteriores menos
      consumos no rechazados de meses anteriores (mínimo $0,00).
    - anticipos_mes_actual: depósitos activos registrados en el mes de referencia.
    - total_anticipo_recibido: anticipos_mes_actual + saldo_efectivo_anterior.
    - consumos_mes_actual: consumos no rechazados con fecha en el mes de referencia.
    - saldo_disponible_actual: total_anticipo_recibido - consumos_mes_actual.
    """
    if fecha_referencia is None:
        fecha_referencia = date.today()
    inicio_mes = date(fecha_referencia.year, fecha_referencia.month, 1)
    ultimo_dia = calendar.monthrange(fecha_referencia.year, fecha_referencia.month)[1]
    fin_mes = date(fecha_referencia.year, fecha_referencia.month, ultimo_dia)

    dep_anteriores = (
        AnticipoDeposito.objects.filter(
            usuario=usuario, estado='ACTIVO', fecha_deposito__lt=inicio_mes
        ).aggregate(total=Sum('monto'))['total'] or Decimal('0.00')
    )
    cons_anteriores = (
        Consumo.objects.filter(
            usuario=usuario, fecha_emision__lt=inicio_mes
        ).exclude(estado='RECHAZADO').aggregate(total=Sum('valor_total'))['total'] or Decimal('0.00')
    )
    saldo_anterior = max(Decimal('0.00'), dep_anteriores - cons_anteriores)

    anticipos_mes_qs = (
        AnticipoDeposito.objects.filter(
            usuario=usuario,
            estado='ACTIVO',
            fecha_deposito__gte=inicio_mes,
            fecha_deposito__lte=fin_mes,
        ).select_related('registrado_por').order_by('-fecha_deposito', '-id')
    )
    anticipos_mes_actual = anticipos_mes_qs.aggregate(total=Sum('monto'))['total'] or Decimal('0.00')
    total_anticipo_recibido = saldo_anterior + anticipos_mes_actual

    cons_mes_actual = (
        Consumo.objects.filter(
            usuario=usuario, fecha_emision__gte=inicio_mes, fecha_emision__lte=fin_mes
        ).exclude(estado='RECHAZADO').aggregate(total=Sum('valor_total'))['total'] or Decimal('0.00')
    )
    saldo_disponible = total_anticipo_recibido - cons_mes_actual

    return {
        'inicio_mes': inicio_mes,
        'fin_mes': fin_mes,
        'depositos_anteriores': dep_anteriores.quantize(Decimal('0.01')),
        'consumos_anteriores': cons_anteriores.quantize(Decimal('0.01')),
        'saldo_efectivo_anterior': saldo_anterior.quantize(Decimal('0.01')),
        'anticipos_mes_actual': anticipos_mes_actual.quantize(Decimal('0.01')),
        'total_anticipo_recibido': total_anticipo_recibido.quantize(Decimal('0.01')),
        'consumos_mes_actual': cons_mes_actual.quantize(Decimal('0.01')),
        'saldo_disponible_actual': saldo_disponible.quantize(Decimal('0.01')),
        'anticipos_mes': list(anticipos_mes_qs),
    }
