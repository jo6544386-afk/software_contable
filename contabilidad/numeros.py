"""Utilidades comunes para decimales ingresados y mostrados en Colombia."""
from decimal import Decimal, InvalidOperation


def parse_decimal(valor):
    """Interpreta decimales con punto/coma decimal o separadores de miles."""
    if isinstance(valor, Decimal):
        resultado = valor
    else:
        texto = str('' if valor is None else valor).strip().replace('\u00a0', '').replace(' ', '')
        texto = texto.replace('$', '').replace('COP', '').replace('cop', '')
        if not texto:
            raise InvalidOperation('Valor decimal vacío')

        coma = texto.rfind(',')
        punto = texto.rfind('.')
        if coma >= 0 and punto >= 0:
            decimal_sep = ',' if coma > punto else '.'
            miles_sep = '.' if decimal_sep == ',' else ','
            texto = texto.replace(miles_sep, '')
            if decimal_sep == ',':
                texto = texto.replace(',', '.')
        elif coma >= 0 or punto >= 0:
            separador = ',' if coma >= 0 else '.'
            partes = texto.split(separador)
            if len(partes) > 2:
                if all(len(grupo) == 3 for grupo in partes[1:]):
                    texto = ''.join(partes)
                else:
                    raise InvalidOperation('Formato decimal inválido')
            else:
                entero, fraccion = partes
                # CO suele escribir 1.234 como miles; preservar 0.005 como decimal.
                if (len(fraccion) == 3 and entero.lstrip('+-').isdigit()
                        and entero.lstrip('+-') not in {'', '0'}):
                    texto = entero + fraccion
                elif separador == ',':
                    texto = entero + '.' + fraccion
        try:
            resultado = Decimal(texto)
        except (InvalidOperation, ValueError) as exc:
            raise InvalidOperation('Formato decimal inválido') from exc

    if not resultado.is_finite():
        raise InvalidOperation('El valor debe ser un decimal finito')
    return resultado


def decimal_para_input(valor):
    """Devuelve sintaxis HTML number: punto decimal, sin agrupación."""
    if valor in (None, ''):
        return ''
    try:
        return format(parse_decimal(valor), 'f')
    except (InvalidOperation, TypeError, ValueError):
        return ''


def decimal_para_mostrar(valor, decimales=2):
    """Formato legible CO, p. ej. 1.234.567,89, sin perder precisión visible."""
    if valor in (None, ''):
        valor = 0
    try:
        numero = parse_decimal(valor)
    except (InvalidOperation, TypeError, ValueError):
        numero = Decimal('0')
    texto = f'{numero:,.{decimales}f}'
    return texto.replace(',', '\x00').replace('.', ',').replace('\x00', '.')
