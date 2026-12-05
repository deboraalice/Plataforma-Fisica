/* FísicaFlow — tela de Configurações
 *
 * - Troca o modo de acessibilidade na hora (pré-visualização ao vivo),
 *   guarda no localStorage e salva no banco pela API.
 * - Controla o modal de exclusão de conta.
 */
(function () {
  'use strict';

  var raiz = document.querySelector('[data-a11y-settings]');
  if (!raiz) return;

  /* ---- Acessibilidade ---- */
  var urlSalvar = raiz.dataset.saveUrl;
  var status = raiz.querySelector('[data-a11y-status]');

  raiz.querySelectorAll('input[name="a11y_modo"]').forEach(function (radio) {
    radio.addEventListener('change', function () {
      var modo = radio.value;
      window.FF.a11y.aplicar(modo);
      window.FF.a11y.guardarLocal(modo);
      status.textContent = 'Salvando...';

      window.FF.api('POST', urlSalvar, { modo: modo }).then(function (res) {
        if (res.ok) {
          status.textContent = 'Preferência salva na sua conta. Ela será usada em qualquer dispositivo.';
          window.FF.toast('Modo de exibição salvo.', 'success');
        } else {
          status.textContent = 'O modo foi aplicado neste navegador, mas não foi possível salvá-lo na conta.';
          window.FF.toast(res.data.error || 'Não foi possível salvar o modo de exibição.', 'danger');
        }
      });
    });
  });

  /* ---- Exclusão de conta ---- */
  var dialogo = document.querySelector('[data-modal="delete-account"]');
  if (!dialogo) return;

  document.querySelectorAll('[data-open-delete]').forEach(function (botao) {
    botao.addEventListener('click', function () { dialogo.showModal(); });
  });
  dialogo.querySelectorAll('[data-close]').forEach(function (botao) {
    botao.addEventListener('click', function () { dialogo.close(); });
  });
  dialogo.addEventListener('click', function (e) {
    if (e.target === dialogo) dialogo.close();
  });
  if (dialogo.hasAttribute('data-open-on-load')) dialogo.showModal();
})();