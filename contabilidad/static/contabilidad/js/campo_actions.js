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
            // dataset proviene de Decimal en formato canónico (punto decimal).
            document.getElementById('valor_total').value = this.dataset.valor;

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
  const EXT = ['pdf', 'jpg', 'jpeg', 'png', 'webp', 'xlsx', 'xls', 'csv', 'xml'], MAX_MB = 10;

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
    input.dispatchEvent(new Event('change', { bubbles: true }));
    return Boolean(input.files && input.files[0]);
  }

  function esArchivoValido(file) {
    const ext = (file.name.split('.').pop() || '').toLowerCase();
    if (!EXT.includes(ext)) {
      U.toast('Formato no permitido. Usa PDF, imágenes, Excel, CSV o XML.', 'error');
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
  const KEEP = ['fecha_emision', 'nit_proveedor', 'nombre_proveedor'];
  if (form) {
    const valorFactura = $('#f-val', form);
    const rows = $('#impuestos-filas', form), payload = $('#impuestos-json', form);
    const totalFacturaDetectado = $('#total-factura-detectado', form);
    let impuestosEditadosManualmente = false;
    let impuestosAutollenados = false;
    const rates = { IVA: [0, 5, 19], IMPOCONSUMO: [4, 8, 16], RETEFUENTE: [0.5, 1, 1.5, 2, 2.5, 3.5, 4], RETEICA: [], RETEIVA: [15] };
    const parseMoney = value => {
      let text = String(value ?? '').trim().replace(/\s|COP|\$/gi, '');
      if (!text) return 0;
      const comma = text.lastIndexOf(','), dot = text.lastIndexOf('.');
      if (comma >= 0 && dot >= 0) {
        text = comma > dot ? text.replace(/\./g, '').replace(',', '.') : text.replace(/,/g, '');
      } else if (comma >= 0 || dot >= 0) {
        const separator = comma >= 0 ? ',' : '.', pieces = text.split(separator);
        const miles = pieces.length > 2
          ? pieces.slice(1).every(part => part.length === 3)
          : pieces.length === 2 && pieces[1].length === 3 && pieces[0].replace(/^[+-]/, '') !== '0';
        if (miles) text = pieces.join('');
        else if (separator === ',') text = text.replace(',', '.');
      }
      const parsed = Number(text);
      return Number.isFinite(parsed) ? Math.max(0, parsed) : 0;
    };
    /* Aritmética decimal 100% en BigInt desde cadena (sin Number/float) */
    const normalizarNumeroTexto = value => {
      let text = String(value ?? '').trim().replace(/\s|COP|\$/gi, '');
      if (!text) return '';
      const neg = text.startsWith('-');
      text = text.replace(/^[+-]/, '');
      const comma = text.lastIndexOf(','), dot = text.lastIndexOf('.');
      if (comma >= 0 && dot >= 0) {
        text = comma > dot ? text.replace(/\./g, '').replace(',', '.') : text.replace(/,/g, '');
      } else if (comma >= 0 || dot >= 0) {
        const sep = comma >= 0 ? ',' : '.', parts = text.split(sep);
        const esMiles = parts.length > 2
          ? parts.slice(1).every(p => p.length === 3)
          : parts.length === 2 && parts[1].length === 3 && parts[0] !== '' && parts[0] !== '0';
        if (esMiles) text = parts.join('');
        else if (sep === ',') text = text.replace(',', '.');
      }
      if (!/^\d*(?:\.\d*)?$/.test(text) || text === '' || text === '.') return '';
      return (neg ? '-' : '') + text;
    };
    const toCents = value => {
      const clean = normalizarNumeroTexto(value);
      if (!clean || clean.startsWith('-')) return 0n;
      const [ent = '0', dec = ''] = clean.split('.');
      const scaled = (ent || '0') + (dec + '000').slice(0, 3); // milésimas
      const raw = BigInt(scaled);
      return (raw + 5n) / 10n; // ROUND_HALF_UP a 2 decimales
    };
    const normalizeRateOption = value => {
      const clean = String(value ?? '').trim().replace('%', '').replace(',', '.');
      if (!/^\d+(?:\.\d+)?$/.test(clean)) return '';
      if (!clean.includes('.')) return String(BigInt(clean));
      const [ent, dec] = clean.split('.');
      const trimmed = dec.replace(/0+$/, '');
      return trimmed ? `${BigInt(ent)}.${trimmed}` : String(BigInt(ent));
    };
    const rateToBp4 = value => {
      // Convierte tarifa porcentual (ej. "19" o "0,966") a entero escalado x 10^4 (sin float).
      const clean = String(value ?? '0').trim().replace('%', '').replace(',', '.').replace(/[^0-9.]/g, '');
      if (!clean || clean === '.') return 0n;
      const [ent = '0', dec = ''] = clean.split('.');
      return BigInt((ent || '0') + (dec + '0000').slice(0, 4));
    };
    const calcPctHalfUp = (baseCents, rateBp4) => {
      // Aproxima SIEMPRE en adición (ROUND_CEILING) al peso entero (.00), sin punto flotante.
      // baseCents (centavos) * rateBp4 (tarifa x 10^4) / 100_000_000 = pesos enteros.
      if (baseCents <= 0n || rateBp4 <= 0n) return 0n;
      const divisor = 100000000n;
      const num = baseCents * rateBp4;
      const pesos = (num + divisor - 1n) / divisor;
      return pesos * 100n;
    };
    const centsToMoney = cents => {
      const abs = cents < 0n ? -cents : cents;
      const sign = cents < 0n ? '-' : '';
      const ent = (abs / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
      const dec = (abs % 100n).toString().padStart(2, '0');
      return `${sign}$${ent},${dec}`;
    };
    const centsToCanonical = cents => {
      const abs = cents < 0n ? -cents : cents;
      const sign = cents < 0n ? '-' : '';
      return `${sign}${abs / 100n}.${(abs % 100n).toString().padStart(2, '0')}`;
    };
    const money = value => centsToMoney(typeof value === 'bigint' ? value : toCents(value));
    const TOLERANCIA_CENTS = 100n; // $1,00 COP

    const addRow = (initial = null) => {
      if (rows.children.length >= 30) return U.toast('Puedes agregar máximo 30 impuestos.', 'error');
      const row = document.createElement('div'); row.className = 'impuesto-row';
      row.innerHTML = '<label>Tipo<select class="tax-type"><option value="IVA">IVA</option><option value="IMPOCONSUMO">Impoconsumo</option><option value="RETEFUENTE">ReteFuente</option><option value="RETEICA">ReteICA</option><option value="RETEIVA">ReteIVA</option></select></label><label>Tarifa<select class="tax-rate"></select><input class="tax-custom" type="number" min="0.0001" max="100" step="0.0001" placeholder="Tarifa %" hidden></label><label>Base<input class="tax-base" readonly></label><label>Signo<input class="tax-sign" readonly></label><label>Valor calculado<input class="tax-value" type="text" inputmode="decimal" title="Puedes ajustar hasta $1,00 para cuadrar redondeo DIAN"></label><button type="button" class="btn btn-ghost tax-remove" aria-label="Eliminar impuesto">Eliminar</button><small class="tax-note" hidden></small>';
      rows.append(row);
      const type = $('.tax-type', row), rate = $('.tax-rate', row), custom = $('.tax-custom', row), valInput = $('.tax-value', row);
      if (initial && initial.tipo) type.value = String(initial.tipo).toUpperCase();
      const syncRateControl = () => {
        custom.hidden = type.value !== 'RETEICA' || rate.value !== 'custom';
        if (custom.hidden) custom.value = '';
        update();
      };
      const configure = (skipUpdate = false) => {
        const kind = type.value, choices = rates[kind] || [];
        rate.replaceChildren(...choices.map(value => { const option = document.createElement('option'); option.value = String(value); option.textContent = value + '%'; return option; }));
        if (kind === 'RETEICA') { const option = document.createElement('option'); option.value = 'custom'; option.textContent = 'Personalizada'; rate.append(option); rate.value = 'custom'; }
        delete row.dataset.valorDeclarado;
        if (!skipUpdate) syncRateControl();
        else custom.hidden = kind !== 'RETEICA' || rate.value !== 'custom';
      };
      type.addEventListener('change', () => configure(false));
      rate.addEventListener('change', () => { delete row.dataset.valorDeclarado; syncRateControl(); });
      custom.addEventListener('input', () => { delete row.dataset.valorDeclarado; update(); });
      valInput.addEventListener('change', () => {
        const text = valInput.value.trim();
        if (!text) { delete row.dataset.valorDeclarado; }
        else { row.dataset.valorDeclarado = centsToCanonical(toCents(text)); }
        impuestosEditadosManualmente = true;
        update();
      });
      $('.tax-remove', row).addEventListener('click', () => {
        impuestosEditadosManualmente = true;
        totalFacturaDetectado.value = '';
        row.remove();
        update();
      });
      // Poblar opciones sin disparar update() antes de aplicar tarifa y valor_declarado iniciales.
      configure(true);
      if (initial && initial.tarifa !== undefined && initial.tarifa !== null && initial.tarifa !== '') {
        const desiredNorm = normalizeRateOption(initial.tarifa);
        if (type.value === 'RETEICA') {
          rate.value = 'custom';
          custom.hidden = false;
          custom.value = desiredNorm || String(initial.tarifa).replace(',', '.');
        } else if (desiredNorm && [...rate.options].some(option => normalizeRateOption(option.value) === desiredNorm)) {
          rate.value = [...rate.options].find(option => normalizeRateOption(option.value) === desiredNorm).value;
        }
      }
      if (initial && initial.valor_declarado !== undefined && initial.valor_declarado !== null && initial.valor_declarado !== '') {
        row.dataset.valorDeclarado = String(initial.valor_declarado);
      }
      update();
    };
    const update = () => {
      const subtotalCents = toCents(valorFactura?.value);
      const rowEls = [...rows.children];
      const estados = rowEls.map(row => {
        const type = $('.tax-type', row).value;
        const rateSelect = $('.tax-rate', row), custom = $('.tax-custom', row);
        const tarifaStr = rateSelect.value === 'custom' ? (custom.value || '0') : (rateSelect.value || '0');
        const tarifaBp4 = rateToBp4(tarifaStr);
        const baseType = type === 'RETEIVA' ? 'iva' : 'subtotal';
        const sign = ['RETEFUENTE', 'RETEICA', 'RETEIVA'].includes(type) ? -1 : 1;
        const declStr = row.dataset.valorDeclarado;
        const declCents = declStr ? toCents(declStr) : null;
        return { row, type, tarifaStr, tarifaBp4, baseType, sign, declCents, valCents: 0n, calcCents: 0n, baseCents: 0n, ajustado: false };
      });

      // Paso 1: Impuestos y retenciones sobre subtotal.
      let totalIvaCents = 0n;
      estados.forEach(item => {
        if (item.baseType === 'iva') return;
        item.baseCents = subtotalCents;
        item.calcCents = calcPctHalfUp(subtotalCents, item.tarifaBp4);
        item.valCents = item.calcCents;
        if (item.declCents !== null) {
          const diff = item.declCents - item.calcCents;
          const absDiff = diff < 0n ? -diff : diff;
          if (absDiff <= TOLERANCIA_CENTS) {
            item.valCents = item.declCents;
            item.ajustado = diff !== 0n;
          }
        }
        if (item.type === 'IVA') totalIvaCents += item.valCents;
      });

      // Paso 2: Si el total del soporte difiere <= $1,00, concilia la diferencia en la línea de IVA/INC
      // para mantener `subtotal + impuestos == total_factura` exacto.
      const totalLeidoCents = totalFacturaDetectado.value ? toCents(totalFacturaDetectado.value) : null;
      const impPosPrev = estados.filter(e => e.sign > 0).reduce((s, e) => s + e.valCents, 0n);
      if (totalLeidoCents !== null) {
        const diffTotal = totalLeidoCents - (subtotalCents + impPosPrev);
        const absDiff = diffTotal < 0n ? -diffTotal : diffTotal;
        if (absDiff > 0n && absDiff <= TOLERANCIA_CENTS) {
          const candidatos = estados.filter(e => e.sign > 0 && e.valCents > 0n && !e.ajustado);
          const objetivo = candidatos.find(e => e.type === 'IVA') || candidatos[0];
          if (objetivo && objetivo.valCents + diffTotal >= 0n) {
            objetivo.valCents += diffTotal;
            objetivo.ajustado = true;
            if (objetivo.type === 'IVA') totalIvaCents += diffTotal;
          }
        }
      }

      // Paso 3: ReteIVA sobre el IVA ya conciliado.
      estados.forEach(item => {
        if (item.baseType !== 'iva') return;
        item.baseCents = totalIvaCents;
        item.calcCents = calcPctHalfUp(totalIvaCents, item.tarifaBp4);
        item.valCents = item.calcCents;
        if (item.declCents !== null) {
          const diff = item.declCents - item.calcCents;
          const absDiff = diff < 0n ? -diff : diff;
          if (absDiff <= TOLERANCIA_CENTS) {
            item.valCents = item.declCents;
            item.ajustado = diff !== 0n;
          }
        }
      });

      const entries = [];
      let positiveCents = 0n, negativeCents = 0n;
      estados.forEach(item => {
        $('.tax-base', item.row).value = item.baseType === 'iva' ? 'IVA: ' + centsToMoney(item.baseCents) : centsToMoney(item.baseCents);
        $('.tax-sign', item.row).value = item.sign > 0 ? '+' : '−';
        const valInput = $('.tax-value', item.row);
        if (document.activeElement !== valInput) valInput.value = centsToMoney(item.valCents);
        const noteEl = $('.tax-note', item.row);
        if (noteEl) {
          if (item.ajustado) {
            const diff = item.valCents - item.calcCents;
            const signTxt = diff >= 0n ? '+' : '-';
            const absDiff = diff >= 0n ? diff : -diff;
            noteEl.textContent = `Ajustado al soporte: calculado ${centsToMoney(item.calcCents)} → ${centsToMoney(item.valCents)} (${signTxt}${centsToMoney(absDiff)}).`;
            noteEl.hidden = false;
          } else {
            noteEl.textContent = '';
            noteEl.hidden = true;
          }
        }
        const entry = { tipo: item.type, tarifa: item.tarifaStr, base: item.baseType };
        if (item.declCents !== null && item.valCents === item.declCents && item.ajustado) {
          entry.valor_declarado = centsToCanonical(item.declCents);
        } else if (item.ajustado) {
          entry.valor_declarado = centsToCanonical(item.valCents);
        }
        entries.push(entry);
        if (item.sign > 0) positiveCents += item.valCents; else negativeCents += item.valCents;
      });

      const totalFacturaCents = subtotalCents + positiveCents;
      payload.value = JSON.stringify(entries);
      $('#resumen-subtotal', form).textContent = centsToMoney(subtotalCents);
      $('#resumen-impuestos', form).textContent = centsToMoney(positiveCents);
      $('#resumen-factura', form).textContent = centsToMoney(totalFacturaCents);
      $('#resumen-retenciones', form).textContent = centsToMoney(negativeCents);
      $('#resumen-neto', form).textContent = centsToMoney(totalFacturaCents - negativeCents);
    };
    $('#agregar-impuesto', form)?.addEventListener('click', () => {
      impuestosEditadosManualmente = true;
      totalFacturaDetectado.value = '';
      addRow();
    });
    rows.addEventListener('input', e => {
      if (e.target.classList.contains('tax-value')) return;
      impuestosEditadosManualmente = true;
      totalFacturaDetectado.value = '';
      update();
    }, true);
    rows.addEventListener('change', e => {
      if (e.target.classList.contains('tax-value')) return;
      impuestosEditadosManualmente = true;
      totalFacturaDetectado.value = '';
      update();
    }, true);
    valorFactura?.addEventListener('input', () => {
      valorFactura.dataset.usuarioEdito = '1';
      totalFacturaDetectado.value = '';
      update();
    });
    valorFactura?.addEventListener('change', () => {
      valorFactura.dataset.usuarioEdito = '1';
      totalFacturaDetectado.value = '';
      update();
    });
    let previos = [];
    try { previos = JSON.parse(payload.value || '[]'); } catch (_) { previos = []; }
    if (Array.isArray(previos) && previos.length) previos.forEach(addRow);
    else addRow();
    update();

    const estadoExtraccion = $('#estado-extraccion', form);
    const camposExtraibles = [
      ['f-num', 'numero_factura'], ['f-nit', 'nit'], ['f-prov', 'proveedor'],
      ['f-fecha', 'fecha'], ['f-descripcion', 'descripcion'], ['f-pago', 'forma_pago'], ['f-val', 'subtotal'],
    ];
    let intentoExtraccion = 0;
    camposExtraibles.forEach(([id]) => {
      const campo = $('#' + id, form);
      campo.addEventListener('input', () => { campo.dataset.usuarioEdito = '1'; });
      campo.addEventListener('change', () => { campo.dataset.usuarioEdito = '1'; });
    });

    const autollenarCampo = (id, valor) => {
      const campo = $('#' + id, form);
      if (!valor || campo.dataset.usuarioEdito === '1') return false;
      if (campo.value.trim() && campo.dataset.autollenado !== '1') return false;
      campo.value = String(valor);
      campo.dataset.autollenado = '1';
      return true;
    };

    const extraerDocumento = async () => {
      const archivo = inputArchivo?.files?.[0];
      const intento = ++intentoExtraccion;
      if (!archivo) {
        totalFacturaDetectado.value = '';
        update();
        estadoExtraccion.hidden = true;
        estadoExtraccion.textContent = '';
        return;
      }
      totalFacturaDetectado.value = '';
      update();
      const extension = (archivo.name.split('.').pop() || '').toLowerCase();
      if (extension === 'xml') {
        estadoExtraccion.textContent = 'XML adjunto. La extracción automática está disponible para PDF, imágenes y Excel/CSV.';
        estadoExtraccion.hidden = false;
        return;
      }
      const tipoDocumento = extension === 'pdf' ? 'PDF (texto/OCR)'
        : ['jpg', 'jpeg', 'png', 'webp'].includes(extension) ? 'imagen con OCR'
          : extension === 'csv' ? 'CSV' : 'libro Excel';
      estadoExtraccion.textContent = `Analizando ${tipoDocumento}: ${archivo.name}…`;
      estadoExtraccion.hidden = false;
      const datosFormulario = new FormData();
      datosFormulario.append('archivo', archivo);
      const token = $('input[name="csrfmiddlewaretoken"]', form)?.value;
      if (token) datosFormulario.append('csrfmiddlewaretoken', token);

      try {
        const respuesta = await fetch(form.dataset.extractUrl, {
          method: 'POST',
          body: datosFormulario,
          credentials: 'same-origin',
          headers: token ? { 'X-CSRFToken': token } : {},
        });
        const resultado = await respuesta.json().catch(() => ({}));
        if (intento !== intentoExtraccion) return;
        if (!respuesta.ok || !resultado.ok) throw new Error(resultado.error || 'No fue posible analizar el archivo.');

        const datos = resultado.datos || {};
        const campoSubtotal = $('#f-val', form);
        if (datos.total && campoSubtotal.dataset.usuarioEdito !== '1' && !impuestosEditadosManualmente) {
          totalFacturaDetectado.value = datos.total;
        }
        let camposLlenados = 0;
        let camposProtegidos = 0;
        camposExtraibles.forEach(([id, clave]) => {
          let valor = datos[clave];
          if (clave === 'descripcion' && Array.isArray(datos.items) && datos.items.length) {
            valor = datos.items.map(item => item.descripcion).filter(Boolean).join('; ') || valor;
          }
          if (clave === 'forma_pago' && valor) {
            const selectPago = $('#' + id, form);
            const norm = String(valor).trim().toLowerCase();
            if (selectPago && [...selectPago.options].some(opt => opt.value === norm)) {
              valor = norm;
            }
          }
          if (clave === 'subtotal' && !valor && datos.total
              && !(datos.impuestos_detectados || []).length) valor = datos.total;
          if (valor && autollenarCampo(id, valor)) camposLlenados += 1;
          else if (valor) camposProtegidos += 1;
        });

        const subtotal = $('#f-val', form);
        const baseSinCambiosManuales = subtotal.dataset.usuarioEdito !== '1'
          && (!subtotal.value.trim() || subtotal.dataset.autollenado === '1');
        let impuestosAplicados = false;
        const impuestos = Array.isArray(datos.impuestos) ? datos.impuestos : [];
        if (!impuestosEditadosManualmente && baseSinCambiosManuales && impuestos.length) {
          rows.replaceChildren();
          impuestos.forEach(impuesto => addRow(impuesto));
          impuestosAplicados = true;
          impuestosAutollenados = true;
        } else if (!impuestosEditadosManualmente && baseSinCambiosManuales && datos.subtotal && datos.iva && Number(parseMoney(datos.iva)) > 0) {
          // Respaldo: si OCR devolvió subtotal e IVA pero sin fila en `impuestos`, intenta empatar tarifa estándar.
          const subC = toCents(datos.subtotal), ivaC = toCents(datos.iva);
          const matched = [19, 5].find(r => {
            const calc = calcPctHalfUp(subC, BigInt(r) * 10000n);
            const diff = ivaC - calc;
            return (diff < 0n ? -diff : diff) <= TOLERANCIA_CENTS;
          });
          if (matched !== undefined) {
            rows.replaceChildren();
            addRow({ tipo: 'IVA', tarifa: String(matched), base: 'subtotal', valor_declarado: centsToCanonical(ivaC) });
            impuestosAplicados = true;
            impuestosAutollenados = true;
          }
        } else if (!impuestosEditadosManualmente && baseSinCambiosManuales && impuestosAutollenados) {
          rows.replaceChildren();
          addRow();
          impuestosAutollenados = false;
        }
        update();

        const advertencias = Array.isArray(datos.advertencias) ? datos.advertencias : [];
        if (!camposLlenados && !impuestosAplicados) {
          estadoExtraccion.textContent = camposProtegidos
            ? 'Se detectaron datos, pero se conservaron los campos que ya tenían información o edición manual.'
            : 'No se detectaron campos para autocompletar. Puedes continuar diligenciándolos manualmente.';
          if (datos.total) estadoExtraccion.textContent += ` Total leído: $${datos.total} COP.`;
          if (advertencias.length) estadoExtraccion.textContent += ' ' + advertencias.join(' ');
          return;
        }
        const metodo = { pdf_texto: 'PDF con texto', pdf_ocr: 'PDF con OCR', imagen_ocr: 'imagen con OCR', excel: 'Excel', csv: 'CSV' }[datos.metodo_extraccion] || 'documento';
        let mensaje = `Datos detectados desde ${metodo}. Revisa la información y los valores antes de guardar.`;
        if (camposProtegidos) mensaje += ' Se conservaron los campos que ya tenían información o edición manual.';
        if (datos.total && !datos.subtotal && (datos.impuestos_detectados || []).length) mensaje += ' No se identificó subtotal; verifica el valor base y los impuestos.';
        if (datos.total && !datos.subtotal && !(datos.impuestos_detectados || []).length) mensaje += ' Como no se detectaron impuestos, se usó el total como base; verifica el resumen.';
        if (datos.total) mensaje += ` Total leído: $${datos.total} COP.`;
        if (datos.iva && !impuestosAplicados) mensaje += ` IVA leído: $${datos.iva} COP; confirma su tarifa en el detalle de impuestos.`;
        if (advertencias.length) mensaje += ' ' + advertencias.join(' ');
        estadoExtraccion.dataset.revision = datos.requiere_revision_ocr ? '1' : '0';
        estadoExtraccion.textContent = mensaje;
      } catch (error) {
        if (intento !== intentoExtraccion) return;
        estadoExtraccion.textContent = error.message || 'No fue posible analizar el archivo. Puedes continuar manualmente.';
      }
    };
    inputArchivo?.addEventListener('change', extraerDocumento);

    let modo = 'legalizar';
    const modoInput = $('#modo-envio', form);
    $$('[data-modo]', form).forEach(b => b.addEventListener('click', () => {
      modo = b.dataset.modo;
      if (modoInput) modoInput.value = modo;
    }));

    form.addEventListener('submit', e => {
      const obligatorios = ['fecha_emision', 'fecha_legalizacion', 'numero_factura', 'nit_proveedor', 'nombre_proveedor', 'descripcion', 'forma_pago', 'valor_total'];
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
        U.toast('Listo para la siguiente factura: conservé fecha y datos del proveedor.');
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
    ['fecha_emision', 'numero_factura', 'nit_proveedor', 'nombre_proveedor', 'descripcion', 'valor_total'].forEach(k => (f[k].value = d[k] || ''));
    f.forma_pago.value = d.formaPago || '';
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
