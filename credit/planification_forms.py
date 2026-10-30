from django import forms
from .models import ModePaiement


class PrevisionForm(forms.Form):
    montant_prevu = forms.DecimalField(label="Montant prévu (FCFA)", max_digits=14, decimal_places=0, min_value=1, widget=forms.NumberInput(attrs={"class": "form-control", "min": "1", "step": "1"}))
    date_prevue = forms.DateField(label="Date prévue", input_formats=["%Y-%m-%d"], widget=forms.DateInput(format="%Y-%m-%d", attrs={"class": "form-control", "type": "date"}))
    mode_envisage = forms.ChoiceField(label="Mode envisagé", required=False, choices=[("", "Non précisé"), *ModePaiement.choices], widget=forms.Select(attrs={"class": "form-control"}))
    note = forms.CharField(label="Note", required=False, max_length=2000, widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))


class ReportPrevisionForm(forms.Form):
    date_prevue = forms.DateField(label="Nouvelle date prévue", input_formats=["%Y-%m-%d"], widget=forms.DateInput(format="%Y-%m-%d", attrs={"class": "form-control", "type": "date"}))


class AnnulationPrevisionForm(forms.Form):
    confirmer = forms.BooleanField(label="Annuler le reste de cette prévision")
    motif = forms.CharField(label="Motif", min_length=3, max_length=2000, widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}))
