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
ROUGE = "B42318"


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


def _titre(
    document,
    texte,
    taille=16,
    couleur=BLEU_NUIT,
):
    paragraphe = document.add_paragraph()
    paragraphe.paragraph_format.space_before = Pt(14)
    paragraphe.paragraph_format.space_after = Pt(8)
    paragraphe.paragraph_format.keep_with_next = True

    morceau = paragraphe.add_run(
        _texte_exportable(texte),
    )
    morceau.bold = True
    morceau.font.size = Pt(taille)
    morceau.font.color.rgb = RGBColor.from_string(couleur)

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
def _nouveau_document(proprietaire, titre, *, genere_le):
    """Prépare un document A4 avec des métadonnées explicites."""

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

    nom_activite = proprietaire.nom_activite or proprietaire.nom

    date_metadata = genere_le.astimezone(
        datetime_timezone.utc,
    ).replace(
        tzinfo=None,
        microsecond=0,
    )

    proprietes = document.core_properties

    proprietes.title = _texte_exportable(titre)[:255]
    proprietes.author = _texte_exportable(nom_activite)[:255]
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

    _titre(document, nom_activite, taille=18)
    _information(document, "Téléphone", proprietaire.telephone)
    _information(document, "Adresse", proprietaire.adresse)

    return document


def _informations_fournisseur(document, fournisseur):
    _titre(
        document,
        "Informations du fournisseur",
        taille=13,
    )
    _information(document, "Fournisseur", fournisseur.nom)
    _information(document, "Téléphone", fournisseur.telephone)
    _information(document, "Adresse", fournisseur.adresse)


def _resume_dette(document, montant, total_verse, solde):
    resume = document.add_table(rows=2, cols=3)
    resume.style = "Table Grid"
    resume.alignment = WD_TABLE_ALIGNMENT.CENTER

    libelle_solde = (
        "Excédent versé" if solde < ZERO else "Reste à payer"
    )
    montant_solde = abs(solde) if solde < ZERO else solde

    libelles = (
        "Montant initial",
        "Total versé validé",
        libelle_solde,
    )
    montants = (
        montant,
        total_verse,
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
            taille=12,
        )


def _finaliser_document(document, texte_pied):
    """Retourne le document en mémoire, positionné au début."""

    pied = document.sections[0].footer.paragraphs[0]

    morceau = pied.add_run(
        _texte_exportable(texte_pied),
    )
    morceau.font.size = Pt(8)
    morceau.font.color.rgb = RGBColor.from_string(BLEU_NUIT)

    flux = BytesIO()
    document.save(flux)
    flux.seek(0)

    return flux


# ==================================================
# FICHE WORD D'UNE DETTE FOURNISSEUR
# ==================================================
def generer_fiche_dette_fournisseur_word(dette):
    """
    Génère la fiche d'une dette déjà autorisée par la vue.

    Retourne un BytesIO positionné au début.
    N'écrit aucun fichier sur disque et ne modifie aucune donnée.

    Les notes internes ne sont pas exportées.
    """

    fournisseur = dette.fournisseur
    proprietaire = fournisseur.proprietaire

    mouvements = list(
        dette.mouvements.order_by(
            "date_paiement",
            "pk",
        )
    )

    total_verse = sum(
        (
            mouvement.montant
            for mouvement in mouvements
            if mouvement.statut == StatutPaiement.VALIDE
        ),
        ZERO,
    )

    solde = dette.montant - total_verse
    genere_le = timezone.localtime()

    document = _nouveau_document(
        proprietaire,
        f"Fiche de dette fournisseur — {dette.numero}",
        genere_le=genere_le,
    )

    _titre(
        document,
        f"FICHE DE DETTE FOURNISSEUR — {dette.numero}",
        taille=20,
    )

    _information(
        document,
        "Date de la dette",
        dette.date.strftime("%d/%m/%Y"),
    )

    _informations_fournisseur(document, fournisseur)

    _titre(
        document,
        "Situation financière",
        taille=13,
    )

    _resume_dette(
        document,
        dette.montant,
        total_verse,
        solde,
    )

    if solde == ZERO:
        etat = "Dette entièrement soldée."
    elif solde < ZERO:
        etat = "Les règlements dépassent le montant initial."
    elif total_verse:
        etat = "Dette partiellement réglée."
    else:
        etat = "Aucun règlement validé à ce jour."

    _paragraphe(document, etat)

    _paragraphe(
        document,
        "Le total versé comprend uniquement les règlements validés.",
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
        "Historique des règlements",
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
            "Les règlements annulés figurent dans l'historique "
            "mais ne réduisent pas le reste à payer.",
        )
    else:
        _paragraphe(
            document,
            "Aucun règlement enregistré pour cette dette.",
        )

    _paragraphe(
        document,
        "Situation au "
        f"{genere_le.strftime('%d/%m/%Y à %H:%M %Z')}. "
        "Les montants représentent la situation à la génération "
        "du document, et non celle à la date de la dette.",
    )

    return _finaliser_document(
        document,
        f"{dette.numero} — Fiche récapitulative de dette fournisseur",
    )


# ==================================================
# JUSTIFICATIF WORD D'UN RÈGLEMENT FOURNISSEUR
# ==================================================
def generer_justificatif_reglement_fournisseur_word(reglement):
    """
    Génère un document pour un règlement déjà autorisé par la vue.

    Un règlement annulé produit un document marqué ANNULÉ.
    Les soldes représentent la situation à la génération.

    Les notes internes ne sont pas exportées.
    Le motif d'annulation est exporté pour un règlement annulé.

    Retourne un BytesIO positionné au début.
    N'écrit aucun fichier sur disque et ne modifie aucune donnée.
    """

    if reglement.statut not in (
        StatutPaiement.VALIDE,
        StatutPaiement.ANNULE,
    ):
        raise ValueError(
            "Le statut de ce règlement ne permet pas "
            "de générer un justificatif."
        )

    dette = reglement.dette
    fournisseur = dette.fournisseur
    proprietaire = fournisseur.proprietaire
    genere_le = timezone.localtime()

    est_annule = reglement.statut == StatutPaiement.ANNULE

    total_verse = dette.total_paye
    solde = dette.montant - total_verse

    titre_document = (
        f"Règlement fournisseur annulé — {reglement.numero}"
        if est_annule
        else f"Justificatif de règlement — {reglement.numero}"
    )

    document = _nouveau_document(
        proprietaire,
        titre_document,
        genere_le=genere_le,
    )

    if est_annule:
        _titre(
            document,
            f"RÈGLEMENT ANNULÉ — {reglement.numero}",
            taille=20,
            couleur=ROUGE,
        )

        _paragraphe(
            document,
            "Ce document retrace un règlement annulé dans "
            "l'application. Il ne doit pas être utilisé comme "
            "justificatif d'un règlement validé.",
        )
    else:
        _titre(
            document,
            f"JUSTIFICATIF DE RÈGLEMENT — {reglement.numero}",
            taille=20,
        )

    _information(
        document,
        "Date du règlement",
        reglement.date_paiement.strftime("%d/%m/%Y"),
    )
    _information(
        document,
        "Dette concernée",
        dette.numero,
    )

    _informations_fournisseur(document, fournisseur)

    _titre(
        document,
        "Informations du règlement",
        taille=13,
    )

    tableau = document.add_table(rows=2, cols=1)
    tableau.style = "Table Grid"
    tableau.alignment = WD_TABLE_ALIGNMENT.CENTER

    couleur_entete = ROUGE if est_annule else BLEU_NUIT

    _fond_cellule(
        tableau.cell(0, 0),
        couleur_entete,
    )
    _texte_cellule(
        tableau.cell(0, 0),
        (
            "Montant du règlement annulé"
            if est_annule
            else "Montant de ce règlement"
        ),
        gras=True,
        couleur=BLANC,
    )

    _fond_cellule(
        tableau.cell(1, 0),
        GRIS_CLAIR,
    )
    _texte_cellule(
        tableau.cell(1, 0),
        _montant_fcfa(reglement.montant),
        gras=True,
        couleur=ROUGE if est_annule else SARCELLE,
        taille=18,
    )

    document.add_paragraph()

    _information(
        document,
        "Mode de paiement",
        reglement.get_mode_paiement_display(),
    )
    _information(
        document,
        "Référence",
        reglement.reference or "Non renseignée",
    )
    _information(
        document,
        "Statut à la génération",
        reglement.get_statut_display(),
    )

    if est_annule:
        _titre(
            document,
            "Informations d'annulation",
            taille=13,
        )

        _information(
            document,
            "Annulé le",
            (
                timezone.localtime(reglement.annule_le).strftime(
                    "%d/%m/%Y à %H:%M %Z"
                )
                if reglement.annule_le
                else "Non renseigné"
            ),
        )

        _information(
            document,
            "Motif de l'annulation",
            reglement.motif_annulation or "Non renseigné",
        )

        _paragraphe(
            document,
            "Ce règlement est exclu du total versé validé. "
            "Son annulation dans l'application ne réalise "
            "aucun remboursement.",
        )
    else:
        _paragraphe(
            document,
            f"Règlement enregistré au profit de {fournisseur.nom}, "
            f"d'un montant de {_montant_fcfa(reglement.montant)}, "
            f"au titre de la dette {dette.numero}.",
        )

    _titre(
        document,
        "Situation de la dette à la génération du document",
        taille=13,
    )

    _resume_dette(
        document,
        dette.montant,
        total_verse,
        solde,
    )

    _paragraphe(
        document,
        "Le total versé comprend uniquement les règlements validés. "
        "Ces montants représentent la situation à la génération "
        "du document, et non celle à la date du règlement.",
    )

    _paragraphe(
        document,
        "Document généré le "
        f"{genere_le.strftime('%d/%m/%Y à %H:%M %Z')}.",
    )

    if not est_annule:
        _paragraphe(
            document,
            "Ce document récapitule les informations enregistrées "
            "dans CréditPro et ne constitue pas, à lui seul, "
            "une confirmation de réception signée par le fournisseur.",
        )

        _paragraphe(
            document,
            "En cas d'annulation ultérieure de ce règlement, "
            "ce document ne doit plus être utilisé comme "
            "justificatif d'un règlement validé.",
        )

    return _finaliser_document(
        document,
        (
            f"{reglement.numero} — Dette {dette.numero}"
            + (" — ANNULÉ" if est_annule else "")
        ),
    )
    
