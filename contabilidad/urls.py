from django.urls import path
from . import views

urlpatterns = [
    path('', views.login_view, name='login'),
    path('recuperar-contrasena/', views.recuperar_contrasena, name='recuperar_contrasena'),
    path('restablecer-contrasena/<str:token>/', views.restablecer_contrasena, name='restablecer_contrasena'),
    path('logout/', views.logout_view, name='logout'),
    path('campo/', views.panel_campo, name='panel_campo'),
    path('campo/extraer-documento/', views.extraer_datos_documento, name='extraer_datos_documento'),
    path('campo/mis-consumos/', views.mis_consumos, name='mis_consumos'),
    path('campo/notificaciones/', views.notificaciones, name='notificaciones'),
    path('campo/historial/', views.historial, name='historial'),
    path('campo/perfil/', views.perfil, name='perfil'),
    path('campo/notificaciones/leidas/', views.marcar_notificaciones_leidas, name='marcar_notificaciones_leidas'),
    path('contabilidad/', views.panel_contabilidad, name='panel_contabilidad'),
    path('contabilidad/bandeja/', views.panel_contabilidad, name='bandeja_consumos'),
    path('contabilidad/exportar/', views.panel_contabilidad, name='vista_exportar_helisa'),
    path('contabilidad/usuarios-campo/', views.panel_contabilidad, name='usuarios_campo_asistente'),
    path('contabilidad/soportes/<int:soporte_id>/', views.ver_soporte_inline, name='ver_soporte_inline'),
    path('contabilidad/anticipos/', views.gestion_anticipos, name='gestion_anticipos'),
    path('anticipos/comprobante/<int:anticipo_id>/', views.ver_comprobante_anticipo, name='ver_comprobante_anticipo'),
    path('contabilidad/exportar-helisa/', views.exportar_helisa, name='exportar_helisa'),
    path('contabilidad/depurar-soportes/', views.depurar_soportes_helisa, name='depurar_soportes'),
    path('administracion/', views.panel_admin, name='panel_admin'),
]
