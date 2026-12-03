# Modèles personnalisés & Catalogue 2026 (`modulis-theme/v1`)

Documentation technique des évolutions de `apps/themes` : modèles personnalisables/importables (`modulis-theme/v1`), options de style whitelistées, nouveaux layouts `canvas` et `swiss`, et extension du catalogue à **35 modèles** répartis dans les **11 catégories**.

---

## 1. Architecture du format déclaratif `modulis-theme/v1`

Un modèle utilisateur (`UserTemplate`) ne stocke jamais de code HTML, CSS ou JavaScript. Il stocke un manifeste JSON validé et normalisé par [apps/themes/manifest.py](../../apps/themes/manifest.py) :

```json
{
  "schema": "modulis-theme/v1",
  "meta": {
    "name": "Lusion Cobalt Perso",
    "description": "Palette cobalt & menthe sur layout canvas.",
    "base_theme": "lusion"
  },
  "theme": {
    "layout": "canvas",
    "font_pair": "archivo",
    "corners": "rounded",
    "cta_label": "Démarrer un projet",
    "palette": {
      "primary": "#1A2FFB",
      "accent": "#00E5A3",
      "background": "#F4F5FC",
      "surface": "#FFFFFF",
      "text": "#0B0D17"
    },
    "style_options": {
      "density": "normal",
      "service_card": "card",
      "gallery_grid": "editorial"
    },
    "sections": [
      {"key": "about", "visible": true},
      {"key": "services", "visible": true},
      {"key": "gallery", "visible": true},
      {"key": "hours", "visible": true},
      {"key": "area", "visible": true},
      {"key": "links", "visible": true},
      {"key": "contact", "visible": true}
    ]
  },
  "starter_blocks": [
    {
      "kind": "faq",
      "title": "Questions fréquentes",
      "data": {
        "items": [
          {"question": "Délai moyen ?", "answer": "Sous 7 jours ouvrés."}
        ]
      },
      "style": {"bg": "surface", "spacing": "normal", "align": "left"}
    }
  ]
}
```

### Règles de sécurité & invariants

| Contrainte | Valeur / Comportement | Emplacement |
|---|---|---|
| Taille brute du manifeste | `<= 32 Ko` (`MAX_MANIFEST_BYTES`) | `apps/themes/manifest.py` |
| Couleurs | Format `#RRGGBB` strict uniquement (`derive_tokens()` garantit WCAG AA `>= 4.5`) | `apps/themes/services.py` |
| Layouts autorisés | `split_photo`, `cover_color`, `centered`, `card`, `editorial`, `magazine`, `canvas`, `swiss` | `apps/themes/models.py` |
| Options de style | `density` (`compact`/`normal`/`airy`), `service_card` (`card`/`lined`/`soft`), `gallery_grid` (`editorial`/`uniform`/`tiles`) → classes `body.t-dens--*`, `body.t-srv--*`, `body.t-gal--*` | `apps/themes/services.py`, `static/css/themes/base.css` |
| Blocs initiaux | `<= 6` blocs texte pur sans fichier binaire, nettoyés par `clean_manifest_block()` et créés via `create_blocks_from_manifest()` | `apps/blocks/services.py` |
| Quota par compte | `20` modèles sauvegardés max (`MAX_USER_TEMPLATES`) | `apps/themes/manifest.py` |
| Partage par code | Privé par défaut (`is_shared=False`), code unique `MOD-XXXX-XXXX`, contrôle anti-IDOR sur lecture/suppression/application | `apps/themes/manifest.py`, `apps/themes/views.py` |
| Rate limit import | `30/h` sur `/espace/modeles/importer/` | `apps/themes/views.py` |

---

## 2. Routes Dashboard

Toutes les vues sont protégées par authentification + `@profile_required` (`apps/themes/urls.py`) :

- `GET /espace/modeles/` : galerie des **35 modèles** filtrables par catégorie + accès vers *Mes modèles* et *Importer*.
- `GET|POST /espace/modeles/personnaliser/` : éditeur temps réel avec aperçu iframe protégé CSP (`FRAME_SELF`), choix de `style_options`, sauvegarde en brouillon et export JSON.
- `GET /espace/modeles/exporter.json` : export téléchargeable en `modulis-theme/v1` (`?source=live|draft|tpl:<id>`).
- `GET|POST /espace/modeles/mes-modeles/` : sauvegarde du design actif en modèle réutilisable, activation/désactivation du partage par code `MOD-XXXX-XXXX`, application ou suppression.
- `GET|POST /espace/modeles/importer/` : import d'un fichier `.json` / JSON collé / code de partage (`applique en brouillon` ou `sauvegarde + applique`).

---

## 3. Catalogue 2026 & Directions `canvas` / `swiss`

- **`canvas` (*Canvas — immersif Lusion*)** : [canvas.html](../../apps/public/templates/public/themes/canvas.html) + [canvas.css](../../static/css/themes/canvas.css). Barre télémétrique haute, halo radial multicouche CSS (`color-mix`), viewport flottant `backdrop-filter`, lueur d'accent sur bordure `1px`.
- **`swiss` (*Index — architectural Studio*)** : [swiss.html](../../apps/public/templates/public/themes/swiss.html) + [swiss.css](../../static/css/themes/swiss.css). Grille `1px solid var(--c-text)`, repères `+`, numérotation `01 //`, bande technique inversée et survol à inversion complète de contraste.
- **Catalogue (`35` modèles)** : [0006_catalogue_expansion_and_layouts.py](../../apps/themes/migrations/0006_catalogue_expansion_and_layouts.py) ajoute 22 modèles (chaque catégorie métier dispose de 3 modèles — gratuit et premium — et `Universel` en dispose de 5), accompagnés de leurs miniatures SVG dans `static/img/themes/`.

---

## 4. Outil CLI & Tests en mode développement

### Valider un manifeste local en lecture seule

```bash
python manage.py validate_theme_manifest chemin/vers/mon_modele.json
python manage.py validate_theme_manifest chemin/vers/mon_modele.json --render-slug profil-demo
```

La commande valide le schéma JSON, calcule tous les ratios de contraste WCAG AA dérivés (`bg`, `surface`, `text`, `muted`, `primary-ink`, `accent-text`) et, si `--render-slug` est fourni, simule un rendu complet sans écrire en base en contrôlant l'absence de `style=` / `<script>` inline.

### Suite de vérification complète

```bash
make check   # Ruff lint + format, manage.py check, makemigrations --check, pytest (>= 80% couv.)
make dtest   # Suite complète sur PostgreSQL dans Docker
make pages   # Parcours HTTP public + espace pro + admin 2FA
```
