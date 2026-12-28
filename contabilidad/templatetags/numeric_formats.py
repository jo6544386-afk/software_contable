from django import template

from contabilidad.numeros import decimal_para_input, decimal_para_mostrar

register = template.Library()


@register.filter
def numero_localizado(valor):
    return decimal_para_mostrar(valor)


@register.filter
def numero_input(valor):
    return decimal_para_input(valor)


@register.filter
def numero_mb(valor):
    return decimal_para_mostrar(valor, decimales=2)
