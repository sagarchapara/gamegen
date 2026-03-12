/**
 * render-libs.js — fallback KaTeX injection for already-generated pages.
 * New pages include KaTeX inline via content_generator._inject_render_libs.
 */
(function () {
  if (typeof renderMathInElement === 'undefined') return;
  renderMathInElement(document.body, {
    delimiters: [
      { left: '$$',  right: '$$',  display: true  },
      { left: '$',   right: '$',   display: false },
      { left: '\\(', right: '\\)', display: false },
      { left: '\\[', right: '\\]', display: true  },
    ],
    throwOnError: false,
  });
})();
