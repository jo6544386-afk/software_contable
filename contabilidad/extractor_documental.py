"""Extracción unificada de datos de facturas sin crear archivos temporales.

Estrategia híbrida para PDF:
1. Intenta extracción de texto nativo con PyMuPDF (`pymupdf`).
2. Si el PDF es escaneado o tiene poco texto, renderiza páginas y ejecuta
   Tesseract OCR (`spa+eng`, preprocesado con escala, autocontraste, deskew).
3. Delega el parsing estructurado, filtros anti-footer DIAN y conciliación
   matemática a `contabilidad.parser_dian.analizar_factura_dian`.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import zipfile
from pathlib import Path

from django.conf import settings

from .parser_dian import (
    analizar_factura_dian,
    normalizar_etiqueta,
    normalizar_importe,
)


MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
SUPPORTED_EXTENSIONS = {'.pdf', '.jpg', '.jpeg', '.png', '.webp', '.xlsx', '.xls', '.csv'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
OCR_MIN_TEXT_CHARS = 45
OCR_TARGET_MIN_WIDTH = 1800
RAW_TEXT_LIMIT = 20000
WINDOWS_TESSERACT_CANDIDATES = (
    r'C:\Program Files\Tesseract-OCR\tesseract.exe',
    r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe',
)


class ExtractorError(Exception):
    """Error de validación, dependencia o procesamiento para responder por JSON."""

    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def extraer_documento(archivo) -> dict:
    """Lee un PDF, imagen, libro Excel o CSV y devuelve campos normalizados."""
    extension = Path(archivo.name or '').suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise ExtractorError('Formato no permitido. Usa PDF, JPG, PNG, WEBP, XLSX, XLS o CSV.', 415)
    if archivo.size > MAX_DOCUMENT_BYTES:
        raise ExtractorError('El archivo supera el límite de 10 MB.', 413)

    try:
        contenido = archivo.read(MAX_DOCUMENT_BYTES + 1)
    finally:
        try:
            archivo.seek(0)
        except (AttributeError, OSError):
            pass
    if len(contenido) > MAX_DOCUMENT_BYTES:
        raise ExtractorError('El archivo supera el límite de 10 MB.', 413)
    if not contenido:
        raise ExtractorError('El archivo está vacío.')
    _validar_firma(contenido, extension)

    items = []
    if extension == '.pdf':
        texto, metodo = _extraer_pdf(contenido)
    elif extension in IMAGE_EXTENSIONS:
        texto, metodo = _extraer_imagen(contenido)
    else:
        texto, metodo, items = _extraer_hoja_calculo(contenido, extension)

    datos = analizar_factura_dian(texto, items_preextraidos=items or None)
    datos.update({
        'metodo_extraccion': metodo,
        'texto_crudo_opcional': texto[:RAW_TEXT_LIMIT],
    })
    return datos


def _validar_firma(contenido: bytes, extension: str) -> None:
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
        raise ExtractorError('El contenido del archivo no coincide con su extensión.')


def _firma_imagen_valida(contenido: bytes, extension: str) -> bool:
    try:
        from PIL import Image

        with Image.open(io.BytesIO(contenido)) as imagen:
            formatos = {
                '.jpg': {'JPEG'}, '.jpeg': {'JPEG'}, '.png': {'PNG'}, '.webp': {'WEBP'},
            }
            return imagen.format in formatos.get(extension, set())
    except ImportError as exc:
        raise ExtractorError('Falta instalar Pillow para leer imágenes.', 503) from exc
    except Exception:
        return False


def _resolver_tesseract_cmd() -> str:
    comando = os.environ.get('TESSERACT_CMD') or getattr(settings, 'TESSERACT_CMD', '')
    if comando:
        return comando
    encontrado = shutil.which('tesseract')
    if encontrado:
        return encontrado
    for candidato in WINDOWS_TESSERACT_CANDIDATES:
        if os.path.exists(candidato):
            return candidato
    return ''


def _extraer_pdf(contenido: bytes) -> tuple[str, str]:
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError as exc:
            raise ExtractorError('Falta instalar PyMuPDF (pymupdf) para leer PDF.', 503) from exc

    try:
        with pymupdf.open(stream=contenido, filetype='pdf') as documento:
            # 1. Texto nativo (sort=True preserva el orden visual horizontal/vertical).
            texto = '\n'.join(pagina.get_text('text', sort=True) or '' for pagina in documento).strip()
            if len(re.sub(r'\s+', '', texto)) >= OCR_MIN_TEXT_CHARS:
                return texto, 'pdf_texto'

            # 2. Fallback OCR para PDF escaneado o basado en imágenes.
            paginas = []
            for pagina in documento:
                pixmap = pagina.get_pixmap(matrix=pymupdf.Matrix(2.2, 2.2), alpha=False)
                imagen_bytes = pixmap.tobytes('png')
                paginas.append(_ocr_bytes(imagen_bytes, es_pdf_render=True))
            texto_ocr = '\n'.join(paginas).strip()
            return texto_ocr or texto, 'pdf_ocr'
    except ExtractorError:
        raise
    except Exception as exc:
        raise ExtractorError('No fue posible leer el PDF. Verifica que no tenga clave y esté completo.') from exc


def _extraer_imagen(contenido: bytes) -> tuple[str, str]:
    try:
        return _ocr_bytes(contenido), 'imagen_ocr'
    except ExtractorError:
        raise
    except Exception as exc:
        raise ExtractorError('No fue posible procesar la imagen.') from exc


def _estimar_inclinacion(imagen):
    """Estima ángulo pequeño de inclinación (deskew) mediante varianza de proyección."""
    try:
        import numpy as np
    except ImportError:
        return 0.0

    # Trabaja sobre una miniatura binarizada para que sea rápido (~ms).
    mini = imagen.copy()
    mini.thumbnail((700, 700))
    arr = np.asarray(mini, dtype=np.uint8)
    umbral = float(arr.mean()) * 0.9
    binaria = (arr < umbral).astype(np.float32)
    if binaria.sum() < 100:
        return 0.0

    mejor_angulo = 0.0
    mejor_score = -1.0
    for angulo in (-2.0, -1.0, -0.5, 0.0, 0.5, 1.0, 2.0):
        rot = mini.rotate(angulo, fillcolor=255)
        rot_arr = (np.asarray(rot, dtype=np.uint8) < umbral).astype(np.float32)
        proyeccion = rot_arr.sum(axis=1)
        score = float(np.var(proyeccion))
        if score > mejor_score:
            mejor_score = score
            mejor_angulo = angulo
    return mejor_angulo


def _preprocesar_para_ocr(original, es_pdf_render: bool = False):
    """Escala, aplica autocontraste, deskew leve y binarización solo en fotos oscuras/ruidosas."""
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    imagen = ImageOps.exif_transpose(original).convert('L')
    imagen = ImageOps.autocontrast(imagen, cutoff=0)

    if not es_pdf_render and imagen.width < OCR_TARGET_MIN_WIDTH:
        alto = max(1, round(imagen.height * OCR_TARGET_MIN_WIDTH / imagen.width))
        imagen = imagen.resize((OCR_TARGET_MIN_WIDTH, alto), Image.Resampling.LANCZOS)

    angulo = _estimar_inclinacion(imagen)
    if abs(angulo) >= 0.5:
        imagen = imagen.rotate(angulo, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)

    # En fotos/escaneos reales (no PDFs renderizados limpiamente), realza contraste y binariza solo si el fondo está oscuro.
    if not es_pdf_render:
        imagen = ImageEnhance.Contrast(imagen).enhance(1.25).filter(ImageFilter.SHARPEN)
        try:
            import numpy as np

            arr = np.asarray(imagen, dtype=np.uint8)
            fondo_oscuro = float(np.median(arr)) < 185
            if fondo_oscuro:
                umbral = max(100, min(190, int(np.percentile(arr, 70) * 0.85)))
                imagen = imagen.point(lambda p: 255 if p > umbral else 0, mode='L')
        except ImportError:
            pass

    return imagen


def _ocr_bytes(contenido: bytes, es_pdf_render: bool = False) -> str:
    try:
        from PIL import Image
        import pytesseract
    except ImportError as exc:
        raise ExtractorError('Falta instalar Pillow y pytesseract para ejecutar OCR.', 503) from exc

    comando = _resolver_tesseract_cmd()
    if comando:
        pytesseract.pytesseract.tesseract_cmd = comando

    try:
        with Image.open(io.BytesIO(contenido)) as original:
            imagen = _preprocesar_para_ocr(original, es_pdf_render=es_pdf_render)
            config = '--oem 3 --psm 6'
            for lang in ('spa+eng', 'spa'):
                try:
                    return pytesseract.image_to_string(imagen, lang=lang, config=config)
                except pytesseract.TesseractNotFoundError as exc:
                    raise ExtractorError(
                        'No se encontró Tesseract. Configura TESSERACT_CMD en el servidor.', 503
                    ) from exc
                except pytesseract.TesseractError:
                    if lang == 'spa':
                        raise ExtractorError(
                            'No se pudo ejecutar OCR en español. Verifica el paquete de idioma spa de Tesseract.',
                            503,
                        )
                    continue
    except ExtractorError:
        raise
    except Exception as exc:
        raise ExtractorError('No fue posible abrir la imagen para OCR.') from exc


def _extraer_hoja_calculo(contenido: bytes, extension: str) -> tuple[str, str, list[dict]]:
    try:
        import pandas as pd
    except ImportError as exc:
        raise ExtractorError('Falta instalar pandas para leer Excel y CSV.', 503) from exc

    try:
        if extension == '.csv':
            try:
                tabla = pd.read_csv(
                    io.BytesIO(contenido), header=None, dtype=str, sep=None,
                    engine='python', encoding='utf-8-sig',
                )
            except UnicodeDecodeError:
                tabla = pd.read_csv(
                    io.BytesIO(contenido), header=None, dtype=str, sep=None,
                    engine='python', encoding='latin-1',
                )
            hojas = {'CSV': tabla}
        else:
            engine = 'openpyxl' if extension == '.xlsx' else 'xlrd'
            hojas = pd.read_excel(io.BytesIO(contenido), sheet_name=None, header=None, dtype=str, engine=engine)
    except ImportError as exc:
        nombre = 'openpyxl' if extension == '.xlsx' else 'xlrd'
        raise ExtractorError(f'Falta instalar {nombre} para leer este archivo.', 503) from exc
    except Exception as exc:
        raise ExtractorError('No fue posible leer el libro. Verifica que sea un Excel o CSV válido.') from exc

    lineas = []
    items = []
    for nombre_hoja, tabla in hojas.items():
        filas = [[_limpiar_celda(valor) for valor in fila] for fila in tabla.fillna('').values.tolist()]
        lineas.append(f'HOJA: {nombre_hoja}')
        lineas.extend(' | '.join(fila) for fila in filas if any(fila))
        lineas.extend(_filas_excel_etiquetadas(filas))
        items.extend(_detectar_items_excel(nombre_hoja, filas))
    return '\n'.join(lineas), 'excel' if extension != '.csv' else 'csv', items


def _limpiar_celda(valor) -> str:
    texto = str(valor or '').strip()
    if texto.endswith('.0') and texto[:-2].isdigit():
        return texto[:-2]
    return texto


def _detectar_items_excel(nombre_hoja: str, filas: list[list[str]]) -> list[dict]:
    for indice, fila in enumerate(filas[:20]):
        encabezados = [normalizar_etiqueta(celda) for celda in fila]
        descripcion_idx = next(
            (i for i, v in enumerate(encabezados) if any(x in v for x in ('descripcion', 'detalle', 'producto', 'articulo', 'item'))),
            None,
        )
        valor_idx = next(
            (i for i, v in enumerate(encabezados) if any(x in v for x in ('valor total', 'importe', 'precio total', 'subtotal'))),
            None,
        )
        if descripcion_idx is None or valor_idx is None:
            continue
        encontrados = []
        for numero_fila, datos in enumerate(filas[indice + 1:], start=indice + 2):
            descripcion = datos[descripcion_idx] if descripcion_idx < len(datos) else ''
            valor = datos[valor_idx] if valor_idx < len(datos) else ''
            if descripcion and valor:
                encontrados.append({
                    'hoja': nombre_hoja,
                    'fila': numero_fila,
                    'descripcion': descripcion[:250],
                    'valor': normalizar_importe(valor),
                })
        return encontrados[:100]
    return []


def _filas_excel_etiquetadas(filas: list[list[str]]) -> list[str]:
    nombres = {
        'nit': 'NIT del Emisor', 'numero_factura': 'Número de Factura', 'fecha': 'Fecha de Emisión',
        'subtotal': 'Subtotal', 'iva': 'IVA', 'total': 'Total factura', 'proveedor': 'Razón Social',
        'forma_pago': 'Forma de pago',
    }
    for indice, fila in enumerate(filas[:15]):
        columnas = {}
        for columna, encabezado in enumerate(fila):
            texto = normalizar_etiqueta(encabezado)
            if 'nit' in texto:
                campo = 'nit'
            elif ('factura' in texto or 'documento' in texto) and ('numero' in texto or 'num' in texto or texto.startswith('no ')):
                campo = 'numero_factura'
            elif 'fecha' in texto or texto == 'date':
                campo = 'fecha'
            elif 'forma de pago' in texto or 'medio de pago' in texto:
                campo = 'forma_pago'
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
