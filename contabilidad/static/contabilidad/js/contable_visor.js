document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.btn-ver-detalle').forEach(btn => {
        btn.addEventListener('click', function () {
            const panel = document.getElementById('panelDetalle');
            panel.style.display = 'block';

            document.getElementById('det_titulo_id').innerText = this.dataset.id;
            document.getElementById('det_consumo_id').value = this.dataset.id;
            document.getElementById('det_usuario').innerText = this.dataset.usuario;
            document.getElementById('det_fecha').innerText = this.dataset.fecha;
            document.getElementById('det_proveedor_text').innerText = this.dataset.proveedor;
            document.getElementById('det_nit_text').innerText = this.dataset.nit;
            document.getElementById('det_factura_text').innerText = this.dataset.factura;
            document.getElementById('det_concepto').innerText = this.dataset.concepto;
            document.getElementById('det_centro').innerText = this.dataset.centro;
            document.getElementById('det_valor_text').innerText = new Intl.NumberFormat('es-CO', {
                style: 'currency', currency: 'COP', maximumFractionDigits: 0
            }).format(Number(this.dataset.valor || 0));
            document.getElementById('det_estado_info').innerText = this.dataset.estado;
            document.getElementById('det_factura').value = this.dataset.factura;
            document.getElementById('det_nit').value = this.dataset.nit;
            document.getElementById('det_proveedor').value = this.dataset.proveedor;
            document.getElementById('det_valor').value = this.dataset.valor.replace(',', '.');

            const urlSoporte = this.dataset.soporte;
            const visor = document.getElementById('visorSoporte');
            const imagen = document.getElementById('imagenSoporte');
            const frame = document.getElementById('frameSoporte');
            const empty = visor.querySelector('.document-empty');
            const link = document.getElementById('linkDescarga');
            const nombre = document.getElementById('nombreSoporte');
            const archivo = this.dataset.soporteNombre || '';

            imagen.hidden = true;
            frame.hidden = true;
            empty.hidden = true;
            imagen.removeAttribute('src');
            frame.removeAttribute('src');
            nombre.innerText = archivo || 'Soporte adjunto por el funcionario';

            if (urlSoporte) {
                const esImagen = /\.(png|jpe?g|gif|webp|bmp)$/i.test(archivo || urlSoporte);
                if (esImagen) {
                    imagen.src = urlSoporte;
                    imagen.hidden = false;
                } else {
                    frame.src = urlSoporte;
                    frame.hidden = false;
                }
                link.href = urlSoporte;
                link.style.display = 'inline-block';
            } else {
                empty.innerText = 'Soporte depurado tras carga en Helisa.';
                empty.hidden = false;
                link.style.display = 'none';
            }

            panel.scrollIntoView({ behavior: 'smooth' });
        });
    });
});
