/* ==================================================
   CRÉDITPRO — REMPLACEMENT DES IMAGES DE L'EN-TÊTE
   ================================================== */

(() => {
    "use strict";

    const images = document.querySelectorAll(
        ".workspace-header img.owner-header-image"
    );

    images.forEach((image) => {
        function showFallback() {
            image.hidden = true;
        }

        function showImage() {
            image.hidden = false;
        }

        image.addEventListener("error", showFallback);
        image.addEventListener("load", showImage);

        // Le chargement peut être terminé avant l'exécution
        // de ce script différé, y compris en cas d'échec.
        if (image.complete) {
            if (image.naturalWidth > 0) {
                showImage();
            } else {
                showFallback();
            }
        }
    });
})();