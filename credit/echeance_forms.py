from django import forms


class EcheanceDetteForm(forms.Form):
    date_echeance = forms.DateField(
        label="Date d’échéance", required=False, input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date", "class": "form-control"}),
        help_text="Laissez vide si aucune date limite n’a été convenue.",
    )
