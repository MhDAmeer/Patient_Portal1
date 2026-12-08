(function () {
  "use strict";
  var shell = document.querySelector(".app-shell");
  var sidebarToggle = document.querySelector("[data-sidebar-toggle]");
  var sidebarClose = document.querySelector(".sidebar-close");

  document.querySelectorAll("[data-sidebar-toggle]").forEach(function (el) {
    el.addEventListener("click", function () {
      if (!shell) return;
      var isOpen = shell.classList.toggle("sidebar-open");
      el.setAttribute("aria-expanded", String(isOpen));
      if (isOpen && sidebarClose) sidebarClose.focus();
    });
  });
  document.querySelectorAll("[data-sidebar-close]").forEach(function (el) {
    el.addEventListener("click", function () {
      if (shell) shell.classList.remove("sidebar-open");
      if (sidebarToggle) {
        sidebarToggle.setAttribute("aria-expanded", "false");
        sidebarToggle.focus();
      }
    });
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && shell && shell.classList.contains("sidebar-open")) {
      shell.classList.remove("sidebar-open");
      if (sidebarToggle) {
        sidebarToggle.setAttribute("aria-expanded", "false");
        sidebarToggle.focus();
      }
    }
  });

  document.querySelectorAll("[data-password-toggle]").forEach(function (toggle) {
    toggle.addEventListener("click", function () {
      var wrapper = toggle.closest(".password-field");
      var input = wrapper && wrapper.querySelector('input[type="password"], input[type="text"]');
      if (!input) return;
      var show = input.type === "password";
      input.type = show ? "text" : "password";
      toggle.setAttribute("aria-label", show ? "Hide password" : "Show password");
      toggle.setAttribute("aria-pressed", String(show));
      toggle.innerHTML = '<i class="bi ' + (show ? "bi-eye-slash" : "bi-eye") + '" aria-hidden="true"></i>';
    });
  });

  // Confirmation prompts on forms/buttons: data-confirm="Are you sure?"
  document.querySelectorAll("[data-confirm]").forEach(function (el) {
    el.addEventListener(el.tagName === "FORM" ? "submit" : "click", function (e) {
      if (!window.confirm(el.getAttribute("data-confirm"))) e.preventDefault();
    });
  });

  // OTP expiry countdown: <span data-countdown="seconds">
  document.querySelectorAll("[data-countdown]").forEach(function (el) {
    var left = parseInt(el.getAttribute("data-countdown"), 10) || 0;
    function pad(n) { return String(n).padStart(2, "0"); }
    (function tick() {
      if (left <= 0) { el.textContent = "expired"; el.classList.add("text-danger"); return; }
      el.textContent = pad(Math.floor(left / 60)) + ":" + pad(left % 60);
      left -= 1;
      setTimeout(tick, 1000);
    })();
  });

  // Auto-dismiss flash messages
  document.querySelectorAll(".alert[data-autohide]").forEach(function (el) {
    setTimeout(function () { if (window.bootstrap) bootstrap.Alert.getOrCreateInstance(el).close(); }, 7000);
  });

  // Report PDF preview modal
  var modal = document.getElementById("pdfModal");
  var frame = document.getElementById("pdf-frame");
  document.querySelectorAll("[data-pdf-preview]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      frame.src = btn.getAttribute("data-pdf-preview");
      document.getElementById("pdf-title").textContent = btn.getAttribute("data-title") || "Report";
      document.getElementById("pdf-download").href = btn.getAttribute("data-download");
    });
  });
  if (modal) modal.addEventListener("hidden.bs.modal", function () { frame.src = "about:blank"; });
})();
