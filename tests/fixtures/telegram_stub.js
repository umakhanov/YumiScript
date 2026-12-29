// A LOCAL stand-in for Telegram's bridge script (https://telegram.org/js/telegram-web-app.js), for the tests and for working on the page in a plain browser.
// It only implements the part of window.Telegram.WebApp that the Mini App uses, with the same names and behaviour.  It is NOT served by the application:
// the tests answer the request for the real script URL with this file, and set window.__TG_STUB first (initData, themeParams, colorScheme).
// Test helpers live under WebApp.__test (clickMain, clickBack, setTheme); the page never calls them.
(function () {
  'use strict';
  var cfg = window.__TG_STUB || {};
  var listeners = {};
  var clicks = {main: [], back: []};
  function emit(name) { (listeners[name] || []).slice().forEach(function (f) { f(); }); }
  function button(kind) {
    return {
      text: '', isVisible: false, isActive: true, isProgressVisible: false,
      setText: function (t) { this.text = t; return this; },
      show: function () { this.isVisible = true; return this; },
      hide: function () { this.isVisible = false; return this; },
      enable: function () { this.isActive = true; return this; },
      disable: function () { this.isActive = false; return this; },
      showProgress: function () { this.isProgressVisible = true; return this; },
      hideProgress: function () { this.isProgressVisible = false; return this; },
      onClick: function (f) { clicks[kind].push(f); return this; },
      offClick: function (f) { clicks[kind] = clicks[kind].filter(function (g) { return g !== f; }); return this; }
    };
  }
  var wa = {
    initData: cfg.initData || '',
    initDataUnsafe: cfg.initDataUnsafe || {},
    version: '7.10', platform: 'tdesktop',
    colorScheme: cfg.colorScheme || 'light',
    themeParams: cfg.themeParams || {},
    isExpanded: false, viewportHeight: window.innerHeight,
    headerColor: '', backgroundColor: '', readyCalls: 0, haptics: [],
    ready: function () { this.readyCalls++; },
    expand: function () { this.isExpanded = true; },
    close: function () {},
    setHeaderColor: function (c) { this.headerColor = c; },
    setBackgroundColor: function (c) { this.backgroundColor = c; },
    onEvent: function (name, f) { (listeners[name] = listeners[name] || []).push(f); },
    offEvent: function (name, f) { listeners[name] = (listeners[name] || []).filter(function (g) { return g !== f; }); },
    MainButton: button('main'),
    BackButton: button('back'),
    HapticFeedback: {
      notificationOccurred: function (t) { wa.haptics.push(t); },
      impactOccurred: function (t) { wa.haptics.push(t); }
    },
    __test: {
      clickMain: function () { clicks.main.slice().forEach(function (f) { f(); }); },
      clickBack: function () { clicks.back.slice().forEach(function (f) { f(); }); },
      setTheme: function (params, scheme) { wa.themeParams = params; if (scheme) wa.colorScheme = scheme; emit('themeChanged'); }
    }
  };
  window.Telegram = {WebApp: wa};
})();
