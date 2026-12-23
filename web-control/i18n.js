/* FD21C 控制台 · 轻量多语言运行时（web-control）。
 * Licensed under Apache-2.0, see ../LICENSE.
 *
 * 经典脚本，不依赖打包器。浏览器中挂到 window.FD21C_I18N 与全局 t；
 * 在没有 window / localStorage / navigator / querySelectorAll 的环境
 * （如 Node 的 vm 单元测试）中必须静默回落到默认语言，绝不抛错。
 * 词条由 i18n-strings.js 调用 FD21C_I18N.register({zh:{...}, en:{...}}) 注入；
 * 页面加载完成后本运行时会自动 applyStatic() + wireToggles()，无需页面额外接线。
 * 动态渲染的文案由各脚本调用全局 t(key, vars) 取值，并可用 onChange 重绘。 */
'use strict';
(function (root) {
  var SUPPORTED = ['zh', 'en'];
  var DEFAULT = 'zh';
  var STORE_KEY = 'fd21c-lang';
  var dict = {zh: {}, en: {}};
  var listeners = [];
  var current = DEFAULT;

  function readStored() {
    try {
      if (typeof localStorage !== 'undefined') {
        var value = localStorage.getItem(STORE_KEY);
        if (value && SUPPORTED.indexOf(value) >= 0) return value;
      }
    } catch (error) { /* 隐私模式或禁用存储时忽略。 */ }
    return null;
  }
  function fromNavigator() {
    try {
      if (typeof navigator !== 'undefined' && navigator.language) {
        return navigator.language.toLowerCase().indexOf('zh') === 0 ? 'zh' : 'en';
      }
    } catch (error) { /* 读取失败按默认处理。 */ }
    return null;
  }
  function detect() { return readStored() || fromNavigator() || DEFAULT; }

  // register({zh:{key:value,...}, en:{...}})，可多次调用，按语言合并。
  function register(tables) {
    if (!tables) return;
    for (var i = 0; i < SUPPORTED.length; i++) {
      var lang = SUPPORTED[i];
      var table = tables[lang];
      if (!table) continue;
      dict[lang] = dict[lang] || {};
      for (var key in table) if (Object.prototype.hasOwnProperty.call(table, key)) dict[lang][key] = table[key];
    }
  }

  // t(key) 返回当前语言文案；缺失则回落默认语言，再回落键名本身。
  // t(key, {name: 'x'}) 会把文案中的 {name} 替换为对应值。
  function t(key, vars) {
    var table = dict[current] || {};
    var text = Object.prototype.hasOwnProperty.call(table, key) ? table[key] : null;
    if (text == null) {
      var base = dict[DEFAULT] || {};
      text = Object.prototype.hasOwnProperty.call(base, key) ? base[key] : key;
    }
    if (vars) {
      text = String(text).replace(/\{(\w+)\}/g, function (whole, name) {
        return vars[name] != null ? vars[name] : whole;
      });
    }
    return text;
  }

  // 用 data-i18n* 属性批量填充静态 DOM。无 querySelectorAll 的环境直接跳过。
  function applyStatic(docRoot) {
    var doc = docRoot || (typeof document !== 'undefined' ? document : null);
    if (!doc || typeof doc.querySelectorAll !== 'function') return;
    doc.querySelectorAll('[data-i18n]').forEach(function (node) {
      node.textContent = t(node.getAttribute('data-i18n'));
    });
    doc.querySelectorAll('[data-i18n-html]').forEach(function (node) {
      node.innerHTML = t(node.getAttribute('data-i18n-html'));
    });
    // data-i18n-attr="placeholder:key;aria-label:key2;title:key3"
    doc.querySelectorAll('[data-i18n-attr]').forEach(function (node) {
      node.getAttribute('data-i18n-attr').split(';').forEach(function (pair) {
        var parts = pair.split(':');
        if (parts.length === 2) node.setAttribute(parts[0].trim(), t(parts[1].trim()));
      });
    });
    if (doc.documentElement) doc.documentElement.setAttribute('lang', current === 'zh' ? 'zh-CN' : 'en');
    if (typeof doc.title === 'string' && dict[current] && dict[current]['doc.title']) doc.title = t('doc.title');
  }

  function notify() { for (var i = 0; i < listeners.length; i++) try { listeners[i](current); } catch (error) { /* 监听器错误不影响切换。 */ } }

  function setLang(lang) {
    if (SUPPORTED.indexOf(lang) < 0 || lang === current) return;
    current = lang;
    try { if (typeof localStorage !== 'undefined') localStorage.setItem(STORE_KEY, lang); } catch (error) { /* 忽略存储失败。 */ }
    applyStatic();
    notify();
  }
  function onChange(fn) { if (typeof fn === 'function') listeners.push(fn); }

  // 自动接管带 data-i18n-toggle 的语言切换控件（需要真实 DOM 事件支持）。
  function wireToggles() {
    if (typeof document === 'undefined' || typeof document.querySelectorAll !== 'function') return;
    document.querySelectorAll('[data-i18n-toggle]').forEach(function (node) {
      if (typeof node.addEventListener !== 'function') return;
      var paint = function () {
        for (var i = 0; i < SUPPORTED.length; i++) {
          var lang = SUPPORTED[i];
          var pressed = lang === current;
          if (node.id === 'lang-' + lang || node.getAttribute('data-i18n-toggle') === lang) {
            node.setAttribute('aria-pressed', String(pressed));
            if (node.classList && node.classList.toggle) node.classList.toggle('is-active', pressed);
          }
        }
      };
      node.addEventListener('click', function () { setLang(node.getAttribute('data-i18n-toggle')); });
      onChange(paint); paint();
    });
  }

  current = detect();

  root.FD21C_I18N = {
    t: t, setLang: setLang, register: register, applyStatic: applyStatic,
    onChange: onChange, wireToggles: wireToggles, SUPPORTED: SUPPORTED,
    get lang() { return current; }
  };
  root.t = t;

  // 页面环境下自动初始化：DOM 就绪后填充静态文案并接管语言开关。
  function boot() { applyStatic(); wireToggles(); }
  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
    else boot();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
