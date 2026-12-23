document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('.btn-corregir').forEach(boton => {
        boton.addEventListener('click', function () {
            mostrarSeccion('sec-registrar', null);

            document.getElementById('tituloForm').innerText =
                'Subsanando Consumo Rechazado #' + this.dataset.id;
            document.getElementById('consumo_id').value = this.dataset.id;
            document.getElementById('fecha_emision').value = this.dataset.fecha;
            document.getElementById('numero_factura').value = this.dataset.factura;
            document.getElementById('nit_proveedor').value = this.dataset.nit;
            document.getElementById('nombre_proveedor').value = this.dataset.proveedor;
            document.getElementById('valor_total').value = this.dataset.valor.replace(',', '.');

            document.getElementById('btnNormal').style.display = 'none';
            document.getElementById('btnOtro').style.display = 'none';
            document.getElementById('btnSubsanar').style.display = 'inline-block';
        });
    });
});

/* campo_actions.js — Vista Funcionario (campo).
   HU-001 validación de archivo + cámara · HU-010 carga continua · HU-005 subsanar rechazados · notificaciones leídas. */
(function () {
  const U = window.UTIPEC, $ = (s, c = document) => c.querySelector(s), $$ = (s, c = document) => [...c.querySelectorAll(s)];
  const EXT = ['pdf', 'jpg', 'jpeg', 'png', 'xml'], MAX_MB = 10;

  function asignarArchivo(input, label, file) {
    if (!input || !file) return false;
    try {
      const dt = new DataTransfer();
      dt.items.add(file);
      input.files = dt.files;
    } catch (_) {
      U.toast('El navegador no pudo adjuntar la foto capturada. Selecciona el archivo manualmente.', 'error');
      return false;
    }
    if (label) {
      label.style.display = 'block';
      label.textContent = '📎 ' + file.name + ' (' + (file.size / 1048576).toFixed(2) + ' MB)';
    }
    return Boolean(input.files && input.files[0]);
  }

  function esArchivoValido(file) {
    const ext = (file.name.split('.').pop() || '').toLowerCase();
    if (!EXT.includes(ext)) {
      U.toast('Formato no permitido. Usa PDF, JPG, PNG o XML.', 'error');
      return false;
    }
    if (file.size > MAX_MB * 1048576) {
      U.toast('El archivo supera ' + MAX_MB + ' MB.', 'error');
      return false;
    }
    return true;
  }

  /* Dropzone */
  $$('.dropzone').forEach(dz => {
    const input = $('input[type=file]', dz);
    const label = $('.dz-file', dz.parentElement);
    const btnSel = $('#btn-seleccionar-archivo', dz);

    const pintar = () => {
      const f = input.files[0];
      if (!label) return;
      label.style.display = f ? 'block' : 'none';
      label.textContent = f ? '📎 ' + f.name + ' (' + (f.size / 1048576).toFixed(2) + ' MB)' : '';
    };

    if (btnSel) btnSel.addEventListener('click', e => { e.stopPropagation(); input.click(); });
    dz.addEventListener('click', () => input.click());
    dz.addEventListener('keydown', e => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), input.click()));
    input.addEventListener('click', e => e.stopPropagation());
    input.addEventListener('change', () => {
      if (input.files[0] && !esArchivoValido(input.files[0])) input.value = '';
      pintar();
    });
    ['dragover', 'dragenter'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add('drag'); }));
    ['dragleave', 'drop'].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove('drag'); }));
    dz.addEventListener('drop', e => {
      const f = e.dataTransfer.files[0];
      if (f && esArchivoValido(f)) asignarArchivo(input, label, f);
    });
  });

  /* Cámara para soporte (getUserMedia en escritorio/navegador + fallback input capture en móvil) */
  const form = $('#form-consumo');
  const inputArchivo = $('#archivo', form);
  const btnCam = $('#btn-abrir-camara');
  const panelCam = $('#panel-camara');
  const videoCam = $('#video-camara');
  const canvasCam = $('#canvas-camara');
  const btnCapturar = $('#btn-capturar-foto');
  const btnCancelarCam = $('#btn-cancelar-camara');
  const inputCamMovil = $('#input-camara-movil');
  let streamActual = null;

  function detenerCamara() {
    if (streamActual) {
      streamActual.getTracks().forEach(t => t.stop());
      streamActual = null;
    }
    if (videoCam) videoCam.srcObject = null;
    if (panelCam) panelCam.hidden = true;
  }

  if (btnCam && form) {
    btnCam.addEventListener('click', async e => {
      e.stopPropagation();
      const soportaCamaraVivo = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.isSecureContext);
      if (!soportaCamaraVivo) {
        inputCamMovil && inputCamMovil.click();
        return;
      }
      try {
        detenerCamara();
        streamActual = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: 'environment' } },
          audio: false
        });
        videoCam.srcObject = streamActual;
        panelCam.hidden = false;
        panelCam.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      } catch (_) {
        inputCamMovil && inputCamMovil.click();
      }
    });

    btnCancelarCam && btnCancelarCam.addEventListener('click', detenerCamara);

    btnCapturar && btnCapturar.addEventListener('click', () => {
      if (!videoCam || !canvasCam || !streamActual) return;
      const w = videoCam.videoWidth || 1280;
      const h = videoCam.videoHeight || 720;
      canvasCam.width = w;
      canvasCam.height = h;
      const ctx = canvasCam.getContext('2d');
      ctx.drawImage(videoCam, 0, 0, w, h);
      canvasCam.toBlob(blob => {
        if (!blob) return U.toast('No se pudo capturar la imagen de la cámara.', 'error');
        const nombre = 'soporte_camara_' + Date.now() + '.jpg';
        const file = new File([blob], nombre, { type: 'image/jpeg' });
        if (esArchivoValido(file)) {
          if (asignarArchivo(inputArchivo, $('.dz-file', form), file)) {
            U.toast('Soporte capturado desde la cámara.');
          }
        }
        detenerCamara();
      }, 'image/jpeg', 0.9);
    });

    inputCamMovil && inputCamMovil.addEventListener('change', () => {
      const f = inputCamMovil.files[0];
      if (f && esArchivoValido(f)) {
        if (asignarArchivo(inputArchivo, $('.dz-file', form), f)) {
          U.toast('Foto de soporte adjuntada.');
        }
      }
      inputCamMovil.value = '';
    });

    window.addEventListener('beforeunload', detenerCamara);
  }

  /* Registrar + Guardar borrador/consumo + Enviar legalización + carga continua (HU-010) */
  const KEEP = ['concepto_id', 'centro_costo_id', 'fecha_emision', 'nit_proveedor', 'nombre_proveedor'];
  if (form) {
    const valorFactura = $('#f-val', form);
    const ivaField = $('#f-iva', form);
    const reteField = $('#f-retencion', form);
    const hipoconsumoField = $('#f-hipoconsumo', form);
    const icaField = $('#f-ica', form);
    const canceladoField = $('#f-cancelado', form);
    const aplicaIva = $('#aplica-iva', form);
    const aplicaRetencion = $('#aplica-retencion', form);
    const aplicaHipoconsumo = $('#aplica-hipoconsumo', form);
    const aplicaIca = $('#aplica-ica', form);
    const money = value => (Math.round((Number(value) + Number.EPSILON) * 100) / 100).toFixed(2);
    const actualizarTotales = () => {
      const base = Number.parseFloat(valorFactura?.value || '0');
      if (!Number.isFinite(base) || base < 0) {
        [ivaField, reteField, hipoconsumoField, icaField, canceladoField].forEach(field => { if (field) field.value = ''; });
        return;
      }
      const iva = aplicaIva?.checked ? base * Number(form.dataset.ivaRate || '0.19') : 0;
      const rete = aplicaRetencion?.checked ? base * Number(form.dataset.reteRate || '0.025') : 0;
      const hipoconsumo = aplicaHipoconsumo?.checked ? base * Number(form.dataset.hipoconsumoRate || '0.08') : 0;
      const ica = aplicaIca?.checked ? base * Number(form.dataset.icaRate || '0.01') : 0;
      if (ivaField) ivaField.value = money(iva);
      if (reteField) reteField.value = money(rete);
      if (hipoconsumoField) hipoconsumoField.value = money(hipoconsumo);
      if (icaField) icaField.value = money(ica);
      if (canceladoField) canceladoField.value = money(base + iva + hipoconsumo + ica - rete);
    };
    valorFactura?.addEventListener('input', actualizarTotales);
    [aplicaIva, aplicaRetencion, aplicaHipoconsumo, aplicaIca].forEach(casilla => casilla?.addEventListener('change', actualizarTotales));
    actualizarTotales();

    let modo = 'legalizar';
    const modoInput = $('#modo-envio', form);
    $$('[data-modo]', form).forEach(b => b.addEventListener('click', () => {
      modo = b.dataset.modo;
      if (modoInput) modoInput.value = modo;
    }));

    form.addEventListener('submit', e => {
      const obligatorios = ['fecha_emision', 'numero_factura', 'nit_proveedor', 'nombre_proveedor', 'concepto_id', 'centro_costo_id', 'valor_total'];
      const faltaCampo = obligatorios.some(k => !form[k] || !String(form[k].value).trim());
      if (faltaCampo) {
        e.preventDefault();
        return U.toast('Completa todos los campos obligatorios del consumo.', 'error');
      }
      if (!inputArchivo || !inputArchivo.files[0]) {
        e.preventDefault();
        return U.toast('Adjunta o captura el soporte (PDF, JPG, PNG o XML).', 'error');
      }
      if (modo !== 'guardar' && !form.confirmo.checked) {
        e.preventDefault();
        return U.toast('Confirma que la información enviada es veraz.', 'error');
      }
      if (modo === 'otro') {
        sessionStorage.setItem('utipec.continua', JSON.stringify(Object.fromEntries(KEEP.map(k => [k, form[k] ? form[k].value : '']))));
      } else {
        sessionStorage.removeItem('utipec.continua');
      }
      $$('button[type=submit]', form).forEach(b => setTimeout(() => (b.disabled = true), 0));
    });

    window.addEventListener('pageshow', () => {
      $$('button[type=submit]', form).forEach(b => (b.disabled = false));
    });

    const guardado = sessionStorage.getItem('utipec.continua');
    if (guardado) {
      sessionStorage.removeItem('utipec.continua');
      if (!form.dataset.previos) {
        const d = JSON.parse(guardado);
        KEEP.forEach(k => form[k] && (form[k].value = d[k] || ''));
        U.mostrar('inicio', '#form-consumo');
        form.numero_factura.focus();
        U.toast('Listo para la siguiente factura: conservé concepto, centro y proveedor.');
      }
    }
    if (form.dataset.previos) U.mostrar('inicio', '#form-consumo');
  }

  /* Subsanar rechazados (HU-005) */
  const sub = $('#modal-subsanar');
  if (sub) $$('[data-subsanar]').forEach(b => b.addEventListener('click', () => {
    const f = $('form', sub), d = b.dataset;
    $('[data-motivo]', sub).textContent = d.motivo || 'Sin observación del asistente.';
    f.consumo_id.value = d.id;
    ['fecha_emision', 'numero_factura', 'nit_proveedor', 'nombre_proveedor', 'concepto_id', 'centro_costo_id', 'valor_total'].forEach(k => (f[k].value = d[k] || ''));
    U.openModal('modal-subsanar');
  }));

  /* Notificaciones: se marcan como leídas al abrir la sección */
  let hecho = false;
  document.addEventListener('vista:cambio', e => {
    if (e.detail !== 'notificaciones' || hecho || !$('.notif li.nueva')) return;
    hecho = true;
    U.post(U.urls.notif_leidas).then(() => {
      const d = $('.nav .dot');
      d && d.remove();
      setTimeout(() => $$('.notif li.nueva').forEach(l => l.classList.remove('nueva')), 1500);
    });
  });
})();
