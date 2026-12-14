// Bouton « afficher / masquer » des champs mot de passe (data-toggle-password="id").
// Permet de vérifier ce que l'on tape ; l'état est annoncé aux lecteurs d'écran.
(() => {
  "use strict";

  document.querySelectorAll("[data-toggle-password]").forEach((button) => {
    const input = document.getElementById(button.dataset.togglePassword);
    if (!input) return;
    const icon = button.querySelector("i");

    button.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      const label = show ? "Masquer le mot de passe" : "Afficher le mot de passe";
      button.setAttribute("aria-pressed", String(show));
      button.setAttribute("aria-label", label);
      button.title = label;
      if (icon) icon.className = show ? "bi bi-eye-slash" : "bi bi-eye";
      input.focus();
    });
  });

  // Par prudence, on remasque les mots de passe au moment de l'envoi.
  document.querySelectorAll("form").forEach((form) => {
    form.addEventListener("submit", () => {
      form.querySelectorAll("[data-toggle-password]").forEach((button) => {
        const input = document.getElementById(button.dataset.togglePassword);
        if (input) input.type = "password";
      });
    });
  });
})();
