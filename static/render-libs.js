/**
 * render-libs.js — loaded by the post-processor injection in content_generator.py
 * Renders any missed markdown / math on pages that Gemini generated before
 * these libraries were required.
 *
 * This file is NOT used by newly generated chapters (they include the libs
 * inline). It's a fallback for already-generated content.
 */
(function () {
  // marked — render elements with data-md attribute or .markdown class
  function renderMarkdown() {
    if (typeof marked === 'undefined') return;
    document.querySelectorAll('[data-md], .markdown').forEach(el => {
      const src = el.dataset.md || el.textContent;
      el.innerHTML = marked.parse(src);
    });
  }

  // KaTeX auto-render
  function renderMath() {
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
  }

  renderMarkdown();
  renderMath();
})();
