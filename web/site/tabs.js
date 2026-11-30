// The rounds' tabs (data-tabs-for): a tab shows its panel and hides the rest. The page's address can
// name a panel (/#audit); else the tab the page marks selected opens. Without script every panel shows,
// one after another. Plain script, no dependencies.
(() => {
  "use strict";

  function tabs(group) {
    const buttons = [...group.querySelectorAll("[data-tab]")];
    const panels = [...document.querySelectorAll(`[data-panel-for="${group.dataset.tabsFor}"]`)];
    const choose = (name, focus) => {
      for (const button of buttons) {
        const chosen = button.dataset.tab === name;
        button.setAttribute("aria-selected", String(chosen));
        button.tabIndex = chosen ? 0 : -1;
        if (chosen && focus) button.focus();
      }
      for (const panel of panels) panel.hidden = panel.dataset.panel !== name;
    };
    for (const button of buttons) {
      const panel = panels.find(each => each.dataset.panel === button.dataset.tab);
      if (!panel) continue;
      button.id = `tab-${button.dataset.tab}`;
      button.setAttribute("aria-controls", panel.id);
      panel.setAttribute("aria-labelledby", button.id);
    }
    group.addEventListener("click", event => {
      const button = event.target.closest("[data-tab]");
      if (button) choose(button.dataset.tab, false);
    });
    group.addEventListener("keydown", event => {
      const index = buttons.findIndex(button => button.getAttribute("aria-selected") === "true");
      const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!move) return;
      event.preventDefault();
      choose(buttons[(index + move + buttons.length) % buttons.length].dataset.tab, true);
    });
    const named = () => buttons.find(button => `#${button.dataset.tab}` === location.hash);
    addEventListener("hashchange", () => {
      const button = named();
      if (button) choose(button.dataset.tab, false);
    });
    const marked = buttons.find(button => button.getAttribute("aria-selected") === "true");
    choose((named() ?? marked ?? buttons[0]).dataset.tab, false);
  }

  function start() {
    for (const group of document.querySelectorAll("[data-tabs-for]")) tabs(group);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
