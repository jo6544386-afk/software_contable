from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from contabilidad.models import Usuario, normalizar_correo_utipec


class Command(BaseCommand):
    help = 'Cambia el dominio de todos los correos de usuarios a @utipec.org.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Muestra los cambios y no modifica la base de datos.',
        )

    def handle(self, *args, **options):
        usuarios = list(Usuario.objects.all().order_by('id'))
        cambios = [
            (usuario, normalizar_correo_utipec(usuario.correo))
            for usuario in usuarios
            if normalizar_correo_utipec(usuario.correo) != usuario.correo
        ]

        destinos = {}
        for usuario, correo_nuevo in cambios:
            anterior = destinos.get(correo_nuevo)
            if anterior is not None and anterior.id != usuario.id:
                raise CommandError(
                    f'Colisión: los usuarios {anterior.id} y {usuario.id} '
                    f'terminarían con {correo_nuevo}.'
                )
            destinos[correo_nuevo] = usuario

        ids_cambiados = {usuario.id for usuario, _ in cambios}
        for correo_nuevo, usuario in destinos.items():
            existente = Usuario.objects.filter(correo=correo_nuevo).exclude(id=usuario.id).first()
            if existente and existente.id not in ids_cambiados:
                raise CommandError(
                    f'Colisión: {correo_nuevo} ya pertenece al usuario {existente.id}.'
                )

        for usuario, correo_nuevo in cambios:
            self.stdout.write(f'{usuario.id}: {usuario.correo} -> {correo_nuevo}')

        if options['dry_run']:
            self.stdout.write(self.style.WARNING('Simulación: no se hicieron cambios.'))
            return

        with transaction.atomic():
            for usuario, correo_nuevo in cambios:
                Usuario.objects.filter(id=usuario.id).update(correo=correo_nuevo)

        self.stdout.write(self.style.SUCCESS(f'{len(cambios)} correos normalizados.'))
