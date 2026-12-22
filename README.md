<p align="center">
  <img src="docs/images/banniere-creditpro.jpg" alt="Bannière CréditPro" width="100%">
</p>

<h1 align="center">
  <img src="credit/static/credit/images/logo-creditpro.png" alt="Logo CréditPro" width="44" align="absmiddle">
  &nbsp;CréditPro
</h1>

<p align="center">
  <strong>Application web de suivi des clients, fournisseurs, dettes, encaissements, règlements et échéances.</strong>
</p>

<p align="center">
  <img alt="Django" src="https://img.shields.io/badge/Django-5.2.18-092E20?style=flat-square&logo=django&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.x-15324F?style=flat-square&logo=python&logoColor=white">
  <img alt="Base de données" src="https://img.shields.io/badge/DB-SQLite%20%7C%20MySQL-0D7C86?style=flat-square">
  <img alt="Exports Word" src="https://img.shields.io/badge/Exports-Word%20(.docx)-2B579A?style=flat-square">
  <img alt="Tests" src="https://img.shields.io/badge/Tests-72%20fichiers-0F9D58?style=flat-square">
  <img alt="Langue" src="https://img.shields.io/badge/Langue-Fran%C3%A7ais-15324F?style=flat-square">
</p>

---

## Sommaire

1. [Présentation du projet](#1-présentation-du-projet)
2. [Aperçu visuel de l'application](#2-aperçu-visuel-de-lapplication)
3. [Fonctionnalités principales](#3-fonctionnalités-principales)
4. [Parcours d'utilisation étape par étape](#4-parcours-dutilisation-étape-par-étape)
5. [Architecture technique](#5-architecture-technique)
6. [Modèle de données](#6-modèle-de-données)
7. [Structure du dépôt](#7-structure-du-dépôt)
8. [Installation et lancement en local](#8-installation-et-lancement-en-local)
9. [Commandes d'administration utiles](#9-commandes-dadministration-utiles)
10. [Tests et validation](#10-tests-et-validation)
11. [Production et déploiement](#11-production-et-déploiement)
12. [Sécurité et règles métier](#12-sécurité-et-règles-métier)
13. [Contact](#13-contact)

---

## 1. Présentation du projet

**CréditPro** est une application web Django multi-propriétaires conçue pour aider les commerçants, indépendants et petites entreprises à centraliser et suivre avec rigueur :

- **Le circuit Clients** : fiches clients, dettes clients (`DET-XXXXXX`), encaissements (`PAY-XXXXXX`), comptabilisation et reçus téléchargeables au format Word (`.docx`).
- **Le circuit Fournisseurs** : fiches fournisseurs, dettes fournisseurs (`DF-XXXXXX`), règlements (`REG-XXXXXX`), comptabilisation et justificatifs téléchargeables au format Word (`.docx`).
- **Le pilotage des échéances et de la trésorerie** : suivi des dettes en retard, du jour ou à venir, et planification de versements prévus (`PREV-XXXXXX`) avec historique et affectation aux paiements réels.
- **L'espace propriétaire** : gestion du profil, de l'identité de l'entreprise (photo & logo stockés en privé), de la sécurité du compte et des abonnements.
- **Le portail d'administration plateforme (`/gestion/`)** : supervision des propriétaires inscrits, activation/suspension manuelle, historique d'administration, offres, abonnements et paramètres globaux.

> **Important** : CréditPro est un **outil de gestion et de suivi**. Il n'accorde pas de prêts, et l'enregistrement d'un encaissement ou d'un règlement dans l'espace de gestion ne déclenche pas de paiement en ligne ni de transfert d'argent.

---

## 2. Aperçu visuel de l'application

> *Les captures ci-dessous ont été générées directement à partir des templates et feuilles CSS réels de CréditPro avec des **données de démonstration fictives** (aucune donnée réelle n'est exposée).*

### Page d'accueil publique (`/`)
Présentation claire du service, accès rapide à la création de compte, à la connexion et aux informations juridiques.

![Page d'accueil publique CréditPro](docs/images/01-accueil-public.png)

### Connexion sécurisée (`/connexion/`)
Authentification avec validation par code de vérification envoyé par e-mail avant l'ouverture complète de la session propriétaire.

![Page de connexion CréditPro](docs/images/02-connexion.png)

### Tableau de bord propriétaire (`/tableau-de-bord/`)
Vue synthétique des compteurs (clients, fournisseurs), des soldes en **FCFA** (reste à recevoir, reste à payer), des mouvements et du suivi des échéances/prévisions.

![Tableau de bord CréditPro](docs/images/03-tableau-de-bord.png)

### Suivi des dettes clients (`/dettes/`)
Liste des dettes clients actives ou comptabilisées, avec numéro de référence, dates d'échéance, montants initiaux, encaissements cumulés et soldes restants.

![Liste des dettes clients](docs/images/04-dettes-clients.png)

### Suivi des dettes fournisseurs (`/dettes-fournisseurs/`)
Circuit dédié et séparé pour les dettes fournisseurs, leurs échéances, règlements associés et comptabilisation.

![Liste des dettes fournisseurs](docs/images/05-dettes-fournisseurs.png)

### Espace propriétaire (`/mon-espace/`)
Gestion des informations personnelles, du profil de l'entreprise, des images privées (photo/logo), du mot de passe et du suivi d'abonnement.

![Espace propriétaire CréditPro](docs/images/06-espace-proprietaire.png)

### Portail d'administration de la plateforme (`/gestion/`)
Tableau de bord administrateur séparé de l'admin Django standard pour piloter les comptes propriétaires, les abonnements et les paramètres généraux.

![Tableau de bord administration CréditPro](docs/images/07-administration.png)

---

## 3. Fonctionnalités principales

| Module | Routes principales | Fonctionnalités clés |
| --- | --- | --- |
| **Vitrine publique** | `/`, `/informations/`, `/informations/<slug>/` | Présentation du service, FAQ, pages d'informations et documents juridiques préparatoires. |
| **Authentification & Email** | `/inscription/`, `/connexion/`, `/verification-email/`, `/deconnexion/` | Inscription propriétaire, code de vérification à usage unique haché en base (expiration 5 min, max 5 tentatives), limitation d'envois, déconnexion en `POST`. |
| **Tableau de bord** | `/tableau-de-bord/` | Indicateurs globaux (reste à recevoir, reste à payer, compteurs), état des échéances et prévisions. |
| **Clients & Dettes** | `/clients/`, `/dettes/`, `/encaissements/`, `/recus-clients/` | Création/modification/désactivation de fiches, autocomplétion (suggestions), dettes `DET-`, comptabilisation, encaissements `PAY-` (espèces, virement, mobile money, chèque, autre), annulation motivée, exports Word (`.docx`). |
| **Fournisseurs & Dettes** | `/fournisseurs/`, `/dettes-fournisseurs/`, `/reglements-fournisseurs/`, `/justificatifs-fournisseurs/` | Fiches fournisseurs, dettes `DF-`, comptabilisation, règlements `REG-`, annulation motivée, exports et justificatifs Word (`.docx`). |
| **Échéances & Planification** | `/dettes/<pk>/echeance/`, `/planification/...` | Date d'échéance (`retard`, `aujourdhui`, `a_venir`, `sans_echeance`, `soldee`, `comptabilisee`), prévisions de versements `PREV-` avec modification, report, annulation motivée et affectation aux mouvements réels. |
| **Espace propriétaire** | `/mon-espace/`, `/mon-espace/images/`, `/mon-espace/securite/` | Profil personnel, profil entreprise (email/téléphone pro, secteur, description), téléversement d'images privées validées (photo/logo), changement de mot de passe. |
| **Abonnements & PayDunya** | `/mon-espace/abonnement/` | Offres (essai gratuit, mensuelle, annuelle), historique des périodes, notifications, préparation de transactions, intégration PayDunya (mode `test` / `live`), webhook IPN sécurisé et réconciliation. |
| **Administration plateforme** | `/gestion/` | Statistiques propriétaires, édition, activation/suspension manuelle, historique d'actions, gestion des offres, abonnements et paramètres globaux. |
| **Socle SSO / MA BOUTIQUE** | `/mon-espace/ma-boutique/` *(éteint par défaut)* | Préparation d'un fournisseur OIDC pour l'intégration **NAFORE DIAMA** (`django-oauth-toolkit`), désactivée par défaut tant qu'elle n'est pas explicitement activée. |

---

## 4. Parcours d'utilisation étape par étape

```mermaid
flowchart LR
    A["1. Inscription"] --> B["2. Code email"]
    B --> C["3. Profil & Entreprise"]
    C --> D["4. Clients & Fournisseurs"]
    D --> E["5. Dettes & Échéances"]
    E --> F["6. Prévisions de versement"]
    F --> G["7. Encaissements / Règlements"]
    G --> H["8. Reçus Word & Comptabilisation"]
```

1. **Créer son compte** — Le propriétaire s'inscrit sur `/inscription/` avec son adresse e-mail et son mot de passe.
2. **Vérifier son adresse e-mail** — Un code temporaire (valable 5 minutes, stocké uniquement sous forme hachée) est envoyé. Sa validation crée une preuve de vérification en session.
3. **Compléter son espace (`/mon-espace/`)** — Renseigner le nom de l'activité, les coordonnées professionnelles, la photo de profil et le logo de l'entreprise (utilisés de manière privée dans l'espace).
4. **Enregistrer les tiers** — Ajouter les fiches **Clients** et **Fournisseurs** (nom, téléphone, adresse, note interne). Les fiches désactivées conservent tout leur historique financier.
5. **Saisir les dettes et échéances** — Enregistrer les dettes clients (`DET-XXXXXX`) ou fournisseurs (`DF-XXXXXX`) en FCFA entiers, avec une date d'échéance optionnelle pour suivre les retards.
6. **Planifier les versements** — Créer des prévisions de versements (`PREV-XXXXXX`) avec date, montant prévu et mode envisagé. Il est possible de les modifier, reporter ou annuler avec motif.
7. **Consigner les mouvements réels** — Enregistrer les encaissements clients (`PAY-XXXXXX`) et les règlements fournisseurs (`REG-XXXXXX`) en rattachant éventuellement une prévision. Toute annulation est tracée avec date et motif (aucune suppression silencieuse).
8. **Générer les documents & clôturer** — Télécharger les reçus et justificatifs Word (`.docx`) puis comptabiliser les dettes soldées ou clôturées.

---

## 5. Architecture technique

```mermaid
flowchart TB
    User["Navigateur (Propriétaire / Administrateur)"] --> Django["Application Django 5.2.18 (config + credit)"]
    PayDunya["PayDunya (API + IPN)"] -.->|"Optionnel (PAYDUNYA_ENABLED)"| Django
    Nafore["NAFORE DIAMA (OIDC)"] -.->|"Désactivé par défaut"| Django

    Django --> DB[("SQLite (local) / MySQL (production)")]
    Django --> Media["Stockage privé (private_media/)"]
    Django --> Docx["Exports Word (python-docx)"]
    Django --> Email["Emails (Console locale / Brevo SMTP)"]
```

### Stack technologique

- **Backend** : Python 3 + **Django 5.2.18**
- **Base de données** :
  - Développement local : **SQLite** (mode `IMMEDIATE`, timeout 20s)
  - Production : **MySQL** (`mysqlclient==2.3.0`, `utf8mb4`, `read committed`, `STRICT_TRANS_TABLES`)
- **Frontend** : Templates Django HTML5, CSS modulaire dédié par écran, JavaScript natif léger (recherche/suggestions, actions dettes, navigation propriétaire), icônes SVG intégrées
- **Génération documentaire** : **python-docx 1.2.0** (reçus clients, fiches dettes, justificatifs fournisseurs), `reportlab==5.1.0`, `pillow==12.3.0`
- **Intégrations réseau & config** : `requests`, `httpx`, `python-dotenv`
- **Paiement d'abonnements** : **PayDunya** (`test` / `live`, vérification serveur, IPN, réconciliation)
- **SSO optionnel** : `django-oauth-toolkit==3.4.1`, `oauthlib`, `jwcrypto`, `cryptography`

---

## 6. Modèle de données

L'application comporte **26 migrations** (`0001_initial` → `0026_planification_versements`) organisées autour d'une isolation stricte par propriétaire :

```mermaid
erDiagram
    PROPRIETAIRE ||--o{ CLIENT : possede
    PROPRIETAIRE ||--o{ FOURNISSEUR : possede
    PROPRIETAIRE ||--o{ CODE_VERIFICATION_EMAIL : verifie
    PROPRIETAIRE ||--o{ ABONNEMENT : souscrit
    PROPRIETAIRE ||--o{ HISTORIQUE_ADMIN : trace

    CLIENT ||--o{ DETTE : contracte
    DETTE ||--o{ PAIEMENT : recoit
    DETTE ||--o{ PREVISION_VERSEMENT : planifie

    FOURNISSEUR ||--o{ DETTE_FOURNISSEUR : facture
    DETTE_FOURNISSEUR ||--o{ REGLEMENT_FOURNISSEUR : regle
    DETTE_FOURNISSEUR ||--o{ PREVISION_VERSEMENT : planifie

    PREVISION_VERSEMENT ||--o{ AFFECTATION_PREVISION : lie
    PAIEMENT |o--o| AFFECTATION_PREVISION : realise
    REGLEMENT_FOURNISSEUR |o--o| AFFECTATION_PREVISION : realise

    OFFRE_ABONNEMENT ||--o{ ABONNEMENT : definit
    COMMANDE_ABONNEMENT ||--o{ TRANSACTION_ABONNEMENT : regroupe
```

---

## 7. Structure du dépôt

```text
CREDITPRO/
├── config/                         # Configuration Django multi-environnements
│   ├── settings.py                 # Paramètres de développement local (SQLite + .env)
│   ├── settings_production.py      # Production PythonAnywhere (MySQL, Brevo SMTP, HTTPS)
│   ├── settings_sandbox.py         # Environnement sandbox isolé
│   ├── settings_mysql_validation.py# Validation dédiée MySQL
│   ├── urls.py                     # Routage racine
│   └── urls_nafore_oidc_validation.py # Routage OIDC optionnel (validation)
├── credit/                         # Application métier principale
│   ├── models.py                   # Modèles cœur, comptes, dettes, mouvements, abonnements
│   ├── facturation_models.py       # Dossier technique de facturation d'abonnement
│   ├── planification_models.py     # Prévisions et affectations de versements
│   ├── *_views.py / *_forms.py     # Vues et formulaires découpés par domaine métier
│   ├── *_services.py               # Logique métier isolée et transactionnelle
│   ├── recu_services.py            # Génération des reçus et justificatifs Word (.docx)
│   ├── paydunya_*.py               # Protocole, lancement, vérification et IPN PayDunya
│   ├── nafore_oidc/                # Socle SSO OIDC (éteint par défaut)
│   ├── management/commands/        # Commandes d'initialisation, rattrapage et réconciliation
│   ├── migrations/                 # 26 migrations de schéma
│   ├── static/credit/              # Feuilles CSS, JS et logo CréditPro
│   ├── templates/credit/           # Templates HTML par module
│   └── tests/                      # 72 fichiers de tests unitaires et d'intégration
├── docs/images/                    # Bannière et captures d'écran de cette documentation
├── manage.py
├── requirements.txt                # Dépendances de base
├── requirements-production.txt     # Dépendances production (+ mysqlclient & OIDC)
├── requirements-nafore-oidc.txt    # Complément OIDC optionnel
└── requirements_mysql_validation.txt
```

---

## 8. Installation et lancement en local

### Étape 1 — Cloner le dépôt

```bash
git clone https://github.com/ZALEDEVLO/creditpro.git
cd creditpro
```

### Étape 2 — Créer et activer l'environnement virtuel

**Windows (PowerShell)** :
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**Linux / macOS** :
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Étape 3 — Installer les dépendances

```bash
pip install -r requirements.txt
```

### Étape 4 — Configurer les variables d'environnement (`.env`)

Créer un fichier `.env` à la racine du projet (ignoré par Git) avec au minimum `DJANGO_SECRET_KEY` :

```env
DJANGO_SECRET_KEY=remplacez-par-une-cle-secrete-longue-et-aleatoire

# Optionnel en local (par défaut, les emails s'affichent dans le terminal)
EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend

# Optionnel — PayDunya désactivé par défaut
PAYDUNYA_ENABLED=false
PAYDUNYA_MODE=test
```

### Étape 5 — Appliquer les migrations et initialiser les données de référence

```bash
python manage.py migrate
python manage.py initialiser_offres_abonnement
python manage.py initialiser_parametres_abonnement
```

### Étape 6 — Créer un compte administrateur (optionnel)

```bash
python manage.py createsuperuser
```

### Étape 7 — Démarrer le serveur de développement

```bash
python manage.py runserver
```

L'application est ensuite accessible sur :
- Accueil public : `http://127.0.0.1:8000/`
- Connexion propriétaire : `http://127.0.0.1:8000/connexion/`
- Tableau de bord propriétaire : `http://127.0.0.1:8000/tableau-de-bord/`
- Administration plateforme : `http://127.0.0.1:8000/gestion/`

---

## 9. Commandes d'administration utiles

| Commande | Rôle |
| --- | --- |
| `python manage.py initialiser_offres_abonnement` | Crée les offres initiales (`essai`, `mensuelle` à 3 000 FCFA, `annuelle` à 30 000 FCFA) sans écraser l'existant. |
| `python manage.py initialiser_parametres_abonnement` | Initialise la configuration singleton des abonnements (essai activé, durée, grâce, seuil d'échéance). |
| `python manage.py rattraper_essais_proprietaires` | Attribue les essais gratuits manquants aux propriétaires existants éligibles. |
| `python manage.py reconcilier_paiements_abonnement [--dry-run] [--limit 50]` | Vérifie et attribue les périodes pour les transactions PayDunya déjà connues sans jamais créer de nouvelle facture. |
| `python manage.py creer_client_nafore_oidc [--mettre-a-jour]` | Crée le client OIDC dédié à NAFORE DIAMA lorsque le SSO est activé (secret lu via variable d'environnement). |

---

## 10. Tests et validation

Le projet dispose de **72 fichiers de tests** dans `credit/tests/` couvrant les modèles, formulaires, services métier, vues, exports, notifications, abonnements, PayDunya, échéances, planification et socle SSO.

```bash
python manage.py test credit
```

Une configuration dédiée (`config.settings_mysql_validation` et `requirements_mysql_validation.txt`) permet également de valider la compatibilité complète des contraintes et migrations sous **MySQL**.

---

## 11. Production et déploiement

La configuration de production (`config/settings_production.py`) est préparée pour un hébergement **PythonAnywhere** (`www.creditprogestion.com`) :

- `DEBUG = False` et cookies sécurisés (`SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `HttpOnly`, `SameSite=Lax`).
- Base de données **MySQL obligatoire** (aucun repli silencieux vers SQLite).
- Envoi d'e-mails transactionnels via **Brevo SMTP** (`smtp-relay.brevo.com:587`, TLS).
- Dépendances complètes via `pip install -r requirements-production.txt`.
- Variables requises côté serveur : `DJANGO_SECRET_KEY`, `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD`, `MYSQL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` (plus les clés PayDunya uniquement si l'intégration est activée).

---

## 12. Sécurité et règles métier

- **Isolation stricte par propriétaire** : chaque requête métier vérifie l'utilisateur connecté, la validité de son espace propriétaire et la preuve de vérification e-mail stockée en session.
- **Codes de vérification e-mail protégés** : aucun code n'est conservé en clair en base de données (empreinte hachée, expiration à 5 minutes, 5 tentatives maximum, limitation des renvois).
- **Intégrité financière** : montants strictement positifs en FCFA entiers, contraintes SQL `CheckConstraint` / `UniqueConstraint`, `on_delete=PROTECT`, aucune suppression silencieuse des mouvements (annulation tracée avec date et motif).
- **Stockage privé des médias** : les photos de profil et logos d'entreprise sont stockés dans `private_media/` sans route publique directe et servis via une vue contrôlée (`/mon-espace/images/<type>/`).
- **Politique d'écriture actuelle** : l'expiration ou l'absence d'abonnement ne bloque pas les écritures métier ; seules la **suspension manuelle** de l'espace/du compte et l'absence de vérification e-mail bloquent les écritures.
- **Secrets hors dépôt** : `.env`, bases SQLite, médias privés, fichiers sandbox et journaux sont exclus via `.gitignore`.

---

## 13. Contact

- **Exploitant** : MAMADOU SALIOU SOW
- **Localisation** : Dakar, Sénégal
- **Contact** : via le dépôt GitHub ([ZALEDEVLO/creditpro](https://github.com/ZALEDEVLO/creditpro/issues)) ou la page **Informations** de l'application déployée.
