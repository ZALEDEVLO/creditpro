import uuid
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .abonnement_acces_services import exiger_ecriture_metier
from .models import AffectationPrevision
from .paiement_forms import EncaissementClientForm
from .reglement_fournisseur_forms import ReglementFournisseurForm
from .planification_forms import AnnulationPrevisionForm, PrevisionForm, ReportPrevisionForm
from .planification_services import annuler_prevision, configuration, creer_prevision, enregistrer_mouvement_prevu, modifier_prevision, prevision_autorisee, reporter_prevision
from .views import _proprietaire_de_la_requete

SALT = "creditpro.planification.v1"


def _jeton(proprietaire, action, cible, version=None):
    return signing.dumps({"proprietaire": proprietaire.pk, "action": action, "cible": cible, "version": version, "nonce": str(uuid.uuid4())}, salt=SALT)


def _lire_jeton(texte, proprietaire, action, cible):
    try:
        donnees = signing.loads(texte, salt=SALT, max_age=3600)
        if donnees["proprietaire"] != proprietaire.pk or donnees["action"] != action or donnees["cible"] != cible:
            raise ValueError()
        uuid.UUID(donnees["nonce"])
        return donnees
    except (signing.BadSignature, KeyError, TypeError, ValueError, AttributeError):
        raise ValidationError("Le formulaire a expiré ou est invalide. Rechargez la page.") from None


def _fiche(dette, circuit):
    return dette.client if circuit == "client" else dette.fournisseur


def _retour(dette, circuit):
    return reverse(configuration(circuit)[3], args=[_fiche(dette, circuit).pk]) + "#planning"


@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
@csrf_protect
def prevision_creer(request, circuit, dette_pk):
    proprietaire = _proprietaire_de_la_requete(request)
    modele, relation, _, _, _ = configuration(circuit)
    dette = get_object_or_404(modele, pk=dette_pk, **{relation + "__proprietaire": proprietaire})
    exiger_ecriture_metier(proprietaire)
    cible = f"{circuit}:{dette.pk}"
    form = PrevisionForm(request.POST if request.method == "POST" else None, initial={"date_prevue": timezone.localdate()})
    jeton = _jeton(proprietaire, "creer", cible)
    statut = 200
    if request.method == "POST":
        valide = form.is_valid()
        try:
            preuve = _lire_jeton(request.POST.get("jeton_planification", ""), proprietaire, "creer", cible)
            if valide:
                creer_prevision(proprietaire_id=proprietaire.pk, circuit=circuit, dette_id=dette.pk, cle_creation=preuve["nonce"], **form.cleaned_data)
                return HttpResponseRedirect(_retour(dette, circuit))
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        statut = 400
    return render(request, "credit/planification/formulaire.html", {"proprietaire": proprietaire, "form": form, "jeton_planification": jeton, "dette": dette, "titre": "Planifier un encaissement" if circuit == "client" else "Planifier un règlement", "retour": _retour(dette, circuit), "circuit": circuit}, status=statut)


@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
@csrf_protect
def prevision_action(request, pk, action):
    proprietaire = _proprietaire_de_la_requete(request)
    p = prevision_autorisee(proprietaire, pk)
    exiger_ecriture_metier(proprietaire)
    classes = {"modifier": PrevisionForm, "reporter": ReportPrevisionForm, "annuler": AnnulationPrevisionForm}
    if action not in classes:
        from django.http import Http404
        raise Http404("Action introuvable.")
    initial = {"montant_prevu": p.montant_prevu, "date_prevue": p.date_prevue, "mode_envisage": p.mode_envisage, "note": p.note}
    form = classes[action](request.POST if request.method == "POST" else None, initial=initial)
    jeton = _jeton(proprietaire, action, p.pk, p.modifie_le.isoformat())
    statut = 200
    if request.method == "POST":
        valide = form.is_valid()
        try:
            preuve = _lire_jeton(request.POST.get("jeton_planification", ""), proprietaire, action, p.pk)
            if valide:
                arguments = {"proprietaire_id": proprietaire.pk, "prevision_id": p.pk, "version": preuve["version"]}
                donnees = dict(form.cleaned_data)
                donnees.pop("confirmer", None)
                service = {"modifier": modifier_prevision, "reporter": reporter_prevision, "annuler": annuler_prevision}[action]
                service(**arguments, **donnees)
                return HttpResponseRedirect(_retour(p.dette, p.circuit))
        except ValidationError as exc:
            form.add_error(None, " ".join(exc.messages))
        statut = 400
    return render(request, "credit/planification/formulaire.html", {"proprietaire": proprietaire, "form": form, "jeton_planification": jeton, "dette": p.dette, "prevision": p, "titre": {"modifier": "Modifier la prévision", "reporter": "Reporter le versement", "annuler": "Annuler la prévision"}[action], "retour": _retour(p.dette, p.circuit), "circuit": p.circuit}, status=statut)


@never_cache
@login_required(login_url="credit:connexion")
@require_http_methods(["GET", "POST"])
@csrf_protect
def prevision_mouvement(request, pk):
    proprietaire = _proprietaire_de_la_requete(request)
    p = prevision_autorisee(proprietaire, pk)
    exiger_ecriture_metier(proprietaire)
    circuit, dette = p.circuit, p.dette
    preuve, erreur_jeton = None, None
    if request.method == "POST":
        try:
            preuve = _lire_jeton(request.POST.get("jeton_planification", ""), proprietaire, "mouvement", p.pk)
        except ValidationError as exc:
            erreur_jeton = exc
        if preuve:
            ancienne = AffectationPrevision.objects.filter(prevision=p, cle_validation=preuve["nonce"]).select_related("paiement", "reglement").first()
            if ancienne:
                return HttpResponseRedirect(reverse(configuration(circuit)[4], args=[(ancienne.paiement or ancienne.reglement).pk]))
    classe = EncaissementClientForm if circuit == "client" else ReglementFournisseurForm
    initial = {"dette": dette.pk, "montant": min(p.reste_prevu, max(dette.solde, 0)), "date_paiement": timezone.localdate(), "note_interne": p.note}
    if p.mode_envisage:
        initial["mode_paiement"] = p.mode_envisage
    form = classe(request.POST if request.method == "POST" else None, proprietaire=proprietaire, initial=initial)
    form.fields["dette"].queryset = form.fields["dette"].queryset.filter(pk=dette.pk)
    statut = 200
    if request.method == "POST":
        valide = form.is_valid()
        if erreur_jeton:
            form.add_error(None, " ".join(erreur_jeton.messages))
        elif valide:
            donnees = dict(form.cleaned_data)
            donnees.pop("dette")
            try:
                mouvement = enregistrer_mouvement_prevu(proprietaire_id=proprietaire.pk, prevision_id=p.pk, cle_validation=preuve["nonce"], version=preuve["version"], **donnees)
            except ValidationError as exc:
                form.add_error(None, " ".join(exc.messages))
            else:
                return HttpResponseRedirect(reverse(configuration(circuit)[4], args=[mouvement.pk]))
        statut = 400
    modele = "credit/paiements/formulaire.html" if circuit == "client" else "credit/reglements_fournisseurs/formulaire.html"
    return render(request, modele, {"proprietaire": proprietaire, "form": form, "titre": "Enregistrer un encaissement" if circuit == "client" else "Enregistrer un règlement fournisseur", "action_planification": request.path, "prevision_planification": p, "jeton_planification": _jeton(proprietaire, "mouvement", p.pk, p.modifie_le.isoformat())}, status=statut)
