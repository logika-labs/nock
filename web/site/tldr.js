// The TL;DR switches of the idea and Get started (data-tldr-section): on, the short form, as every
// visit opens; off, the full one. Nothing is kept: the privacy page promises the legal pages' switch
// is the only thing the site stores. Without script both forms show and the switches stay hidden.
(() => {
  "use strict";
  function start() {
    for (const section of document.querySelectorAll("[data-tldr-section]")) {
      const toggle = section.querySelector(".switch");
      const show = on => {
        section.dataset.tldr = on ? "on" : "off";
        toggle.setAttribute("aria-checked", String(on));
      };
      show(true);
      section.querySelector(".tldr-control").hidden = false;
      toggle.addEventListener("click", () => show(section.dataset.tldr !== "on"));
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
