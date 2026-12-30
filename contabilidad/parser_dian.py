"""Parser especializado para facturas electrónicas DIAN (Colombia).

Módulo puro sin E/S: recibe texto extraído (nativo de PDF o de OCR) y devuelve
campos normalizados, metadatos de confianza/origen, advertencias y conciliación
matemática (subtotal + impuestos - retenciones == total_factura).
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP

from .numeros import parse_decimal


AMOUNT_TOKEN = re.compile(r'[-+]?\s*(?:COP\s*)?\$?\s*\d[\d.,]*', re.IGNORECASE)
DATE_TOKEN = re.compile(r'(?<!\d)(\d{1,4}[/-]\d{1,2}[/-]\d{1,4})(?!\d)')

# NIT oficial de la DIAN (pie de página "Solución Gratuita DIAN").
NITS_EXCLUIDOS_DIAN = {'800197268'}

# Palabras que nunca son un número de factura válido.
FACTURA_BLACKLIST = {
    'dian', 'jan', 'electronica', 'electronico', 'venta', 'numero', 'nro',
    'factura', 'documento', 'comprobante', 'representacion', 'grafica',
    'datos', 'codigo', 'unico', 'cufe', 'de', 'la', 'del', 'el',
}

# Encabezados de la columna derecha en representaciones gráficas DIAN (2 columnas).
RIGHT_COLUMN_LABELS_REGEX = (
    r'(?:forma\s+de\s+pago|medio\s+de\s+pago|metodo\s+de\s+pago|'
    r'orden\s+de\s+pedido|fecha\s+de\s+orden|fecha\s+de\s+vencimiento|'
    r'fecha\s+de\s+emision|pais|departamento|municipio|ciudad|'
    r'direccion|telefono|movil|correo|email|actividad\s+economica)'
)
RIGHT_COLUMN_SPLIT = re.compile(rf'\s+{RIGHT_COLUMN_LABELS_REGEX}\s*[:#\-]?', re.IGNORECASE)

# Líneas de pie de página / validación DIAN que jamás deben aportar NIT ni razón social.
FOOTER_DIAN_PATTERNS = (
    re.compile(r'solucion\s+gratuita\s+dian', re.IGNORECASE),
    re.compile(r'pdf\s+generado\s+por', re.IGNORECASE),
    re.compile(r'xml\s+generado\s+por', re.IGNORECASE),
    re.compile(r'documento\s+(?:generado|validado)\s+(?:el|por)', re.IGNORECASE),
    re.compile(r'numero\s+de\s+autorizacion', re.IGNORECASE),
    re.compile(r'rango\s+desde', re.IGNORECASE),
    re.compile(r'codigo\s+unico\s+de\s+factura|\bcufe\b', re.IGNORECASE),
    re.compile(r'software\s+propio', re.IGNORECASE),
    re.compile(r'hoja\s+\d+\s+de\s+\d+', re.IGNORECASE),
)

# Encabezados de tabla de productos que se deben ignorar como descripción.
ITEM_HEADER_WORDS = {
    'nro', 'no', 'item', 'codigo', 'cod', 'descripcion', 'producto', 'articulo',
    'u', 'm', 'um', 'und', 'unidad', 'cant', 'cantidad', 'precio', 'unitario',
    'descuento', 'detalle', 'recargo', 'venta', 'impuestos', 'impuesto', 'iva',
    'inc', 'valor', 'total', 'subtotal', 'de', 'la', 'del',
}

# Unidades de medida típicas de tablas DIAN (para recortar el final de una fila de ítem).
UNIT_STOP_REGEX = re.compile(
    r'\s+(?:NIU|UND|UNID|UN|EA|U/M|KG|KGM|GR|GRM|LT|LTR|GL|GLL|MT|MTR|M2|M3|HR|HUR|SV|ZZ|WSD|94)\b.*$',
    re.IGNORECASE,
)

# Tarifas estándar de impuestos en Colombia.
TARIFAS_PERMITIDAS = {
    'IVA': (Decimal('0'), Decimal('5'), Decimal('19')),
    'IMPOCONSUMO': (Decimal('4'), Decimal('8'), Decimal('16')),
    'RETEFUENTE': (
        Decimal('0.5'), Decimal('1'), Decimal('1.5'), Decimal('2'),
        Decimal('2.5'), Decimal('3.5'), Decimal('4'),
    ),
    'RETEICA': (),
    'RETEIVA': (Decimal('15'),),
}

# Etiquetas genéricas que no deben aceptarse como Razón Social.
PROVEEDOR_BLACKLIST = {
    'vendedor', 'emisor', 'comprador', 'adquiriente', 'adquirente',
    'datos del emisor', 'datos del vendedor', 'datos del adquiriente',
    'datos del adquirente', 'dian', 'nombre comercial', 'razon social',
    'persona juridica', 'persona natural', 'colombia', 'bogota',
}

# Valores normalizados de forma de pago (solo "efectivo" o "tarjeta", igual al <select id="f-pago">).
# Regla de negocio: Contado -> efectivo; Transferencia / Crédito / Débito / Tarjeta -> tarjeta.
FORMAS_PAGO_MAP = (
    ('efectivo', r'\b(?:contado|efectivo|cash)\b'),
    ('tarjeta', r'\b(?:transferencia|consignacion|tarjeta|debito|credito|visa|mastercard|american\s+express|amex|datafono|pse|nequi|daviplata)\b'),
)

TWO_DEC = Decimal('0.01')


def normalizar_etiqueta(valor: str) -> str:
    """Convierte texto a minúsculas ASCII sin tildes ni puntuación."""
    texto = unicodedata.normalize('NFKD', str(valor or '')).encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9 ]+', ' ', texto).strip()


def normalizar_importe(valor) -> str | None:
    """Normaliza importes colombianos/europeos (p. ej. '100.840,33') a string Decimal 2 dec."""
    if valor is None:
        return None
    limpio = re.sub(r'(?i)COP|\$|\s', '', str(valor)).replace('%', '')
    limpio = limpio.strip('|[](){}:;')
    # Recupera OCR tipo "19,159,60" -> "19159.60" cuando hay comas de miles y 2 decimales al final.
    if limpio.count(',') >= 2 and '.' not in limpio:
        partes = limpio.split(',')
        if len(partes[-1]) == 2 and all(len(p) == 3 for p in partes[1:-1]):
            limpio = ''.join(partes[:-1]) + '.' + partes[-1]
    if not limpio:
        return None
    try:
        numero = parse_decimal(limpio).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
        return format(numero, 'f')
    except (InvalidOperation, ValueError, TypeError):
        return None


def _es_linea_footer_dian(linea: str) -> bool:
    norm = normalizar_etiqueta(linea)
    if any(p.search(norm) for p in FOOTER_DIAN_PATTERNS):
        return True
    # Bloque de cadena CUFE hexadecimal larga (p. ej. 60+ chars sin espacios).
    if re.search(r'[0-9a-f]{40,}', linea, re.IGNORECASE):
        return True
    return False


def _es_nit_excluido(nit_raw: str, linea: str, en_footer: bool) -> bool:
    solo_digitos = re.sub(r'\D', '', nit_raw or '')
    if not solo_digitos:
        return True
    sin_dv = solo_digitos[:-1] if '-' in (nit_raw or '') and len(solo_digitos) >= 9 else solo_digitos
    if sin_dv in NITS_EXCLUIDOS_DIAN or solo_digitos in NITS_EXCLUIDOS_DIAN:
        return True
    # OCR puede leer "800197268" como "300197268" justo bajo "Solución Gratuita DIAN".
    if en_footer or re.search(r'dian|solucion\s+gratuita|pdf\s+generado', normalizar_etiqueta(linea)):
        if len(sin_dv) == 9 and sin_dv[1:] == '00197268':
            return True
        if en_footer:
            return True
    return False


def _limpiar_columna_derecha(valor: str) -> str:
    """Corta el texto antes de una etiqueta de la columna derecha (formato DIAN 2 columnas)."""
    limpio = (valor or '').strip()
    match = RIGHT_COLUMN_SPLIT.search(normalizar_etiqueta(limpio))
    if match:
        # Busca aproximadamente el corte en el string original por palabras clave.
        cortes = [
            re.search(rf'\s+{RIGHT_COLUMN_LABELS_REGEX}\s*[:#\-]?', _sin_tildes(limpio), re.IGNORECASE),
            re.search(r'\s{2,}|\s*\|\s*', limpio),
        ]
        posiciones = [m.start() for m in cortes if m]
        if posiciones:
            limpio = limpio[:min(posiciones)]
    else:
        limpio = re.split(r'\s{2,}|\s*\|\s*', limpio, maxsplit=1)[0]
    return limpio.strip(' :#-|/.')


def _sin_tildes(texto: str) -> str:
    """Reemplaza caracteres acentuados manteniendo 1-a-1 la longitud para indexar."""
    resultado = []
    for ch in texto:
        desc = unicodedata.normalize('NFKD', ch).encode('ascii', 'ignore').decode('ascii')
        resultado.append(desc if desc else ch)
    return ''.join(resultado)


def _segmentar_secciones(lineas: list[str]) -> dict[str, list[str]]:
    """Agrupa las líneas del documento por sección DIAN."""
    secciones: dict[str, list[str]] = {
        'encabezado': [],
        'documento': [],
        'emisor': [],
        'adquiriente': [],
        'items': [],
        'notas': [],
        'totales': [],
        'retenciones': [],
        'anticipos': [],
        'footer_dian': [],
    }
    actual = 'encabezado'
    for linea in lineas:
        norm = normalizar_etiqueta(linea)
        if _es_linea_footer_dian(linea):
            secciones['footer_dian'].append(linea)
            # En PDFs de 2 columnas (ej. DIAN), "PDF Generado por:" o "Documento generado el:"
            # puede caer en la misma línea que "Total factura (=)" o "IVA". Conservamos solo
            # el fragmento de totales/impuestos para no perder el importe, sin contaminar NIT/proveedor.
            m_tot = re.search(
                r'(?:total\s*(?:factura|neto|impuesto|bruto|a\s+pagar)|subtotal|(?<!rete\s)\biva\b|\binc\b|rete\s*(?:fuente|iva|ica))',
                _sin_tildes(linea),
                re.IGNORECASE,
            )
            if m_tot:
                secciones['totales'].append(linea[m_tot.start():])
            continue
        if re.search(r'\bdatos\s+del\s+documento\b', norm):
            actual = 'documento'
            continue
        if re.search(r'\bdatos\s+del\s+emisor\b|\bemisor\s+vendedor\b', norm):
            actual = 'emisor'
            continue
        if re.search(r'\bdatos\s+del\s+adquiri?ente\b|\badquiri?ente\s+comprador\b', norm):
            actual = 'adquiriente'
            continue
        if re.search(r'\bdetalles?\s+de\s+productos?\b|\bdetalle\s+de\s+(?:la\s+)?factura\b', norm):
            actual = 'items'
            continue
        if re.search(r'\bnotas\s+finales\b', norm):
            actual = 'notas'
            continue
        if re.search(r'\bdatos\s+totales\b', norm):
            actual = 'totales'
            continue
        if re.fullmatch(r'retenciones', norm):
            actual = 'retenciones'
            continue
        if re.fullmatch(r'anticipos', norm):
            actual = 'anticipos'
            continue
        # Evita que el "Nit:800197268" huérfano del bloque DIAN termine en otra sección.
        if actual == 'totales' and re.match(r'^\s*n\s*\.?\s*i\s*\.?\s*t\s*[:#\-]?\s*[38]00197268\b', norm):
            secciones['footer_dian'].append(linea)
            continue
        secciones[actual].append(linea)
    return secciones


def _filtrar_lineas_sin_footer(lineas: list[str]) -> list[str]:
    """Devuelve líneas excluyendo pies de página DIAN y la línea inmediatamente posterior."""
    filtradas = []
    omitir_siguiente_nit = False
    for linea in lineas:
        if _es_linea_footer_dian(linea):
            norm = normalizar_etiqueta(linea)
            omitir_siguiente_nit = bool(re.search(r'solucion\s+gratuita|pdf\s+generado|xml\s+generado', norm))
            continue
        if omitir_siguiente_nit:
            norm = normalizar_etiqueta(linea)
            if re.match(r'^(?:n\s*i\s*t\b|\d{6,12})', norm):
                omitir_siguiente_nit = False
                continue
            omitir_siguiente_nit = False
        filtradas.append(linea)
    return filtradas


def _campo(valor, confianza: float = 0.0, origen: str = 'no_detectado') -> dict:
    return {'valor': valor, 'confianza': round(float(confianza), 2), 'origen': origen}


def _extraer_numero_factura(secciones: dict[str, list[str]], lineas_limpias: list[str]) -> dict:
    patron_etiqueta = re.compile(
        r'\b(?:numero|nro\.?|no\.?|n[º°])\s*(?:de\s*)?(?:la\s*)?(?:factura|documento|comprobante)\s*[:#\-]\s*'
        r'([A-Z0-9][A-Z0-9./\-]{1,30})',
        re.IGNORECASE,
    )
    patron_factura_num = re.compile(
        r'\bfactura(?:\s+electronica?)?(?:\s+de\s+venta)?\s*(?:numero|nro\.?|no\.?|n[º°]|#)\s*[:#\-]?\s*'
        r'([A-Z0-9][A-Z0-9./\-]{1,30})',
        re.IGNORECASE,
    )
    patron_prefijo = re.compile(
        r'\bfactura(?:\s+electronica?)?(?:\s+de\s+venta)?\s*[:#\-]?\s*([A-Z]{1,6}[\-/]?\d{2,12})\b',
        re.IGNORECASE,
    )

    def buscar(grupo: list[str], origen_base: str, conf_alta: float) -> dict | None:
        for linea in grupo:
            st = _sin_tildes(linea)
            # Evita líneas de fecha/autorización/documento comprador.
            norm = normalizar_etiqueta(linea)
            if re.search(r'\b(?:cufe|autorizacion|rango|numero\s+documento\s*:?\s*\d{6,})\b', norm):
                continue
            for patron, conf in ((patron_etiqueta, conf_alta), (patron_factura_num, conf_alta - 0.05)):
                match = patron.search(st)
                if not match:
                    continue
                candidato = match.group(1).strip(' .:/-|')
                if candidato and normalizar_etiqueta(candidato) not in FACTURA_BLACKLIST:
                    return _campo(candidato[:50], conf, origen_base)
        for linea in grupo:
            st = _sin_tildes(linea)
            match = patron_prefijo.search(st)
            if not match:
                continue
            candidato = match.group(1).strip(' .:/-|')
            if (
                candidato
                and any(ch.isdigit() for ch in candidato)
                and normalizar_etiqueta(candidato) not in FACTURA_BLACKLIST
            ):
                return _campo(candidato[:50], 0.78, f'{origen_base}_prefijo')
        return None

    return (
        buscar(secciones['documento'], 'dian_documento', 0.98)
        or buscar(lineas_limpias, 'texto_etiqueta', 0.92)
        or _campo('', 0.0, 'no_detectado')
    )


def _extraer_nit_proveedor(secciones: dict[str, list[str]], lineas_limpias: list[str]) -> dict:
    # Permite "Nit del Emisor:", "NIT del vendedor:", "NIT:", "N.I.T.:"
    patron_emisor = re.compile(
        r'\bN\s*\.?\s*I\s*\.?\s*T\s*\.?\s*(?:del?\s+(?:emisor|vendedor|proveedor))?\s*[:#\-]?\s*'
        r'([0-9][0-9. ]{5,17}(?:-\s*\d)?)',
        re.IGNORECASE,
    )
    patron_doc_emisor = re.compile(
        r'\b(?:numero\s+(?:de\s+)?documento|nit\s+del?\s+emisor)\s*[:#\-]?\s*'
        r'([0-9][0-9. ]{5,17}(?:-\s*\d)?)',
        re.IGNORECASE,
    )

    def limpiar_nit(raw: str) -> str:
        return re.sub(r'\s+', '', raw).strip('.-')

    # Prioridad 1: Sección explícita del Emisor / Vendedor.
    for linea in secciones['emisor']:
        st = _sin_tildes(linea)
        for patron in (patron_emisor, patron_doc_emisor):
            match = patron.search(st)
            if not match:
                continue
            candidato = limpiar_nit(match.group(1))
            if not _es_nit_excluido(candidato, linea, en_footer=False):
                return _campo(candidato, 0.98, 'dian_emisor')

    # Prioridad 2: Cualquier "Nit del Emisor" explícito fuera de adquiriente/footer.
    for linea in lineas_limpias:
        if linea in secciones['adquiriente']:
            continue
        st = _sin_tildes(linea)
        if re.search(r'\bnit\s+del?\s+(?:emisor|vendedor|proveedor)\b', st, re.IGNORECASE):
            match = patron_emisor.search(st)
            if match:
                candidato = limpiar_nit(match.group(1))
                if not _es_nit_excluido(candidato, linea, en_footer=False):
                    return _campo(candidato, 0.94, 'etiqueta_emisor')

    # Prioridad 3: NIT genérico fuera de adquiriente y bloques DIAN/footer.
    for linea in lineas_limpias:
        if linea in secciones['adquiriente']:
            continue
        if re.search(r'dian|solucion\s+gratuita|pdf\s+generado|adquiri?ente|comprador', normalizar_etiqueta(linea)):
            continue
        match = patron_emisor.search(_sin_tildes(linea))
        if match:
            candidato = limpiar_nit(match.group(1))
            if not _es_nit_excluido(candidato, linea, en_footer=False):
                return _campo(candidato, 0.72, 'nit_generico')

    return _campo('', 0.0, 'no_detectado')


def _extraer_proveedor(secciones: dict[str, list[str]], lineas_limpias: list[str]) -> dict:
    patrones = (
        (re.compile(r'\brazon\s+social\s*[:#\-]\s*(.+)$', re.IGNORECASE), 0.98),
        (re.compile(r'\bnombre\s+comercial\s*[:#\-]\s*(.+)$', re.IGNORECASE), 0.92),
        (re.compile(r'\bnombre\s+(?:del?\s+)?(?:emisor|proveedor|vendedor)\s*[:#\-]\s*(.+)$', re.IGNORECASE), 0.90),
        (re.compile(r'\bproveedor\s*[:#\-]\s*(.+)$', re.IGNORECASE), 0.85),
    )

    def es_valido(texto: str) -> bool:
        norm = normalizar_etiqueta(texto)
        if not norm or len(norm) < 3:
            return False
        if norm in PROVEEDOR_BLACKLIST:
            return False
        if re.fullmatch(r'[\d.,\-$ ]+', texto.strip()):
            return False
        if 'datos del' in norm or 'emisor vendedor' in norm:
            return False
        return True

    # Prioridad 1: Dentro de la sección Emisor / Vendedor.
    for patron, conf in patrones:
        for linea in secciones['emisor']:
            st = _sin_tildes(linea)
            match = patron.search(st)
            if not match:
                continue
            valor = _limpiar_columna_derecha(linea[match.start(1):])
            if es_valido(valor):
                return _campo(valor[:150], conf, 'dian_emisor')

    # Prioridad 2: Fuera de adquiriente y footer (con ":" obligatorio).
    for patron, conf in patrones:
        for linea in lineas_limpias:
            if linea in secciones['adquiriente']:
                continue
            st = _sin_tildes(linea)
            match = patron.search(st)
            if not match:
                continue
            valor = _limpiar_columna_derecha(linea[match.start(1):])
            if es_valido(valor):
                return _campo(valor[:150], conf - 0.12, 'texto_etiqueta')

    return _campo('', 0.0, 'no_detectado')


def _extraer_fecha(secciones: dict[str, list[str]], lineas_limpias: list[str]) -> tuple[dict, str]:
    def parsear(linea: str) -> tuple[str, str] | None:
        match = DATE_TOKEN.search(linea)
        if not match:
            return None
        partes = match.group(1).replace('-', '/').split('/')
        try:
            if len(partes[0]) == 4:
                fecha = datetime(int(partes[0]), int(partes[1]), int(partes[2]))
            else:
                anio = int(partes[2])
                if anio < 100:
                    anio += 2000
                fecha = datetime(anio, int(partes[1]), int(partes[0]))
            return fecha.strftime('%Y-%m-%d'), fecha.strftime('%d/%m/%Y')
        except ValueError:
            return None

    # Prioridad 1: "Fecha de Emisión" / "Fecha de Expedición" / "Fecha Factura".
    for grupo, origen in ((secciones['documento'], 'dian_documento'), (lineas_limpias, 'texto_etiqueta')):
        for linea in grupo:
            norm = normalizar_etiqueta(linea)
            if re.search(r'\bfecha\s+(?:de\s+)?(?:emision|expedicion|factura)\b', norm):
                parsed = parsear(linea)
                if parsed:
                    return _campo(parsed[0], 0.98 if origen == 'dian_documento' else 0.90, origen), parsed[1]

    # Prioridad 2: Cualquier fecha que no sea vencimiento, validación ni orden de pedido.
    for linea in lineas_limpias:
        norm = normalizar_etiqueta(linea)
        if not re.search(r'\bfecha\b|\bdate\b', norm):
            continue
        if re.search(r'vencimiento|validado|generado|orden\s+de\s+pedido|vigencia', norm):
            continue
        parsed = parsear(linea)
        if parsed:
            return _campo(parsed[0], 0.72, 'fecha_generica'), parsed[1]

    return _campo('', 0.0, 'no_detectado'), ''


def _extraer_forma_pago(secciones: dict[str, list[str]], lineas_limpias: list[str]) -> tuple[dict, str]:
    etiqueta_forma = re.compile(r'\bforma\s+de\s+pago\s*[:#\-]?\s*(.+)$', re.IGNORECASE)
    etiqueta_medio = re.compile(r'\b(?:medio|metodo)\s+de\s+pago\s*[:#\-]?\s*(.+)$', re.IGNORECASE)

    medio_pago_detectado = ''
    for grupo in (secciones['documento'], lineas_limpias):
        for linea in grupo:
            st = _sin_tildes(linea)
            m_medio = etiqueta_medio.search(st)
            if m_medio and not medio_pago_detectado:
                medio_pago_detectado = _limpiar_columna_derecha(linea[m_medio.start(1):])[:80]

    def mapear_valor(texto: str) -> str:
        norm = normalizar_etiqueta(texto)
        for clave, patron in FORMAS_PAGO_MAP:
            if re.search(patron, norm, re.IGNORECASE):
                return clave
        return ''

    # Prioridad 1: Etiqueta exacta "Forma de pago:" en Datos del Documento.
    for grupo, origen, conf in (
        (secciones['documento'], 'dian_documento', 0.96),
        (lineas_limpias, 'texto_etiqueta', 0.88),
    ):
        for idx, linea in enumerate(grupo):
            st = _sin_tildes(linea)
            match = etiqueta_forma.search(st)
            if not match:
                continue
            valor_raw = _limpiar_columna_derecha(linea[match.start(1):])
            mapeado = mapear_valor(valor_raw)
            if mapeado:
                return _campo(mapeado, conf, origen), medio_pago_detectado
            # Por si el valor cayó en la siguiente línea.
            if idx + 1 < len(grupo):
                mapeado = mapear_valor(grupo[idx + 1])
                if mapeado:
                    return _campo(mapeado, conf - 0.1, origen), medio_pago_detectado

    # Prioridad 2: Usar "Medio de pago:" solo si coincide con efectivo/tarjeta/contado/credito.
    if medio_pago_detectado:
        mapeado = mapear_valor(medio_pago_detectado)
        if mapeado:
            return _campo(mapeado, 0.78, 'dian_medio_pago'), medio_pago_detectado

    # Prioridad 3: Expresiones explícitas ("pagado en efectivo", "pago con tarjeta").
    for linea in lineas_limpias:
        norm = normalizar_etiqueta(linea)
        if re.search(r'\b(?:pagado|pago\s+con|cancelado\s+con)\b', norm):
            mapeado = mapear_valor(norm)
            if mapeado:
                return _campo(mapeado, 0.70, 'texto_libre'), medio_pago_detectado

    return _campo('', 0.0, 'no_detectado'), medio_pago_detectado


def _es_encabezado_tabla_items(linea: str) -> bool:
    norm = normalizar_etiqueta(linea)
    if not norm:
        return False
    tokens = norm.split()
    if not tokens:
        return False
    # Encabezado típico: mayoría de palabras pertenecen al vocabulario de cabecera
    # (incluye líneas de 1 sola palabra como "Precio", "Descuento", "Impuestos").
    coincidencias = sum(1 for t in tokens if t in ITEM_HEADER_WORDS)
    if coincidencias == len(tokens):
        return True
    if len(tokens) >= 2 and coincidencias / len(tokens) >= 0.7:
        return True
    # Frases parciales de cabecera partidas por OCR ("IMPUESTOS Precio", "Descuento unitario de").
    if re.search(r'\b(?:u\s*/?\s*m\s+cantidad|precio\s+unitario|descuento\s+unitario|recargo\s+detalle)\b', norm):
        return True
    if re.fullmatch(r'(?:iva|inc|impuestos?|venta|codigo|descripcion|cantidad|u m|nro)+', norm):
        return True
    return False


def _limpiar_fila_item(linea: str) -> dict | None:
    """Extrae número, descripción limpia y primer importe relevante de una fila de tabla DIAN."""
    texto = linea.strip()
    if not texto or _es_encabezado_tabla_items(texto):
        return None
    norm = normalizar_etiqueta(texto)
    if re.search(r'\b(?:subtotal|total\s+bruto|total\s+neto|total\s+factura|notas\s+finales|hoja\s+\d)\b', norm):
        return None

    # Captura importes presentes antes de recortar la descripción.
    montos = [normalizar_importe(m.group()) for m in AMOUNT_TOKEN.finditer(texto)]
    montos_validos = [m for m in montos if m and Decimal(m) > 0]

    # Quita el número de ítem inicial ("1 ", "01 ") y posible código corto antes del texto.
    cuerpo = re.sub(r'^\s*\d{1,3}\s*[|.\-]?\s*', '', texto)
    # Corta en la primera unidad de medida ("NIU", "UND", ...), "|" o primer monto con miles/decimales.
    cuerpo = UNIT_STOP_REGEX.sub('', cuerpo)
    cuerpo = re.split(
        r'\s*\|\s*|\s*\$|\s+\d{1,3}(?:\.\d{3})+(?:,\d+)?|\s+\d+[.,]\d{2,}\b',
        cuerpo,
        maxsplit=1,
    )[0]
    cuerpo = re.sub(r'\s+', ' ', cuerpo).strip(' |.,;:-')

    # Debe contener al menos 2 letras seguidas y no ser una palabra de encabezado.
    if not re.search(r'[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]{2,}', cuerpo):
        return None
    if _es_encabezado_tabla_items(cuerpo):
        return None

    num_match = re.match(r'^\s*(\d{1,3})\b', texto)
    item = {'descripcion': cuerpo[:250]}
    if num_match:
        item['numero'] = num_match.group(1)
    if montos_validos:
        # En la fila DIAN típica el precio unitario aparece primero.
        item['valor'] = montos_validos[0]
    return item


def _extraer_items_y_descripcion(secciones: dict[str, list[str]], lineas_limpias: list[str]) -> tuple[list[dict], dict]:
    items: list[dict] = []

    # Prioridad 1: Parsear la sección explícita "Detalles de Productos".
    for linea in secciones['items']:
        item = _limpiar_fila_item(linea)
        if item:
            items.append(item)

    if items:
        numerados = [it for it in items if it.get('numero')]
        if numerados:
            items = numerados
        descripcion = '; '.join(it['descripcion'] for it in items[:5])[:250]
        return items[:100], _campo(descripcion, 0.94, 'tabla_productos_dian')

    # Prioridad 2: Buscar un encabezado de tabla en cualquier parte del documento.
    for idx, linea in enumerate(lineas_limpias):
        norm = normalizar_etiqueta(linea)
        if not (re.search(r'\bdescripcion\b', norm) and re.search(r'\b(?:cantidad|cant|precio|valor|u\s+m|um)\b', norm)):
            continue
        for fila in lineas_limpias[idx + 1:idx + 15]:
            fila_norm = normalizar_etiqueta(fila)
            if re.search(r'\b(?:subtotal|total\s+factura|total\s+a\s+pagar|notas\s+finales)\b', fila_norm):
                break
            item = _limpiar_fila_item(fila)
            if item:
                items.append(item)
                if len(items) >= 10:
                    break
        if items:
            descripcion = '; '.join(it['descripcion'] for it in items[:5])[:250]
            return items, _campo(descripcion, 0.86, 'tabla_productos')

    # Prioridad 3: Etiqueta explícita "Descripción:" que NO sea encabezado de tabla.
    patron_desc = re.compile(
        r'\b(?:descripcion(?:\s+(?:(?:del|de la)\s+(?:producto|articulo|bien|servicio|compra)|de lo comprado))?|'
        r'detalle\s+(?:de\s+)?(?:productos?|compra|servicio))\s*[:#\-]\s*(.+)$',
        re.IGNORECASE,
    )
    for linea in lineas_limpias:
        st = _sin_tildes(linea)
        match = patron_desc.search(st)
        if not match:
            continue
        valor = _limpiar_columna_derecha(linea[match.start(1):])
        if valor and not _es_encabezado_tabla_items(valor):
            return [], _campo(valor[:250], 0.80, 'texto_etiqueta')

    return [], _campo('', 0.0, 'no_detectado')


def _extraer_importe_linea(linea: str) -> str | None:
    cantidades = []
    for match in AMOUNT_TOKEN.finditer(linea):
        if re.match(r'\s*%', linea[match.end():]):
            continue
        token = match.group().strip()
        if token:
            cantidades.append(token)
    # Si hay monto y porcentaje sin signo (ej. "IVA 19.159,60 19.00"), descarta la tarifa final.
    if len(cantidades) >= 2:
        ultimo = normalizar_importe(cantidades[-1])
        anterior = normalizar_importe(cantidades[-2])
        try:
            if (
                ultimo and anterior
                and Decimal('0') < Decimal(ultimo) <= Decimal('100')
                and Decimal(anterior) > Decimal('100')
            ):
                cantidades.pop()
        except InvalidOperation:
            pass
    if cantidades:
        return normalizar_importe(cantidades[-1])
    return None


def _buscar_importe_en_grupos(grupos: list[tuple[list[str], str, float]], etiquetas: tuple[str, ...], excluir: tuple[str, ...] = ()) -> dict:
    patrones = [re.compile(et, re.IGNORECASE) for et in etiquetas]
    patrones_exc = [re.compile(et, re.IGNORECASE) for et in excluir]
    for grupo, origen, conf in grupos:
        for linea in grupo:
            norm = normalizar_etiqueta(linea)
            if 'responsabilidad tributaria' in norm:
                continue
            if any(pe.search(norm) for pe in patrones_exc):
                continue
            if not any(p.search(norm) for p in patrones):
                continue
            valor = _extraer_importe_linea(linea)
            if valor is not None:
                return _campo(valor, conf, origen)
    return _campo(None, 0.0, 'no_detectado')


def _extraer_tarifa_impuesto(lineas: list[str], etiquetas: tuple[str, ...], tipo: str) -> str | None:
    """Extrae la tarifa porcentual priorizando la MISMA línea para evitar contaminación vertical."""
    permitidas = TARIFAS_PERMITIDAS.get(tipo, ())
    patrones = [re.compile(et, re.IGNORECASE) for et in etiquetas]

    def validar_tarifa(tarifa: Decimal) -> bool:
        if not tarifa.is_finite() or tarifa < 0 or tarifa > Decimal('100'):
            return False
        if not permitidas and tipo == 'RETEICA':
            return tarifa > Decimal('0')
        return tarifa in permitidas

    def buscar_porcentaje_en_texto(texto: str) -> str | None:
        # 1. Por mil (ej. "ReteICA 9,66 x 1000" o "9.66‰" -> 0.966%).
        if tipo == 'RETEICA':
            for pm in re.findall(r'(?<!\d)(\d{1,3}(?:[.,]\d{1,4})?)\s*(?:‰|x\s*1\.?000|por\s+mil)\b', texto, re.IGNORECASE):
                try:
                    tarifa = (parse_decimal(pm) / Decimal('10')).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
                except (InvalidOperation, ValueError, TypeError):
                    continue
                if validar_tarifa(tarifa):
                    return format(tarifa, 'f').rstrip('0').rstrip('.') if '.' in format(tarifa, 'f') else format(tarifa, 'f')
        # 2. Porcentaje explícito con "%".
        for pct in re.findall(r'(?<!\d)(\d{1,2}(?:[.,]\d{1,4})?)\s*%', texto):
            try:
                tarifa = parse_decimal(pct)
            except (InvalidOperation, ValueError, TypeError):
                continue
            if validar_tarifa(tarifa):
                return format(tarifa, 'f')
        return None

    def buscar_tarifa_sin_simbolo(texto: str) -> str | None:
        # Tarifa en columna "%" sin símbolo literal (ej. "IVA 19.159,60 19.00").
        valores = []
        for match in AMOUNT_TOKEN.finditer(texto):
            if re.match(r'\s*%', texto[match.end():]):
                continue
            norm_val = normalizar_importe(match.group())
            if norm_val is not None:
                try:
                    valores.append(Decimal(norm_val))
                except InvalidOperation:
                    pass
        for pos in range(len(valores) - 1, 0, -1):
            posible, anterior = valores[pos], valores[pos - 1]
            if anterior > Decimal('100') and validar_tarifa(posible):
                return format(posible, 'f').rstrip('0').rstrip('.') if '.' in format(posible, 'f') else format(posible, 'f')
        return None

    for linea in lineas:
        norm = normalizar_etiqueta(linea)
        if 'responsabilidad tributaria' in norm or not any(p.search(norm) for p in patrones):
            continue
        # Prioridad 1: misma línea (con % / x1000 / sin símbolo tras el monto).
        encontrado = buscar_porcentaje_en_texto(linea) or buscar_tarifa_sin_simbolo(linea)
        if encontrado is not None:
            return encontrado
    return None


def _formatear_tarifa_corta(tasa: Decimal) -> str:
    texto = format(tasa.normalize() if tasa == tasa.to_integral() else tasa, 'f')
    return texto.rstrip('0').rstrip('.') if '.' in texto else texto


def _impuestos_para_formulario(detectados: list[dict], subtotal: str | None, iva: str | None) -> list[dict]:
    if not subtotal:
        return []
    base = Decimal(subtotal).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
    if base <= 0:
        return []
    resultado = []
    for impuesto in detectados:
        tipo = impuesto['tipo']
        valor = impuesto.get('valor')
        tasa_impresa = impuesto.get('tarifa')
        if not valor and not tasa_impresa:
            continue
        monto = Decimal(valor).quantize(TWO_DEC, rounding=ROUND_HALF_UP) if valor is not None else None
        if monto is not None and monto == 0:
            continue
        base_impuesto = Decimal(iva).quantize(TWO_DEC, rounding=ROUND_HALF_UP) if tipo == 'RETEIVA' and iva else base
        if base_impuesto <= 0:
            continue
        tasa = (
            Decimal(tasa_impresa)
            if tasa_impresa is not None
            else (monto * Decimal('100') / base_impuesto).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
        )
        opciones = TARIFAS_PERMITIDAS.get(tipo, ())
        if opciones:
            if tasa not in opciones:
                coincidencia = next(
                    (
                        t for t in opciones
                        if monto is not None
                        and abs((base_impuesto * t / Decimal('100')).quantize(TWO_DEC, rounding=ROUND_HALF_UP) - monto) <= Decimal('1.00')
                    ),
                    None,
                )
                if coincidencia is None:
                    continue
                tasa = coincidencia
        elif tipo != 'RETEICA' or tasa <= 0 or tasa > 100:
            continue

        valor_calculado = (base_impuesto * tasa / Decimal('100')).quantize(Decimal('1'), rounding=ROUND_CEILING).quantize(TWO_DEC)
        signo = -1 if tipo in {'RETEFUENTE', 'RETEICA', 'RETEIVA'} else 1
        item_form = {
            'tipo': tipo,
            'tarifa': _formatear_tarifa_corta(tasa),
            'base': 'iva' if tipo == 'RETEIVA' else 'subtotal',
            'base_monto': format(base_impuesto, 'f'),
            'signo': signo,
            'valor_calculado': format(valor_calculado, 'f'),
        }
        if monto is not None:
            item_form['valor_declarado'] = format(monto, 'f')
        resultado.append(item_form)
    return resultado[:30]


def analizar_factura_dian(texto: str, items_preextraidos: list[dict] | None = None) -> dict:
    """Analiza texto de una factura electrónica DIAN y devuelve resultado estructurado."""
    lineas_crudas = [linea.strip() for linea in (texto or '').splitlines() if linea.strip()]
    secciones = _segmentar_secciones(lineas_crudas)
    lineas_limpias = _filtrar_lineas_sin_footer(lineas_crudas)

    advertencias: list[str] = []
    requiere_revision_ocr = False

    # 1. Campos de identificación y cabecera.
    campo_factura = _extraer_numero_factura(secciones, lineas_limpias)
    campo_nit = _extraer_nit_proveedor(secciones, lineas_limpias)
    campo_proveedor = _extraer_proveedor(secciones, lineas_limpias)
    campo_fecha, fecha_display = _extraer_fecha(secciones, lineas_limpias)
    campo_pago, medio_pago = _extraer_forma_pago(secciones, lineas_limpias)

    # 2. Ítems y descripción (usa los ítems de Excel/CSV si ya venían estructurados).
    if items_preextraidos:
        items = items_preextraidos
        desc = '; '.join(it.get('descripcion', '') for it in items[:5] if it.get('descripcion'))[:250]
        campo_descripcion = _campo(desc, 0.95, 'hoja_calculo') if desc else _campo('', 0.0, 'no_detectado')
    else:
        items, campo_descripcion = _extraer_items_y_descripcion(secciones, lineas_limpias)

    # 3. Importes y totales (prioriza sección "Datos Totales" y nunca confunde Total Bruto con Total Factura).
    grupos_totales = [
        (secciones['totales'], 'dian_totales', 0.97),
        (lineas_limpias, 'texto_etiqueta', 0.85),
    ]
    grupos_retenciones = [
        (secciones['retenciones'], 'dian_retenciones', 0.95),
        (secciones['totales'], 'dian_totales', 0.90),
        (lineas_limpias, 'texto_etiqueta', 0.80),
    ]

    campo_subtotal = _buscar_importe_en_grupos(
        grupos_totales,
        (r'^subtotal\b', r'\bsubtotal\b', r'\bbase\s+gravable\b', r'\bbase\s+imponible\b'),
    )
    if campo_subtotal['valor'] is None:
        # Fallback: "Total Bruto Factura" solo si el OCR lo leyó > 0 y coherente.
        campo_subtotal = _buscar_importe_en_grupos(grupos_totales, (r'\btotal\s+bruto\s+factura\b',))

    campo_iva = _buscar_importe_en_grupos(
        grupos_totales,
        (r'\biva\b', r'\btotal\s*impuesto\b', r'\bimpuesto\s+al\s+valor\s+agregado\b'),
        excluir=(r'rete\s*iva', r'responsabilidad\s+tributaria', r'\binc\b'),
    )
    etiquetas_iva_tarifa = (r'\biva(?:\s+total)?\b', r'\bimpuesto\s+al\s+valor\s+agregado\b')
    tarifa_iva = _extraer_tarifa_impuesto(secciones['totales'] + secciones['items'], etiquetas_iva_tarifa, 'IVA')

    subtotal_val = campo_subtotal['valor']
    iva_val = campo_iva['valor']
    # Si no vino el valor de IVA en totales pero sí la tarifa + subtotal, lo calculamos.
    if iva_val is None and subtotal_val and tarifa_iva is not None:
        iva_val = format(
            (Decimal(subtotal_val) * Decimal(tarifa_iva) / Decimal('100')).quantize(Decimal('1'), rounding=ROUND_CEILING).quantize(TWO_DEC),
            'f',
        )
        campo_iva = _campo(iva_val, 0.80, 'calculado_tarifa')

    # Total factura: estricto orden "Total factura (=)" > "Total a pagar" > "Total neto factura (=)".
    # Admite fusión OCR como "Totalfactura(=)". Nunca usa "Total Bruto Factura" como total final.
    campo_total = _buscar_importe_en_grupos(
        grupos_totales,
        (r'\btotal\s*factura\b', r'\btotal\s+a\s+pagar\b', r'\bgran\s+total\b', r'\bvalor\s+total\b'),
        excluir=(r'total\s*bruto', r'total\s*neto', r'total\s*impuesto'),
    )
    if campo_total['valor'] is None:
        campo_total = _buscar_importe_en_grupos(
            grupos_totales,
            (r'\btotal\s*neto\s*factura\b', r'^total\b'),
            excluir=(r'total\s*bruto', r'total\s*impuesto'),
        )

    # 3.1 Si el OCR omitió la línea "Subtotal" (fila sombreada), intenta derivarlo de Total − IVA.
    if subtotal_val is None and campo_total['valor'] is not None and iva_val is not None:
        try:
            derivado = (Decimal(campo_total['valor']) - Decimal(iva_val)).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
            if derivado > 0:
                subtotal_val = format(derivado, 'f')
                campo_subtotal = _campo(subtotal_val, 0.82, 'derivado_total_menos_iva')
                advertencias.append(
                    f'No se leyó la línea de subtotal; se derivó ${subtotal_val} COP a partir del total menos impuestos.'
                )
        except InvalidOperation:
            pass

    # 3.2 Si el OCR leyó Subtotal y Total (con diferencia > 0) pero omitió la línea de IVA,
    # intenta inferir la tarifa estándar (5% o 19%) con tolerancia de redondeo DIAN ($1,00).
    if subtotal_val is not None and campo_total['valor'] is not None and iva_val is None:
        try:
            sub_dec = Decimal(subtotal_val).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
            tot_dec = Decimal(campo_total['valor']).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
            diff_iva = (tot_dec - sub_dec).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
            if diff_iva > 0:
                for tasa_cand in (Decimal('19'), Decimal('5')):
                    esperado = (sub_dec * tasa_cand / Decimal('100')).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
                    if abs(diff_iva - esperado) <= Decimal('1.00'):
                        iva_val = format(diff_iva, 'f')
                        tarifa_iva = format(tasa_cand, 'f')
                        campo_iva = _campo(iva_val, 0.78, 'inferido_total_menos_subtotal')
                        advertencias.append(
                            f'IVA {tarifa_iva}% (${iva_val} COP) inferido a partir de Total − Subtotal; confirma en la tabla de impuestos.'
                        )
                        break
        except InvalidOperation:
            pass

    # 4. Impuestos y retenciones detallados.
    impuestos_detectados: list[dict] = []
    total_impuestos_pos = Decimal('0.00')
    total_retenciones = Decimal('0.00')

    config_impuestos = (
        ('IVA', (r'\biva\b', r'\biva\s+total\b', r'\bimpuesto\s+al\s+valor\s+agregado\b'), (r'rete\s*iva', r'\binc\b'), grupos_totales, 1),
        ('IMPOCONSUMO', (r'\bimpoconsumo\b', r'\bimpuesto\s+al\s+consumo\b', r'\binc\b'), (r'iva\s+inc',), grupos_totales, 1),
        ('RETEFUENTE', (r'\brete\s*fuente\b', r'\bretencion\s+en\s+la\s+fuente\b'), (), grupos_retenciones, -1),
        ('RETEICA', (r'\brete\s*ica\b', r'\bretencion\s+ica\b'), (), grupos_retenciones, -1),
        ('RETEIVA', (r'\brete\s*iva\b', r'\bretencion\s+iva\b'), (), grupos_retenciones, -1),
    )
    for tipo, ets, excs, grupos, signo in config_impuestos:
        if tipo == 'IVA':
            valor_imp = iva_val
            tarifa_imp = tarifa_iva
        else:
            res_imp = _buscar_importe_en_grupos(grupos, ets, excluir=excs)
            valor_imp = res_imp['valor']
            tarifa_imp = _extraer_tarifa_impuesto(secciones['totales'] + secciones['retenciones'], ets, tipo)
            if valor_imp is None and subtotal_val and tarifa_imp is not None:
                base_imp = Decimal(iva_val) if tipo == 'RETEIVA' and iva_val else Decimal(subtotal_val)
                valor_imp = format(
                    (base_imp * Decimal(tarifa_imp) / Decimal('100')).quantize(Decimal('1'), rounding=ROUND_CEILING).quantize(TWO_DEC),
                    'f',
                )
        # Ignora impuestos explícitamente en 0,00 (muy comunes en tablas DIAN).
        monto_dec = Decimal(valor_imp) if valor_imp is not None else None
        if monto_dec is not None and monto_dec > 0:
            if signo > 0:
                total_impuestos_pos += monto_dec
            else:
                total_retenciones += monto_dec
            entrada = {'tipo': tipo, 'valor': format(monto_dec, 'f')}
            if tarifa_imp is not None:
                entrada['tarifa'] = tarifa_imp
            impuestos_detectados.append(entrada)
        elif monto_dec is None and tarifa_imp is not None:
            impuestos_detectados.append({'tipo': tipo, 'tarifa': tarifa_imp})

    impuestos = _impuestos_para_formulario(impuestos_detectados, subtotal_val, iva_val)
    # Sincroniza la tarifa conciliada de vuelta en `impuestos_detectados` para mayor claridad.
    tarifas_por_tipo = {it['tipo']: it['tarifa'] for it in impuestos}
    for det in impuestos_detectados:
        if 'tarifa' not in det and det['tipo'] in tarifas_por_tipo:
            det['tarifa'] = tarifas_por_tipo[det['tipo']]
    for it in impuestos:
        if it.get('valor_declarado') and it.get('valor_calculado') and it['valor_declarado'] != it['valor_calculado']:
            diff_imp = Decimal(it['valor_declarado']) - Decimal(it['valor_calculado'])
            if abs(diff_imp) <= Decimal('1.00'):
                signo_txt = '+' if diff_imp > 0 else '-'
                advertencias.append(
                    f"Ajuste de redondeo DIAN en {it['tipo']} ({it['tarifa']}%): "
                    f"calculado ${it['valor_calculado']} → soporte ${it['valor_declarado']} ({signo_txt}${abs(diff_imp)})."
                )

    # 5. Conciliación matemática: subtotal + impuestos - retenciones == total_factura.
    total_leido = campo_total['valor']
    total_calculado = None
    cuadra = False
    if subtotal_val is not None:
        sub_dec = Decimal(subtotal_val)
        calc_dec = (sub_dec + total_impuestos_pos - total_retenciones).quantize(TWO_DEC, rounding=ROUND_HALF_UP)
        total_calculado = format(calc_dec, 'f')
        if total_leido is None:
            campo_total = _campo(total_calculado, 0.85, 'conciliacion_matematica')
            advertencias.append(
                f'No se leyó el total impreso; se calculó ${total_calculado} COP (subtotal + impuestos − retenciones).'
            )
            cuadra = True
        else:
            leido_dec = Decimal(total_leido)
            diferencia = abs(leido_dec - calc_dec)
            if diferencia <= Decimal('1.00'):
                cuadra = True
                campo_total['confianza'] = max(campo_total['confianza'], 0.99)
            else:
                cuadra = False
                requiere_revision_ocr = True
                advertencias.append(
                    f'Discrepancia OCR en el total: leído ${total_leido} COP vs calculado ${total_calculado} COP. '
                    'Se priorizó el valor conciliado; verifica antes de guardar.'
                )
                campo_total = _campo(total_calculado, 0.70, 'conciliacion_priorizada')

    # Advertencias útiles si faltó algún campo clave.
    for clave, nombre_legible in (
        ('numero_factura', 'No. de factura'),
        ('nit', 'NIT del proveedor'),
        ('proveedor', 'Razón social'),
        ('fecha', 'Fecha de emisión'),
        ('forma_pago', 'Forma de pago'),
        ('descripcion', 'Descripción'),
    ):
        obj = {
            'numero_factura': campo_factura,
            'nit': campo_nit,
            'proveedor': campo_proveedor,
            'fecha': campo_fecha,
            'forma_pago': campo_pago,
            'descripcion': campo_descripcion,
        }[clave]
        if not obj['valor']:
            advertencias.append(f'No se detectó {nombre_legible}; ingrésalo manualmente.')
            requiere_revision_ocr = True

    campos = {
        'numero_factura': campo_factura,
        'nit': campo_nit,
        'proveedor': campo_proveedor,
        'descripcion': campo_descripcion,
        'forma_pago': campo_pago,
        'fecha': campo_fecha,
        'subtotal': campo_subtotal,
        'iva': campo_iva,
        'total': campo_total,
    }

    return {
        # Campos planos (compatibles con frontend actual)
        'nit': campo_nit['valor'],
        'numero_factura': campo_factura['valor'],
        'proveedor': campo_proveedor['valor'],
        'descripcion': campo_descripcion['valor'],
        'forma_pago': campo_pago['valor'],
        'medio_pago': medio_pago,
        'fecha': campo_fecha['valor'],
        'fecha_display': fecha_display,
        'subtotal': campo_subtotal['valor'],
        'iva': campo_iva['valor'],
        'total': campo_total['valor'],
        'impuestos': impuestos,
        'impuestos_detectados': impuestos_detectados,
        'items': items,
        # Nuevos metadatos estructurados
        'campos': campos,
        'requiere_revision_ocr': requiere_revision_ocr,
        'advertencias': advertencias,
        'conciliacion': {
            'subtotal': subtotal_val,
            'impuestos': format(total_impuestos_pos, 'f'),
            'retenciones': format(total_retenciones, 'f'),
            'total_calculado': total_calculado,
            'total_leido': total_leido,
            'cuadra': cuadra,
        },
    }
