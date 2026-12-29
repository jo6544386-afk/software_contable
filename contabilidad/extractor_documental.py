"""Extraccion unificada de datos de facturas sin crear archivos temporales."""

import io
import os
import re
import unicodedata
import zipfile
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from django.conf import settings

from .numeros import parse_decimal


MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
SUPPORTED_EXTENSIONS = {'.pdf', '.jpg', '.jpeg', '.png', '.webp', '.xlsx', '.xls', '.csv'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
OCR_MIN_TEXT_CHARS = 45
RAW_TEXT_LIMIT = 20000
AMOUNT_TOKEN = re.compile(r'[-+]?\s*(?:COP\s*)?\$?\s*\d[\d.,]*', re.IGNORECASE)
DATE_TOKEN = re.compile(r'(?<!\d)(\d{1,4}[/-]\d{1,2}[/-]\d{1,4})(?!\d)')


class ExtractorError(Exception):
    """Error de validacion, dependencia o procesamiento para responder por JSON."""

    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def extraer_documento(archivo):
    """Lee un PDF, imagen, libro Excel o CSV y devuelve campos normalizados."""
    extension = Path(archivo.name or '').suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ExtractorError('Formato no permitido. Usa PDF, JPG, PNG, WEBP, XLSX, XLS o CSV.', 415)
    if archivo.size > MAX_DOCUMENT_BYTES:
        raise ExtractorError('El archivo supera el limite de 10 MB.', 413)

    try:
        contenido = archivo.read(MAX_DOCUMENT_BYTES + 1)
    finally:
        try:
            archivo.seek(0)
        except (AttributeError, OSError):
            pass
    if len(contenido) > MAX_DOCUMENT_BYTES:
        raise ExtractorError('El archivo supera el limite de 10 MB.', 413)
    if not contenido:
        raise ExtractorError('El archivo esta vacio.')
    _validar_firma(contenido, extension)

    items = []
    if extension == '.pdf':
        texto, metodo = _extraer_pdf(contenido)
    elif extension in IMAGE_EXTENSIONS:
        texto, metodo = _extraer_imagen(contenido)
    else:
        texto, metodo, items = _extraer_hoja_calculo(contenido, extension)

    datos = _analizar_texto(texto)
    datos.update({
        'items': items,
        'metodo_extraccion': metodo,
        'texto_crudo_opcional': texto[:RAW_TEXT_LIMIT],
    })
    return datos


def _validar_firma(contenido, extension):
    if extension == '.pdf':
        valido = contenido.startswith(b'%PDF-')
    elif extension == '.xlsx':
        try:
            with zipfile.ZipFile(io.BytesIO(contenido)) as libro:
                valido = 'xl/workbook.xml' in libro.namelist()
        except (zipfile.BadZipFile, OSError):
            valido = False
    elif extension == '.xls':
        valido = contenido.startswith(bytes.fromhex('D0CF11E0A1B11AE1'))
    elif extension == '.csv':
        try:
            contenido.decode('utf-8-sig')
            valido = True
        except UnicodeDecodeError:
            try:
                contenido.decode('latin-1')
                valido = True
            except UnicodeDecodeError:
                valido = False
    else:
        valido = _firma_imagen_valida(contenido, extension)
    if not valido:
        raise ExtractorError('El contenido del archivo no coincide con su extension.')


def _firma_imagen_valida(contenido, extension):
    try:
        from PIL import Image

        with Image.open(io.BytesIO(contenido)) as imagen:
            formatos = {
                '.jpg': {'JPEG'}, '.jpeg': {'JPEG'}, '.png': {'PNG'}, '.webp': {'WEBP'},
            }
            return imagen.format in formatos.get(extension, set())
    except ImportError as exc:
        raise ExtractorError('Falta instalar Pillow para leer imagenes.', 503) from exc
    except Exception:
        return False


def _extraer_pdf(contenido):
    try:
        import fitz
    except ImportError as exc:
        raise ExtractorError('Falta instalar PyMuPDF (pymupdf) para leer PDF.', 503) from exc

    try:
        with fitz.open(stream=contenido, filetype='pdf') as documento:
            texto = '\n'.join(pagina.get_text('text') or '' for pagina in documento).strip()
            if len(re.sub(r'\s+', '', texto)) >= OCR_MIN_TEXT_CHARS:
                return texto, 'pdf_texto'
            paginas = []
            for pagina in documento:
                pixmap = pagina.get_pixmap(matrix=fitz.Matrix(1.8, 1.8), alpha=False)
                imagen_bytes = pixmap.tobytes('png')
                paginas.append(_ocr_bytes(imagen_bytes))
            texto_ocr = '\n'.join(paginas).strip()
            return texto_ocr or texto, 'pdf_ocr'
    except ExtractorError:
        raise
    except Exception as exc:
        raise ExtractorError('No fue posible leer el PDF. Verifica que no tenga clave y este completo.') from exc


def _extraer_imagen(contenido):
    try:
        return _ocr_bytes(contenido), 'imagen_ocr'
    except ExtractorError:
        raise
    except Exception as exc:
        raise ExtractorError('No fue posible procesar la imagen.') from exc


def _ocr_bytes(contenido):
    try:
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps
        import pytesseract
    except ImportError as exc:
        raise ExtractorError('Falta instalar Pillow y pytesseract para ejecutar OCR.', 503) from exc

    comando = os.environ.get('TESSERACT_CMD') or getattr(settings, 'TESSERACT_CMD', '')
    if comando:
        pytesseract.pytesseract.tesseract_cmd = comando
    try:
        with Image.open(io.BytesIO(contenido)) as original:
            imagen = ImageOps.exif_transpose(original).convert('L')
            imagen = ImageOps.autocontrast(imagen)
            if imagen.width < 1600:
                alto = max(1, round(imagen.height * 1600 / imagen.width))
                imagen = imagen.resize((1600, alto), Image.Resampling.LANCZOS)
            imagen = ImageEnhance.Contrast(imagen).enhance(1.25).filter(ImageFilter.SHARPEN)
            try:
                return pytesseract.image_to_string(imagen, lang='spa')
            except pytesseract.TesseractNotFoundError as exc:
                raise ExtractorError('No se encontro Tesseract. Configura TESSERACT_CMD en el servidor.', 503) from exc
            except pytesseract.TesseractError as exc:
                raise ExtractorError('No se pudo ejecutar OCR en espanol. Verifica el paquete de idioma spa de Tesseract.', 503) from exc
    except ExtractorError:
        raise
    except Exception as exc:
        raise ExtractorError('No fue posible abrir la imagen para OCR.') from exc


def _extraer_hoja_calculo(contenido, extension):
    try:
        import pandas as pd
    except ImportError as exc:
        raise ExtractorError('Falta instalar pandas para leer Excel y CSV.', 503) from exc

    try:
        if extension == '.csv':
            try:
                tabla = pd.read_csv(io.BytesIO(contenido), header=None, dtype=str, sep=None, engine='python', encoding='utf-8-sig')
            except UnicodeDecodeError:
                tabla = pd.read_csv(io.BytesIO(contenido), header=None, dtype=str, sep=None, engine='python', encoding='latin-1')
            hojas = {'CSV': tabla}
        else:
            engine = 'openpyxl' if extension == '.xlsx' else 'xlrd'
            hojas = pd.read_excel(io.BytesIO(contenido), sheet_name=None, header=None, dtype=str, engine=engine)
    except ImportError as exc:
        nombre = 'openpyxl' if extension == '.xlsx' else 'xlrd'
        raise ExtractorError(f'Falta instalar {nombre} para leer este archivo.', 503) from exc
    except Exception as exc:
        raise ExtractorError('No fue posible leer el libro. Verifica que sea un Excel o CSV valido.') from exc

    lineas = []
    items = []
    for nombre_hoja, tabla in hojas.items():
        filas = [[_limpiar_celda(valor) for valor in fila] for fila in tabla.fillna('').values.tolist()]
        lineas.append(f'HOJA: {nombre_hoja}')
        lineas.extend(' | '.join(fila) for fila in filas if any(fila))
        lineas.extend(_filas_excel_etiquetadas(filas))
        items.extend(_detectar_items_excel(nombre_hoja, filas))
    return '\n'.join(lineas), 'excel' if extension != '.csv' else 'csv', items


def _limpiar_celda(valor):
    texto = str(valor or '').strip()
    if texto.endswith('.0') and texto[:-2].isdigit():
        return texto[:-2]
    return texto


def _detectar_items_excel(nombre_hoja, filas):
    for indice, fila in enumerate(filas[:20]):
        encabezados = [_normalizar_etiqueta(celda) for celda in fila]
        descripcion_idx = next((i for i, valor in enumerate(encabezados) if any(x in valor for x in ('descripcion', 'detalle', 'producto', 'articulo', 'item'))), None)
        valor_idx = next((i for i, valor in enumerate(encabezados) if any(x in valor for x in ('valor total', 'importe', 'precio total', 'subtotal'))), None)
        if descripcion_idx is None or valor_idx is None:
            continue
        encontrados = []
        for numero_fila, datos in enumerate(filas[indice + 1:], start=indice + 2):
            descripcion = datos[descripcion_idx] if descripcion_idx < len(datos) else ''
            valor = datos[valor_idx] if valor_idx < len(datos) else ''
            if descripcion and valor:
                encontrados.append({'hoja': nombre_hoja, 'fila': numero_fila, 'descripcion': descripcion[:250], 'valor': _normalizar_importe(valor)})
        return encontrados[:100]
    return []


def _filas_excel_etiquetadas(filas):
    nombres = {
        'nit': 'NIT', 'numero_factura': 'Numero de factura', 'fecha': 'Fecha',
        'subtotal': 'Subtotal', 'iva': 'IVA', 'total': 'Total', 'proveedor': 'Razon social',
    }
    for indice, fila in enumerate(filas[:15]):
        columnas = {}
        for columna, encabezado in enumerate(fila):
            texto = _normalizar_etiqueta(encabezado)
            if 'nit' in texto:
                campo = 'nit'
            elif ('factura' in texto or 'documento' in texto) and ('numero' in texto or 'num' in texto or texto.startswith('no ')):
                campo = 'numero_factura'
            elif 'fecha' in texto or texto == 'date':
                campo = 'fecha'
            elif 'subtotal' in texto or 'base gravable' in texto or 'base imponible' in texto:
                campo = 'subtotal'
            elif texto == 'iva' or texto.startswith('iva '):
                campo = 'iva'
            elif 'total' in texto or 'valor factura' in texto:
                campo = 'total'
            elif 'proveedor' in texto or 'razon social' in texto or 'emisor' in texto:
                campo = 'proveedor'
            else:
                continue
            columnas[columna] = campo
        if len(columnas) < 2:
            continue
        lineas = []
        for fila in filas[indice + 1:]:
            for columna, campo in columnas.items():
                valor = fila[columna].strip() if columna < len(fila) else ''
                if valor:
                    lineas.append(f'{nombres[campo]}: {valor}')
        return lineas
    return []


def _analizar_texto(texto):
    lineas = [linea.strip() for linea in (texto or '').splitlines() if linea.strip()]
    nit = _extraer_nit(lineas)
    factura = _extraer_numero_factura(lineas)
    fecha = _extraer_fecha(lineas)
    subtotal = _extraer_importe(lineas, (r'subtotal', r'base\s+gravable', r'base\s+imponible'))
    etiquetas_iva = (r'iva(?:\s+total)?', r'impuesto\s+al\s+valor\s+agregado')
    tarifa_iva = _extraer_tarifa_impuesto(lineas, etiquetas_iva, 'IVA')
    iva = _extraer_importe(lineas, etiquetas_iva)
    if subtotal and tarifa_iva is not None:
        iva = format((Decimal(subtotal) * Decimal(tarifa_iva) / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), 'f')
    total = _extraer_importe(lineas, (r'total\s+a\s+pagar', r'total\s+factura', r'valor\s+total', r'gran\s+total', r'^total\b'))
    proveedor = _extraer_texto_etiquetado(lineas, r'(?:razon\s+social|nombre\s+(?:del\s+)?emisor|proveedor|emisor)')
    descripcion = _extraer_descripcion_compra(lineas)
    forma_pago = _extraer_forma_pago(lineas)

    impuestos_detectados = []
    for tipo, etiquetas in (
        ('IVA', etiquetas_iva),
        ('IMPOCONSUMO', (r'impoconsumo', r'impuesto\s+al\s+consumo')),
        ('RETEFUENTE', (r'retefuente', r'retencion\s+en\s+la\s+fuente')),
        ('RETEICA', (r'reteica', r'retencion\s+ica')),
        ('RETEIVA', (r'reteiva', r'retencion\s+iva')),
    ):
        valor = _extraer_importe(lineas, etiquetas)
        tarifa = _extraer_tarifa_impuesto(lineas, etiquetas, tipo)
        if subtotal and tarifa is not None:
            base = Decimal(iva) if tipo == 'RETEIVA' and iva else Decimal(subtotal)
            valor = format((base * Decimal(tarifa) / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), 'f')
        if valor is not None or tarifa is not None:
            impuesto = {'tipo': tipo}
            if valor is not None:
                impuesto['valor'] = valor
            if tarifa is not None:
                impuesto['tarifa'] = tarifa
            impuestos_detectados.append(impuesto)

    impuestos = _impuestos_para_formulario(impuestos_detectados, subtotal, iva)
    return {
        'nit': nit,
        'numero_factura': factura,
        'proveedor': proveedor,
        'descripcion': descripcion,
        'forma_pago': forma_pago,
        'fecha': fecha,
        'subtotal': subtotal,
        'iva': iva,
        'total': total,
        'impuestos': impuestos,
        'impuestos_detectados': impuestos_detectados,
    }


def _extraer_numero_factura(lineas):
    patrones = (
        re.compile(r'\b(?:n[uú]mero|nro\.?|no\.?|n[º°])\s*(?:de\s*)?(?:la\s*)?(?:factura|documento|comprobante)\s*[:#\-]?\s*([A-Z0-9][A-Z0-9./\-]{1,})', re.IGNORECASE),
        re.compile(r'\b(?:factura|documento|comprobante)(?:\s+electr[oó]nica?)?(?:\s+de\s+venta)?\s*(?:n[uú]mero|nro\.?|no\.?|n[º°]|#)?\s*[:#\-]?\s*([A-Z0-9][A-Z0-9./\-]{1,})', re.IGNORECASE),
    )
    for linea in lineas:
        for patron in patrones:
            match = patron.search(linea)
            if not match:
                continue
            candidato = match.group(1).strip(' .:/-')
            if candidato and not _normalizar_etiqueta(candidato) in {'electronica', 'electronico', 'venta', 'numero', 'factura', 'documento'}:
                return candidato[:50]
    return ''


def _extraer_descripcion_compra(lineas):
    descripcion = _extraer_texto_etiquetado(
        lineas,
        r'(?:descripcion(?:\s+(?:(?:del|de la)\s+(?:producto|articulo|bien|servicio|compra)|de lo comprado))?|producto|articulo|detalle\s+(?:de\s+)?(?:productos?|compra|factura))',
    )
    if descripcion:
        normalizada = _normalizar_etiqueta(descripcion)
        encabezado = re.fullmatch(r'(?:(?:cantidad|cant|unidad|und|precio|valor|codigo|referencia|producto|articulo|descripcion)\s*){1,6}', normalizada)
        etiqueta_no_producto = re.match(r'^(?:(?:del|de la)\s*)?(?:gasto|pago|factura|documento|compra)\b', normalizada)
        if not encabezado and not etiqueta_no_producto:
            return descripcion[:250]

    # En texto de PDF/OCR con encabezado tabular, toma las filas de producto
    # posteriores al encabezado y corta al comenzar totales o datos fiscales.
    for indice, linea in enumerate(lineas):
        normalizada = _normalizar_etiqueta(linea)
        if not re.search(r'\b(?:descripcion|producto|articulo)\b', normalizada):
            continue
        hallazgos = []
        for fila in lineas[indice + 1:indice + 12]:
            fila_norm = _normalizar_etiqueta(fila)
            if re.search(r'\b(?:subtotal|total|iva|nit|fecha|forma de pago|medio de pago|metodo de pago)\b', fila_norm):
                break
            if not re.search(r'[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}', fila):
                continue
            if re.fullmatch(r'(?i)(?:cant(?:idad)?|und|unidad|valor|precio|codigo|referencia)', fila.strip()):
                continue
            hallazgos.append(fila.strip())
            if len(hallazgos) == 5:
                break
        if hallazgos:
            return '; '.join(hallazgos)[:250]
    return ''


def _extraer_forma_pago(lineas):
    patrones = (
        ('efectivo', r'\b(?:efectivo|cash)\b'),
        ('tarjeta', r'\b(?:tarjeta|debito|credito|visa|mastercard|american express|amex|dat[aá]fono)\b'),
    )
    etiquetas_pago = re.compile(r'\b(?:forma|medio|metodo)\s+de\s+pago\b|\bpago\s*[:#]', re.IGNORECASE)
    for indice, linea in enumerate(lineas):
        normalizada = _normalizar_etiqueta(linea)
        contexto = etiquetas_pago.search(normalizada)
        candidatas = [normalizada]
        if contexto and not any(re.search(patron, normalizada, re.IGNORECASE) for _, patron in patrones):
            if indice + 1 < len(lineas):
                candidatas.append(_normalizar_etiqueta(lineas[indice + 1]))
        if not contexto and not re.search(r'\b(?:pagado|pago con|cancelado con)\b', normalizada):
            continue
        for texto in candidatas:
            for metodo, patron in patrones:
                if re.search(patron, texto, re.IGNORECASE):
                    return metodo
    return ''


def _extraer_nit(lineas):
    patron = re.compile(r'\bN\s*\.?\s*I\s*\.?\s*T\s*\.?\b\s*[:#\-]?\s*([0-9][0-9. ]{5,17}(?:-\s*\d)?)', re.IGNORECASE)
    for linea in lineas:
        match = patron.search(linea)
        if match:
            return re.sub(r'\s+', '', match.group(1)).strip('.-')
    return ''


def _extraer_texto_etiquetado(lineas, etiqueta_regex):
    patron = re.compile(rf'\b{etiqueta_regex}\b\s*[:#\-]?\s*(.+)$', re.IGNORECASE)
    for linea in lineas:
        normalizada = _normalizar_etiqueta(linea)
        match = patron.search(normalizada)
        if match:
            valor = re.split(r'\s{2,}|\s\|\s', linea[match.start(1):], maxsplit=1)[0].strip(' :#-')
            if valor and not AMOUNT_TOKEN.fullmatch(valor):
                return valor[:150]
    return ''


def _extraer_fecha(lineas):
    for linea in lineas:
        if not re.search(r'fecha|date', _normalizar_etiqueta(linea), re.IGNORECASE):
            continue
        match = DATE_TOKEN.search(linea)
        if not match:
            continue
        valor = match.group(1).replace('-', '/').split('/')
        try:
            if len(valor[0]) == 4:
                fecha = datetime(int(valor[0]), int(valor[1]), int(valor[2]))
            else:
                anio = int(valor[2])
                if anio < 100:
                    anio += 2000
                fecha = datetime(anio, int(valor[1]), int(valor[0]))
            return fecha.strftime('%Y-%m-%d')
        except ValueError:
            continue
    return ''


def _extraer_importe(lineas, etiquetas):
    patrones = [re.compile(rf'\b{etiqueta}\b', re.IGNORECASE) for etiqueta in etiquetas]
    for linea in lineas:
        normalizada = _normalizar_etiqueta(linea)
        if 'responsabilidad tributaria' in normalizada or not any(patron.search(normalizada) for patron in patrones):
            continue
        cantidades = []
        for match in AMOUNT_TOKEN.finditer(linea):
            if re.match(r'\s*%', linea[match.end():]):
                continue
            cantidades.append(match.group())
        # En algunas facturas el OCR deja la fila como "IVA 19.159,60 19.00";
        # el ultimo numero es la tarifa de la columna %, no el valor del impuesto.
        if len(cantidades) >= 2:
            ultimo = _normalizar_importe(cantidades[-1])
            anterior = _normalizar_importe(cantidades[-2])
            try:
                if ultimo and anterior and Decimal('0') < Decimal(ultimo) <= Decimal('100') and Decimal(anterior) > Decimal('100'):
                    cantidades.pop()
            except InvalidOperation:
                pass
        if cantidades:
            valor = _normalizar_importe(cantidades[-1])
            if valor:
                return valor
    return None


def _extraer_tarifa_impuesto(lineas, etiquetas, tipo):
    tarifas_validas = {
        'IVA': (Decimal('0'), Decimal('5'), Decimal('19')),
        'IMPOCONSUMO': (Decimal('4'), Decimal('8'), Decimal('16')),
        'RETEFUENTE': (Decimal('0.5'), Decimal('1'), Decimal('1.5'), Decimal('2'), Decimal('2.5'), Decimal('3.5'), Decimal('4')),
        'RETEICA': (),
        'RETEIVA': (Decimal('15'),),
    }
    permitidas = tarifas_validas.get(tipo, ())
    patrones = [re.compile(rf'\b{etiqueta}\b', re.IGNORECASE) for etiqueta in etiquetas]
    for indice, linea in enumerate(lineas):
        normalizada = _normalizar_etiqueta(linea)
        if 'responsabilidad tributaria' in normalizada or not any(patron.search(normalizada) for patron in patrones):
            continue
        contexto = [linea, *lineas[indice + 1:indice + 3]]
        for texto in contexto:
            porcentajes = re.findall(r'(?<!\d)(\d{1,2}(?:[.,]\d{1,4})?)\s*%', texto)
            for porcentaje in porcentajes:
                try:
                    tarifa = parse_decimal(porcentaje)
                except (InvalidOperation, ValueError, TypeError):
                    continue
                if (not permitidas and tipo == 'RETEICA' and Decimal('0') < tarifa <= Decimal('100')) or tarifa in permitidas:
                    return format(tarifa, 'f')

        # La tarifa puede estar bajo una columna cuyo encabezado es "%" y por
        # eso el OCR la transcribe como 19.00, sin el signo porcentual.
        tokens = [
            _normalizar_importe(match.group())
            for texto in contexto
            for match in AMOUNT_TOKEN.finditer(texto)
            if not re.match(r'\s*%', texto[match.end():])
        ]
        valores = []
        for token in tokens:
            try:
                valores.append(Decimal(token))
            except (InvalidOperation, TypeError):
                continue
        for posicion in range(len(valores) - 1, 0, -1):
            posible = valores[posicion]
            anterior = valores[posicion - 1]
            if anterior <= Decimal('100') or posible <= 0 or posible > Decimal('100'):
                continue
            if (not permitidas and tipo == 'RETEICA') or posible in permitidas:
                return format(posible, 'f')
    return None


def _normalizar_importe(valor):
    limpio = re.sub(r'(?i)COP|\$|\s', '', str(valor)).replace('%', '')
    try:
        numero = parse_decimal(limpio).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        return format(numero, 'f')
    except (InvalidOperation, ValueError, TypeError):
        return None


def _normalizar_etiqueta(valor):
    texto = unicodedata.normalize('NFKD', str(valor)).encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9 ]+', ' ', texto).strip()


def _impuestos_para_formulario(detectados, subtotal, iva):
    if not subtotal:
        return []
    base = Decimal(subtotal)
    if base <= 0:
        return []
    tarifas_permitidas = {
        'IVA': (Decimal('0'), Decimal('5'), Decimal('19')),
        'IMPOCONSUMO': (Decimal('4'), Decimal('8'), Decimal('16')),
        'RETEFUENTE': (Decimal('0.5'), Decimal('1'), Decimal('1.5'), Decimal('2'), Decimal('2.5'), Decimal('3.5'), Decimal('4')),
        'RETEICA': (),
        'RETEIVA': (Decimal('15'),),
    }
    resultado = []
    for impuesto in detectados:
        tipo = impuesto['tipo']
        valor = impuesto.get('valor')
        tasa_impresa = impuesto.get('tarifa')
        if not valor and not tasa_impresa:
            continue
        monto = Decimal(valor) if valor else None
        base_impuesto = Decimal(iva) if tipo == 'RETEIVA' and iva else base
        if base_impuesto <= 0:
            continue
        tasa = Decimal(tasa_impresa) if tasa_impresa else (monto * Decimal('100') / base_impuesto).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
        opciones = tarifas_permitidas.get(tipo, ())
        if opciones:
            if tasa not in opciones:
                coincidencia = next((t for t in opciones if monto is not None and abs((base_impuesto * t / Decimal('100')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP) - monto) <= Decimal('1.00')), None)
                if coincidencia is None:
                    continue
                tasa = coincidencia
        elif tipo != 'RETEICA' or tasa <= 0 or tasa > 100:
            continue
        resultado.append({'tipo': tipo, 'tarifa': format(tasa, 'f'), 'base': 'iva' if tipo == 'RETEIVA' else 'subtotal'})
    return resultado[:30]
