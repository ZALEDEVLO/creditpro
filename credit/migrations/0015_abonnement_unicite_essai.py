from django.db import migrations, models
from django.db.models import Count


def verifier_avant_unicite(apps, schema_editor):
    connexion = schema_editor.connection
    alias = connexion.alias

    if not connexion.features.supports_virtual_generated_columns:
        raise RuntimeError(
            "Cette base ne prend pas en charge les colonnes "
            "calculées virtuelles nécessaires à l'unicité de l'essai."
        )

    Abonnement = apps.get_model("credit", "Abonnement")

    doublons = list(
        Abonnement.objects.using(alias)
        .filter(type_offre_applique="essai")
        .order_by()
        .values("proprietaire_id")
        .annotate(nombre=Count("pk"))
        .filter(nombre__gt=1)[:20]
    )

    if doublons:
        details = ", ".join(
            f"#{ligne['proprietaire_id']} "
            f"({ligne['nombre']} essais)"
            for ligne in doublons
        )

        raise RuntimeError(
            "Migration arrêtée : plusieurs essais existent "
            f"pour certains propriétaires : {details}. "
            "Aucune suppression automatique n'est effectuée."
        )

    if connexion.vendor == "mysql":
        Proprietaire = apps.get_model("credit", "Proprietaire")
        OffreAbonnement = apps.get_model("credit", "OffreAbonnement")

        Utilisateur = (
            Proprietaire._meta
            .get_field("utilisateur")
            .remote_field.model
        )

        tables = [
            Proprietaire._meta.db_table,
            Utilisateur._meta.db_table,
            OffreAbonnement._meta.db_table,
            Abonnement._meta.db_table,
        ]

        placeholders = ", ".join(["%s"] * len(tables))

        with connexion.cursor() as cursor:
            cursor.execute(
                "SELECT TABLE_NAME, ENGINE "
                "FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() "
                f"AND TABLE_NAME IN ({placeholders})",
                tables,
            )

            moteurs = {
                nom: moteur
                for nom, moteur in cursor.fetchall()
            }

        non_innodb = [
            nom
            for nom in tables
            if str(moteurs.get(nom, "")).upper() != "INNODB"
        ]

        if non_innodb:
            raise RuntimeError(
                "Migration arrêtée : les tables suivantes "
                "doivent utiliser InnoDB pour les transactions "
                "et verrouillages du service : "
                + ", ".join(non_innodb)
            )


class Migration(migrations.Migration):
    dependencies = [
        ("credit", "0014_proprietaire_telephone_professionnel"),
    ]

    operations = [
        migrations.RunPython(
            verifier_avant_unicite,
            reverse_code=migrations.RunPython.noop,
        ),
        migrations.AddField(
            model_name="abonnement",
            name="marqueur_essai",
            field=models.GeneratedField(
                verbose_name="Marqueur technique de l'essai",
                expression=models.Case(
                    models.When(
                        type_offre_applique="essai",
                        then=models.Value(1),
                    ),
                    default=models.Value(None),
                    output_field=models.IntegerField(),
                ),
                output_field=models.IntegerField(),
                db_persist=False,
                null=True,
                blank=True,
            ),
        ),
        migrations.AddConstraint(
            model_name="abonnement",
            constraint=models.UniqueConstraint(
                fields=["proprietaire", "marqueur_essai"],
                name="credit_abo_un_essai_owner",
            ),
        ),
    ]