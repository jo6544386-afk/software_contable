import json
import mimetypes
import os
import secrets
from io import BytesIO
from zipfile import BadZipFile
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from datetime import datetime, date
from functools import wraps
from xml.etree.ElementTree import ParseError

from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.contrib import messages
from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.core.paginator import Paginator
from django.core.mail import send_mail
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from django.db.models import Q, Count, Max, Sum
from django.db import transaction
from django.db.models.functions import TruncMonth
from django.utils import timezone
from django.utils.cache import patch_cache_control
from django.contrib.auth.hashers import check_password, make_password
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.views.decorators.clickjacking import xframe_options_sameorigin
import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

from .models import (
    Usuario, CentroCosto, ConceptoGasto, PeriodoContable, Consumo, Soporte, FacturaImpuesto,
    SolicitudExcepcion, Notificacion, LogAuditoria, Configuracion, obtener_config,
    ESTADOS_PENDIENTES, ESTADOS_APROBADOS, normalizar_correo_utipec,
)
from .reglas_negocio import (
    validar_reglas_carga,
    obtener_o_crear_periodo,
    calcular_tasa_aprobacion,
    calcular_impuestos_legalizacion,
    asegurar_conceptos_gasto_estandar,
)
from .numeros import parse_decimal

EXTENSIONES_VALIDAS = {'.pdf', '.jpg', '.jpeg', '.png', '.webp', '.xml', '.xlsx', '.xls', '.csv'}
MAX_TAMANO = 10 * 1024 * 1024  # 10 MB (HU-001)
RUTA_POR_ROL = {'campo': 'panel_campo', 'asistente': 'panel_contabilidad', 'admin': 'panel_admin'}
RECUPERACION_SALT = 'utipec-password-recovery-v1'
RECUPERACION_MAX_AGE = 60 * 30


def get_usuario_sesion(request):
    uid = request.session.get('usuario_id')
    if not uid:
        return None
    return Usuario.objects.filter(id=uid, activo=True).first()


def _respuesta_sin_cache(response):
    """Evita que el navegador conserve pantallas privadas al usar Atrás."""
    patch_cache_control(response, private=True, no_cache=True, no_store=True, must_revalidate=True)
    response['Pragma'] = 'no-cache'
    response['Expires'] = '0'
    return response


def _password_valida(password, almacenada):
    if not almacenada:
        return False
    if almacenada.startswith(('pbkdf2_', 'argon2', 'bcrypt', 'scrypt')):
        return check_password(password, almacenada)
    return secrets.compare_digest(password, almacenada)


def rol_requerido(rol, roles_adicionales=()):
    """NUEVO: cada panel solo lo abre su rol (antes cualquier sesión podía entrar a /administracion/)."""
    def deco(fn):
        @wraps(fn)
        def wrapper(request, *args, **kwargs):
            usuario = get_usuario_sesion(request)
            if not usuario:
                return _respuesta_sin_cache(redirect('login'))
            roles_permitidos = {rol, *roles_adicionales}
            if rol == 'asistente':
                roles_permitidos.add('admin')
            if usuario.rol_menu not in roles_permitidos:
                messages.error(request, "No tiene permisos para acceder a esa sección.")
                return _respuesta_sin_cache(redirect(RUTA_POR_ROL[usuario.rol_menu]))
            request.usuario = usuario
            return _respuesta_sin_cache(fn(request, *args, **kwargs))
        return wrapper
    return deco


# ==================== LOGIN Y ROLES (HU-007) ====================
@never_cache
def login_view(request):
    if request.method == 'POST':
        correo = normalizar_correo_utipec(request.POST.get('correo'))
        password = request.POST.get('password') or ''
        usuario = Usuario.objects.filter(correo=correo).first()
        if not usuario:
            messages.error(request, "Credenciales inválidas.")
        elif not usuario.activo:
            messages.error(request, "Usuario INACTIVO. Contacte al Administrador.")
        elif not _password_valida(password, usuario.password_hash):
            messages.error(request, "Credenciales inválidas.")
        else:
            if not usuario.password_hash.startswith(('pbkdf2_', 'argon2', 'bcrypt', 'scrypt')):
                usuario.password_hash = make_password(password)
                usuario.save(update_fields=['password_hash'])
            request.session.flush()
            request.session['usuario_id'] = usuario.id
            return redirect(RUTA_POR_ROL[usuario.rol_menu])
    return render(request, 'contabilidad/login.html', {
        'usuarios_prueba': getattr(settings, 'USUARIOS_PRUEBA', []),
    })


@never_cache
def recuperar_contrasena(request):
    """Solicita un enlace de recuperación sin revelar si el correo existe."""
    if request.method == 'POST':
        correo = normalizar_correo_utipec(request.POST.get('correo'))
        usuario = Usuario.objects.filter(correo=correo, activo=True).first()
        if usuario:
            token = TimestampSigner(salt=RECUPERACION_SALT).sign(str(usuario.id))
            usuario.token_recuperacion = token
            usuario.save(update_fields=['token_recuperacion'])
            enlace = request.build_absolute_uri(reverse('restablecer_contrasena', args=[token]))
            send_mail(
                'Recupera tu contraseña de UTIPEC',
                f'Hola {usuario.nombre}, usa este enlace para crear una nueva contraseña: {enlace}\n\nEl enlace vence en 30 minutos.',
                getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@utipec.org'),
                [usuario.correo],
                fail_silently=False,
            )
        return render(request, 'contabilidad/recuperar_contrasena.html', {'enviado': True})
    return render(request, 'contabilidad/recuperar_contrasena.html')


@never_cache
def restablecer_contrasena(request, token):
    """Valida el enlace temporal y permite establecer una nueva contraseña."""
    signer = TimestampSigner(salt=RECUPERACION_SALT)
    try:
        usuario_id = signer.unsign(token, max_age=RECUPERACION_MAX_AGE)
        usuario = Usuario.objects.get(id=int(usuario_id), token_recuperacion=token, activo=True)
    except (BadSignature, SignatureExpired, ValueError, Usuario.DoesNotExist):
        return render(request, 'contabilidad/restablecer_contrasena.html', {'invalido': True})

    if request.method == 'POST':
        nueva = request.POST.get('password_nueva') or ''
        confirmacion = request.POST.get('password_confirmacion') or ''
        if len(nueva) < 8:
            return render(request, 'contabilidad/restablecer_contrasena.html', {'error': 'La contraseña debe tener al menos 8 caracteres.'})
        if nueva != confirmacion:
            return render(request, 'contabilidad/restablecer_contrasena.html', {'error': 'Las contraseñas no coinciden.'})
        usuario.password_hash = make_password(nueva)
        usuario.token_recuperacion = None
        usuario.save(update_fields=['password_hash', 'token_recuperacion'])
        messages.success(request, 'Contraseña actualizada. Ya puedes iniciar sesión.')
        return redirect('login')
    return render(request, 'contabilidad/restablecer_contrasena.html')


@require_POST
@never_cache
def logout_view(request):
    request.session.flush()
    return redirect('login')


# ==================== Funcionario (HU-001, 003, 005, 008, 010 + PERFIL) ====================
# ==================== FUNCIONARIO (HU-001, 003, 005, 008, 010 + PERFIL) ====================
@rol_requerido('campo')
def panel_campo(request):
    usuario = request.usuario
    asegurar_conceptos_gasto_estandar()
    requiere_excepcion = False
    datos_previos = {}

    if request.method == 'POST':
        accion = request.POST.get('accion_guardar')

        # Actualizar perfil personal
        if accion == 'actualizar_perfil':
            usuario.nombre_completo = request.POST.get('nombre_completo', usuario.nombre_completo)
            usuario.correo = normalizar_correo_utipec(
                request.POST.get('correo', usuario.correo)
            )
            usuario.telefono = request.POST.get('telefono', usuario.telefono)
            usuario.direccion = request.POST.get('direccion', usuario.direccion)
            usuario.lugar_trabajo = request.POST.get('lugar_trabajo', usuario.lugar_trabajo)
            usuario.cargo = (request.POST.get('cargo', usuario.cargo) or '').strip()
            usuario.area = (request.POST.get('area', usuario.area) or '').strip()
            usuario.punto_atencion = (request.POST.get('punto_atencion', usuario.punto_atencion) or '').strip()
            pass_antigua = request.POST.get('password_antigua', '')
            pass_nueva = request.POST.get('password_nueva', '')
            if pass_nueva:
                if _password_valida(pass_antigua, usuario.password_hash):
                    usuario.password_hash = make_password(pass_nueva)
                else:
                    messages.error(request, "La contraseña antigua no coincide.")
                    return redirect('panel_campo')
            usuario.save()
            messages.success(request, "Información personal actualizada correctamente.")
            return redirect('panel_campo')

        # Validar campos base
        fecha_raw = (request.POST.get('fecha_emision') or '').strip()
        try:
            fecha_emision = date.fromisoformat(fecha_raw)
        except ValueError:
            messages.error(request, "Debe ingresar una fecha de emisión válida.")
            datos_previos = request.POST
            consumos = Consumo.objects.filter(usuario=usuario).select_related('concepto', 'centro_costo').order_by('-id')
            return render(request, 'contabilidad/campo.html', {
                'usuario': usuario,
                'conceptos': ConceptoGasto.objects.filter(activo=True),
                'centros': CentroCosto.objects.filter(activo=True),
                'consumos': consumos,
                'total_registrados': consumos.count(),
                'total_pendientes': consumos.filter(estado__in=ESTADOS_PENDIENTES).count(),
                'total_aprobados': consumos.filter(estado__in=ESTADOS_APROBADOS).count(),
                'total_rechazados': consumos.filter(estado='RECHAZADO').count(),
                'notificaciones': Notificacion.objects.filter(usuario=usuario).order_by('-id')[:15],
                'notif_sin_leer': Notificacion.objects.filter(usuario=usuario, leida=False).count(),
                'historial': LogAuditoria.objects.filter(usuario=usuario).order_by('-id')[:30],
                'requiere_excepcion': False,
                'datos_previos': datos_previos,
            })

        fecha_legalizacion_raw = (request.POST.get('fecha_legalizacion') or '').strip()
        try:
            fecha_legalizacion = date.fromisoformat(fecha_legalizacion_raw)
        except ValueError:
            fecha_legalizacion = None

        numero_factura = (request.POST.get('numero_factura') or '').strip()
        nit_proveedor = (request.POST.get('nit_proveedor') or '').strip()
        nombre_proveedor = (request.POST.get('nombre_proveedor') or '').strip()
        descripcion = (request.POST.get('descripcion') or '').strip()
        forma_pago = (request.POST.get('forma_pago') or '').strip().lower()
        concepto_id = request.POST.get('concepto_id')
        centro_costo_id = request.POST.get('centro_costo_id')
        valor_total = (request.POST.get('valor_total') or '').strip()
        es_extemporaneo = request.POST.get('es_extemporaneo') == 'true'
        justificacion = request.POST.get('justificacion_extemporanea', '').strip()
        modo_envio = request.POST.get('modo_envio', 'legalizar')  # guardar | otro | legalizar
        confirmo = bool(request.POST.get('confirmo'))
        archivo = request.FILES.get('archivo')

        try:
            valor_decimal = parse_decimal(valor_total)
            valor_valido = valor_decimal > 0
        except (InvalidOperation, TypeError):
            valor_decimal = None
            valor_valido = False

        try:
            filas_impuesto, resumen_impuestos = calcular_impuestos_legalizacion(
                valor_decimal or 0, request.POST.get('impuestos_json', '[]'),
                request.POST.get('total_factura_detectado'),
            )
        except ValueError as exc:
            filas_impuesto, resumen_impuestos = [], None
            messages.error(request, str(exc))

        # Subsanar consumo rechazado (HU-005)
        if accion == 'subsanar':
            consumo = get_object_or_404(
                Consumo, id=request.POST.get('consumo_id'), usuario=usuario, estado='RECHAZADO'
            )
            if not all([numero_factura, nit_proveedor, nombre_proveedor, descripcion, forma_pago]):
                messages.error(request, "Completa todos los datos obligatorios de la factura.")
                return redirect('panel_campo')
            if forma_pago not in {'tarjeta', 'efectivo'}:
                messages.error(request, "Selecciona una forma de pago válida.")
                return redirect('panel_campo')
            if not valor_valido:
                messages.error(request, "El valor total debe ser un número mayor que cero.")
                return redirect('panel_campo')
            if concepto_id and not ConceptoGasto.objects.filter(id=concepto_id, activo=True).exists():
                messages.error(request, 'Cuenta de gasto invalida.')
                return redirect('panel_campo')
            if centro_costo_id and not CentroCosto.objects.filter(id=centro_costo_id, activo=True).exists():
                messages.error(request, 'Centro de costo invalido.')
                return redirect('panel_campo')
            if archivo:
                ext = os.path.splitext(archivo.name)[1].lower()
                if ext not in EXTENSIONES_VALIDAS or archivo.size > MAX_TAMANO or archivo.size == 0:
                    messages.error(request, "Nuevo soporte inválido: solo PDF, JPG, PNG o XML de máximo 10 MB.")
                    return redirect('panel_campo')
            consumo.fecha_emision = fecha_emision
            consumo.numero_factura = numero_factura
            consumo.nit_proveedor = nit_proveedor
            consumo.nombre_proveedor = nombre_proveedor
            consumo.descripcion = descripcion
            consumo.forma_pago = forma_pago
            if concepto_id:
                consumo.concepto_id = concepto_id
            if centro_costo_id:
                consumo.centro_costo_id = centro_costo_id
            consumo.valor_total = valor_decimal
            consumo.estado = 'PENDIENTE'
            consumo.reenviado_subsanado = True
            consumo.save()
            if archivo:
                ext = os.path.splitext(archivo.name)[1].lower()
                if ext not in EXTENSIONES_VALIDAS or archivo.size > MAX_TAMANO or archivo.size == 0:
                    messages.error(request, "Nuevo soporte inválido: solo PDF, JPG, PNG o XML de máximo 10 MB.")
                    return redirect('panel_campo')
                Soporte.objects.filter(consumo=consumo, estado_archivo='ACTIVO').update(
                    estado_archivo='REEMPLAZADO'
                )
                guardar_soporte_fisico(consumo, archivo)
            LogAuditoria.objects.create(
                usuario=usuario, tabla_afectada='consumos', registro_id=consumo.id,
                accion='Consumo subsanado', detalle=f"Factura {consumo.numero_factura} reenviada a Contabilidad"
            )
            messages.success(request, f"Consumo #{consumo.id} subsanado y reenviado a Contabilidad (HU-005).")
            return redirect('panel_campo')

        # Validación de campos obligatorios en registro nuevo
        if not all([numero_factura, nit_proveedor, nombre_proveedor, descripcion, forma_pago, valor_total]) or fecha_legalizacion is None:
            messages.error(request, "Completa todos los campos obligatorios del consumo.")
            datos_previos = request.POST
        elif forma_pago not in {'tarjeta', 'efectivo'}:
            messages.error(request, "Selecciona una forma de pago válida.")
            datos_previos = request.POST
        elif not valor_valido:
            messages.error(request, "El valor total debe ser un número mayor que cero.")
            datos_previos = request.POST
        elif resumen_impuestos is None:
            datos_previos = request.POST
        elif modo_envio != 'guardar' and not confirmo:
            messages.error(request, "Confirma que la información enviada es veraz.")
            datos_previos = request.POST
        elif not archivo:
            messages.error(request, "Debe adjuntar o capturar un soporte digital.")
            datos_previos = request.POST
        else:
            ext = os.path.splitext(archivo.name)[1].lower()
            if ext not in EXTENSIONES_VALIDAS or archivo.size > MAX_TAMANO or archivo.size == 0:
                messages.error(request, "Archivo inválido: PDF, JPG, PNG, WEBP, Excel/CSV o XML de máximo 10 MB.")
                datos_previos = request.POST
            else:
                validacion = validar_reglas_carga(fecha_emision)
                estado_inicial = 'PENDIENTE'
                marca_extemp = False
                puede_crear = validacion['valido']

                if not validacion['valido']:
                    if validacion['requiere_excepcion'] and es_extemporaneo and justificacion:
                        estado_inicial = 'EXTEMPORANEO_PENDIENTE'
                        marca_extemp = True
                        puede_crear = True
                    else:
                        messages.warning(request, validacion['mensaje'])
                        requiere_excepcion = validacion['requiere_excepcion']
                        datos_previos = request.POST

                if puede_crear:
                    periodo = obtener_o_crear_periodo(fecha_emision)
                    with transaction.atomic():
                        consumo = Consumo.objects.create(
                            usuario=usuario, periodo=periodo, concepto_id=concepto_id or None,
                            centro_costo_id=centro_costo_id or None, fecha_emision=fecha_emision,
                            numero_factura=numero_factura, nit_proveedor=nit_proveedor,
                            nombre_proveedor=nombre_proveedor, descripcion=descripcion, forma_pago=forma_pago,
                            valor_total=resumen_impuestos['total_factura'],
                            estado=estado_inicial, es_extemporaneo=marca_extemp
                        )
                        FacturaImpuesto.objects.bulk_create([
                            FacturaImpuesto(consumo=consumo, **fila) for fila in filas_impuesto
                        ])
                    guardar_soporte_fisico(consumo, archivo)
                    if marca_extemp:
                        SolicitudExcepcion.objects.create(
                            consumo=consumo, usuario_solicitante=usuario,
                            justificacion=justificacion, estado='PENDIENTE'
                        )
                    accion_log = 'Consumo guardado' if modo_envio == 'guardar' else 'Consumo registrado'
                    LogAuditoria.objects.create(
                        usuario=usuario, tabla_afectada='consumos', registro_id=consumo.id,
                        accion=accion_log,
                        detalle=(
                            f"Factura {numero_factura} · {nombre_proveedor} · ${valor_total} · "
                            f"Subtotal: ${resumen_impuestos['subtotal']} · Total factura: ${resumen_impuestos['total_factura']} · "
                            f"Neto a pagar: ${resumen_impuestos['neto']}"
                        )
                    )
                    if modo_envio == 'guardar':
                        messages.success(request, f"Consumo guardado. ID_Consumo asignado: #{consumo.id}")
                    else:
                        messages.success(request, f"Legalización enviada. ID_Consumo asignado: #{consumo.id}")
                    return redirect('panel_campo')

    consumos = (Consumo.objects.filter(usuario=usuario)
                .select_related('concepto', 'centro_costo').order_by('-id'))
    notificaciones = Notificacion.objects.filter(usuario=usuario).order_by('-id')[:15]
    return render(request, 'contabilidad/campo.html', {
        'usuario': usuario,
        'conceptos': ConceptoGasto.objects.filter(activo=True),
        'centros': CentroCosto.objects.filter(activo=True),
        'consumos': consumos,
        'total_registrados': consumos.count(),
        'total_pendientes': consumos.filter(estado__in=ESTADOS_PENDIENTES).count(),
        'total_aprobados': consumos.filter(estado__in=ESTADOS_APROBADOS).count(),
        'total_rechazados': consumos.filter(estado='RECHAZADO').count(),
        'notificaciones': notificaciones,
        'notif_sin_leer': Notificacion.objects.filter(usuario=usuario, leida=False).count(),
        'historial': LogAuditoria.objects.filter(usuario=usuario).order_by('-id')[:30],
        'requiere_excepcion': requiere_excepcion,
        'datos_previos': datos_previos
    })


@rol_requerido('campo')
def mis_consumos(request):
    """Página independiente con los consumos del funcionario autenticado."""
    usuario = request.usuario
    consumos = (Consumo.objects.filter(usuario=usuario)
                .select_related('concepto', 'centro_costo')
                .order_by('-id'))
    return render(request, 'contabilidad/mis_consumos.html', {
        'usuario': usuario,
        'consumos': consumos,
        'total_registrados': consumos.count(),
        'total_pendientes': consumos.filter(estado__in=ESTADOS_PENDIENTES).count(),
        'total_aprobados': consumos.filter(estado__in=ESTADOS_APROBADOS).count(),
        'total_rechazados': consumos.filter(estado='RECHAZADO').count(),
        'notif_sin_leer': Notificacion.objects.filter(usuario=usuario, leida=False).count(),
    })


@rol_requerido('campo')
def notificaciones(request):
    usuario = request.usuario
    return render(request, 'contabilidad/notificaciones.html', {
        'usuario': usuario,
        'notificaciones': Notificacion.objects.filter(usuario=usuario).order_by('-fecha_creacion', '-id'),
        'notif_sin_leer': Notificacion.objects.filter(usuario=usuario, leida=False).count(),
    })


@rol_requerido('campo')
def historial(request):
    usuario = request.usuario
    hoy = timezone.localdate()
    grupos = []
    for registro in LogAuditoria.objects.filter(usuario=usuario).order_by('-fecha_hora', '-id')[:100]:
        fecha = timezone.localtime(registro.fecha_hora).date() if timezone.is_aware(registro.fecha_hora) else registro.fecha_hora.date()
        if fecha == hoy:
            etiqueta = 'Hoy'
        elif fecha == hoy - timedelta(days=1):
            etiqueta = 'Ayer'
        else:
            meses = ('Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic')
            etiqueta = f'{fecha.day} {meses[fecha.month - 1]} {fecha.year}'
        if not grupos or grupos[-1]['etiqueta'] != etiqueta:
            grupos.append({'etiqueta': etiqueta, 'registros': []})
        grupos[-1]['registros'].append(registro)
    return render(request, 'contabilidad/historial.html', {
        'usuario': usuario,
        'grupos_historial': grupos,
        'notif_sin_leer': Notificacion.objects.filter(usuario=usuario, leida=False).count(),
    })


@rol_requerido('campo', roles_adicionales=('asistente', 'admin'))
def perfil(request):
    """Consulta y actualización del perfil personal de cualquier rol interno."""
    usuario = request.usuario
    if request.method == 'POST':
        nombre = request.POST.get('nombre_completo', '').strip()
        identificacion = request.POST.get('identificacion', '').strip()
        correo = normalizar_correo_utipec(request.POST.get('correo'))
        nueva = request.POST.get('password_nueva', '')
        antigua = request.POST.get('password_antigua', '')

        if not nombre or not identificacion or not correo:
            messages.error(request, 'Ingresa un nombre, identificación y correo válidos.')
            return redirect('perfil')
        if Usuario.objects.filter(identificacion=identificacion).exclude(id=usuario.id).exists():
            messages.error(request, 'Esa identificación ya está asociada a otro usuario.')
            return redirect('perfil')
        if Usuario.objects.filter(correo=correo).exclude(id=usuario.id).exists():
            messages.error(request, 'Ese correo ya está asociado a otro usuario.')
            return redirect('perfil')
        if nueva and not _password_valida(antigua, usuario.password_hash):
            messages.error(request, 'La contraseña antigua no coincide.')
            return redirect('perfil')

        usuario.nombre_completo = nombre
        usuario.identificacion = identificacion
        usuario.correo = correo
        usuario.telefono = request.POST.get('telefono', '').strip()
        usuario.direccion = request.POST.get('direccion', '').strip()
        usuario.lugar_trabajo = request.POST.get('lugar_trabajo', '').strip()
        usuario.cargo = request.POST.get('cargo', '').strip()
        usuario.area = request.POST.get('area', '').strip()
        usuario.punto_atencion = request.POST.get('punto_atencion', '').strip()
        if nueva:
            usuario.password_hash = make_password(nueva)
        usuario.save()
        messages.success(request, 'Perfil actualizado correctamente.')
        return redirect('perfil')

    return render(request, 'contabilidad/perfil.html', {
        'usuario': usuario,
        'notif_sin_leer': Notificacion.objects.filter(usuario=usuario, leida=False).count(),
    })


@rol_requerido('campo')
def marcar_notificaciones_leidas(request):
    """NUEVO: la llama campo_actions.js al abrir la sección Notificaciones."""
    if request.method == 'POST':
        Notificacion.objects.filter(usuario=request.usuario, leida=False).update(leida=True)
    return HttpResponse(status=204)


@require_POST
@rol_requerido('campo')
def extraer_datos_documento(request):
    """API JSON para autocompletar una legalizaciÃ³n desde un documento."""
    archivo = request.FILES.get('archivo')
    if not archivo:
        return JsonResponse({'ok': False, 'error': 'Adjunta un archivo para analizar.'}, status=400)
    try:
        from .extractor_documental import ExtractorError, extraer_documento

        datos = extraer_documento(archivo)
        return JsonResponse({'ok': True, 'datos': datos})
    except ExtractorError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=exc.status)
    except Exception:
        return JsonResponse(
            {'ok': False, 'error': 'No fue posible analizar el documento. Puedes continuar ingresando los datos manualmente.'},
            status=500,
        )


def guardar_soporte_fisico(consumo, archivo):
    fs = FileSystemStorage(location=os.path.join(settings.MEDIA_ROOT, 'soportes'))
    nombre_guardado = fs.save(f"consumo_{consumo.id}_{archivo.name}", archivo)
    Soporte.objects.create(
        consumo=consumo, nombre_archivo=archivo.name,
        extension=os.path.splitext(archivo.name)[1].lower().replace('.', ''),
        ruta_archivo='soportes/' + nombre_guardado,  # con "/" para que funcione igual en Windows y Linux
        tamano_bytes=archivo.size, estado_archivo='ACTIVO'
    )


@rol_requerido('asistente')
@xframe_options_sameorigin
def ver_soporte_inline(request, soporte_id):
    """Sirve un soporte activo inline y permite embeberlo solo desde este origen."""
    soporte = get_object_or_404(Soporte, id=soporte_id, estado_archivo='ACTIVO')
    storage = FileSystemStorage(location=settings.MEDIA_ROOT)
    try:
        archivo = storage.open(soporte.ruta_archivo, 'rb')
    except (FileNotFoundError, OSError):
        raise Http404('El archivo de soporte no está disponible.')
    content_type = mimetypes.guess_type(soporte.nombre_archivo)[0] or 'application/octet-stream'
    return FileResponse(
        archivo,
        as_attachment=False,
        filename=os.path.basename(soporte.nombre_archivo),
        content_type=content_type,
    )


# ==================== ASISTENTE CONTABLE Y HELISA (HU-002, 014) ====================
@rol_requerido('asistente')
def panel_contabilidad(request):
    usuario = request.usuario
    asegurar_conceptos_gasto_estandar()
    if getattr(request.resolver_match, 'url_name', '') == 'vista_exportar_helisa':
        return redirect(f"{reverse('panel_contabilidad')}?seccion=exportar")
    if getattr(request.resolver_match, 'url_name', '') == 'usuarios_campo_asistente':
        return redirect(f"{reverse('panel_contabilidad')}?seccion=usuarios")
    seccion_inicial = {
        'exportar': 'sec-exportar',
        'usuarios': 'sec-usuarios-campo',
        'vista_exportar_helisa': 'sec-exportar',
        'usuarios_campo_asistente': 'sec-usuarios-campo',
    }.get(getattr(request.resolver_match, 'url_name', ''), 'sec-bandeja')
    seccion_inicial = {
        'exportar': 'sec-exportar',
        'usuarios': 'sec-usuarios-campo',
    }.get(request.GET.get('seccion'), seccion_inicial)

    if request.method == 'POST':
        consumo = get_object_or_404(Consumo, id=request.POST.get('consumo_id'))
        accion = (request.POST.get('accion') or '').strip().upper()  # APROBAR | RECHAZAR | EDITAR

        if accion not in {'APROBAR', 'RECHAZAR', 'EDITAR'}:
            messages.error(request, "Acción de revisión no válida.")
            return redirect('panel_contabilidad')

        numero_factura = (request.POST.get('numero_factura') or '').strip()
        nit_proveedor = (request.POST.get('nit_proveedor') or '').strip()
        nombre_proveedor = (request.POST.get('nombre_proveedor') or '').strip()
        valor_raw = (request.POST.get('valor_total') or '').strip()
        concepto_id = (request.POST.get('concepto_id') or '').strip()
        centro_costo_id = (request.POST.get('centro_costo_id') or '').strip()

        if concepto_id and not ConceptoGasto.objects.filter(id=concepto_id, activo=True).exists():
            messages.error(request, "Selecciona una cuenta de gasto válida.")
            return redirect('panel_contabilidad')
        if centro_costo_id and not CentroCosto.objects.filter(id=centro_costo_id, activo=True).exists():
            messages.error(request, "Selecciona un centro de costo válido.")
            return redirect('panel_contabilidad')

        if accion in {'APROBAR', 'EDITAR'} and not (concepto_id or consumo.concepto_id):
            messages.error(request, "Asigna una cuenta de gasto antes de aprobar o guardar el consumo.")
            return redirect('panel_contabilidad')
        if accion in {'APROBAR', 'EDITAR'} and not (centro_costo_id or consumo.centro_costo_id):
            messages.error(request, "Asigna un centro de costo antes de aprobar o guardar el consumo.")
            return redirect('panel_contabilidad')

        if numero_factura:
            consumo.numero_factura = numero_factura
        if nit_proveedor:
            consumo.nit_proveedor = nit_proveedor
        if nombre_proveedor:
            consumo.nombre_proveedor = nombre_proveedor
        if concepto_id:
            consumo.concepto_id = concepto_id
        if centro_costo_id:
            consumo.centro_costo_id = centro_costo_id

        if valor_raw:
            try:
                consumo.valor_total = parse_decimal(valor_raw)
            except InvalidOperation:
                messages.error(request, "El valor total no es un número decimal válido.")
                return redirect('panel_contabilidad')
        elif accion == 'EDITAR':
            messages.error(request, "Debe ingresar un valor total válido para editar el consumo.")
            return redirect('panel_contabilidad')

        if accion == 'APROBAR':
            consumo.estado = 'APROBADO_EXTEMPORANEO' if consumo.es_extemporaneo else 'APROBADO'
            consumo.motivo_rechazo = None
            consumo.aprobador = usuario
            consumo.fecha_aprobacion = timezone.now()
            Notificacion.objects.create(
                usuario=consumo.usuario, consumo=consumo, tipo='CAMBIO_ESTADO',
                titulo=f"Consumo #{consumo.id} APROBADO",
                mensaje=f"Su soporte por ${consumo.valor_total} fue aprobado para Helisa."
            )
        elif accion == 'RECHAZAR':
            motivo = (request.POST.get('motivo_rechazo') or '').strip()
            if not motivo:
                messages.error(request, "Debe ingresar un motivo de rechazo obligatorio (HU-002).")
                return redirect('panel_contabilidad')
            consumo.estado = 'RECHAZADO'
            consumo.motivo_rechazo = motivo
            consumo.aprobador = usuario
            consumo.fecha_aprobacion = timezone.now()
            Notificacion.objects.create(
                usuario=consumo.usuario, consumo=consumo, tipo='CAMBIO_ESTADO',
                titulo=f"Consumo #{consumo.id} RECHAZADO",
                mensaje=f"Motivo: {motivo}"
            )
        elif accion == 'EDITAR':
            Notificacion.objects.create(
                usuario=consumo.usuario, consumo=consumo, tipo='CAMBIO_ESTADO',
                titulo=f"Consumo #{consumo.id} ACTUALIZADO",
                mensaje="Contabilidad actualizó los datos del soporte."
            )

        consumo.save()
        LogAuditoria.objects.create(
            usuario=usuario, tabla_afectada='consumos', registro_id=consumo.id,
            accion=f"CONTABLE_{accion}", detalle=f"Consumo #{consumo.id} -> {consumo.estado}"
        )
        messages.success(request, f"Consumo #{consumo.id} actualizado ({consumo.estado}).")
        return redirect('panel_contabilidad')

    # Filtros de bandeja (Figma Asistente)
    consumos = (Consumo.objects.select_related('usuario', 'concepto', 'centro_costo')
                .prefetch_related('soportes').order_by('-id'))
    estado_filtro = request.GET.get('estado', '')
    usuario_filtro = request.GET.get('usuario', '')
    concepto_filtro = request.GET.get('concepto', '')
    fecha_inicio = request.GET.get('fecha_inicio', '')
    fecha_fin = request.GET.get('fecha_fin', '')
    busqueda = request.GET.get('q', '').strip()

    if estado_filtro:
        consumos = consumos.filter(estado=estado_filtro)
    if usuario_filtro:
        consumos = consumos.filter(usuario_id=usuario_filtro)
    if concepto_filtro:
        consumos = consumos.filter(concepto_id=concepto_filtro)
    if fecha_inicio:
        consumos = consumos.filter(fecha_emision__gte=fecha_inicio)
    if fecha_fin:
        consumos = consumos.filter(fecha_emision__lte=fecha_fin)
    if busqueda:
        consumos = consumos.filter(
            Q(numero_factura__icontains=busqueda) |
            Q(nit_proveedor__icontains=busqueda) |
            Q(nombre_proveedor__icontains=busqueda)
        )

    params = request.GET.copy()          # NUEVO: paginación que conserva los filtros
    params.pop('page', None)
    params.pop('seccion', None)
    page_obj = Paginator(consumos, 8).get_page(request.GET.get('page'))
    for consumo in page_obj:
        consumo.soportes_json = json.dumps([
            {'url': soporte.url, 'nombre': soporte.nombre_archivo}
            for soporte in consumo.soportes.all()
            if soporte.estado_archivo == 'ACTIVO'
        ], ensure_ascii=False)

    resumen_estados = {
        'pendientes': consumos.filter(estado__in=ESTADOS_PENDIENTES).count(),
        'aprobados': consumos.filter(estado__in=ESTADOS_APROBADOS).count(),
        'rechazados': consumos.filter(estado='RECHAZADO').count(),
    }

    soportes_purgables = Soporte.objects.filter(consumo__exportado_helisa=True, estado_archivo='ACTIVO')
    mb_purgables = round(sum(s.tamano_bytes for s in soportes_purgables) / (1024 * 1024), 2)
    usuarios_campo = list(Usuario.objects.filter(rol='campo').annotate(
        pendientes=Count('consumos', filter=Q(consumos__estado__in=ESTADOS_PENDIENTES)),
        ultimo_consumo=Max('consumos__fecha_carga')))
    cargas_por_usuario = {u.id: [] for u in usuarios_campo}
    if cargas_por_usuario:
        historial_cargas = (Consumo.objects.filter(usuario_id__in=cargas_por_usuario)
                            .select_related('concepto', 'centro_costo')
                            .order_by('-fecha_emision', '-id'))
        for carga in historial_cargas:
            cargas_por_usuario[carga.usuario_id].append(carga)
    for usuario_campo in usuarios_campo:
        usuario_campo.historial_cargas = cargas_por_usuario[usuario_campo.id]

    return render(request, 'contabilidad/contabilidad.html', {
        'usuario': usuario,
        'seccion_inicial': seccion_inicial,
        'consumos': page_obj,
        'qs': params.urlencode(),
        'aprobados_helisa': (Consumo.objects.filter(
                             estado__in=ESTADOS_APROBADOS,
                             concepto__isnull=False, centro_costo__isnull=False)
                             .select_related('usuario', 'concepto', 'centro_costo')
                             .order_by('-fecha_emision', '-id')),
        'usuarios_campo': usuarios_campo,
        'total_usuarios_campo': len(usuarios_campo),
        'usuarios_activos': sum(1 for u in usuarios_campo if u.activo),
        'usuarios_inactivos': sum(1 for u in usuarios_campo if not u.activo),
        'conceptos': ConceptoGasto.objects.filter(activo=True),
        'centros': CentroCosto.objects.filter(activo=True),
        'resumen_estados': resumen_estados,
        'usuario_filtro': usuario_filtro,
        'estado_filtro': estado_filtro,
        'concepto_filtro': concepto_filtro,
        'fecha_inicio': fecha_inicio,
        'fecha_fin': fecha_fin,
        'busqueda': busqueda,
        'cant_purgables': soportes_purgables.count(),
        'mb_purgables': mb_purgables
    })


@rol_requerido('asistente')
def exportar_helisa(request):
    usuario = request.usuario
    aprobados = (
        Consumo.objects.filter(
            estado__in=ESTADOS_APROBADOS,
            concepto__isnull=False, centro_costo__isnull=False)
        .select_related('concepto', 'centro_costo')
        .order_by('-fecha_emision', '-id')
    )
    if request.method == 'POST':
        ids = [int(i) for i in request.POST.getlist('ids') if str(i).isdigit()]
        if not ids:
            messages.warning(request, "Selecciona al menos un consumo aprobado para exportar.")
            return redirect(f"{reverse('panel_contabilidad')}?seccion=exportar")
        aprobados = aprobados.filter(id__in=ids)

    lista_aprobados = list(aprobados)
    if not lista_aprobados:
        messages.warning(request, "No hay consumos aprobados para exportar a Helisa.")
        return redirect(f"{reverse('panel_contabilidad')}?seccion=exportar")

    ruta_plantilla = os.path.join(
        settings.BASE_DIR, 'contabilidad', 'plantillas_excel', 'plantilla_helisa.xlsx'
    )
    encabezados = [
        'Tipo registro', 'Fecha', 'Número documento', 'NIT', 'Beneficiario',
        'Cuenta Helisa', 'Centro de costo', 'Concepto', 'Valor', 'ID consumo',
    ]
    try:
        wb = openpyxl.load_workbook(ruta_plantilla)
        if 'Carga_Helisa' in wb.sheetnames:
            ws = wb['Carga_Helisa']
        else:
            ws = wb.create_sheet('Carga_Helisa')
            ws.append(encabezados)
    except (OSError, EOFError, BadZipFile, InvalidFileException, ParseError, ValueError, KeyError):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = 'Carga_Helisa'
        ws.append(encabezados)

    fila = 2  # Ajusta si tu plantilla tiene título/logo antes de los datos
    for c in lista_aprobados:
        valor = c.valor_total or Decimal('0.00')
        ws.cell(row=fila, column=1, value='LEG')
        ws.cell(row=fila, column=2, value=c.fecha_emision.strftime('%Y-%m-%d') if c.fecha_emision else '')
        ws.cell(row=fila, column=3, value=(c.numero_factura or '').strip())
        ws.cell(row=fila, column=4, value=(c.nit_proveedor or '').strip())
        ws.cell(row=fila, column=5, value=(c.nombre_proveedor or '').strip())
        ws.cell(row=fila, column=6, value=getattr(c.concepto, 'cuenta_helisa', '') or '')
        ws.cell(row=fila, column=7, value=getattr(c.centro_costo, 'codigo', '') or '')
        ws.cell(row=fila, column=8, value=getattr(c.concepto, 'nombre', '') or '')
        ws.cell(row=fila, column=9, value=valor)
        ws.cell(row=fila, column=10, value=c.id)
        fila += 1

    ahora = timezone.now()
    nombre_archivo = f"legalizaciones_helisa_{ahora.strftime('%Y%m%d_%H%M')}.xlsx"
    salida = BytesIO()
    wb.save(salida)
    response = HttpResponse(
        salida.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{nombre_archivo}"'
    Consumo.objects.filter(id__in=[c.id for c in lista_aprobados]).update(
        exportado_helisa=True,
        fecha_exportacion_helisa=ahora,
    )
    LogAuditoria.objects.create(
        usuario=usuario,
        tabla_afectada='consumos',
        accion='EXPORTACION_HELISA',
        detalle=f"Exportados {len(lista_aprobados)} consumos con formato Helisa.",
    )
    return response


@rol_requerido('asistente')
def depurar_soportes_helisa(request):
    if request.method != 'POST':      # NUEVO: la purga solo se dispara con el modal de confirmación
        return redirect('panel_contabilidad')
    usuario = request.usuario
    soportes = Soporte.objects.filter(consumo__exportado_helisa=True, estado_archivo='ACTIVO')
    total_bytes = 0
    cantidad = soportes.count()

    for s in soportes:
        ruta_completa = os.path.join(settings.MEDIA_ROOT, s.ruta_archivo)
        if os.path.exists(ruta_completa):
            os.remove(ruta_completa)
        total_bytes += s.tamano_bytes
        s.estado_archivo = 'DEPURADO'
        s.fecha_depuracion = datetime.now()
        s.save()

    mb = round(total_bytes / (1024 * 1024), 2)
    LogAuditoria.objects.create(
        usuario=usuario, tabla_afectada='soportes',
        accion='DEPURACION_SOPORTES', detalle=f"Eliminados {cantidad} archivos ya cargados en Helisa.",
        megabytes_liberados=mb
    )
    messages.success(request, f"Depuración exitosa (HU-014): {cantidad} archivos eliminados, {mb} MB liberados.")
    return redirect('panel_contabilidad')


# ==================== ADMINISTRADOR (HU-003, 004, 006, 007) ====================
@rol_requerido('admin')
def panel_admin(request):
    usuario = request.usuario
    seccion_inicial = {
        'excepciones': 'sec-tiempos',
        'usuarios': 'sec-crear-usuario',
        'periodos': 'sec-tiempos',
        'reportes': 'sec-reportes',
        'auditoria': 'sec-auditoria',
    }.get(request.GET.get('seccion'), 'sec-dashboard')

    if request.method == 'POST':
        tipo_form = request.POST.get('tipo_form')
        if tipo_form == 'resolver_excepcion':
            exc = get_object_or_404(SolicitudExcepcion, id=request.POST.get('excepcion_id'))
            decision = request.POST.get('decision')   # APROBADA | RECHAZADA
            obs = request.POST.get('observacion_admin', '')
            exc.estado = decision
            exc.administrador = usuario
            exc.observacion_admin = obs
            exc.fecha_resolucion = datetime.now()
            exc.save()

            if decision == 'APROBADA':
                exc.consumo.estado = 'APROBADO_EXTEMPORANEO'
                msg = f"Su solicitud extemporánea #{exc.consumo.id} fue APROBADA."
            else:
                exc.consumo.estado = 'RECHAZADO'
                exc.consumo.motivo_rechazo = f"Excepción denegada: {obs}"
                msg = f"Su solicitud extemporánea #{exc.consumo.id} fue DENEGADA: {obs}"
            exc.consumo.save()

            Notificacion.objects.create(
                usuario=exc.usuario_solicitante, consumo=exc.consumo, tipo='EXCEPCION',
                titulo=f"Excepción Consumo #{exc.consumo.id}", mensaje=msg
            )
            LogAuditoria.objects.create(
                usuario=usuario, tabla_afectada='solicitudes_excepcion', registro_id=exc.id,
                accion=f"EXCEPCION_{decision}", detalle=msg
            )
            messages.success(request, f"Excepción marcada como {decision}.")

        elif tipo_form == 'crear_usuario':
            cedula = request.POST.get('identificacion')
            nombres = request.POST.get('nombres', '').strip()
            apellidos = request.POST.get('apellidos', '').strip()
            nombre_completo = f"{nombres} {apellidos}".strip() or request.POST.get('nombre_completo', '')
            clave_temp = request.POST.get('password_temporal') or cedula

            Usuario.objects.create(
                nombre_completo=nombre_completo,
                identificacion=cedula,
                telefono=request.POST.get('telefono', ''),
                correo=normalizar_correo_utipec(request.POST.get('correo')),
                password_hash=clave_temp,
                rol=request.POST.get('rol'),
                cargo=request.POST.get('cargo', '').strip(),
                area=request.POST.get('area', '').strip(),
                punto_atencion=request.POST.get('punto_atencion', '').strip(),
                activo=True
            )
            LogAuditoria.objects.create(
                usuario=usuario, tabla_afectada='usuarios',
                accion='CREACION_USUARIO', detalle=f"Usuario {nombre_completo} creado ({request.POST.get('rol')})"
            )
            messages.success(request, f"Usuario {nombre_completo} creado. Contraseña temporal: {clave_temp}")

        elif tipo_form == 'toggle_usuario':
            u_target = get_object_or_404(Usuario, id=request.POST.get('target_id'))
            u_target.activo = not u_target.activo
            u_target.save()
            LogAuditoria.objects.create(
                usuario=usuario, tabla_afectada='usuarios', registro_id=u_target.id,
                accion='CAMBIO_ESTADO_USUARIO', detalle=f"{u_target.nombre_completo} -> {'ACTIVO' if u_target.activo else 'INACTIVO'}"
            )
            messages.success(request, f"Estado de {u_target.nombre_completo} actualizado.")

        elif tipo_form == 'periodo_cierre':
            p = get_object_or_404(PeriodoContable, id=request.POST.get('periodo_id'))
            p.estado = request.POST.get('estado_periodo')
            p.save()
            LogAuditoria.objects.create(
                usuario=usuario, tabla_afectada='periodos_contables', registro_id=p.id,
                accion='CAMBIO_PERIODO', detalle=f"Periodo {p.anio}-{p.mes} cambiado a {p.estado}"
            )
            messages.success(request, f"Periodo {p.anio}-{p.mes} actualizado a {p.estado}.")

        elif tipo_form == 'config_tiempos':   # NUEVO: "Apertura oportuna" del Figma
            dias = request.POST.get('dias_apertura', '5')
            Configuracion.objects.update_or_create(clave='dias_apertura', defaults={'valor': dias})
            LogAuditoria.objects.create(
                usuario=usuario, tabla_afectada='configuracion',
                accion='CONFIG_TIEMPOS', detalle=f"Apertura oportuna: {dias} días"
            )
            messages.success(request, f"Apertura oportuna actualizada a {dias} días.")

        return redirect('panel_admin')

    # Filtros Panel de Reportes (Figma Admin)
    fecha_desde = request.GET.get('fecha_desde', '')
    fecha_hasta = request.GET.get('fecha_hasta', '')
    tipo_reporte = request.GET.get('tipo_reporte', 'todos')

    consumos_qs = Consumo.objects.all()
    if fecha_desde:
        consumos_qs = consumos_qs.filter(fecha_emision__gte=fecha_desde)
    if fecha_hasta:
        consumos_qs = consumos_qs.filter(fecha_emision__lte=fecha_hasta)
    if tipo_reporte == 'extemporaneo':
        consumos_qs = consumos_qs.filter(es_extemporaneo=True)
    elif tipo_reporte == 'regular':
        consumos_qs = consumos_qs.filter(es_extemporaneo=False)

    aprobados = consumos_qs.filter(estado__in=ESTADOS_APROBADOS)
    total_regular = sum(c.valor_total for c in aprobados if not c.es_extemporaneo)
    total_extemp = sum(c.valor_total for c in aprobados if c.es_extemporaneo)
    centros = CentroCosto.objects.annotate(
        cargas_registradas=Count('consumo', distinct=True),
        cargas_aprobadas=Count(
            'consumo',
            filter=Q(consumo__estado__in=ESTADOS_APROBADOS),
            distinct=True,
        ),
        valor_aprobado=Sum(
            'consumo__valor_total',
            filter=Q(consumo__estado__in=ESTADOS_APROBADOS),
        ),
    )

    # NUEVO: KPIs, dona por estado y serie mensual del Dashboard / Panel de reportes
    n_total = Consumo.objects.count()
    n_apr = Consumo.objects.filter(estado__in=ESTADOS_APROBADOS).count()
    n_pen = Consumo.objects.filter(estado__in=ESTADOS_PENDIENTES).count()
    n_rec = Consumo.objects.filter(estado='RECHAZADO').count()
    pct_apr = round(n_apr * 100 / n_total) if n_total else 0
    pct_pen = round(n_pen * 100 / n_total) if n_total else 0
    pct_rec = max(0, 100 - pct_apr - pct_pen) if n_total else 0
    serie = (consumos_qs.annotate(m=TruncMonth('fecha_emision')).values('m')
             .annotate(n=Count('id')).order_by('m'))
    serie = [s for s in serie if s['m']][-12:]

    return render(request, 'contabilidad/admin_panel.html', {
        'usuario': usuario,
        'seccion_inicial': seccion_inicial,
        'total_cargas': consumos_qs.count(),
        'cargas_pendientes': consumos_qs.filter(estado__in=ESTADOS_PENDIENTES).count(),
        'cargas_extemporaneas': consumos_qs.filter(es_extemporaneo=True).count(),
        'total_regular': total_regular,
        'total_extemp': total_extemp,
        'total_aprobados_reporte': aprobados.count(),
        'total_ejecutado': total_regular + total_extemp,
        'tasa_aprobacion': calcular_tasa_aprobacion(
            consumos_qs.count(), aprobados.count()
        ),
        'centros': centros,
        'periodos': PeriodoContable.objects.all().order_by('-anio', '-mes'),
        'excepciones': SolicitudExcepcion.objects.select_related('consumo', 'usuario_solicitante').order_by('-id'),
        'usuarios': Usuario.objects.all().order_by('-id'),
        'usuarios_campo': Usuario.objects.filter(rol='campo').annotate(
            num_consumos=Count('consumos'), ultimo_consumo=Max('consumos__fecha_carga')).order_by('-id')[:6],
        'auditoria': LogAuditoria.objects.select_related('usuario').order_by('-id')[:25],
        'fecha_desde': fecha_desde,
        'fecha_hasta': fecha_hasta,
        'tipo_reporte': tipo_reporte,
        # nuevos
        'kpi': {'usuarios_campo': Usuario.objects.filter(rol='campo', activo=True).count(),
                'consumos': n_total, 'aprobados': n_apr, 'pendientes': n_pen, 'rechazados': n_rec},
        'pct': {'aprobado': pct_apr, 'pendiente': pct_pen, 'rechazado': pct_rec},
        'serie_labels': json.dumps([s['m'].strftime('%m/%y') for s in serie]),
        'serie_points': json.dumps([s['n'] for s in serie]),
        'dias_apertura': obtener_config('dias_apertura', '5'),
    })
