(function () {
  try {
    var theme = localStorage.getItem("polyglav-hub-theme");
    if (theme === "dark" || theme === "light") {
      document.documentElement.dataset.theme = theme;
    }
  } catch (error) {
    /* ignore */
  }
})();
