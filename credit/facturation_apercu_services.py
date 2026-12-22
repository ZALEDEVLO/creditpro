"""Apercu PDF non fiscal : lecture seule, aucun fichier public ni envoi."""
from io import BytesIO
from pathlib import Path
import threading
from xml.sax.saxutils import escape

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError

from .models import DossierFacturationAbonnement

VERROU_PDF = threading.RLock()
TITRE = "APERÇU TECHNIQUE — NE VAUT PAS FACTURE"


def _bibliotheque():
    try:
        import reportlab
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        raise ImproperlyConfigured("Installer la dependance ReportLab avant de generer un apercu.") from None
    nom = "CreditProApercuVera"
    if nom not in pdfmetrics.getRegisteredFontNames():
        chemin = Path(reportlab.__file__).resolve().parent / "fonts" / "Vera.ttf"
        if not chemin.is_file():
            raise ImproperlyConfigured("Police PDF locale indisponible.")
        pdfmetrics.registerFont(TTFont(nom, str(chemin)))
    return nom, pdfmetrics.getFont(nom)


def _texte(valeur, police):
    texte = str(valeur)
    if len(texte) > 1000 or any(not c.isprintable() for c in texte):
        raise ValidationError("Texte incompatible avec l'apercu.", code="texte_pdf_invalide")
    if any(ord(c) not in police.face.charToGlyph for c in texte):
        raise ValidationError("Un caractere exige une autre police PDF.", code="caractere_pdf_non_pris_en_charge")
    return escape(texte)


def _rendre_pdf(dossier):
    """Rendu interne depuis un instantane ; aucun acces ORM dans cette fonction."""
    with VERROU_PDF:
        nom_police, police = _bibliotheque()
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        normal = ParagraphStyle("normal", fontName=nom_police, fontSize=10, leading=15)
        titre = ParagraphStyle("titre", parent=normal, fontSize=15, leading=21, textColor=colors.HexColor("#087b54"))
        def paragraphe(valeur, style=normal):
            return Paragraph(_texte(valeur, police), style)
        lignes = [
            ("Référence technique du dossier", str(dossier.pk)),
            ("État", "À compléter — aucune facture émise"),
            ("Destinataire", dossier.nom_destinataire),
            ("Adresse e-mail du dossier", dossier.email_destinataire),
            ("Offre enregistrée", dossier.nom_offre),
            ("Montant de la commande", format(dossier.montant_commande, "f") + " XOF"),
            ("Début de période", dossier.debut_periode.isoformat()),
            ("Échéance de période", dossier.fin_periode.isoformat()),
            ("Émetteur", "Non renseigné"),
            ("Traitement fiscal", "Non défini — montant non qualifié HT ou TTC"),
        ]
        tableau = Table([[paragraphe(a), paragraphe(b)] for a,b in lignes], colWidths=[62*mm, 108*mm], hAlign="LEFT")
        tableau.setStyle(TableStyle([
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("LEFTPADDING", (0,0), (-1,-1), 7), ("RIGHTPADDING", (0,0), (-1,-1), 7),
            ("TOPPADDING", (0,0), (-1,-1), 7), ("BOTTOMPADDING", (0,0), (-1,-1), 7),
            ("LINEBELOW", (0,0), (-1,-1), .4, colors.HexColor("#dce7e1")),
        ]))
        contenu = [paragraphe("CréditPro", titre), Spacer(1, 6*mm), paragraphe(TITRE, titre), Spacer(1, 7*mm), tableau, Spacer(1, 7*mm),
            paragraphe("Document de contrôle uniquement. Aucun numéro de facture, aucune émission fiscale, aucun envoi d’e-mail."),
            paragraphe("Le lien de paiement et le token PayTech ne figurent pas dans cet aperçu."),
        ]
        def pied(page, document):
            page.saveState()
            page.setFont(nom_police, 8)
            page.setFillColor(colors.HexColor("#7a4d00"))
            page.drawCentredString(A4[0]/2, 13*mm, TITRE + " — page " + str(document.page))
            page.restoreState()
        def canevas(*args, **kwargs):
            kwargs["invariant"] = 1
            return canvas.Canvas(*args, **kwargs)
        tampon = BytesIO()
        document = SimpleDocTemplate(tampon, pagesize=A4, leftMargin=20*mm, rightMargin=20*mm, topMargin=18*mm, bottomMargin=24*mm,
            title=TITRE, author="CréditPro", pageCompression=1)
        document.build(contenu, onFirstPage=pied, onLaterPages=pied, canvasmaker=canevas)
        resultat = tampon.getvalue()
        if not resultat.startswith(b"%PDF-") or len(resultat) > 1048576:
            raise ValidationError("Apercu PDF non exploitable.", code="apercu_pdf_invalide")
        return resultat


def generer_apercu_dossier_pdf(*, proprietaire_id, dossier_id):
    """Acces proprietaire fourni par le serveur, jamais par un champ navigateur."""
    if getattr(settings, "FACTURATION_APERCU_ENABLED", False) is not True:
        raise ImproperlyConfigured("Apercus de facturation desactives.")
    dossier = DossierFacturationAbonnement.objects.select_related(
        "transaction__abonnement", "commande",
    ).get(pk=dossier_id, proprietaire_id=proprietaire_id)
    dossier.full_clean()
    paiement = dossier.transaction
    if (
        dossier.etat != "a_completer" or dossier.emetteur != {}
        or paiement.prestataire != "paytech" or paiement.environnement != "production"
        or paiement.statut != "payee" or paiement.paiement_confirme_le is None
        or paiement.a_verifier or paiement.creation_resultat_incertain
        or paiement.abonnement_id is None
        or dossier.commande.abonnement_id != paiement.abonnement_id
        or dossier.debut_periode != paiement.abonnement.debut_le
        or dossier.fin_periode != paiement.abonnement.echeance_le
    ):
        raise ValidationError("Dossier a examiner avant apercu.", code="dossier_a_verifier")
    return _rendre_pdf(dossier)
