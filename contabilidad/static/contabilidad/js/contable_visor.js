document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.btn-ver-detalle').forEach(btn => {
        btn.addEventListener('click', function () {
            const panel = document.getElementById('panelDetalle');
            panel.style.display = 'block';

            document.getElementById('det_titulo_id').innerText = this.dataset.id;
            document.getElementById('det_consumo_id').value = this.dataset.id;
            document.getElementById('det_usuario').innerText = this.dataset.usuario;
            document.getElementById('det_fecha').innerText = this.dataset.fecha;
            document.getElementById('det_concepto').innerText = this.dataset.concepto;
            document.getElementById('det_factura').value = this.dataset.factura;
            document.getElementById('det_nit').value = this.dataset.nit;
            document.getElementById('det_proveedor').value = this.dataset.proveedor;
            document.getElementById('det_valor').value = this.dataset.valor.replace(',', '.');

            const urlSoporte = this.dataset.soporte;
            const visor = document.getElementById('visorSoporte');
            const link = document.getElementById('linkDescarga');

            if (urlSoporte) {
                visor.removeAttribute('srcdoc');
                visor.src = urlSoporte;
                link.href = urlSoporte;
                link.style.display = 'inline-block';
            } else {
                visor.removeAttribute('src');
                visor.srcdoc = '<p style="padding:20px;font-family:Arial;">Soporte depurado tras carga en Helisa.</p>';
                link.style.display = 'none';
            }

            panel.scrollIntoView({ behavior: 'smooth' });
        });
    });
});