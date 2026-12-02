/**
 * Regex Droid shareable pattern links (pure, no DOM).
 *
 * Encodes the pattern + flags + code language into a shareable query string
 * (?pattern=&flags=&lang=) and parses it back with strict allowlists.
 * Prefill only — pure client-side render, never touches the network.
 *
 * UMD: works as window.RegexShare in the browser and as a CommonJS module
 * under node for unit tests.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.RegexShare = factory();
  }
}(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var LANGS = ['python', 'javascript', 'rust', 'go', 'php'];
  var FLAGS = ['i', 'm', 's'];

  function isValidPattern(s) {
    if (typeof s !== 'string') return false;
    if (s.length < 1 || s.length > 500) return false;
    // eslint-disable-next-line no-control-regex
    if (/[\x00-\x1f\x7f]/.test(s)) return false;
    try {
      // eslint-disable-next-line no-new
      new RegExp(s);
    } catch (e) {
      return false;
    }
    return true;
  }

  function isValidFlags(s) {
    if (typeof s !== 'string') return false;
    if (s.length > 3) return false;
    for (var i = 0; i < s.length; i++) {
      if (FLAGS.indexOf(s[i]) < 0) return false;
    }
    return true;
  }

  function parseRegexView(search) {
    var p;
    try {
      p = new URLSearchParams(search || '');
    } catch (e) {
      return null;
    }
    var out = {};
    if (p.has('pattern')) {
      var t = p.get('pattern');
      if (isValidPattern(t)) out.pattern = t;
    }
    if (p.has('flags')) {
      var f = p.get('flags');
      if (isValidFlags(f)) out.flags = f;
    }
    if (p.has('lang')) {
      var l = p.get('lang');
      if (LANGS.indexOf(l) >= 0) out.lang = l;
    }
    return Object.keys(out).length ? out : null;
  }

  function buildRegexQuery(o) {
    var p = new URLSearchParams();
    o = o || {};
    if (isValidPattern(o.pattern)) p.set('pattern', o.pattern);
    if (typeof o.flags === 'string' && o.flags.length && isValidFlags(o.flags)) p.set('flags', o.flags);
    if (LANGS.indexOf(o.lang) >= 0) p.set('lang', o.lang);
    return p.toString() ? '?' + p.toString() : '';
  }

  return {
    LANGS: LANGS,
    FLAGS: FLAGS,
    isValidPattern: isValidPattern,
    isValidFlags: isValidFlags,
    parseRegexView: parseRegexView,
    buildRegexQuery: buildRegexQuery
  };
}));
