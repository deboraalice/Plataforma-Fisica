/* FísicaFlow — modo de acessibilidade visual
 *
 * Carregado no <head> (sem defer) para aplicar o modo antes de a página ser
 * desenhada e evitar o "piscar" do visual padrão.
 *
 * Fonte da preferência:
 *   - usuário logado: valor salvo no banco (atributo data-a11y-server no <html>),
 *     que também é copiado para o localStorage;
 *   - visitante (telas de login/cadastro): valor do localStorage.
 */
(function () {
  'use strict';

  var CHAVE = 'ff-a11y';
  var VALIDOS = ['padrao', 'contraste-escuro', 'contraste-claro', 'cinza',
                 'protanopia', 'deuteranopia', 'tritanopia'];
  var root = document.documentElement;

  var forcouTema = false;
  var temaAnterior = null;

  /* Os modos de alto contraste forçam o tema escuro/claro correspondente;
     ao voltar para outro modo, restauramos o tema que estava ativo. */
  function aplicar(modo) {
    if (VALIDOS.indexOf(modo) < 0) modo = 'padrao';

    var forcado = modo === 'contraste-escuro' ? 'dark'
                : modo === 'contraste-claro' ? 'light' : null;

    if (forcado) {
      if (!forcouTema) {
        temaAnterior = root.getAttribute('data-theme');
        forcouTema = true;
      }
      root.setAttribute('data-theme', forcado);
    } else if (forcouTema) {
      if (temaAnterior) root.setAttribute('data-theme', temaAnterior);
      else root.removeAttribute('data-theme');
      forcouTema = false;
    }

    if (modo === 'padrao') root.removeAttribute('data-a11y');
    else root.setAttribute('data-a11y', modo);
  }

  function guardarLocal(modo) {
    try { localStorage.setItem(CHAVE, modo); } catch (e) { /* sem storage */ }
  }

  var FF = window.FF = window.FF || {};
  FF.a11y = { aplicar: aplicar, guardarLocal: guardarLocal, modos: VALIDOS };

  var modo = root.getAttribute('data-a11y-server');
  try {
    if (modo) localStorage.setItem(CHAVE, modo);
    else modo = localStorage.getItem(CHAVE);
  } catch (e) { /* sem storage */ }

  aplicar(modo || 'padrao');
})();