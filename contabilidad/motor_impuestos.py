"""Motor centralizado en Decimal para impuestos, retenciones y conciliación DIAN.

Fuente única de verdad usada por:
- `reglas_negocio.calcular_impuestos_legalizacion` (compatibilidad)
- `views.panel_campo` (registro y subsanación -> `consumos` + `facturas_impuestos`)
- `views.panel_contabilidad` (`panelDetalle`)
- `views.exportar_helisa` (cuadre contable para Helisa)
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP

from .numeros import parse_decimal, decimal_para_mostrar


DOS_DEC = Decimal('0.01')
CUATRO_DEC = Decimal('0.0001')
UN_PESO = Decimal('1')
CIEN = Decimal('100')
TOLERANCIA_REDONDEO_DEFAULT = Decimal('1.00')

TARIFAS_IMPUESTOS = {
    'IVA': {Decimal('0'), Decimal('5'), Decimal('19')},
    'IMPOCONSUMO': {Decimal('4'), Decimal('8'), Decimal('16')},
    'RETEFUENTE': {
        Decimal('0.5'), Decimal('1'), Decimal('1.5'), Decimal('2'),
        Decimal('2.5'), Decimal('3.5'), Decimal('4'),
    },
    'RETEICA': set(),  # tarifa municipal personalizada en porcentaje
    'RETEIVA': {Decimal('15')},
}
TIPOS_RETENCION = {'RETEFUENTE', 'RETEICA', 'RETEIVA'}
POLITICAS_REDONDEO = {'centavo', 'peso', 'conciliar_soporte'}


def cuantizar_moneda(valor, politica: str = 'centavo') -> Decimal:
    """Cuantiza un valor Decimal: ROUND_HALF_UP en centavo o ROUND_CEILING (en adición) al peso."""
    dec = parse_decimal(valor) if not isinstance(valor, Decimal) else valor
    if politica == 'peso':
        return dec.quantize(UN_PESO, rounding=ROUND_CEILING).quantize(DOS_DEC)
    return dec.quantize(DOS_DEC, rounding=ROUND_HALF_UP)


def calcular_impuesto_aprox_arriba(base: Decimal, tarifa: Decimal) -> Decimal:
    """Calcula base * (tarifa / 100) siempre aproximando hacia arriba (ROUND_CEILING) al peso."""
    if base <= Decimal('0') or tarifa <= Decimal('0'):
        return Decimal('0.00')
    bruto = base * tarifa / CIEN
    return bruto.quantize(UN_PESO, rounding=ROUND_CEILING).quantize(DOS_DEC)


def parse_tarifa_decimal(tarifa_raw) -> Decimal:
    """Interpreta una tarifa porcentual evitando tratar '0.966' o '0,966' como miles."""
    texto = str('' if tarifa_raw is None else tarifa_raw).strip().replace('%', '').replace(' ', '')
    if not texto:
        raise ValueError('Tarifa inválida.')
    if ',' in texto and '.' not in texto:
        texto = texto.replace(',', '.')
    elif ',' in texto and '.' in texto:
        raise ValueError('Usa un solo separador decimal en la tarifa.')
    try:
        tarifa = Decimal(texto)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError('Tarifa inválida.') from exc
    if not tarifa.is_finite() or tarifa < 0 or tarifa > CIEN:
        raise ValueError('La tarifa debe estar entre 0 y 100%.')
    if tarifa != tarifa.quantize(CUATRO_DEC):
        raise ValueError('La tarifa admite máximo 4 decimales.')
    return tarifa


def signo_impuesto(tipo: str) -> int:
    return -1 if str(tipo or '').upper() in TIPOS_RETENCION else 1


def _validar_filas(filas_raw) -> list[dict]:
    if isinstance(filas_raw, str):
        try:
            filas = json.loads(filas_raw or '[]')
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError('El detalle de impuestos no tiene un formato válido.') from exc
    elif isinstance(filas_raw, list):
        filas = filas_raw
    else:
        raise ValueError('El detalle de impuestos no tiene un formato válido.')

    if not isinstance(filas, list) or len(filas) > 30:
        raise ValueError('El detalle debe contener máximo 30 impuestos.')

    validadas = []
    for fila in filas:
        if not isinstance(fila, dict):
            raise ValueError('Cada impuesto debe ser un objeto válido.')
        tipo = str(fila.get('tipo', '')).upper().strip()
        if tipo not in TARIFAS_IMPUESTOS:
            raise ValueError('Tipo de impuesto no permitido.')
        tarifa = parse_tarifa_decimal(fila.get('tarifa', ''))
        if tipo == 'RETEICA':
            if tarifa == 0:
                raise ValueError('ReteICA requiere una tarifa municipal mayor que cero.')
        elif tarifa not in TARIFAS_IMPUESTOS[tipo]:
            raise ValueError(f'Tarifa no permitida para {tipo}.')

        base_tipo = 'iva' if tipo == 'RETEIVA' else 'subtotal'
        base_enviada = fila.get('base', base_tipo)
        if base_enviada != base_tipo:
            raise ValueError(f'La base de {tipo} debe ser {base_tipo}.')

        valor_declarado = None
        raw_decl = fila.get('valor_declarado')
        if raw_decl not in (None, ''):
            try:
                valor_declarado = cuantizar_moneda(raw_decl)
            except (InvalidOperation, ValueError, TypeError) as exc:
                raise ValueError(f'El valor declarado de {tipo} no es válido.') from exc
            if valor_declarado < 0:
                raise ValueError(f'El valor declarado de {tipo} no puede ser negativo.')

        validadas.append({
            'tipo': tipo,
            'tarifa': tarifa,
            'base_tipo': base_tipo,
            'valor_declarado': valor_declarado,
        })
    return validadas


def calcular_impuestos_legalizacion(
    subtotal,
    filas_json,
    total_documento=None,
    politica_redondeo: str = 'conciliar_soporte',
    tolerancia_redondeo: Decimal = TOLERANCIA_REDONDEO_DEFAULT,
) -> tuple[list[dict], dict]:
    """Calcula impuestos y retenciones en Decimal con conciliación trazable.

    Devuelve `(filas_para_bd, resumen)`:
    - Cada fila incluye `tipo`, `base`, `tarifa`, `signo`, `valor` (exactos para
      `FacturaImpuesto`), además de metadatos (`valor_calculado`, `valor_declarado`,
      `diferencia_redondeo`, `ajustado`, `origen_valor`).
    - `resumen` incluye `subtotal`, `impuestos`, `total_factura`, `retenciones`,
      `neto`, `diferencia_redondeo_total`, `cuadra` y `advertencias`.
    """
    if politica_redondeo not in POLITICAS_REDONDEO:
        politica_redondeo = 'conciliar_soporte'

    try:
        subtotal_dec = cuantizar_moneda(subtotal)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError('El subtotal no es un valor numérico válido.') from exc

    tolerancia = cuantizar_moneda(tolerancia_redondeo)
    filas = _validar_filas(filas_json)
    advertencias: list[str] = []

    def aplicar_politica(calculado: Decimal, declarado: Decimal | None, tipo: str) -> tuple[Decimal, str]:
        if politica_redondeo == 'peso':
            ajustado = cuantizar_moneda(calculado, 'peso')
            if ajustado != calculado:
                return ajustado, 'redondeo_peso'
            return calculado, 'calculado'
        if politica_redondeo == 'conciliar_soporte' and declarado is not None:
            diff = declarado - calculado
            if abs(diff) <= tolerancia:
                if diff != Decimal('0.00'):
                    signo_txt = '+' if diff > 0 else '-'
                    advertencias.append(
                        f'Ajuste por redondeo en {tipo}: calculado ${decimal_para_mostrar(calculado)} '
                        f'→ soporte ${decimal_para_mostrar(declarado)} '
                        f'({signo_txt}${decimal_para_mostrar(abs(diff))}).'
                    )
                    return declarado, 'declarado_soporte'
                return calculado, 'calculado'
            advertencias.append(
                f'Diferencia en {tipo} mayor a la tolerancia (${decimal_para_mostrar(tolerancia)}): '
                f'calculado ${decimal_para_mostrar(calculado)} vs declarado ${decimal_para_mostrar(declarado)}. '
                'Se conservó el valor calculado; verifica el soporte.'
            )
        return calculado, 'calculado'

    # Paso 1: Impuestos y retenciones sobre subtotal (todos aproximan en adición / ROUND_CEILING al peso).
    detalle: list[dict] = []
    total_iva = Decimal('0.00')
    for f in filas:
        if f['base_tipo'] == 'iva':
            continue
        calc = calcular_impuesto_aprox_arriba(subtotal_dec, f['tarifa'])
        valor_final, origen = aplicar_politica(calc, f['valor_declarado'], f['tipo'])
        if f['tipo'] == 'IVA':
            total_iva += valor_final
        detalle.append({
            'tipo': f['tipo'],
            'base': subtotal_dec,
            'tarifa': f['tarifa'],
            'signo': signo_impuesto(f['tipo']),
            'valor': valor_final,
            'valor_calculado': calc,
            'valor_declarado': f['valor_declarado'],
            'diferencia_redondeo': (valor_final - calc).quantize(DOS_DEC),
            'ajustado': valor_final != calc,
            'origen_valor': origen,
        })

    # Paso 2: Si el soporte trae un total_documento que difiere <= tolerancia del calculado
    # y NO hay valor_declarado explícito en el impuesto, concilia el redondeo en la fila de IVA/INC
    # para que `subtotal + impuestos == total_factura` se conserve EXACTO en BD, visor y Helisa.
    impuestos_pos = sum((r['valor'] for r in detalle if r['signo'] > 0), Decimal('0.00'))
    total_calculado = (subtotal_dec + impuestos_pos).quantize(DOS_DEC)

    total_leido = None
    if total_documento not in (None, ''):
        try:
            total_leido = cuantizar_moneda(total_documento)
        except (InvalidOperation, ValueError, TypeError):
            total_leido = None

    if total_leido is not None and politica_redondeo == 'conciliar_soporte':
        diff_total = (total_leido - total_calculado).quantize(DOS_DEC)
        if Decimal('0.00') < abs(diff_total) <= tolerancia:
            candidatos = [r for r in detalle if r['signo'] > 0 and r['valor'] > 0 and not r['ajustado']]
            # Prioriza ajustar la única línea de IVA/INC (caso típico DIAN: 100.840,00 + 19.159,60 vs 120.000,00).
            if candidatos:
                objetivo = next((r for r in candidatos if r['tipo'] == 'IVA'), candidatos[0])
                nuevo_valor = (objetivo['valor'] + diff_total).quantize(DOS_DEC)
                if nuevo_valor >= Decimal('0.00'):
                    previo = objetivo['valor']
                    objetivo['valor'] = nuevo_valor
                    objetivo['diferencia_redondeo'] = (nuevo_valor - objetivo['valor_calculado']).quantize(DOS_DEC)
                    objetivo['ajustado'] = True
                    objetivo['origen_valor'] = 'conciliacion_total'
                    if objetivo['tipo'] == 'IVA':
                        total_iva = (total_iva + diff_total).quantize(DOS_DEC)
                    signo_txt = '+' if diff_total > 0 else '-'
                    advertencias.append(
                        f"Ajuste por redondeo DIAN en {objetivo['tipo']}: calculado ${decimal_para_mostrar(previo)} "
                        f"→ conciliado ${decimal_para_mostrar(nuevo_valor)} ({signo_txt}${decimal_para_mostrar(abs(diff_total))}) "
                        f"para cuadrar con el total del soporte (${decimal_para_mostrar(total_leido)})."
                    )
        elif abs(diff_total) > tolerancia:
            advertencias.append(
                f'El total del soporte (${decimal_para_mostrar(total_leido)}) difiere del calculado '
                f'(${decimal_para_mostrar(total_calculado)}) en ${decimal_para_mostrar(abs(diff_total))}. Verifica los valores.'
            )

    # Paso 3: ReteIVA usando el IVA ya conciliado (también aproxima en adición / ROUND_CEILING al peso).
    for f in filas:
        if f['base_tipo'] != 'iva':
            continue
        calc = calcular_impuesto_aprox_arriba(total_iva, f['tarifa'])
        valor_final, origen = aplicar_politica(calc, f['valor_declarado'], f['tipo'])
        detalle.append({
            'tipo': f['tipo'],
            'base': total_iva.quantize(DOS_DEC),
            'tarifa': f['tarifa'],
            'signo': -1,
            'valor': valor_final,
            'valor_calculado': calc,
            'valor_declarado': f['valor_declarado'],
            'diferencia_redondeo': (valor_final - calc).quantize(DOS_DEC),
            'ajustado': valor_final != calc,
            'origen_valor': origen,
        })

    impuestos_total = sum((r['valor'] for r in detalle if r['signo'] > 0), Decimal('0.00')).quantize(DOS_DEC)
    retenciones_total = sum((r['valor'] for r in detalle if r['signo'] < 0), Decimal('0.00')).quantize(DOS_DEC)
    total_factura = (subtotal_dec + impuestos_total).quantize(DOS_DEC)
    neto = (total_factura - retenciones_total).quantize(DOS_DEC)
    diff_redondeo_total = sum((r['diferencia_redondeo'] for r in detalle if r['signo'] > 0), Decimal('0.00')).quantize(DOS_DEC)

    return detalle, {
        'subtotal': subtotal_dec,
        'impuestos': impuestos_total,
        'total_factura': total_factura,
        'retenciones': retenciones_total,
        'neto': neto,
        'total_iva': total_iva.quantize(DOS_DEC),
        'diferencia_redondeo': diff_redondeo_total,
        'total_leido': total_leido,
        'cuadra': (subtotal_dec + impuestos_total == total_factura) and (total_factura - retenciones_total == neto),
        'advertencias': advertencias,
    }


def extraer_campos_modelo(fila: dict) -> dict:
    """Devuelve exclusivamente los campos de `FacturaImpuesto` listos para `bulk_create`."""
    return {
        'tipo': fila['tipo'],
        'base': cuantizar_moneda(fila['base']),
        'tarifa': fila['tarifa'].quantize(CUATRO_DEC),
        'signo': int(fila['signo']),
        'valor': cuantizar_moneda(fila['valor']),
    }


def resumir_impuestos_consumo(consumo) -> dict:
    """Construye el desglose fiscal exacto en Decimal de un `Consumo` persistido."""
    filas = list(consumo.impuestos.all())
    total_factura = cuantizar_moneda(consumo.valor_total or Decimal('0.00'))

    impuestos_pos = sum(
        (cuantizar_moneda(f.valor) for f in filas if f.signo > 0),
        Decimal('0.00'),
    ).quantize(DOS_DEC)
    retenciones = sum(
        (cuantizar_moneda(f.valor) for f in filas if f.signo < 0),
        Decimal('0.00'),
    ).quantize(DOS_DEC)

    if filas:
        # La base de los impuestos/retenciones que no son RETEIVA representa el subtotal exacto.
        base_sub = next((cuantizar_moneda(f.base) for f in filas if f.tipo != 'RETEIVA'), None)
        subtotal = base_sub if base_sub is not None else (total_factura - impuestos_pos).quantize(DOS_DEC)
    else:
        subtotal = total_factura

    neto = (total_factura - retenciones).quantize(DOS_DEC)
    cuadra = (subtotal + impuestos_pos) == total_factura

    detalle = [
        {
            'tipo': f.tipo,
            'base': format(cuantizar_moneda(f.base), 'f'),
            'tarifa': format(Decimal(f.tarifa).normalize() if Decimal(f.tarifa) == Decimal(f.tarifa).to_integral() else Decimal(f.tarifa), 'f'),
            'signo': int(f.signo),
            'valor': format(cuantizar_moneda(f.valor), 'f'),
        }
        for f in filas
    ]

    return {
        'subtotal': subtotal,
        'impuestos': impuestos_pos,
        'retenciones': retenciones,
        'total_factura': total_factura,
        'neto': neto,
        'cuadra': cuadra,
        'detalle': detalle,
    }
