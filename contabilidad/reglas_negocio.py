from datetime import date
import calendar
from decimal import Decimal, ROUND_HALF_UP
import json
import holidays
from .models import PeriodoContable, ConceptoGasto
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

TARIFAS_IMPUESTOS = {
    'IVA': {Decimal('0'), Decimal('5'), Decimal('19')},
    'IMPOCONSUMO': {Decimal('4'), Decimal('8'), Decimal('16')},
    'RETEFUENTE': {Decimal('0.5'), Decimal('1'), Decimal('1.5'), Decimal('2'), Decimal('2.5'), Decimal('3.5'), Decimal('4')},
    'RETEICA': set(),  # tarifa municipal personalizada, en porcentaje
    'RETEIVA': {Decimal('15')},
}
TIPOS_RETENCION = {'RETEFUENTE', 'RETEICA', 'RETEIVA'}


def calcular_impuestos_legalizacion(subtotal, filas_json, total_documento=None):
    """Valida filas no confiables y devuelve importes recalculados con Decimal."""
    try:
        filas = json.loads(filas_json or '[]')
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError('El detalle de impuestos no tiene un formato válido.') from exc
    if not isinstance(filas, list) or len(filas) > 30:
        raise ValueError('El detalle debe contener máximo 30 impuestos.')
    try:
        subtotal = parse_decimal(subtotal).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    except Exception as exc:
        raise ValueError('El subtotal no es un valor numérico válido.') from exc
    resultado = []
    tarifas_validadas = []
    for fila in filas:
        if not isinstance(fila, dict):
            raise ValueError('Cada impuesto debe ser un objeto válido.')
        tipo = str(fila.get('tipo', '')).upper()
        if tipo not in TARIFAS_IMPUESTOS:
            raise ValueError('Tipo de impuesto no permitido.')
        try:
            tarifa_raw = str(fila.get('tarifa', '')).strip()
            # Una tarifa no lleva separador de miles; tanto 0,966 como 0.966
            # deben interpretarse como porcentaje decimal, no como 966.
            if ',' in tarifa_raw and '.' not in tarifa_raw:
                tarifa_raw = tarifa_raw.replace(',', '.')
            tarifa = Decimal(tarifa_raw)
        except Exception as exc:
            raise ValueError('Tarifa inválida.') from exc
        if (not tarifa.is_finite() or tarifa < 0 or tarifa > 100
                or tarifa != tarifa.quantize(Decimal('0.0001'))):
            raise ValueError('La tarifa debe estar entre 0 y 100%.')
        if tipo == 'RETEICA':
            if tarifa == 0:
                raise ValueError('ReteICA requiere una tarifa municipal mayor que cero.')
        elif tarifa not in TARIFAS_IMPUESTOS[tipo]:
            raise ValueError(f'Tarifa no permitida para {tipo}.')
        base_tipo = 'iva' if tipo == 'RETEIVA' else 'subtotal'
        base_enviada = fila.get('base', base_tipo)
        if base_enviada != base_tipo:
            raise ValueError(f'La base de {tipo} debe ser {base_tipo}.')
        tarifas_validadas.append((tipo, tarifa, base_tipo))
    total_iva = sum(
        ((subtotal * tarifa / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
         for tipo, tarifa, _ in tarifas_validadas if tipo == 'IVA'),
        Decimal('0.00'),
    )
    for tipo, tarifa, base_tipo in tarifas_validadas:
        base = total_iva if base_tipo == 'iva' else subtotal
        signo = -1 if tipo in TIPOS_RETENCION else 1
        valor = (base * tarifa / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        resultado.append({'tipo': tipo, 'base': base, 'tarifa': tarifa, 'signo': signo, 'valor': valor})
    impuestos = sum((r['valor'] for r in resultado if r['signo'] > 0), Decimal('0.00'))
    retenciones = sum((r['valor'] for r in resultado if r['signo'] < 0), Decimal('0.00'))
    total_factura = subtotal + impuestos
    if total_documento not in (None, ''):
        try:
            total_leido = parse_decimal(total_documento).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        except (InvalidOperation, TypeError, ValueError):
            total_leido = None
        # Algunas facturas muestran impuestos con centavos, pero redondean el total al peso.
        if total_leido is not None and abs(total_leido - total_factura) <= Decimal('1.00'):
            total_factura = total_leido
    return resultado, {'subtotal': subtotal, 'impuestos': impuestos,
                       'total_factura': total_factura, 'retenciones': retenciones,
                       'neto': total_factura - retenciones}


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
