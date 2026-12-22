(() => {
    const champ = document.getElementById("recherche-fournisseur");
    const liste = document.getElementById("suggestions-fournisseurs");
    const statut = document.getElementById("statut-fournisseur");

    if (!champ || !liste || !champ.dataset.suggestionsUrl) {
        return;
    }

    let minuterie;
    let controleur;
    let version = 0;

    function programmerRecherche() {
        clearTimeout(minuterie);

        if (controleur) {
            controleur.abort();
        }

        const versionActuelle = ++version;
        const texte = champ.value.trim();

        liste.replaceChildren();

        if (!texte || texte.length > 150) {
            return;
        }

        minuterie = setTimeout(async () => {
            const requete = new AbortController();
            controleur = requete;

            const url = new URL(
                champ.dataset.suggestionsUrl,
                window.location.origin
            );

            url.searchParams.set("q", texte);
            url.searchParams.set(
                "statut",
                statut ? statut.value : "tous"
            );

            try {
                const reponse = await fetch(url, {
                    signal: requete.signal,
                    credentials: "same-origin",
                    headers: {
                        Accept: "application/json",
                    },
                });

                if (!reponse.ok || reponse.redirected) {
                    return;
                }

                const donnees = await reponse.json();

                if (
                    versionActuelle !== version ||
                    !Array.isArray(donnees.suggestions)
                ) {
                    return;
                }

                const options = donnees.suggestions
                    .filter((nom) => typeof nom === "string")
                    .map((nom) => {
                        const option = document.createElement("option");
                        option.value = nom;
                        return option;
                    });

                liste.replaceChildren(...options);
            } catch (erreur) {
                if (
                    erreur.name !== "AbortError" &&
                    versionActuelle === version
                ) {
                    liste.replaceChildren();
                }
            }
        }, 250);
    }

    champ.addEventListener("input", programmerRecherche);

    if (statut) {
        statut.addEventListener("change", programmerRecherche);
    }
})();