/**
 * render-libs.js — loaded by the post-processor injection in content_generator.py
 * Renders any missed markdown / math on pages that Gemini generated before
 * these libraries were required.
 *
 * This file is NOT used by newly generated chapters (they include the libs
 * inline). It's a fallback for already-generated content.
 */
(function () {
  // marked — render explicit containers, then auto-detect raw markdown in leaf nodes
  function renderMarkdown() {
    if (typeof marked === 'undefined') return;

    // Explicit containers
    document.querySelectorAll('[data-md], .markdown').forEach(el => {
      el.innerHTML = marked.parse(el.dataset.md || el.textContent);
    });

    // Auto-detect: leaf elements whose text contains markdown syntax
    const MD_PATTERN = /(\*\*|__|\*[^*]|_[^_]|`[^`]|\[.+?\]\()/;
    document.querySelectorAll('p, li, td, th, span, div').forEach(el => {
      if (el.children.length > 0) return;
      const text = el.textContent || '';
      if (!MD_PATTERN.test(text)) return;
      let rendered = marked.parse(text).trim();
      if (rendered.startsWith('<p>') && rendered.endsWith('</p>')) {
        rendered = rendered.slice(3, -4);
      }
      el.innerHTML = rendered;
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
