document.addEventListener('DOMContentLoaded', () => {
    const $ = id => document.getElementById(id);
    const fileExtension = name => {
        const clean = String(name || '').split(/[?#]/, 1)[0];
        const match = clean.match(/\.([a-z0-9]+)$/i);
        return match ? match[1].toLowerCase() : '';
    };
    const formatXml = source => {
        const parsed = new DOMParser().parseFromString(source, 'application/xml');
        if (parsed.querySelector('parsererror')) throw new Error('El XML no tiene un formato válido.');
        const serialized = new XMLSerializer().serializeToString(parsed);
        let depth = 0;
        return serialized.replace(/>\s*</g, '>\n<').split('\n').map(part => {
            const line = part.trim();
            if (!line) return '';
            if (/^<\//.test(line)) depth = Math.max(0, depth - 1);
            const formatted = `${'  '.repeat(depth)}${line}`;
            if (/^<[^!?/][^>]*[^/]?>$/.test(line) && !/^<[^>]+>[^<]+<\//.test(line)) depth += 1;
            return formatted;
        }).filter(Boolean).join('\n');
    };

    document.querySelectorAll('.btn-ver-detalle').forEach(button => {
        button.addEventListener('click', () => {
            const panel = $('panelDetalle');
            panel.style.display = 'block';
            $('det_titulo_id').textContent = button.dataset.id;
            $('det_consumo_id').value = button.dataset.id;
            $('det_usuario').textContent = button.dataset.usuario;
            $('det_identificacion').textContent = button.dataset.identificacion || '—';
            $('det_correo').textContent = button.dataset.correo || '—';
            $('det_telefono').textContent = button.dataset.telefono || '—';
            $('det_direccion').textContent = button.dataset.direccion || '—';
            $('det_lugar_trabajo').textContent = button.dataset.lugarTrabajo || '—';
            $('det_cargo').textContent = button.dataset.cargo || '—';
            $('det_area').textContent = button.dataset.area || '—';
            $('det_punto_atencion').textContent = button.dataset.puntoAtencion || '—';
            $('det_rol').textContent = button.dataset.rol || '—';
            $('det_estado_usuario').textContent = button.dataset.estadoUsuario || '—';
            $('det_fecha').textContent = button.dataset.fecha;
            $('det_concepto').textContent = button.dataset.concepto;
            $('det_centro').textContent = button.dataset.centro;
            $('det_concepto_id').value = button.dataset.conceptoId || '';
            $('det_centro_costo_id').value = button.dataset.centroCostoId || '';
            const conceptoSelect = $('det_concepto_id');
            const centroSelect = $('det_centro_costo_id');
            const actualizarClasificacion = () => {
                $('det_concepto').textContent = conceptoSelect.selectedOptions[0]?.textContent.trim() || '—';
                $('det_centro').textContent = centroSelect.selectedOptions[0]?.textContent.trim() || '—';
            };
            conceptoSelect.onchange = actualizarClasificacion;
            centroSelect.onchange = actualizarClasificacion;
            actualizarClasificacion();
            $('det_estado_info').textContent = button.dataset.estado;
            $('det_proveedor_text').textContent = button.dataset.proveedor;
            $('det_nit_text').textContent = button.dataset.nit;
            $('det_factura_text').textContent = button.dataset.factura;

            const rawValue = String(button.dataset.valor || '0').trim().replace(',', '.');
            const numericValue = Number(rawValue);
            const fmtCop = val => {
                const n = Number(String(val ?? '0').trim().replace(',', '.'));
                return Number.isFinite(n)
                    ? new Intl.NumberFormat('es-CO', { style: 'currency', currency: 'COP', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)
                    : '$0,00';
            };
            let fiscal = null;
            try { fiscal = JSON.parse(button.dataset.fiscal || 'null'); } catch (_) { fiscal = null; }
            const subEl = $('det_subtotal_text');
            const impEl = $('det_impuestos_text');
            const retEl = $('det_retenciones_text');
            const netEl = $('det_neto_text');
            const detImpEl = $('det_impuestos_detalle');
            if (fiscal && subEl && impEl && retEl && netEl) {
                subEl.textContent = fmtCop(fiscal.subtotal);
                impEl.textContent = fmtCop(fiscal.impuestos);
                retEl.textContent = fmtCop(fiscal.retenciones);
                netEl.textContent = fmtCop(fiscal.neto);
                $('det_valor_text').textContent = fmtCop(fiscal.total_factura);
                if (detImpEl) {
                    detImpEl.replaceChildren();
                    if (Array.isArray(fiscal.detalle) && fiscal.detalle.length) {
                        fiscal.detalle.forEach(item => {
                            const line = document.createElement('div');
                            line.style.display = 'flex';
                            line.style.justifyContent = 'space-between';
                            line.style.padding = '2px 0';
                            const signo = item.signo > 0 ? '+' : '−';
                            const left = document.createElement('span');
                            left.textContent = `${item.tipo} (${item.tarifa}%) · base ${fmtCop(item.base)}`;
                            const right = document.createElement('strong');
                            right.textContent = `${signo}${fmtCop(item.valor)}`;
                            line.append(left, right);
                            detImpEl.appendChild(line);
                        });
                    }
                    if (fiscal.cuadra === false) {
                        const warn = document.createElement('div');
                        warn.style.color = '#b42318';
                        warn.style.fontWeight = '700';
                        warn.style.marginTop = '4px';
                        warn.textContent = 'Atención: subtotal + impuestos no coincide con valor total guardado.';
                        detImpEl.appendChild(warn);
                    }
                }
            } else {
                $('det_valor_text').textContent = Number.isFinite(numericValue) ? fmtCop(numericValue) : '$0,00';
                if (subEl) subEl.textContent = '—';
                if (impEl) impEl.textContent = '—';
                if (retEl) retEl.textContent = '—';
                if (netEl) netEl.textContent = '—';
                if (detImpEl) detImpEl.replaceChildren();
            }
            $('det_factura').value = button.dataset.factura || '';
            $('det_nit').value = button.dataset.nit || '';
            $('det_proveedor').value = button.dataset.proveedor || '';
            $('det_valor').value = Number.isFinite(numericValue) ? numericValue.toFixed(2) : '';

            const image = $('imagenSoporte');
            const frame = $('frameSoporte');
            const xml = $('xmlSoporte');
            const state = $('visorEstado');
            const fallback = $('visorFallback');
            const link = $('linkDescarga');
            const name = $('nombreSoporte');
            const counter = $('contadorSoporte');
            const previous = $('soporteAnterior');
            const next = $('soporteSiguiente');
            let supports = [];
            try { supports = JSON.parse(button.dataset.soportes || '[]'); } catch (_) { supports = []; }
            let current = 0;
            let renderId = 0;
            let pdfTimer;

            const hidePreviews = () => {
                image.hidden = true;
                frame.hidden = true;
                xml.hidden = true;
                state.hidden = true;
                fallback.hidden = true;
                image.removeAttribute('src');
                frame.removeAttribute('src');
                xml.textContent = '';
                clearTimeout(pdfTimer);
            };
            const showFallback = (message, id) => {
                if (id !== renderId) return;
                fallback.textContent = message;
                fallback.hidden = false;
            };
            const showSupport = async index => {
                const id = ++renderId;
                hidePreviews();
                const support = supports[index];
                if (!support || !support.url) {
                    state.textContent = supports.length ? 'El archivo no está disponible.' : 'Soporte depurado o no adjuntado.';
                    state.hidden = false;
                    name.textContent = 'Soporte no disponible';
                    counter.textContent = `0 / ${supports.length}`;
                    link.removeAttribute('href');
                    link.style.display = 'none';
                    previous.hidden = next.hidden = true;
                    return;
                }

                name.textContent = support.nombre || 'Soporte adjunto por el funcionario';
                counter.textContent = `${index + 1} / ${supports.length}`;
                link.href = support.url;
                link.style.display = 'inline-flex';
                previous.hidden = next.hidden = supports.length < 2;
                const extension = fileExtension(support.nombre || support.url);

                if (['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp'].includes(extension)) {
                    image.hidden = false;
                    image.onerror = () => showFallback('No fue posible cargar la imagen. Usa “Abrir documento completo”.', id);
                    image.src = support.url;
                } else if (extension === 'pdf') {
                    frame.hidden = false;
                    frame.onload = () => { clearTimeout(pdfTimer); fallback.hidden = true; };
                    frame.onerror = () => showFallback('El navegador no pudo mostrar el PDF aquí. Usa “Abrir documento completo”.', id);
                    frame.src = `${support.url}#toolbar=1&navpanes=0`;
                    pdfTimer = setTimeout(() => showFallback('Si la vista PDF no aparece, usa “Abrir documento completo”.', id), 5000);
                } else if (extension === 'xml') {
                    try {
                        const response = await fetch(support.url, { credentials: 'same-origin' });
                        if (!response.ok) throw new Error(`HTTP ${response.status}`);
                        const source = await response.text();
                        if (id !== renderId) return;
                        xml.textContent = formatXml(source);
                        xml.hidden = false;
                    } catch (_) {
                        showFallback('No fue posible cargar o interpretar el XML. Usa “Abrir documento completo”.', id);
                    }
                } else {
                    state.textContent = extension
                        ? `No hay vista previa disponible para archivos .${extension}. Usa “Abrir documento completo”.`
                        : 'Formato de archivo desconocido. Usa “Abrir documento completo”.';
                    state.hidden = false;
                }
            };

            previous.onclick = () => { current = (current - 1 + supports.length) % supports.length; showSupport(current); };
            next.onclick = () => { current = (current + 1) % supports.length; showSupport(current); };
            showSupport(current);
            panel.scrollIntoView({ behavior: 'smooth' });
        });
    });
});
