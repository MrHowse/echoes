// Theme picker shared by the board, the guide and the server pages (see web/theme.css).
// Sets <html data-skin="...">; "auto:<family>" follows the device, or the host page's
// data-theme="light|dark" when there is one. The choice is remembered per browser.
(() => {
  const PAIRS = { github: ["github-light", "github-dark"], solarized: ["solarized-light", "solarized-dark"], vscode: ["vscode-light", "vscode-dark"] };
  const GROUPS = [
    ["Match device", [["auto:github", "GitHub"], ["auto:solarized", "Solarized"], ["auto:vscode", "VS Code"]]],
    ["Light", [["github-light", "GitHub Light"], ["solarized-light", "Solarized Light"], ["vscode-light", "VS Code Light Modern"], ["xcode-light", "Xcode (light)"]]],
    ["Dark", [["github-dark", "GitHub Dark"], ["solarized-dark", "Solarized Dark"], ["vscode-dark", "VS Code Dark Modern"]]],
  ];
  const KNOWN = new Set(GROUPS.flatMap(([, opts]) => opts.map(([v]) => v)));
  const KEY = "race-condition-skin";
  const root = document.documentElement;
  const mq = window.matchMedia ? matchMedia("(prefers-color-scheme: dark)") : null;
  let choice = "auto:github";
  try { const v = localStorage.getItem(KEY); if (KNOWN.has(v)) choice = v; } catch (e) { /* storage blocked: use the default */ }

  const dark = () => {
    const host = root.getAttribute("data-theme");
    if (host === "dark") return true;
    if (host === "light") return false;
    return !!(mq && mq.matches);
  };
  const resolve = (c) => (c.startsWith("auto:") ? (PAIRS[c.slice(5)] || PAIRS.github)[dark() ? 1 : 0] : c);
  const apply = () => { root.dataset.skin = resolve(choice); };
  const pickers = () => document.querySelectorAll("select[data-skin-picker]");

  function wire(sel) {
    if (sel.dataset.wired) return;
    sel.dataset.wired = "1";
    if (!sel.getAttribute("aria-label")) sel.setAttribute("aria-label", "Colour theme");
    sel.classList.add("skinpick");
    sel.innerHTML = GROUPS.map(([g, opts]) => `<optgroup label="${g}">${opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</optgroup>`).join("");
    sel.value = choice;
    sel.addEventListener("change", () => {
      choice = KNOWN.has(sel.value) ? sel.value : "auto:github";
      try { localStorage.setItem(KEY, choice); } catch (e) { /* not remembered, still applied */ }
      apply();
      pickers().forEach((s) => { s.value = choice; });
    });
  }

  apply();
  if (mq && mq.addEventListener) mq.addEventListener("change", apply);
  new MutationObserver(apply).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  const init = () => pickers().forEach(wire);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
  window.RaceTheme = { wire, current: () => root.dataset.skin };
})();
