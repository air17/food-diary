// The browser owns installation; no prompt, tracking or persistence on page load.
let installPrompt;
const displayMode = window.matchMedia("(display-mode: standalone)");
function refresh() {
  document.querySelectorAll("portion-install").forEach((item) => item.render());
}
window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installPrompt = event;
  refresh();
});
window.addEventListener("appinstalled", () => { installPrompt = null; refresh(); });
displayMode.addEventListener("change", refresh);
class PortionInstall extends HTMLElement {
  connectedCallback() { this.render(); }
  render() {
    const title = document.createElement("h2");
    title.textContent = "Приложение «Порция»";
    const text = document.createElement("p");
    text.className = "small";
    this.replaceChildren(title, text);
    if (displayMode.matches || navigator.standalone) {
      text.textContent = "Дневник открыт как приложение. Для работы нужен интернет.";
    } else if (!window.isSecureContext) {
      text.textContent = "Для установки открой дневник по HTTPS.";
    } else if (installPrompt) {
      text.textContent = "Открывай дневник с главного экрана в отдельном окне.";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn";
      button.textContent = "Установить приложение";
      button.onclick = async () => {
        const prompt = installPrompt;
        installPrompt = null;
        if (!prompt) return;
        try { await prompt.prompt(); await prompt.userChoice; }
        catch { /* The browser can dismiss or invalidate a saved prompt. */ }
        refresh();
      };
      this.append(button);
    } else if (/iPad|iPhone|iPod/.test(navigator.userAgent) ||
               (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)) {
      text.textContent = "В Safari нажми «Поделиться» → «На экран Домой».";
    } else {
      text.textContent = "В меню браузера выбери «Установить приложение» или «Добавить на главный экран», если такой пункт доступен.";
    }
  }
}
customElements.define("portion-install", PortionInstall);
if (window.isSecureContext && "serviceWorker" in navigator) {
  // A new release takes effect on a normal subsequent launch. No forced reload
  // while a user is editing a meal, saving a label, or awaiting Codex.
  navigator.serviceWorker.register("/sw.js", {scope: "/", updateViaCache: "none"}).catch(() => {});
}
