"""Pruebas unitarias para el parser de facturas electrónicas DIAN (FEC-2402 / AV INGENIO)."""

from django.test import SimpleTestCase

from .parser_dian import analizar_factura_dian, normalizar_importe


OCR_AV_INGENIO = """JAN FACTURA ELECTRÓNICA DE VENTA DIAN

Representación Gráfica

Datos del Documento

Código Único de Factura - CUFE :
5f0b7a70916cd1c92d4a8882bf7bbc13a9d2fb88eacf469ca6c00a54c7146fff1e162d29cb9e29caf2d2527303d1ecb2

Número de Factura: FEC-2402 Forma de pago: Contado
Fecha de Emisión: 12/12/2026 Medio de Pago: Acuerdo mutuo
Fecha de Vencimiento: 12/12/2026 Orden de pedido:

Tipo de Operación: 10 - Estándar Fecha de orden de pedido:

Datos del Emisor / Vendedor

Razón Social: AV INGENIO INDUSTRIES CLOTHING SAS
Nombre Comercial: AV INGENIO INDUSTRIES CLOTHING SAS

Nit del Emisor: 900648579 País: Colombia

Tipo de Contribuyente: Persona Jurídica Departamento: BOGOTA- D.C.

Régimen Fiscal:R-99-PN Municipio / Ciudad: BOGOTA - D.C.
Responsabilidad tributaria: 01 - IVA Dirección: CARRERA 10 NO 9-37 LOCAL 22-61
Actividad Económica: Teléfono / Móvil: NA

Correo: BumerangjeansO'gmai.com

Datos del Adquiriente / Comprador

Nombre o Razón Social: UNION DE TRABAJADORES DE LA INDUSTRIA PETROLERA Y ENERGIA DE COLOMBIA

Tipo de Documento: NIT País: Colombia
Número Documento: 901036308 Departamento: BOGOTA- D.C.
Tipo de Contribuyente: Persona Natural Municipio / Ciudad: BOGOTA - D.C.
Régimen fiscal: R-99-PN Dirección: CALLE 121 NO 6-46 CENTRO EMPRESARIAL
Responsabilidad tributaria: 01 - IVA Teléfono / Móvil: 3167427520 -

Correo: RADICACIONESQUTIPE.ORG

Detalles de Productos

IMPUESTOS Precio

Descuento unitario de
Nro. | Código Descripción U/M Cantidad | Precio unitario detalle Recargo detalle Venta

IVA % INC
1 BUZO IMP REF 70 NIU 100  |$ 100.840,33| $ 0,00| $ 0,00|$ 19,159,60| 19.00 ME: 100.840,00|

Notas Finales

Hoja 1 de 2

Datos Totales

Documento generado el:
12/12/2026 17:20:50
Documento validado por la
DIAN:

12/12/2026 17:20:04

XML Generado por: Software
Propio

900648579

PDF Generado por:
Solución Gratuita DIAN
Nit:300197268

MONEDA COP
TASA DE CAMBIO

Subtotal 100.840,00
Descuento detalle 0,00
Recargo detalle 0,00
[total Bruto Factura 100050]
IVA 19.160,00
INC 0,00
Bolsas 0,00
Otros impuestos 0,00
Total impuesto (=) 19.160,00
Total neto factura (=) 120.000,00
Descuento Global (-) 0,00
Recargo Global (+) 0,00

Total factura (=) COP $ $  120.000,00

Valores informativos

ANTICIPOS

Rete fuente 0,00
Rete IVA 0,00
Rete ICA 0,00

Numero de Autorización: 18764112657945 Rango desde: 2002 Rango hasta: 5000 Vigencia: 2028-07-16

Hoja 2 de 2
"""


class ParserDianAvIngenioTests(SimpleTestCase):
    def test_extrae_todos_los_campos_de_av_ingenio(self):
        res = analizar_factura_dian(OCR_AV_INGENIO)

        self.assertEqual(res['numero_factura'], 'FEC-2402')
        self.assertEqual(res['nit'], '900648579')
        self.assertEqual(res['proveedor'], 'AV INGENIO INDUSTRIES CLOTHING SAS')
        self.assertEqual(res['descripcion'], 'BUZO IMP REF 70')
        self.assertEqual(res['forma_pago'], 'efectivo')
        self.assertEqual(res['medio_pago'], 'Acuerdo mutuo')
        self.assertEqual(res['fecha'], '2026-12-12')
        self.assertEqual(res['fecha_display'], '12/12/2026')
        self.assertEqual(res['subtotal'], '100840.00')
        self.assertEqual(res['iva'], '19160.00')
        self.assertEqual(res['total'], '120000.00')
        self.assertFalse(res['requiere_revision_ocr'])
        self.assertTrue(res['conciliacion']['cuadra'])
        self.assertEqual(res['impuestos'], [{
            'tipo': 'IVA',
            'tarifa': '19',
            'base': 'subtotal',
            'base_monto': '100840.00',
            'signo': 1,
            'valor_calculado': '19160.00',
            'valor_declarado': '19160.00',
        }])

        # Metadatos estructurados por campo
        for campo in ('numero_factura', 'nit', 'proveedor', 'descripcion', 'forma_pago', 'fecha', 'subtotal', 'iva', 'total'):
            self.assertIn(campo, res['campos'])
            self.assertIn('valor', res['campos'][campo])
            self.assertIn('confianza', res['campos'][campo])
            self.assertIn('origen', res['campos'][campo])
            self.assertGreater(res['campos'][campo]['confianza'], 0.8)

    def test_excluye_nit_dian_y_footer(self):
        texto_solo_dian = """
        FACTURA ELECTRÓNICA DE VENTA DIAN
        PDF Generado por:
        Solución Gratuita DIAN
        Nit:800197268
        """
        res = analizar_factura_dian(texto_solo_dian)
        self.assertEqual(res['nit'], '')
        self.assertEqual(res['numero_factura'], '')
        self.assertTrue(res['requiere_revision_ocr'])

    def test_detecta_discrepancia_matematica_en_total_ocr(self):
        texto_discrepante = """
        Datos del Documento
        Número de Factura: FEC-2402 Forma de pago: Contado
        Fecha de Emisión: 12/12/2026
        Datos del Emisor / Vendedor
        Razón Social: AV INGENIO INDUSTRIES CLOTHING SAS
        Nit del Emisor: 900648579
        Detalles de Productos
        Nro. | Código Descripción U/M Cantidad | Precio unitario
        1 BUZO IMP REF 70 NIU 1,00 $ 100.840,00
        Datos Totales
        Subtotal 100.840,00
        IVA 19.160,00
        Total factura (=) $ 100.050,00
        """
        res = analizar_factura_dian(texto_discrepante)
        self.assertTrue(res['requiere_revision_ocr'])
        self.assertFalse(res['conciliacion']['cuadra'])
        self.assertEqual(res['conciliacion']['total_leido'], '100050.00')
        self.assertEqual(res['conciliacion']['total_calculado'], '120000.00')
        # Prioriza el valor conciliado
        self.assertEqual(res['total'], '120000.00')
        self.assertTrue(any('Discrepancia OCR' in a for a in res['advertencias']))

    def test_normalizar_importes_colombianos(self):
        self.assertEqual(normalizar_importe('100.840,00'), '100840.00')
        self.assertEqual(normalizar_importe('100.840,33'), '100840.33')
        self.assertEqual(normalizar_importe('$ 19,159,60'), '19159.60')
        self.assertEqual(normalizar_importe('COP 1.234.567,89'), '1234567.89')

    def test_mapeo_formas_de_pago(self):
        casos = (
            ('Forma de pago: Contado', 'efectivo'),
            ('Forma de pago: Efectivo', 'efectivo'),
            ('Forma de pago: Transferencia bancaria', 'tarjeta'),
            ('Forma de pago: Crédito', 'tarjeta'),
            ('Forma de pago: Tarjeta débito', 'tarjeta'),
        )
        for linea, esperado in casos:
            res = analizar_factura_dian(f'Datos del Documento\n{linea}\n')
            self.assertEqual(res['forma_pago'], esperado)

    def test_no_toma_encabezado_de_tabla_como_descripcion(self):
        texto = """
        Detalles de Productos
        Nro. | Código Descripción U/M Cantidad | Precio unitario
        IMPUESTOS Precio
        1 CAMISETA POLO AZUL UND 2,00 $ 45.000,00
        Datos Totales
        Subtotal 90.000,00
        """
        res = analizar_factura_dian(texto)
        self.assertEqual(res['descripcion'], 'CAMISETA POLO AZUL')

    def test_extrae_inc_con_ruido_y_reteica_por_mil(self):
        texto = """
        Datos del Documento
        Número de Factura: FE-998 Forma de pago: Transferencia
        Fecha de Emisión: 20/12/2026
        Datos del Emisor / Vendedor
        Razón Social: RESTAURANTE PRUEBA SAS
        Nit del Emisor: 900123456
        Datos Totales
        Subtotal 100.000,00
        QR123 INC 8.000,00
        Total factura (=) $ 108.000,00
        RETENCIONES
        ReteICA 9,66 x 1000 966,00
        """
        res = analizar_factura_dian(texto)
        self.assertEqual(res['forma_pago'], 'tarjeta')
        por_tipo = {it['tipo']: it for it in res['impuestos']}
        self.assertIn('IMPOCONSUMO', por_tipo)
        self.assertEqual(por_tipo['IMPOCONSUMO']['tarifa'], '8')
        self.assertEqual(por_tipo['IMPOCONSUMO']['base_monto'], '100000.00')
        self.assertEqual(por_tipo['IMPOCONSUMO']['valor_calculado'], '8000.00')
        self.assertIn('RETEICA', por_tipo)
        self.assertEqual(por_tipo['RETEICA']['tarifa'], '0.966')
        self.assertEqual(por_tipo['RETEICA']['signo'], -1)
        self.assertEqual(por_tipo['RETEICA']['valor_calculado'], '966.00')

    def test_infiere_iva_cuando_ocr_omite_fila_pero_lee_subtotal_y_total(self):
        texto = """
        Datos del Documento
        Número de Factura: FE-555 Forma de pago: Contado
        Fecha de Emisión: 22/12/2026
        Datos del Emisor / Vendedor
        Razón Social: PROVEEDOR TEST SAS
        Nit del Emisor: 900555666
        Datos Totales
        Subtotal 100.840,00
        Total factura (=) $ 120.000,00
        """
        res = analizar_factura_dian(texto)
        self.assertEqual(res['iva'], '19160.00')
        self.assertEqual(len(res['impuestos']), 1)
        self.assertEqual(res['impuestos'][0]['tipo'], 'IVA')
        self.assertEqual(res['impuestos'][0]['tarifa'], '19')
        self.assertEqual(res['impuestos'][0]['base_monto'], '100840.00')
        self.assertEqual(res['impuestos'][0]['valor_declarado'], '19160.00')
        self.assertTrue(any('inferido' in a for a in res['advertencias']))
