/* ==================================================
   CRÉDITPRO — INTERACTIONS DU COMPTE PROPRIÉTAIRE
   Aucun remplacement des validations côté serveur.
   ================================================== */

(() => {
    "use strict";

    const page = document.querySelector(".proprietaire-page");

    if (!page) {
        return;
    }

    const forms = Array.from(
        page.querySelectorAll("form.proprietaire-form")
    );

    const states = [];
    const previewControllers = [];

    let submitting = false;
    let warningAttached = false;

    /* ==================================================
       DÉTECTION DES MODIFICATIONS
       ================================================== */
    function snapshot(form) {
        return JSON.stringify(
            Array.from(new FormData(form).entries())
                .filter(([name]) => name !== "csrfmiddlewaretoken")
                .map(([name, value]) => {
                    if (value instanceof File) {
                        return [
                            name,
                            value.name,
                            value.size,
                            value.lastModified,
                        ];
                    }

                    return [name, value];
                })
        );
    }

    function hasUnsavedChanges() {
        return states.some(
            (state) => snapshot(state.form) !== state.initial
        );
    }

    function beforeUnload(event) {
        if (submitting || !hasUnsavedChanges()) {
            return;
        }

        event.preventDefault();
        event.returnValue = true;
    }

    function updateWarning() {
        const needed = !submitting && hasUnsavedChanges();

        if (needed && !warningAttached) {
            window.addEventListener("beforeunload", beforeUnload);
            warningAttached = true;
        } else if (!needed && warningAttached) {
            window.removeEventListener("beforeunload", beforeUnload);
            warningAttached = false;
        }
    }

    function updateState(state) {
        const dirty = snapshot(state.form) !== state.initial;

        state.status.hidden = !dirty;
        state.status.textContent = dirty
            ? "Vous avez des modifications non enregistrées."
            : "";

        updateWarning();
    }

    forms.forEach((form) => {
        const status = document.createElement("p");
        status.className = "proprietaire-form-status";
        status.setAttribute("role", "status");
        status.setAttribute("aria-live", "polite");
        status.hidden = true;
        form.appendChild(status);

        const state = {
            form,
            status,
            initial: snapshot(form),
        };

        states.push(state);

        form.addEventListener("input", () => updateState(state));
        form.addEventListener("change", () => updateState(state));

        form.addEventListener("reset", () => {
            window.setTimeout(() => updateState(state), 0);
        });

        form.addEventListener("submit", (event) => {
            queueMicrotask(() => {
                if (event.defaultPrevented) {
                    return;
                }

                submitting = true;
                form.setAttribute("aria-busy", "true");
                status.hidden = false;
                status.textContent = "Envoi des modifications en cours…";

                // Les contrôles restent actifs afin de conserver
                // les données normalement envoyées par le formulaire.
                updateWarning();
            });
        });
    });

    /* ==================================================
       ERREURS ASSOCIÉES AUX CHAMPS
       ================================================== */
    page.querySelectorAll(".proprietaire-field").forEach(
        (container, index) => {
            const errorList = container.querySelector(".errorlist");
            const field = container.querySelector(
                'input:not([type="hidden"]), select, textarea'
            );

            if (!errorList || !field) {
                return;
            }

            if (!errorList.id) {
                errorList.id = `compte-erreur-${index}`;
            }

            field.setAttribute("aria-invalid", "true");

            const describedBy = new Set(
                (field.getAttribute("aria-describedby") || "")
                    .split(/\s+/)
                    .filter(Boolean)
            );

            describedBy.add(errorList.id);

            field.setAttribute(
                "aria-describedby",
                Array.from(describedBy).join(" ")
            );
        }
    );

    /* ==================================================
       APERÇU LOCAL DES PHOTOS ET LOGOS
       ================================================== */
    page.querySelectorAll('input[type="file"]').forEach((input) => {
        const card = input.closest(".proprietaire-card");
        const form = input.closest("form");
        const preview = card?.querySelector(
            ".proprietaire-image-preview"
        );

        if (!preview || !form) {
            return;
        }

        const originalElements = Array.from(preview.children).map(
            (element) => ({
                element,
                hidden: element.hidden,
            })
        );

        const originalImage = preview.querySelector(
            "img.proprietaire-image"
        );

        const placeholder = preview.querySelector(
            ".proprietaire-image-placeholder"
        );

        const localImage = document.createElement("img");
        localImage.className = "proprietaire-image";
        localImage.alt = "Aperçu local de l’image sélectionnée";
        localImage.width = 112;
        localImage.height = 112;
        localImage.hidden = true;

        if (
            originalImage?.classList.contains("proprietaire-image-photo") ||
            placeholder?.classList.contains("proprietaire-image-photo")
        ) {
            localImage.classList.add("proprietaire-image-photo");
        }

        const caption = document.createElement("p");
        caption.className = "proprietaire-preview-caption";
        caption.setAttribute("role", "status");
        caption.setAttribute("aria-live", "polite");
        caption.hidden = true;

        preview.append(localImage, caption);

        let objectUrl = null;

        function restoreOriginal() {
            localImage.hidden = true;
            localImage.removeAttribute("src");

            originalElements.forEach(({ element, hidden }) => {
                element.hidden = hidden;
            });

            if (objectUrl) {
                URL.revokeObjectURL(objectUrl);
                objectUrl = null;
            }
        }

        function refreshPreview() {
            restoreOriginal();
            caption.hidden = true;
            caption.textContent = "";

            const file = input.files?.[0];

            if (!file) {
                return;
            }

            // Le type annoncé sert uniquement à décider
            // si un aperçu peut être tenté dans le navigateur.
            if (!file.type.startsWith("image/")) {
                caption.hidden = false;
                caption.textContent =
                    "Aperçu indisponible. Le fichier sera vérifié à l’enregistrement.";
                return;
            }

            const currentUrl = URL.createObjectURL(file);
            objectUrl = currentUrl;

            localImage.onload = () => {
                if (objectUrl !== currentUrl) {
                    return;
                }

                originalElements.forEach(({ element }) => {
                    element.hidden = true;
                });

                localImage.hidden = false;
                caption.hidden = false;
                caption.textContent =
                    `${file.name} — aperçu local, non enregistré.`;
            };

            localImage.onerror = () => {
                if (objectUrl !== currentUrl) {
                    return;
                }

                restoreOriginal();
                caption.hidden = false;
                caption.textContent =
                    "Impossible d’afficher cet aperçu. Le fichier sera vérifié à l’enregistrement.";
            };

            localImage.src = currentUrl;
        }

        input.addEventListener("change", refreshPreview);

        form.addEventListener("reset", () => {
            window.setTimeout(refreshPreview, 0);
        });

        previewControllers.push({
            refresh: refreshPreview,
            release: restoreOriginal,
        });
    });

    /* ==================================================
       RETOUR ARRIÈRE ET LIBÉRATION DES APERÇUS
       ================================================== */
    window.addEventListener("pageshow", () => {
        submitting = false;

        states.forEach((state) => {
            state.form.removeAttribute("aria-busy");
            updateState(state);
        });

        previewControllers.forEach((controller) => {
            controller.refresh();
        });
    });

    window.addEventListener("pagehide", () => {
        previewControllers.forEach((controller) => {
            controller.release();
        });
    });
})();