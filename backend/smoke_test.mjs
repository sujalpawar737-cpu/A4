import { JSDOM } from "jsdom";

const routes = ["/", "/assets", "/assets/CNC-01", "/alerts", "/scenarios", "/models", "/data-room", "/trust"];
const dom = new JSDOM(`<!doctype html><html><body><div id="root"></div></body></html>`, {
  url: "http://127.0.0.1:5173/", pretendToBeVisual: true,
});
const { window } = dom;
global.window = window; global.document = window.document;
Object.defineProperty(global, "navigator", { value: window.navigator, configurable: true });
global.HTMLElement = window.HTMLElement;
global.Element = window.Element;
global.Node = window.Node;
global.getComputedStyle = window.getComputedStyle;
global.requestAnimationFrame = (cb) => setTimeout(cb, 16);
global.cancelAnimationFrame = clearTimeout;
global.ResizeObserver = class { observe(){} unobserve(){} disconnect(){} };
window.ResizeObserver = global.ResizeObserver;
global.matchMedia = () => ({ matches:false, addListener(){}, removeListener(){}, addEventListener(){}, removeEventListener(){} });
window.matchMedia = global.matchMedia;
global.IS_REACT_ACT_ENVIRONMENT = false;
// route fetch to the real backend
const realFetch = (await import("node:http")) && null;
const origFetch = global.fetch;
global.fetch = (url, opts) => {
  const u = String(url);
  const target = u.startsWith("/api") ? `http://127.0.0.1:8000${u}` : u;
  return origFetch(target, opts);
};
window.fetch = global.fetch;

const React = (await import("react")).default;
const { createRoot } = await import("react-dom/client");
const { BrowserRouter } = await import("react-router-dom");
const App = (await import(new URL("../dist/ssr/app.js", import.meta.url).pathname)).default;

let errors = [];
const origErr = console.error;
console.error = (...a) => { errors.push(a.map(String).join(" ")); origErr(...a); };
window.addEventListener("error", (e) => errors.push("window error: " + e.message));

for (const route of routes) {
  errors.length = 0;
  window.history.pushState({}, "", route);
  const el = window.document.createElement("div");
  window.document.body.appendChild(el);
  const root = createRoot(el);
  try { root.render(React.createElement(BrowserRouter, null, React.createElement(App))); }
  catch (e) { errors.push("render threw: " + e.message); }
  await new Promise((r) => setTimeout(r, 2200));
  const text = el.textContent || "";
  // exercise any modal-opening control the page exposes
  const clickable = el.querySelectorAll("button");
  for (const b of clickable) {
    const label = (b.textContent || "").toLowerCase();
    if (label.includes("brief") || label.includes("evidence") || label.includes("run scenario")) {
      try { b.click(); } catch (e) { errors.push("click threw: " + e.message); }
      await new Promise((r) => setTimeout(r, 1200));
      console.log("   clicked:", label, "→ modal present:", !!el.querySelector(".modal-back"));
      break;
    }
  }
  const bad = errors.filter((e) => !/act\(|not wrapped in act|Warning: Each child|unique "key"/.test(e));
  console.log(`${route.padEnd(18)} chars=${String(text.length).padStart(6)}  ${bad.length ? "ERRORS: " + bad.slice(0,2).join(" | ").slice(0,300) : "ok"}`);
  console.log("   sample:", text.replace(/\s+/g," ").slice(0, 150));
  root.unmount();
  el.remove();
}
process.exit(0);
