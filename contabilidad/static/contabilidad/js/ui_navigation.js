(function () {
  const U = window.UTIPEC = window.UTIPEC || { urls: {} };

  function vistaId(id) {
    if (!id) return null;
    if (document.getElementById(id)) return id;
    return document.getElementById('vista-' + id) ? 'vista-' + id : null;
  }

  function mostrarSeccion(id, enlace, scrollSelector) {
    const targetId = vistaId(id);
    if (!targetId) return;
    document.querySelectorAll('.vista, .seccion-panel').forEach(panel => panel.classList.remove('activa'));
    document.getElementById(targetId).classList.add('activa');
    document.querySelectorAll('.nav a[data-target]').forEach(item => item.classList.remove('activo'));
    if (enlace) enlace.classList.add('activo');
    document.dispatchEvent(new CustomEvent('vista:cambio', {
      detail: targetId.replace(/^vista-/, '')
    }));
    if (scrollSelector) {
      document.querySelector(scrollSelector)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  U.mostrar = (id, scrollSelector) => mostrarSeccion(id, null, scrollSelector);
  U.toast = (text, type) => {
    const stack = document.getElementById('toast-stack');
    if (!stack) return;
    const toast = document.createElement('div');
    toast.className = 'toast' + (type === 'error' ? ' error' : '');
    toast.textContent = text;
    stack.appendChild(toast);
    window.setTimeout(() => toast.remove(), 4500);
  };
  U.openModal = id => document.getElementById(id)?.classList.add('abierto');
  U.closeModal = modal => modal?.classList.remove('abierto');
  U.post = url => fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]')?.value || '' }
  });

  window.toggleSidebar = () => {
    const mobile = window.matchMedia('(max-width: 900px)').matches;
    const body = document.body;
    if (mobile) {
      body.classList.remove('sidebar-collapsed');
      body.classList.toggle('sidebar-open');
    } else {
      body.classList.remove('sidebar-open');
      body.classList.toggle('sidebar-collapsed');
    }
    const button = document.getElementById('btn-burger');
    const visible = mobile ? body.classList.contains('sidebar-open') : !body.classList.contains('sidebar-collapsed');
    button?.setAttribute('aria-expanded', String(visible));
    button?.setAttribute('aria-pressed', String(visible));
  };
  window.mostrarSeccion = mostrarSeccion;

  function validarObligatorios(form) {
    let primero;
    form.querySelectorAll('input[required], select[required], textarea[required]').forEach(field => {
      if (field.disabled || field.type === 'hidden') return;
      const vacio = !String(field.value || '').trim();
      field.classList.toggle('campo-obligatorio-error', vacio);
      if (vacio && !primero) primero = field;
    });
    return primero;
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('form').forEach(form => {
      form.addEventListener('input', event => {
        if (event.target.matches('input[required], select[required], textarea[required]') && String(event.target.value || '').trim()) {
          event.target.classList.remove('campo-obligatorio-error');
        }
      });
      form.addEventListener('change', event => {
        if (event.target.matches('input[required], select[required], textarea[required]') && String(event.target.value || '').trim()) {
          event.target.classList.remove('campo-obligatorio-error');
        }
      });
      form.addEventListener('submit', event => {
        const primero = validarObligatorios(form);
        if (primero) {
          event.preventDefault();
          primero.focus();
        }
      }, true);
    });
    const burger = document.getElementById('btn-burger');
    const back = document.getElementById('btn-back');
    const path = window.location.pathname.replace(/\/+$/, '/') || '/';
    const search = new URLSearchParams(window.location.search);
    const secondaryPaths = new Set([
      '/campo/mis-consumos/', '/campo/historial/', '/campo/notificaciones/', '/campo/perfil/'
    ]);
    const isAdminSecondary = path === '/administracion/' && location.hash && location.hash !== '#sec-dashboard';
    const isSecondary = secondaryPaths.has(path) || search.has('seccion') || isAdminSecondary;
    if (back) {
      const fallback = path.startsWith('/campo/') ? '/campo/' : path.startsWith('/contabilidad/') ? '/contabilidad/' : '/administracion/';
      back.href = fallback;
      back.hidden = !isSecondary;
    }
    burger?.setAttribute('aria-expanded', 'true');
    burger?.setAttribute('aria-pressed', 'true');
    burger?.addEventListener('click', window.toggleSidebar);
    document.addEventListener('click', event => {
      const sidebar = document.getElementById('sidebar');
      const mobile = window.matchMedia('(max-width: 900px)').matches;
      if (mobile && document.body.classList.contains('sidebar-open') && sidebar &&
          !sidebar.contains(event.target) && !burger?.contains(event.target)) {
        document.body.classList.remove('sidebar-open');
        burger?.setAttribute('aria-expanded', 'false');
      }
    });
    document.querySelectorAll('[data-target][href^="#"]').forEach(link => {
      link.addEventListener('click', event => {
        event.preventDefault();
        mostrarSeccion(link.dataset.target, link, link.dataset.scroll);
        document.body.classList.remove('sidebar-open');
      });
    });
    document.querySelectorAll('[data-modal-close]').forEach(button => {
      button.addEventListener('click', () => U.closeModal(button.closest('.modal')));
    });
    document.querySelectorAll('.modal').forEach(modal => {
      modal.addEventListener('click', event => {
        if (event.target === modal) U.closeModal(modal);
      });
    });
    const initial = location.hash.replace(/^#/, '') || 'inicio';
    const initialLink = document.querySelector(`.nav a[data-target="${initial}"]`);
    if (vistaId(initial)) {
      mostrarSeccion(initial, initialLink);
    } else if (!document.querySelector('.vista.activa')) {
      document.querySelector('.vista')?.classList.add('activa');
    }

    const panelHash = location.hash.replace(/^#/, '') || document.getElementById('assistant-section-state')?.dataset.section || document.getElementById('admin-section-state')?.dataset.section || '';
    const panel = panelHash && document.getElementById(panelHash);
    if (panel?.classList.contains('seccion-panel')) {
      document.querySelectorAll('.seccion-panel').forEach(item => item.classList.remove('activa'));
      panel.classList.add('activa');
      const panelLink = document.querySelector(`.nav a[href$="#${panelHash}"]`);
      if (panelLink) {
        document.querySelectorAll('.nav a').forEach(item => item.classList.remove('activo'));
        panelLink.classList.add('activo');
      }
    } else if (document.querySelector('.seccion-panel')) {
      document.querySelector('.seccion-panel')?.classList.add('activa');
    }

    if (location.hash === '#form-consumo') {
      window.setTimeout(() => document.getElementById('form-consumo')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 80);
    }
  });

  // El navegador puede restaurar una página privada desde bfcache al pulsar
  // "Atrás". Se fuerza una nueva petición para validar la sesión vigente.
  window.addEventListener('pageshow', event => {
    if (event.persisted) window.location.reload();
  });
})();
