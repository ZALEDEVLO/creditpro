(() => {
    "use strict";

    const page = document.querySelector(".abonnement-page");

    if (!page) {
        return;
    }

    /*
     * Masquage temporaire de l’avertissement.
     * Aucun enregistrement côté serveur ou navigateur.
     */
    const alerte = page.querySelector("[data-abonnement-alerte]");
    const fermerAlerte = page.querySelector("[data-fermer-alerte]");

    if (alerte && fermerAlerte) {
        fermerAlerte.hidden = false;

        fermerAlerte.addEventListener("click", () => {
            const lienSuivant = page.querySelector(
                ".abonnement-profil .abonnement-button"
            );

            if (lienSuivant) {
                lienSuivant.focus();
            }

            alerte.hidden = true;
        });
    }

    /*
     * Défilement horizontal de l’historique.
     */
    const zone = page.querySelector("[data-table-scroll]");
    const commandes = page.querySelector("[data-table-commandes]");
    const precedent = page.querySelector("[data-table-precedent]");
    const suivant = page.querySelector("[data-table-suivant]");

    if (!zone || !commandes || !precedent || !suivant) {
        return;
    }

    const preferenceMouvementReduit = window.matchMedia(
        "(prefers-reduced-motion: reduce)"
    );

    function actualiserCommandes() {
        const maximum = Math.max(
            0,
            zone.scrollWidth - zone.clientWidth
        );

        const position = Math.max(
            0,
            Math.min(zone.scrollLeft, maximum)
        );

        const debordement = maximum > 2;

        if (!debordement && commandes.contains(document.activeElement)) {
            zone.focus({ preventScroll: true });
        }

        commandes.hidden = !debordement;
        precedent.disabled = !debordement || position <= 2;
        suivant.disabled = !debordement || position >= maximum - 2;
    }

    function faireDefiler(direction) {
        const distance = Math.max(
            160,
            Math.round(zone.clientWidth * 0.7)
        );

        zone.scrollBy({
            left: direction * distance,
            behavior: preferenceMouvementReduit.matches
                ? "auto"
                : "smooth",
        });
    }

    precedent.addEventListener("click", () => {
        faireDefiler(-1);
    });

    suivant.addEventListener("click", () => {
        faireDefiler(1);
    });

    let actualisationPlanifiee = false;

    zone.addEventListener(
        "scroll",
        () => {
            if (actualisationPlanifiee) {
                return;
            }

            actualisationPlanifiee = true;

            window.requestAnimationFrame(() => {
                actualiserCommandes();
                actualisationPlanifiee = false;
            });
        },
        { passive: true }
    );

    if ("ResizeObserver" in window) {
        const observateur = new ResizeObserver(actualiserCommandes);

        observateur.observe(zone);

        const tableau = zone.querySelector("table");

        if (tableau) {
            observateur.observe(tableau);
        }
    } else {
        window.addEventListener("resize", actualiserCommandes);
    }

    window.addEventListener("load", actualiserCommandes, { once: true });

    if (document.fonts && document.fonts.ready) {
        document.fonts.ready.then(actualiserCommandes);
    }

    actualiserCommandes();
})();