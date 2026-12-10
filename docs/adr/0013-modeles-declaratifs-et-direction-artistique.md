# ADR-0013 — Modèles déclaratifs (`modulis-theme/v1`), options de style et directions artistiques (`canvas` / `swiss`)

- Statut : acceptée
- Date : 4 décembre 2026

## Contexte

Le système de modèles (`apps/themes`) proposait 13 thèmes statiques (1 par métier, 3 universels) et une personnalisation limitée aux couleurs, typographies, angles, variante d'en-tête et ordre des sections. Les utilisateurs souhaitaient :

1. Créer, sauvegarder, exporter, partager et importer des modèles personnalisés sur la plateforme sans exposer le serveur ni les visiteurs à des risques XSS ou de contournement CSP.
2. Disposer d'un choix élargi par catégorie métier avec des directions artistiques inspirées des standards web primés, sans alourdir la page ni introduire de dépendances CDN / WebGL.

## Décision

1. **Format déclaratif strict `modulis-theme/v1`** (`apps/themes/manifest.py`, modèle `UserTemplate`) :
   - Validation par liste blanche de clés, plafond de taille JSON à `32 Ko`, couleurs `#RRGGBB` uniquement, polices/angles/layouts whitelistés, options de style whitelistées (`density`, `service_card`, `gallery_grid`) et `<= 6` blocs texte pur (aucun HTML/CSS/JS arbitraire ni fichier binaire).
   - Partage opt-in via code dédié `MOD-XXXX-XXXX` (`is_shared=False` par défaut), quota de `20` modèles sauvegardés par utilisateur, protection anti-IDOR stricte et journalisation dans `platform.audit`.
   - Limiteur de débit sur l'import (`30/h`) et contrôle CSP strict sur la prévisualisation (`FRAME_SELF`).
2. **Extension CSS/HTML sans WebGL** (`apps/public/templates/public/themes/`, `static/css/themes/`) :
   - Ajout des layouts `canvas` (*Canvas — immersif spatial*) et `swiss` (*Index — architectural Studio*) en CSS pur + hooks `data-*` existants (`site-motion.js` < `8 Ko`), en préservant la CSP sans style ni script inline, la sémantique SEO (`<h1>` unique, JSON-LD) et le budget `< 120 Ko`.
   - Extension du catalogue de `13` à `35` modèles (`3` par catégorie métier, `5` universels, tous dotés d'au moins un thème gratuit actif et d'un thème premium par catégorie) via la migration `0006_catalogue_expansion_and_layouts`.
3. **Outillage de validation développeur** : commande en lecture seule `python manage.py validate_theme_manifest <fichier.json> [--render-slug <slug>]` contrôlant schéma, contrastes WCAG AA, CSP et invariants SEO.

## Alternatives écartées

- **Upload de templates HTML/CSS/JS libres par les utilisateurs** : introduirait des failles XSS/CSRF stockées, casserait la politique CSP sans `unsafe-inline`, exposerait le domaine public à du phishing et dégraderait le SEO et les budgets mobiles (`< 120 Ko`).
- **Chargement WebGL / Three.js ou Google Fonts CDN** : incompatible avec la CSP stricte (`script-src 'self'`, `font-src 'self'`), dépasserait le budget JS (`8 Ko`) et pénaliserait les connexions mobiles 3G/4G.

## Conséquences

- Les utilisateurs disposent d'une bibliothèque de `35` modèles prêts à l'emploi + création/import/export JSON illimité dans les bornes de `modulis-theme/v1`.
- Aucune régression possible sur les pages publiées existantes : tous les tokens de couleur passent par `derive_tokens()` (contraste WCAG AA garanti `>= 4.5`) et les migrations précédentes restent intactes.

## Note (10 déc. 2026)

Six modèles reprenaient le nom de marques ou de studios réels (code, nom, palettes ou vignette). La migration `0007_rename_brand_named_themes` les renomme (`lusion`→`cobalt`, `obys`→`index`, `linear`→`obsidienne`, `freight`→`grille`, `aesop`→`botanique`, `jacquemus`→`soleil`) : aucun nom de marque tierce dans le catalogue, les vignettes ni les pages publiques.
