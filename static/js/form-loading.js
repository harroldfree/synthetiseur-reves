// Indicateur de chargement des formulaires marqués data-loading="Texte…".
// Au clic, le bouton est désactivé et affiche une roue jusqu'à la réponse du
// serveur : l'utilisateur voit que sa demande est prise en compte et ne peut
// pas l'envoyer deux fois.
(() => {
  "use strict";

  document.querySelectorAll("form[data-loading]").forEach((form) => {
    const button = form.querySelector('button[type="submit"]');
    if (!button) return;
    const original = button.innerHTML;

    form.addEventListener("submit", (event) => {
      if (form.dataset.submitting === "1") {
        event.preventDefault(); // second clic : la première demande est en cours
        return;
      }
      form.dataset.submitting = "1";
      form.setAttribute("aria-busy", "true");
      button.disabled = true;

      const spinner = document.createElement("span");
      spinner.className = "spinner-border spinner-border-sm me-2";
      spinner.setAttribute("aria-hidden", "true");
      const label = document.createElement("span");
      label.setAttribute("role", "status"); // annoncé par les lecteurs d'écran
      label.textContent = form.dataset.loading;
      button.replaceChildren(spinner, label);
    });

    // Retour arrière : le navigateur peut réafficher la page depuis son cache,
    // il faut alors rendre le bouton utilisable.
    window.addEventListener("pageshow", () => {
      delete form.dataset.submitting;
      form.removeAttribute("aria-busy");
      button.disabled = false;
      button.innerHTML = original;
    });
  });
})();
