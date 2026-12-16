(function () {
  const root = document.documentElement;
  const themeToggle = document.getElementById("themeToggle");
  const tabButtons = document.querySelectorAll(".tab-btn[data-mode]");
  const previewViews = document.querySelectorAll(".preview-view[data-view]");

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    if (themeToggle) {
      themeToggle.textContent = theme === "dark" ? "Light Theme" : "Dark Theme";
    }
  }

  if (themeToggle) {
    themeToggle.addEventListener("click", function () {
      const current = root.getAttribute("data-theme") === "light" ? "light" : "dark";
      applyTheme(current === "dark" ? "light" : "dark");
    });
  }

  tabButtons.forEach(function (button) {
    button.addEventListener("click", function () {
      const targetMode = button.getAttribute("data-mode");
      tabButtons.forEach(function (btn) {
        const active = btn === button;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });
      previewViews.forEach(function (view) {
        view.classList.toggle("is-hidden", view.getAttribute("data-view") !== targetMode);
      });
    });
  });
})();
