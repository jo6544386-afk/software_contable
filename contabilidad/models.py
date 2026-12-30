from django.db import models
from django.urls import reverse

ESTADOS_PENDIENTES = ['PENDIENTE', 'EXTEMPORANEO_PENDIENTE']
ESTADOS_APROBADOS = ['APROBADO', 'APROBADO_EXTEMPORANEO']
DOMINIO_CORREO_UTIPEC = '@utipec.org'


def normalizar_correo_utipec(correo):
    """Reemplaza únicamente el dominio legado empresa.com."""
    valor = (correo or '').strip().lower()
    if not valor:
        return ''
    if '@' not in valor:
        return f'{valor}{DOMINIO_CORREO_UTIPEC}'
    local, dominio = valor.rsplit('@', 1)
    if dominio in {'empresa.com', 'empresa'}:
        return f'{local}{DOMINIO_CORREO_UTIPEC}'
    return valor


class Usuario(models.Model):
    nombre_completo = models.CharField(max_length=150)
    identificacion = models.CharField(max_length=30, unique=True)
    telefono = models.CharField(max_length=30, null=True, blank=True)
    correo = models.CharField(max_length=120, unique=True)
    password_hash = models.CharField(max_length=255)
    rol = models.CharField(max_length=20, default='campo')
    direccion = models.CharField(max_length=180, null=True, blank=True)
    lugar_trabajo = models.CharField(max_length=120, null=True, blank=True)
    cargo = models.CharField(max_length=120, null=True, blank=True)
    area = models.CharField(max_length=120, null=True, blank=True)
    punto_atencion = models.CharField(max_length=120, null=True, blank=True)
    activo = models.BooleanField(default=True)
    token_recuperacion = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'usuarios'

    # ---- Ayudas para las plantillas (no tocan la base de datos) ----
    @property
    def rol_menu(self):
        """campo | asistente | admin (cualquier otro valor se trata como admin, igual que en login_view)."""
        return self.rol if self.rol in ('campo', 'asistente') else 'admin'

    @property
    def rol_label(self):
        return {'campo': 'Funcionario', 'asistente': 'Asistente contable'}.get(self.rol_menu, 'Administrador')

    @property
    def nombre(self):
        return (self.nombre_completo or '').split(' ')[0]

    @property
    def iniciales(self):
        p = (self.nombre_completo or 'U').split()
        return (p[0][0] + (p[1][0] if len(p) > 1 else '')).upper()


class CentroCosto(models.Model):
    codigo = models.CharField(max_length=20, unique=True)
    nombre = models.CharField(max_length=100)
    presupuesto_asignado = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = 'centros_costos'


class ConceptoGasto(models.Model):
    cuenta_helisa = models.CharField(max_length=30, unique=True)
    nombre = models.CharField(max_length=100)
    activo = models.BooleanField(default=True)

    class Meta:
        managed = False
        db_table = 'conceptos_gasto'


class PeriodoContable(models.Model):
    anio = models.IntegerField()
    mes = models.IntegerField()
    fecha_inicio = models.DateField()
    fecha_fin = models.DateField()
    estado = models.CharField(max_length=20, default='ABIERTO')

    class Meta:
        managed = False
        db_table = 'periodos_contables'


class Consumo(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.DO_NOTHING, related_name='consumos')
    periodo = models.ForeignKey(PeriodoContable, on_delete=models.DO_NOTHING)
    concepto = models.ForeignKey(ConceptoGasto, on_delete=models.DO_NOTHING, null=True, blank=True)
    centro_costo = models.ForeignKey(CentroCosto, on_delete=models.DO_NOTHING, null=True, blank=True)

    fecha_emision = models.DateField()
    numero_factura = models.CharField(max_length=50)
    nit_proveedor = models.CharField(max_length=30)
    nombre_proveedor = models.CharField(max_length=150)
    descripcion = models.CharField(max_length=500, null=True, blank=True)
    forma_pago = models.CharField(max_length=30, null=True, blank=True)
    valor_total = models.DecimalField(max_digits=15, decimal_places=2)

    estado = models.CharField(max_length=30, default='PENDIENTE')
    es_extemporaneo = models.BooleanField(default=False)
    reenviado_subsanado = models.BooleanField(default=False)
    motivo_rechazo = models.TextField(null=True, blank=True)

    fecha_carga = models.DateTimeField(auto_now_add=True)
    aprobador = models.ForeignKey(Usuario, on_delete=models.DO_NOTHING, null=True, blank=True, related_name='aprobaciones')
    fecha_aprobacion = models.DateTimeField(null=True, blank=True)
    exportado_helisa = models.BooleanField(default=False)
    fecha_exportacion_helisa = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'consumos'

    # ---- Ayudas para las plantillas ----
    @property
    def estado_css(self):
        if self.estado == 'RECHAZADO':
            return 'rechazado'
        return 'aprobado' if self.estado in ESTADOS_APROBADOS else 'pendiente'

    @property
    def estado_label(self):
        return {'PENDIENTE': 'Pendiente', 'EXTEMPORANEO_PENDIENTE': 'Extemporáneo', 'APROBADO': 'Aprobado',
                'APROBADO_EXTEMPORANEO': 'Aprobado (ext.)', 'RECHAZADO': 'Rechazado'}.get(self.estado, self.estado)

    @property
    def soporte_activo(self):
        return next((s for s in self.soportes.all() if s.estado_archivo == 'ACTIVO'), None)


class FacturaImpuesto(models.Model):
    """Detalle de impuestos calculados para una legalización de factura."""
    TIPOS = [('IVA', 'IVA'), ('IMPOCONSUMO', 'Impoconsumo'), ('RETEFUENTE', 'ReteFuente'),
             ('RETEICA', 'ReteICA'), ('RETEIVA', 'ReteIVA')]
    consumo = models.ForeignKey(Consumo, on_delete=models.CASCADE, related_name='impuestos')
    tipo = models.CharField(max_length=20, choices=TIPOS)
    base = models.DecimalField(max_digits=15, decimal_places=2)
    tarifa = models.DecimalField(max_digits=7, decimal_places=4)
    signo = models.SmallIntegerField()  # +1 suma; -1 retención
    valor = models.DecimalField(max_digits=15, decimal_places=2)

    class Meta:
        managed = False
        db_table = 'facturas_impuestos'


class Soporte(models.Model):
    consumo = models.ForeignKey(Consumo, on_delete=models.CASCADE, related_name='soportes')
    nombre_archivo = models.CharField(max_length=255)
    extension = models.CharField(max_length=10)
    ruta_archivo = models.CharField(max_length=500)
    tamano_bytes = models.BigIntegerField()
    estado_archivo = models.CharField(max_length=20, default='ACTIVO')
    fecha_carga = models.DateTimeField(auto_now_add=True)
    fecha_depuracion = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'soportes'

    @property
    def url(self):
        """URL pública del archivo (corrige las barras invertidas de Windows)."""
        return reverse('ver_soporte_inline', args=[self.pk])


class SolicitudExcepcion(models.Model):
    consumo = models.OneToOneField(Consumo, on_delete=models.CASCADE, related_name='excepcion')
    usuario_solicitante = models.ForeignKey(Usuario, on_delete=models.DO_NOTHING, related_name='solicitudes')
    justificacion = models.TextField()
    estado = models.CharField(max_length=20, default='PENDIENTE')
    administrador = models.ForeignKey(Usuario, on_delete=models.DO_NOTHING, null=True, blank=True, related_name='excepciones_resueltas')
    observacion_admin = models.TextField(null=True, blank=True)
    fecha_solicitud = models.DateTimeField(auto_now_add=True)
    fecha_resolucion = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'solicitudes_excepcion'


class Notificacion(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.CASCADE)
    consumo = models.ForeignKey(Consumo, on_delete=models.SET_NULL, null=True, blank=True)
    tipo = models.CharField(max_length=20)
    titulo = models.CharField(max_length=150)
    mensaje = models.TextField()
    leida = models.BooleanField(default=False)
    fecha_creacion = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = 'notificaciones'


class LogAuditoria(models.Model):
    usuario = models.ForeignKey(Usuario, on_delete=models.DO_NOTHING)
    tabla_afectada = models.CharField(max_length=50)
    registro_id = models.IntegerField(null=True, blank=True)
    accion = models.CharField(max_length=100)
    detalle = models.TextField()
    megabytes_liberados = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    fecha_hora = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = 'log_auditoria'


class AnticipoDeposito(models.Model):
    """Aviso de depósito o anticipo registrado por admin/asistente para un funcionario."""
    ESTADOS = [('ACTIVO', 'Activo'), ('ANULADO', 'Anulado')]

    usuario = models.ForeignKey(Usuario, on_delete=models.DO_NOTHING, related_name='anticipos_recibidos')
    registrado_por = models.ForeignKey(Usuario, on_delete=models.DO_NOTHING, related_name='anticipos_registrados')
    periodo = models.ForeignKey(PeriodoContable, on_delete=models.DO_NOTHING, related_name='anticipos')

    fecha_deposito = models.DateField()
    monto = models.DecimalField(max_digits=15, decimal_places=2)
    referencia = models.CharField(max_length=150, null=True, blank=True)
    observacion = models.TextField(null=True, blank=True)

    nombre_archivo = models.CharField(max_length=255)
    extension = models.CharField(max_length=10)
    ruta_archivo = models.CharField(max_length=500)
    tamano_bytes = models.BigIntegerField()

    estado = models.CharField(max_length=20, choices=ESTADOS, default='ACTIVO')
    fecha_creacion = models.DateTimeField(auto_now_add=True)
    anulado_por = models.ForeignKey(
        Usuario, on_delete=models.DO_NOTHING, null=True, blank=True, related_name='anticipos_anulados'
    )
    fecha_anulacion = models.DateTimeField(null=True, blank=True)
    motivo_anulacion = models.TextField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = 'anticipos_depositos'

    @property
    def url_comprobante(self):
        return reverse('ver_comprobante_anticipo', args=[self.pk])

    @property
    def estado_css(self):
        return 'aprobado' if self.estado == 'ACTIVO' else 'rechazado'

    @property
    def estado_label(self):
        return 'Activo' if self.estado == 'ACTIVO' else 'Anulado'


# ---- NUEVO: parámetros editables desde "Administración de tiempos" (requiere crear la tabla, ver SQL) ----
class Configuracion(models.Model):
    clave = models.CharField(max_length=50, unique=True)
    valor = models.CharField(max_length=100)

    class Meta:
        managed = False
        db_table = 'configuracion'


def obtener_config(clave, defecto=None):
    """Úsala desde reglas_negocio.py, p. ej. int(obtener_config('dias_apertura', 5))."""
    try:
        c = Configuracion.objects.filter(clave=clave).first()
    except Exception:  # la tabla aún no existe
        return defecto
    return c.valor if c else defecto
