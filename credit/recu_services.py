from datetime import timezone as datetime_timezone
from io import BytesIO

from django.utils import timezone

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .models import ZERO, StatutPaiement


BLEU_NUIT = "15324F"
SARCELLE = "0D7C86"
GRIS_CLAIR = "F1F5F9"
BLANC = "FFFFFF"


# ==================================================
# TEXTE ET FORMATAGE
# ==================================================
def _texte_exportable(valeur):
    """Prépare un texte compatible avec XML 1.0."""

    if valeur is None:
        return ""

    texte = str(valeur)

    return "".join(
        caractere
        if (
            ord(caractere) in (0x09, 0x0A, 0x0D)
            or 0x20 <= ord(caractere) <= 0xD7FF
            or 0xE000 <= ord(caractere) <= 0xFFFD
            or 0x10000 <= ord(caractere) <= 0x10FFFF
        )
        else "\uFFFD"
        for caractere in texte
    )


def _montant_fcfa(montant):
    """Affiche les montants entiers avec des espaces."""

    return f"{montant:,.0f}".replace(",", " ") + " FCFA"


def _fond_cellule(cellule, couleur):
    proprietes = cellule._tc.get_or_add_tcPr()
    fond = proprietes.find(qn("w:shd"))

    if fond is None:
        fond = OxmlElement("w:shd")
        proprietes.append(fond)

    fond.set(qn("w:fill"), couleur)


def _texte_cellule(
    cellule,
    texte,
    *,
    gras=False,
    couleur=BLEU_NUIT,
    taille=10,
):
    cellule.text = _texte_exportable(texte)

    paragraphe = cellule.paragraphs[0]
    paragraphe.paragraph_format.space_after = Pt(5)
    paragraphe.paragraph_format.space_before = Pt(5)

    for morceau in paragraphe.runs:
        morceau.bold = gras
        morceau.font.size = Pt(taille)
        morceau.font.color.rgb = RGBColor.from_string(couleur)


def _titre(document, texte, taille=16):
    paragraphe = document.add_paragraph()
    paragraphe.paragraph_format.space_before = Pt(14)
    paragraphe.paragraph_format.space_after = Pt(8)
    paragraphe.paragraph_format.keep_with_next = True

    morceau = paragraphe.add_run(
        _texte_exportable(texte),
    )
    morceau.bold = True
    morceau.font.size = Pt(taille)
    morceau.font.color.rgb = RGBColor.from_string(BLEU_NUIT)

    return paragraphe


def _information(document, libelle, valeur):
    if valeur is None or valeur == "":
        return

    paragraphe = document.add_paragraph()
    paragraphe.paragraph_format.space_after = Pt(4)

    paragraphe.add_run(
        f"{_texte_exportable(libelle)} : "
    ).bold = True

    paragraphe.add_run(
        _texte_exportable(valeur),
    )


def _paragraphe(document, texte):
    return document.add_paragraph(
        _texte_exportable(texte),
    )


# ==================================================
# CONFIGURATION COMMUNE DES DOCUMENTS
# ==================================================
def _creer_document(*, titre, auteur, genere_le):
    """Crée un document A4 avec des métadonnées explicites."""

    document = Document()

    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.8)
    section.bottom_margin = Cm(1.8)
    section.left_margin = Cm(1.5)
    section.right_margin = Cm(1.5)

    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)
    style.font.color.rgb = RGBColor.from_string(BLEU_NUIT)
    style.paragraph_format.space_after = Pt(6)

    date_metadata = genere_le.astimezone(
        datetime_timezone.utc,
    ).replace(
        tzinfo=None,
        microsecond=0,
    )

    proprietes = document.core_properties

    proprietes.title = _texte_exportable(titre)[:255]
    proprietes.author = _texte_exportable(auteur)[:255]
    proprietes.last_modified_by = "CréditPro"

    proprietes.subject = ""
    proprietes.comments = ""
    proprietes.keywords = ""
    proprietes.category = ""
    proprietes.content_status = ""
    proprietes.identifier = ""
    proprietes.version = ""

    proprietes.language = "fr"
    proprietes.created = date_metadata
    proprietes.modified = date_metadata
    proprietes.revision = 1

    # Ne pas affecter None à last_printed :
    # son setter exige un datetime.
    # Aucune date d'impression n'est inventée.

    return document


def _identite_activite(document, proprietaire):
    nom_activite = (
        proprietaire.nom_activite or proprietaire.nom
    )

    _titre(
        document,
        nom_activite,
        taille=18,
    )
    _information(
        document,
        "Téléphone",
        proprietaire.telephone,
    )
    _information(
        document,
        "Adresse",
        proprietaire.adresse,
    )


def _identite_client(document, client):
    _titre(
        document,
        "Informations du client",
        taille=13,
    )
    _information(document, "Client", client.nom)
    _information(document, "Téléphone", client.telephone)
    _information(document, "Adresse", client.adresse)


def _resume_financier(
    document,
    *,
    montant_initial,
    total_recu,
    solde,
    libelle_total,
    taille=13,
):
    resume = document.add_table(rows=2, cols=3)
    resume.style = "Table Grid"
    resume.alignment = WD_TABLE_ALIGNMENT.CENTER

    libelle_solde = (
        "Trop-perçu" if solde < ZERO else "Reste dû"
    )
    montant_solde = abs(solde) if solde < ZERO else solde

    libelles = (
        "Montant initial",
        libelle_total,
        libelle_solde,
    )
    montants = (
        montant_initial,
        total_recu,
        montant_solde,
    )

    for index, libelle in enumerate(libelles):
        cellule_entete = resume.cell(0, index)
        cellule_montant = resume.cell(1, index)

        _fond_cellule(cellule_entete, BLEU_NUIT)
        _texte_cellule(
            cellule_entete,
            libelle,
            gras=True,
            couleur=BLANC,
        )

        _fond_cellule(cellule_montant, GRIS_CLAIR)
        _texte_cellule(
            cellule_montant,
            _montant_fcfa(montants[index]),
            gras=True,
            couleur=SARCELLE,
            taille=taille,
        )


def _pied_document(document, texte):
    pied = document.sections[0].footer.paragraphs[0]

    pied.add_run(
        _texte_exportable(texte),
    )

    for morceau in pied.runs:
        morceau.font.size = Pt(8)
        morceau.font.color.rgb = RGBColor.from_string(BLEU_NUIT)


def _flux_document(document):
    """Retourne le document en mémoire, positionné au début."""

    flux = BytesIO()
    document.save(flux)
    flux.seek(0)

    return flux


# ==================================================
# FICHE WORD D'UNE DETTE CLIENT
# ==================================================
def generer_fiche_dette_word(dette):
    """
    Génère une fiche Word pour une dette déjà autorisée par la vue.

    Retourne un BytesIO positionné au début du document.
    N'écrit aucun fichier sur disque et ne modifie aucune donnée.

    Les notes internes ne sont pas exportées.
    """

    client = dette.client
    proprietaire = client.proprietaire

    mouvements = list(
        dette.mouvements.order_by(
            "date_paiement",
            "pk",
        )
    )

    total_recu = sum(
        (
            mouvement.montant
            for mouvement in mouvements
            if mouvement.statut == StatutPaiement.VALIDE
        ),
        ZERO,
    )

    solde = dette.montant - total_recu
    genere_le = timezone.localtime()

    document = _creer_document(
        titre=f"Fiche de dette — {dette.numero}",
        auteur=proprietaire.nom_activite or proprietaire.nom,
        genere_le=genere_le,
    )

    _identite_activite(document, proprietaire)

    _titre(
        document,
        f"FICHE DE DETTE — {dette.numero}",
        taille=20,
    )
    _information(
        document,
        "Date de la dette",
        dette.date.strftime("%d/%m/%Y"),
    )

    _identite_client(document, client)

    _titre(
        document,
        "Situation financière",
        taille=13,
    )

    _resume_financier(
        document,
        montant_initial=dette.montant,
        total_recu=total_recu,
        solde=solde,
        libelle_total="Total versé par le client",
    )

    if solde == ZERO:
        statut = "Dette entièrement soldée."
    elif solde < ZERO:
        statut = "Les encaissements dépassent le montant initial."
    elif total_recu:
        statut = "Dette partiellement réglée."
    else:
        statut = "Aucun encaissement validé à ce jour."

    _paragraphe(document, statut)

    _paragraphe(
        document,
        "Le total versé comprend uniquement "
        "les encaissements validés.",
    )

    if dette.description:
        _titre(
            document,
            "Description de la dette",
            taille=13,
        )
        _paragraphe(
            document,
            dette.description,
        )

    _titre(
        document,
        "Historique des encaissements",
        taille=13,
    )

    if mouvements:
        tableau = document.add_table(rows=1, cols=6)
        tableau.style = "Table Grid"
        tableau.alignment = WD_TABLE_ALIGNMENT.CENTER

        entetes = (
            "Numéro",
            "Date",
            "Montant",
            "Mode",
            "Référence",
            "Statut",
        )

        ligne_entete = tableau.rows[0]
        proprietes_ligne = ligne_entete._tr.get_or_add_trPr()

        repetition = OxmlElement("w:tblHeader")
        repetition.set(qn("w:val"), "true")
        proprietes_ligne.append(repetition)

        for cellule, libelle in zip(
            ligne_entete.cells,
            entetes,
        ):
            _fond_cellule(cellule, BLEU_NUIT)
            _texte_cellule(
                cellule,
                libelle,
                gras=True,
                couleur=BLANC,
                taille=9,
            )

        for index, mouvement in enumerate(mouvements):
            cellules = tableau.add_row().cells

            valeurs = (
                mouvement.numero,
                mouvement.date_paiement.strftime("%d/%m/%Y"),
                _montant_fcfa(mouvement.montant),
                mouvement.get_mode_paiement_display(),
                mouvement.reference or "—",
                mouvement.get_statut_display(),
            )

            for cellule, valeur in zip(cellules, valeurs):
                _texte_cellule(
                    cellule,
                    valeur,
                    taille=9,
                )

                if index % 2 == 0:
                    _fond_cellule(cellule, GRIS_CLAIR)

        _paragraphe(
            document,
            "Les encaissements annulés figurent dans "
            "l'historique mais ne réduisent pas le reste dû.",
        )
    else:
        _paragraphe(
            document,
            "Aucun encaissement enregistré pour cette dette.",
        )

    _paragraphe(
        document,
        "Situation au "
        f"{genere_le.strftime('%d/%m/%Y à %H:%M %Z')}.",
    )

    _pied_document(
        document,
        f"{dette.numero} — Fiche récapitulative de dette",
    )

    return _flux_document(document)


# ==================================================
# REÇU WORD D'UN ENCAISSEMENT CLIENT
# ==================================================
def generer_recu_paiement_word(paiement):
    """
    Génère le reçu Word d'un encaissement validé.

    Le paiement doit être autorisé par la vue avant cet appel.

    Les soldes représentent la situation consultée à la génération,
    et non la situation historique à la date du paiement.

    Les notes internes ne sont pas exportées.
    """

    if paiement.statut != StatutPaiement.VALIDE:
        raise ValueError(
            "Un encaissement annulé ne peut pas produire "
            "un reçu de paiement valide."
        )

    dette = paiement.dette
    client = dette.client
    proprietaire = client.proprietaire

    total_recu = dette.total_paye
    solde = dette.montant - total_recu
    genere_le = timezone.localtime()

    document = _creer_document(
        titre=f"Reçu d'encaissement — {paiement.numero}",
        auteur=proprietaire.nom_activite or proprietaire.nom,
        genere_le=genere_le,
    )

    _identite_activite(document, proprietaire)

    _titre(
        document,
        f"REÇU D'ENCAISSEMENT — {paiement.numero}",
        taille=20,
    )

    _information(
        document,
        "Date du paiement",
        paiement.date_paiement.strftime("%d/%m/%Y"),
    )
    _information(
        document,
        "Dette concernée",
        dette.numero,
    )

    _identite_client(document, client)

    _titre(
        document,
        "Paiement reçu",
        taille=13,
    )

    tableau_paiement = document.add_table(rows=2, cols=1)
    tableau_paiement.style = "Table Grid"
    tableau_paiement.alignment = WD_TABLE_ALIGNMENT.CENTER

    _fond_cellule(
        tableau_paiement.cell(0, 0),
        BLEU_NUIT,
    )
    _texte_cellule(
        tableau_paiement.cell(0, 0),
        "Montant de cet encaissement",
        gras=True,
        couleur=BLANC,
    )

    _fond_cellule(
        tableau_paiement.cell(1, 0),
        GRIS_CLAIR,
    )
    _texte_cellule(
        tableau_paiement.cell(1, 0),
        _montant_fcfa(paiement.montant),
        gras=True,
        couleur=SARCELLE,
        taille=18,
    )

    document.add_paragraph()

    _information(
        document,
        "Mode de paiement",
        paiement.get_mode_paiement_display(),
    )
    _information(
        document,
        "Référence",
        paiement.reference or "Non renseignée",
    )
    _information(
        document,
        "Statut à la génération",
        paiement.get_statut_display(),
    )

    _paragraphe(
        document,
        f"Encaissement enregistré pour {client.nom}, "
        f"d'un montant de {_montant_fcfa(paiement.montant)}, "
        f"au titre de la dette {dette.numero}.",
    )

    _titre(
        document,
        "Situation de la dette à la génération du reçu",
        taille=13,
    )

    _resume_financier(
        document,
        montant_initial=dette.montant,
        total_recu=total_recu,
        solde=solde,
        libelle_total="Total reçu validé",
        taille=12,
    )

    _paragraphe(
        document,
        "Le total reçu comprend uniquement les encaissements "
        "validés. Ces montants représentent la situation consultée "
        "à la génération du document, et non celle à la date "
        "du paiement.",
    )

    _paragraphe(
        document,
        "Document généré le "
        f"{genere_le.strftime('%d/%m/%Y à %H:%M %Z')}.",
    )

    _paragraphe(
        document,
        "En cas d'annulation ultérieure de cet encaissement, "
        "ce reçu ne doit plus être utilisé comme justificatif "
        "d'un paiement validé.",
    )

    _pied_document(
        document,
        f"{paiement.numero} — Dette {dette.numero}",
    )

    return _flux_document(document)