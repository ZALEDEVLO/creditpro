(() => {
    const listes = document.querySelectorAll(".dettes-action-select");
    listes.forEach((liste) => {
        liste.value = "";
        liste.addEventListener("change", () => {
            const destination = liste.value;
            liste.value = "";
            if (destination) window.location.assign(destination);
        });
    });
    window.addEventListener("pageshow", () => {
        listes.forEach((liste) => { liste.value = ""; });
    });
})();
