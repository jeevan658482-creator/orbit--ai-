const theme = document.querySelector("#themeToggle");
theme.addEventListener("click", () => {
  const light = document.documentElement.dataset.theme === "dark";
  document.documentElement.dataset.theme = light ? "light" : "dark";
  theme.textContent = light ? "☾" : "☼";
  theme.setAttribute("aria-label", light ? "Switch to dark theme" : "Switch to light theme");
});

const buttons = document.querySelectorAll("[data-mode]");
function showMode(mode) {
  for (const button of buttons) {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
  }
  for (const view of document.querySelectorAll("[data-view]")) {
    view.hidden = view.dataset.view !== mode;
  }
}
for (const button of buttons) {
  button.addEventListener("click", () => showMode(button.dataset.mode));
}
showMode("chat");
