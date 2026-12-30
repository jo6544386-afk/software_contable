"""Pruebas unitarias para el motor centralizado Decimal de impuestos y retenciones."""

import json
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from .motor_impuestos import (
    calcular_impuestos_legalizacion,
    extraer_campos_modelo,
    parse_tarifa_decimal,
    resumir_impuestos_consumo,
)


class MotorImpuestosTests(SimpleTestCase):
    def test_fec_2402_concilia_iva_por_total_documento(self):
        filas, res = calcular_impuestos_legalizacion(
            subtotal='100.840,00',
            filas_json=json.dumps([{'tipo': 'IVA', 'tarifa': '19', 'base': 'subtotal'}]),
            total_documento='120.000,00',
        )
        self.assertEqual(len(filas), 1)
        iva = filas[0]
        # ROUND_CEILING al peso: 100.840 * 19% = 19.159,60 -> 19.160,00 directamente en adición
        self.assertEqual(iva['valor_calculado'], Decimal('19160.00'))
        self.assertEqual(iva['valor'], Decimal('19160.00'))
        self.assertEqual(iva['diferencia_redondeo'], Decimal('0.00'))
        self.assertFalse(iva['ajustado'])

        self.assertEqual(res['subtotal'], Decimal('100840.00'))
        self.assertEqual(res['impuestos'], Decimal('19160.00'))
        self.assertEqual(res['total_factura'], Decimal('120000.00'))
        self.assertEqual(res['retenciones'], Decimal('0.00'))
        self.assertEqual(res['neto'], Decimal('120000.00'))
        self.assertTrue(res['cuadra'])

        campos_bd = extraer_campos_modelo(iva)
        self.assertEqual(campos_bd, {
            'tipo': 'IVA',
            'base': Decimal('100840.00'),
            'tarifa': Decimal('19.0000'),
            'signo': 1,
            'valor': Decimal('19160.00'),
        })

    def test_fec_2402_concilia_iva_por_valor_declarado(self):
        filas, res = calcular_impuestos_legalizacion(
            subtotal='100840.00',
            filas_json=json.dumps([{
                'tipo': 'IVA',
                'tarifa': '19',
                'base': 'subtotal',
                'valor_declarado': '19160.00',
            }]),
            total_documento='120000.00',
        )
        self.assertEqual(filas[0]['valor'], Decimal('19160.00'))
        self.assertEqual(res['total_factura'], Decimal('120000.00'))
        self.assertTrue(res['cuadra'])

    def test_todos_los_impuestos_aproximan_en_adicion(self):
        # 100.001 * 19% = 19.000,19 -> 19.001,00 (nunca baja a 19.000,00)
        filas, res = calcular_impuestos_legalizacion(
            subtotal='100001.00',
            filas_json=json.dumps([{'tipo': 'IVA', 'tarifa': '19', 'base': 'subtotal'}]),
        )
        self.assertEqual(filas[0]['valor'], Decimal('19001.00'))
        self.assertEqual(res['total_factura'], Decimal('119002.00'))

        # 100.010 * 2.5% = 2.500,25 -> 2.501,00 (nunca baja a 2.500,00)
        filas_rf, _ = calcular_impuestos_legalizacion(
            subtotal='100010.00',
            filas_json=json.dumps([{'tipo': 'RETEFUENTE', 'tarifa': '2.5', 'base': 'subtotal'}]),
        )
        self.assertEqual(filas_rf[0]['valor'], Decimal('2501.00'))

    def test_politica_redondeo_peso(self):
        filas, res = calcular_impuestos_legalizacion(
            subtotal='100840.00',
            filas_json=json.dumps([{'tipo': 'IVA', 'tarifa': '19', 'base': 'subtotal'}]),
            politica_redondeo='peso',
        )
        self.assertEqual(filas[0]['valor'], Decimal('19160.00'))
        self.assertEqual(res['total_factura'], Decimal('120000.00'))

    def test_iva_tarifas_19_5_0(self):
        for tarifa, esperado in (('19', '19000.00'), ('5', '5000.00'), ('0', '0.00')):
            filas, res = calcular_impuestos_legalizacion(
                subtotal='100000.00',
                filas_json=json.dumps([{'tipo': 'IVA', 'tarifa': tarifa, 'base': 'subtotal'}]),
            )
            self.assertEqual(filas[0]['valor'], Decimal(esperado))
            self.assertEqual(filas[0]['signo'], 1)
            self.assertEqual(res['total_factura'], Decimal('100000.00') + Decimal(esperado))

    def test_impoconsumo_tarifas_4_8_16(self):
        for tarifa, esperado in (('4', '4000.00'), ('8', '8000.00'), ('16', '16000.00')):
            filas, _ = calcular_impuestos_legalizacion(
                subtotal='100000.00',
                filas_json=json.dumps([{'tipo': 'IMPOCONSUMO', 'tarifa': tarifa, 'base': 'subtotal'}]),
            )
            self.assertEqual(filas[0]['valor'], Decimal(esperado))
            self.assertEqual(filas[0]['signo'], 1)

    def test_retefuente_reteica_y_reteiva_conciliada(self):
        self.assertEqual(parse_tarifa_decimal('0,966'), Decimal('0.966'))
        self.assertEqual(parse_tarifa_decimal('0.966'), Decimal('0.966'))

        filas, res = calcular_impuestos_legalizacion(
            subtotal='100840.00',
            filas_json=json.dumps([
                {'tipo': 'IVA', 'tarifa': '19', 'base': 'subtotal'},
                {'tipo': 'RETEFUENTE', 'tarifa': '2.5', 'base': 'subtotal'},
                {'tipo': 'RETEICA', 'tarifa': '0,966', 'base': 'subtotal'},
                {'tipo': 'RETEIVA', 'tarifa': '15', 'base': 'iva'},
            ]),
            total_documento='120000.00',
        )
        por_tipo = {f['tipo']: f for f in filas}
        self.assertEqual(por_tipo['IVA']['valor'], Decimal('19160.00'))
        self.assertEqual(por_tipo['RETEFUENTE']['valor'], Decimal('2521.00'))
        self.assertEqual(por_tipo['RETEFUENTE']['signo'], -1)
        # 100.840 * 0,966% = 974,1144 -> ROUND_CEILING al peso: 975,00
        self.assertEqual(por_tipo['RETEICA']['valor'], Decimal('975.00'))
        self.assertEqual(por_tipo['RETEICA']['signo'], -1)
        # ReteIVA 15% sobre IVA 19.160,00 = 2.874,00 (exacto)
        self.assertEqual(por_tipo['RETEIVA']['base'], Decimal('19160.00'))
        self.assertEqual(por_tipo['RETEIVA']['valor'], Decimal('2874.00'))
        self.assertEqual(por_tipo['RETEIVA']['signo'], -1)

        self.assertEqual(res['total_factura'], Decimal('120000.00'))
        self.assertEqual(res['retenciones'], Decimal('6370.00'))
        self.assertEqual(res['neto'], Decimal('113630.00'))
        self.assertTrue(res['cuadra'])

    def test_diferencia_mayor_a_tolerancia_conserva_calculado_y_advierte(self):
        filas, res = calcular_impuestos_legalizacion(
            subtotal='100840.00',
            filas_json=json.dumps([{
                'tipo': 'IVA',
                'tarifa': '19',
                'base': 'subtotal',
                'valor_declarado': '25000.00',
            }]),
        )
        self.assertEqual(filas[0]['valor'], Decimal('19160.00'))
        self.assertFalse(filas[0]['ajustado'])
        self.assertTrue(any('mayor a la tolerancia' in a for a in res['advertencias']))

    def test_resumir_impuestos_consumo_para_panel_y_helisa(self):
        fake_impuestos = [
            SimpleNamespace(tipo='IVA', base=Decimal('100840.00'), tarifa=Decimal('19.0000'), signo=1, valor=Decimal('19160.00')),
            SimpleNamespace(tipo='RETEIVA', base=Decimal('19160.00'), tarifa=Decimal('15.0000'), signo=-1, valor=Decimal('2874.00')),
        ]
        fake_consumo = SimpleNamespace(
            valor_total=Decimal('120000.00'),
            impuestos=SimpleNamespace(all=lambda: fake_impuestos),
        )
        res = resumir_impuestos_consumo(fake_consumo)
        self.assertEqual(res['subtotal'], Decimal('100840.00'))
        self.assertEqual(res['impuestos'], Decimal('19160.00'))
        self.assertEqual(res['retenciones'], Decimal('2874.00'))
        self.assertEqual(res['total_factura'], Decimal('120000.00'))
        self.assertEqual(res['neto'], Decimal('117126.00'))
        self.assertTrue(res['cuadra'])
