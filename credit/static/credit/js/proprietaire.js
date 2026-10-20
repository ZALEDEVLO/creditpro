/* Interactions locales du compte. Les validations restent côté serveur. */
(() => {
    "use strict";
    const page = document.querySelector(".proprietaire-page");
    if (!page) return;
    const states = [];
    const previews = [];
    let submitting = false;
    let warningAttached = false;

    function snapshot(form) {
        return JSON.stringify(Array.from(new FormData(form).entries())
            .filter(([name]) => name !== "csrfmiddlewaretoken")
            .map(([name, value]) => {
                if (value instanceof File) return [name, value.name, value.size, value.lastModified];
                const field = Array.from(form.elements).find(element => element.name === name);
                return [name, field?.type === "password" ? Boolean(value) : value];
            }));
    }
    function hasChanges() {
        return states.some(state => snapshot(state.form) !== state.initial);
    }
    function beforeUnload(event) {
        if (submitting || !hasChanges()) return;
        event.preventDefault();
        event.returnValue = true;
    }
    function updateWarning() {
        const needed = !submitting && hasChanges();
        if (needed && !warningAttached) {
            window.addEventListener("beforeunload", beforeUnload);
            warningAttached = true;
        } else if (!needed && warningAttached) {
            window.removeEventListener("beforeunload", beforeUnload);
            warningAttached = false;
        }
    }
    function update(state) {
        const dirty = snapshot(state.form) !== state.initial;
        state.status.hidden = !dirty;
        state.status.textContent = dirty ? "Modifications non enregistrées." : "";
        updateWarning();
    }
    page.querySelectorAll("form.proprietaire-form").forEach(form => {
        const status = document.createElement("p");
        status.className = "proprietaire-form-status";
        status.setAttribute("role", "status");
        status.hidden = true;
        form.appendChild(status);
        const state = {form, status, initial: snapshot(form)};
        states.push(state);
        form.addEventListener("input", () => update(state));
        form.addEventListener("change", () => update(state));
        form.addEventListener("reset", () => window.setTimeout(() => update(state), 0));
        form.addEventListener("submit", event => {
            if (form.dataset.envoiEnCours === "true") {
                event.preventDefault();
                return;
            }
            queueMicrotask(() => {
                if (event.defaultPrevented) return;
                form.dataset.envoiEnCours = "true";
                submitting = true;
                form.setAttribute("aria-busy", "true");
                status.hidden = false;
                status.textContent = "Enregistrement en cours…";
                updateWarning();
            });
        });
    });
    page.querySelectorAll(".proprietaire-field").forEach((container, index) => {
        const field = container.querySelector('input:not([type="hidden"]), select, textarea');
        const errors = container.querySelector(".errorlist");
        const help = container.querySelector(".proprietaire-help");
        if (!field) return;
        const ids = new Set((field.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean));
        if (help) {
            help.id ||= `compte-aide-${index}`;
            ids.add(help.id);
        }
        if (errors) {
            errors.id ||= `compte-erreur-${index}`;
            ids.add(errors.id);
            field.setAttribute("aria-invalid", "true");
        }
        if (ids.size) field.setAttribute("aria-describedby", Array.from(ids).join(" "));
    });
    page.querySelectorAll('input[type="file"]').forEach(input => {
        const form = input.closest("form");
        const preview = input.closest(".proprietaire-card")?.querySelector(".proprietaire-image-preview");
        if (!form || !preview) return;
        const original = Array.from(preview.children).map(element => ({element, hidden:element.hidden}));
        const image = document.createElement("img");
        image.className = "proprietaire-image";
        image.alt = "Aperçu de l’image sélectionnée";
        image.width = 112;
        image.height = 112;
        image.hidden = true;
        if (preview.querySelector(".proprietaire-image-photo")) image.classList.add("proprietaire-image-photo");
        const caption = document.createElement("p");
        caption.className = "proprietaire-preview-caption";
        caption.setAttribute("role", "status");
        caption.hidden = true;
        preview.append(image, caption);
        let objectUrl = null;
        function restore() {
            image.onload = null;
            image.onerror = null;
            image.hidden = true;
            image.removeAttribute("src");
            original.forEach(({element, hidden}) => {element.hidden = hidden;});
            if (objectUrl) URL.revokeObjectURL(objectUrl);
            objectUrl = null;
        }
        function refresh() {
            restore();
            caption.hidden = true;
            caption.textContent = "";
            const file = input.files?.[0];
            if (!file) return;
            if (!file.type.startsWith("image/")) {
                caption.hidden = false;
                caption.textContent = "Aperçu indisponible. Vérifiez le format du fichier.";
                return;
            }
            const current = URL.createObjectURL(file);
            objectUrl = current;
            image.onload = () => {
                if (objectUrl !== current) return;
                original.forEach(({element}) => {element.hidden = true;});
                image.hidden = false;
                caption.hidden = false;
                caption.textContent = `${file.name} — non enregistré`;
            };
            image.onerror = () => {
                if (objectUrl !== current) return;
                restore();
                caption.hidden = false;
                caption.textContent = "Impossible d’afficher cet aperçu.";
            };
            image.src = current;
        }
        input.addEventListener("change", refresh);
        form.addEventListener("reset", () => window.setTimeout(refresh, 0));
        previews.push({refresh, release:restore});
    });
    window.addEventListener("pageshow", () => {
        submitting = false;
        states.forEach(state => {
            delete state.form.dataset.envoiEnCours;
            state.form.removeAttribute("aria-busy");
            update(state);
        });
        previews.forEach(controller => controller.refresh());
    });
    window.addEventListener("pagehide", () => previews.forEach(controller => controller.release()));
})();
