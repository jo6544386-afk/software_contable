from django.test import SimpleTestCase

from .models import normalizar_correo_utipec


class NormalizarCorreoUtipecTests(SimpleTestCase):
    def test_reemplaza_dominio_existente(self):
        self.assertEqual(
            normalizar_correo_utipec(' Usuario@empresa.com '),
            'usuario@utipec.org',
        )

    def test_agrega_dominio_si_solo_llega_el_usuario(self):
        self.assertEqual(normalizar_correo_utipec('usuario'), 'usuario@utipec.org')

    def test_conserva_otro_dominio(self):
        self.assertEqual(normalizar_correo_utipec('persona@ejemplo.com'), 'persona@ejemplo.com')
