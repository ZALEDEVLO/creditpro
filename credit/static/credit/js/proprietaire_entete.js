/* Images d'en-tête : conserve l'initiale ou l'icône en cas d'échec. */
(() => {
    "use strict";
    document.querySelectorAll(".workspace-header img.owner-header-image").forEach(image => {
        const showFallback = () => { image.hidden = true; };
        const showImage = () => { image.hidden = false; };
        image.addEventListener("error", showFallback);
        image.addEventListener("load", showImage);
        if (image.complete) image.hidden = image.naturalWidth === 0;
    });
})();
