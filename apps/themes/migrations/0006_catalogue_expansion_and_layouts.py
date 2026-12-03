"""Expand catalogue from 13 to 35 themes across all 11 categories and add Lusion/Studio layouts."""

from django.db import migrations, models

ALL = ["about", "services", "gallery", "hours", "area", "links", "contact"]
LAYOUT_CHOICES = [
    ("split_photo", "Studio — colonne image fixe"),
    ("cover_color", "Signature — typographie XXL"),
    ("centered", "Bento — grille de tuiles"),
    ("card", "Carte — luxe épuré"),
    ("editorial", "Éditorial — serif magazine"),
    ("magazine", "Vitrine — grande image"),
    ("canvas", "Canvas — immersif Lusion"),
    ("swiss", "Index — architectural Studio"),
]
PREVIOUS_LAYOUT_CHOICES = LAYOUT_CHOICES[:-2]


def pal(primary, accent, background, surface, text, name=""):
    data = {"primary": primary, "accent": accent, "background": background, "surface": surface, "text": text}
    if name:
        data["name"] = name
    return data


NEW_THEMES = [
    {
        "code": "lusion",
        "name": "Lusion Cobalt",
        "category": "universel",
        "layout": "canvas",
        "font_pair": "archivo",
        "corners": "rounded",
        "order": 5,
        "premium": False,
        "cta_label": "Démarrer un projet",
        "description": "Inspiré des studios WebGL : bandeau télémétrique, bleu cobalt électrique et lueur spatiale. "
        "Net, immersif et léger.",
        "palette": pal("#1A2FFB", "#00E5A3", "#F4F5FC", "#FFFFFF", "#0B0D17"),
        "presets": [
            pal("#1A2FFB", "#00E5A3", "#F4F5FC", "#FFFFFF", "#0B0D17", "Cobalt Lusion"),
            pal("#3B5BFF", "#00F0B5", "#090B14", "#111528", "#F1F3FC", "Nuit spatiale"),
            pal("#0E172A", "#1A2FFB", "#F5F7FB", "#FFFFFF", "#0B0D17", "Carbone & cobalt"),
        ],
        "sections": ALL,
    },
    {
        "code": "obys",
        "name": "Index Obys",
        "category": "universel",
        "layout": "swiss",
        "font_pair": "bricolage",
        "corners": "sharp",
        "order": 15,
        "premium": True,
        "cta_label": "Prendre contact",
        "description": "Grille architecturale exposée 1 px, croix d'alignement et contraste franc vermillon. "
        "L'esthétique des agences primées.",
        "palette": pal("#111111", "#FF4D29", "#F3F2EE", "#FFFFFF", "#111111"),
        "presets": [
            pal("#111111", "#FF4D29", "#F3F2EE", "#FFFFFF", "#111111", "Vermillon Obys"),
            pal("#FF4D29", "#ECEAE4", "#101012", "#18181B", "#F3F2EE", "Noir Freight"),
            pal("#1736F5", "#111111", "#F4F5F7", "#FFFFFF", "#111111", "Bleu Klein"),
        ],
        "sections": ALL,
    },
    {
        "code": "linear",
        "name": "Linear Void",
        "category": "tech_freelance",
        "layout": "canvas",
        "font_pair": "bricolage",
        "corners": "soft",
        "order": 130,
        "premium": True,
        "cta_label": "Discuter de ton produit",
        "description": "Mode nuit obsidienne façon Linear : bordures fines lumineuses, halo indigo/cyan et "
        "hiérarchie chirurgicale.",
        "palette": pal("#6E7BF2", "#38BDF8", "#090A0F", "#11131D", "#F1F5F9"),
        "presets": [
            pal("#6E7BF2", "#38BDF8", "#090A0F", "#11131D", "#F1F5F9", "Obsidienne"),
            pal("#A855F7", "#2DD4BF", "#0B0A12", "#151324", "#F4F1FA", "Nébuleuse"),
            pal("#4338CA", "#0284C7", "#F5F6FA", "#FFFFFF", "#0F172A", "Clair technique"),
        ],
        "sections": ["about", "services", "gallery", "links", "hours", "area", "contact"],
    },
    {
        "code": "freight",
        "name": "Grid Studio",
        "category": "tech_freelance",
        "layout": "swiss",
        "font_pair": "mono",
        "corners": "sharp",
        "order": 140,
        "premium": False,
        "cta_label": "Réserver un créneau",
        "description": "Système grille suisse & monospace : fiches techniques encadrées, zéro superflu, pensé pour "
        "ingénieurs et designers.",
        "palette": pal("#0D9488", "#F59E0B", "#F7F6F2", "#FFFFFF", "#131615"),
        "presets": [
            pal("#0D9488", "#F59E0B", "#F7F6F2", "#FFFFFF", "#131615", "Papier & sarcelle"),
            pal("#2DD4BF", "#FBBF24", "#0C1110", "#131B19", "#ECF4F2", "Terminal brut"),
            pal("#2563EB", "#EF4444", "#F4F5F7", "#FFFFFF", "#111827", "Cobalt blueprint"),
        ],
        "sections": ["about", "services", "links", "gallery", "hours", "area", "contact"],
    },
    {
        "code": "beton",
        "name": "Béton & Plan",
        "category": "artisan_btp",
        "layout": "swiss",
        "font_pair": "archivo",
        "corners": "sharp",
        "order": 150,
        "premium": False,
        "cta_label": "Demander un devis",
        "description": "Inspiration plan d'architecte : béton minéral, orange brique, grilles d'atelier et "
        "chantiers structurés au millimètre.",
        "palette": pal("#2B2D2F", "#E05A2B", "#EAE8E3", "#FFFFFF", "#161718"),
        "presets": [
            pal("#2B2D2F", "#E05A2B", "#EAE8E3", "#FFFFFF", "#161718", "Béton & brique"),
            pal("#1E3A5F", "#F59E0B", "#ECEFF4", "#FFFFFF", "#111827", "Acier chantier"),
            pal("#E05A2B", "#F4D35E", "#171718", "#202124", "#F2F0EC", "Asphalte"),
        ],
        "sections": ["services", "gallery", "about", "area", "hours", "links", "contact"],
    },
    {
        "code": "architecte",
        "name": "Maître d'Œuvre",
        "category": "artisan_btp",
        "layout": "canvas",
        "font_pair": "bricolage",
        "corners": "soft",
        "order": 160,
        "premium": True,
        "cta_label": "Étudier mon projet",
        "description": "Studio d'architecture contemporain : ardoise profonde, laiton chaud, grandes vues et "
        "présentation statutaire.",
        "palette": pal("#182026", "#C89B54", "#F5F3EE", "#FFFFFF", "#14191D"),
        "presets": [
            pal("#182026", "#C89B54", "#F5F3EE", "#FFFFFF", "#14191D", "Ardoise & laiton"),
            pal("#C89B54", "#8FA8B8", "#12171B", "#1A2127", "#EEECE6", "Nuit d'atelier"),
            pal("#4A3F35", "#B5653B", "#F6F2EC", "#FFFFFF", "#211C17", "Bois & argile"),
        ],
        "sections": ["gallery", "services", "about", "area", "hours", "links", "contact"],
    },
    {
        "code": "aesop",
        "name": "Botanique",
        "category": "beaute",
        "layout": "editorial",
        "font_pair": "fraunces",
        "corners": "soft",
        "order": 170,
        "premium": True,
        "cta_label": "Réserver un soin",
        "description": "Inspiration apothicaire éditoriale : vert olive, ambre doux, papier lin et serif Fraunces. "
        "Serein et tactile.",
        "palette": pal("#3A4637", "#C58F5E", "#F4EFE6", "#FAF7F1", "#22261E"),
        "presets": [
            pal("#3A4637", "#C58F5E", "#F4EFE6", "#FAF7F1", "#22261E", "Olive & ambre"),
            pal("#5A3E36", "#D4A373", "#F7F1EB", "#FFFFFF", "#271A16", "Cacao & miel"),
            pal("#C58F5E", "#A3B18A", "#161B15", "#1F261E", "#F1ECE2", "Soir botanique"),
        ],
        "sections": ["about", "services", "gallery", "hours", "area", "links", "contact"],
    },
    {
        "code": "nacre",
        "name": "Nacre Studio",
        "category": "beaute",
        "layout": "canvas",
        "font_pair": "instrument",
        "corners": "rounded",
        "order": 180,
        "premium": False,
        "cta_label": "Prendre rendez-vous",
        "description": "Luxe doux et lumineux : halo nacré, grenat poudré, serif Instrument et cartes flottantes "
        "pour soins et beauté.",
        "palette": pal("#7C3E4F", "#E6C2B8", "#FAF4F0", "#FFFFFF", "#23171B"),
        "presets": [
            pal("#7C3E4F", "#E6C2B8", "#FAF4F0", "#FFFFFF", "#23171B", "Nacre & grenat"),
            pal("#4B5563", "#D8C3A5", "#F7F5F2", "#FFFFFF", "#1F242B", "Perle grise"),
            pal("#9C4A6A", "#F2D5DF", "#FAF2F6", "#FFFFFF", "#28141E", "Fleur de soie"),
        ],
        "sections": ["about", "services", "gallery", "hours", "area", "links", "contact"],
    },
    {
        "code": "bistrot",
        "name": "Comptoir & Carte",
        "category": "restauration",
        "layout": "editorial",
        "font_pair": "fraunces",
        "corners": "soft",
        "order": 190,
        "premium": False,
        "cta_label": "Réserver une table",
        "description": "Esprit menu de chef : vert pin, terre cuite, filets pointillés devant les prix et "
        "ambiance conviviale.",
        "palette": pal("#1D352A", "#C96A32", "#F6F1E7", "#FFFDF8", "#18241D"),
        "presets": [
            pal("#1D352A", "#C96A32", "#F6F1E7", "#FFFDF8", "#18241D", "Pin & terre cuite"),
            pal("#7A2323", "#D4A14C", "#F9F4EB", "#FFFFFF", "#261212", "Bistro bordeaux"),
            pal("#2C3E50", "#E07A5F", "#F5F3EE", "#FFFFFF", "#19222B", "Ardoise marine"),
        ],
        "sections": ["services", "gallery", "about", "hours", "area", "links", "contact"],
    },
    {
        "code": "braise",
        "name": "Braise Nocturne",
        "category": "restauration",
        "layout": "canvas",
        "font_pair": "instrument",
        "corners": "rounded",
        "order": 200,
        "premium": True,
        "cta_label": "Commander ou réserver",
        "description": "Atmosphère table gastronomique du soir : fond charbon, braise cuivrée, dorure douce et "
        "mise en avant du plat signature.",
        "palette": pal("#C84B2F", "#E8C170", "#120E0C", "#1B1512", "#F4EDE4"),
        "presets": [
            pal("#C84B2F", "#E8C170", "#120E0C", "#1B1512", "#F4EDE4", "Braise & or"),
            pal("#8C2F39", "#E9C46A", "#140D10", "#20151A", "#F6EDF0", "Vignoble nuit"),
            pal("#9E331B", "#E8A838", "#F8F2EA", "#FFFFFF", "#26140F", "Midi épicé"),
        ],
        "sections": ["services", "gallery", "hours", "about", "area", "links", "contact"],
    },
    {
        "code": "jacquemus",
        "name": "Soleil & Lin",
        "category": "mode",
        "layout": "magazine",
        "font_pair": "bricolage",
        "corners": "rounded",
        "order": 210,
        "premium": False,
        "cta_label": "Voir la sélection",
        "description": "Énergie solaire méditerranéenne : ocre, citron doux, grand visuel lookbook et ruban "
        "incliné très mode.",
        "palette": pal("#D45B2A", "#F4D35E", "#FBF7EE", "#FFFFFF", "#261912"),
        "presets": [
            pal("#D45B2A", "#F4D35E", "#FBF7EE", "#FFFFFF", "#261912", "Soleil & lin"),
            pal("#1E40AF", "#FBBF24", "#F7F8FC", "#FFFFFF", "#131C3A", "Azur Riviera"),
            pal("#2D6A4F", "#F4A261", "#F5F7F2", "#FFFFFF", "#16241B", "Figuier"),
        ],
        "sections": ["gallery", "services", "about", "area", "hours", "links", "contact"],
    },
    {
        "code": "avantgarde",
        "name": "Monolith Noir",
        "category": "mode",
        "layout": "swiss",
        "font_pair": "archivo",
        "corners": "sharp",
        "order": 220,
        "premium": True,
        "cta_label": "Commander sur mesure",
        "description": "Maison de création contemporaine : noir absolu, grège architectural, lignes strictes "
        "inspirées des grands lookbooks.",
        "palette": pal("#D6CFC2", "#B8A27A", "#0C0C0C", "#151515", "#ECEAE4"),
        "presets": [
            pal("#D6CFC2", "#B8A27A", "#0C0C0C", "#151515", "#ECEAE4", "Monolith noir"),
            pal("#141414", "#A68A5B", "#F3F1EC", "#FFFFFF", "#141414", "Craie & sable"),
            pal("#E05252", "#ECEAE4", "#0E0D0D", "#191717", "#F2EFEA", "Écarlate nuit"),
        ],
        "sections": ["gallery", "about", "services", "area", "hours", "links", "contact"],
    },
    {
        "code": "clinique",
        "name": "Clinique Claire",
        "category": "sante",
        "layout": "split_photo",
        "font_pair": "humanist",
        "corners": "soft",
        "order": 230,
        "premium": False,
        "cta_label": "Prendre rendez-vous",
        "description": "Clarté médicale moderne : colonne portrait fixe, bleu clinique rassurant, vert soin et "
        "accès direct aux horaires.",
        "palette": pal("#0F5C6E", "#3EB489", "#F3F8F9", "#FFFFFF", "#102830"),
        "presets": [
            pal("#0F5C6E", "#3EB489", "#F3F8F9", "#FFFFFF", "#102830", "Bleu clinique"),
            pal("#2563EB", "#60A5FA", "#F4F7FC", "#FFFFFF", "#13203B", "Azur clair"),
            pal("#1F6E58", "#84CC16", "#F3F8F5", "#FFFFFF", "#132921", "Pharmacie"),
        ],
        "sections": ["about", "services", "hours", "area", "gallery", "links", "contact"],
    },
    {
        "code": "equilibre",
        "name": "Équilibre",
        "category": "sante",
        "layout": "card",
        "font_pair": "fraunces",
        "corners": "rounded",
        "order": 240,
        "premium": True,
        "cta_label": "Planifier une séance",
        "description": "Carte zen centrée façon maison de soin : sauge apaisante, sable chaud, typographie "
        "éditoriale douce.",
        "palette": pal("#2E5A44", "#D9A773", "#F6F4EE", "#FFFFFF", "#1B2821"),
        "presets": [
            pal("#2E5A44", "#D9A773", "#F6F4EE", "#FFFFFF", "#1B2821", "Sauge & sable"),
            pal("#3B5270", "#E2B49A", "#F4F6F9", "#FFFFFF", "#1A2330", "Brume"),
            pal("#6B4E71", "#E2C2C6", "#F7F4F8", "#FFFFFF", "#261B29", "Lavande douce"),
        ],
        "sections": ["about", "services", "hours", "area", "gallery", "links", "contact"],
    },
    {
        "code": "statut",
        "name": "Chancellerie",
        "category": "conseil_juridique",
        "layout": "swiss",
        "font_pair": "serif",
        "corners": "sharp",
        "order": 250,
        "premium": False,
        "cta_label": "Demander un avis",
        "description": "Sommaire structuré en grille 1 px : marine institutionnel, laiton discret, lecture "
        "limpide de tes domaines.",
        "palette": pal("#1B2D48", "#B08B4F", "#F5F4F0", "#FFFFFF", "#141B29"),
        "presets": [
            pal("#1B2D48", "#B08B4F", "#F5F4F0", "#FFFFFF", "#141B29", "Marine & laiton"),
            pal("#22252A", "#8B6F47", "#F4F4F2", "#FFFFFF", "#181A1E", "Anthracite"),
            pal("#183E2E", "#B69154", "#F3F4F0", "#FFFFFF", "#13221B", "Vert conseil"),
        ],
        "sections": ["about", "services", "area", "hours", "links", "gallery", "contact"],
    },
    {
        "code": "verdict",
        "name": "Verdict & Conseil",
        "category": "conseil_juridique",
        "layout": "canvas",
        "font_pair": "instrument",
        "corners": "soft",
        "order": 260,
        "premium": True,
        "cta_label": "Solliciter le cabinet",
        "description": "Direction haute autorité sur fond nuit bleu encre : or patiné, halo discret et "
        "typographie Instrument Serif.",
        "palette": pal("#C6A463", "#6888B5", "#0F141E", "#171E2C", "#EEECE6"),
        "presets": [
            pal("#C6A463", "#6888B5", "#0F141E", "#171E2C", "#EEECE6", "Encre & or"),
            pal("#D4B483", "#A4B0BD", "#121316", "#1C1E24", "#F0EFEA", "Noir barreau"),
            pal("#14284B", "#C6A463", "#F5F3EE", "#FFFFFF", "#141B2B", "Papier ivoire"),
        ],
        "sections": ["about", "services", "area", "hours", "links", "gallery", "contact"],
    },
    {
        "code": "comptoir",
        "name": "Objet & Échoppe",
        "category": "commerce",
        "layout": "magazine",
        "font_pair": "bricolage",
        "corners": "soft",
        "order": 270,
        "premium": True,
        "cta_label": "Commander l'article",
        "description": "Concept-store éditorial : grande photo produit, étiquette tarif flottante et bandeau "
        "dynamique de ton catalogue.",
        "palette": pal("#1D5B47", "#F07142", "#F6F2EB", "#FFFFFF", "#16211B"),
        "presets": [
            pal("#1D5B47", "#F07142", "#F6F2EB", "#FFFFFF", "#16211B", "Émeraude & corail"),
            pal("#1F2937", "#F59E0B", "#F5F4F0", "#FFFFFF", "#111827", "Concept noir"),
            pal("#9A3412", "#15803D", "#FAF5EF", "#FFFFFF", "#27140B", "Terre & palme"),
        ],
        "sections": ["services", "gallery", "about", "hours", "area", "links", "contact"],
    },
    {
        "code": "rayon",
        "name": "Sélection Directe",
        "category": "commerce",
        "layout": "centered",
        "font_pair": "geometric",
        "corners": "rounded",
        "order": 280,
        "premium": False,
        "cta_label": "Commander sur WhatsApp",
        "description": "Grille Bento marchande : statut d'ouverture en direct, compteur d'articles et accès "
        "rapide à la boutique.",
        "palette": pal("#2238B5", "#FFB703", "#F4F5FA", "#FFFFFF", "#121629"),
        "presets": [
            pal("#2238B5", "#FFB703", "#F4F5FA", "#FFFFFF", "#121629", "Bleu vitrine"),
            pal("#047857", "#FB7185", "#F2F7F5", "#FFFFFF", "#0E241C", "Menthe pop"),
            pal("#B91C1C", "#FACC15", "#FAF4F4", "#FFFFFF", "#261010", "Marché rouge"),
        ],
        "sections": ["services", "gallery", "hours", "about", "area", "links", "contact"],
    },
    {
        "code": "pellicule",
        "name": "Chambre Noire",
        "category": "evenementiel_photo",
        "layout": "canvas",
        "font_pair": "instrument",
        "corners": "sharp",
        "order": 290,
        "premium": True,
        "cta_label": "Réserver un shooting",
        "description": "Inspiration galerie photo noire : fond charbon, ruban argentique, halo ambre doux "
        "qui sublime chaque cliché.",
        "palette": pal("#E65A38", "#D8C7A8", "#0B0B0D", "#141418", "#F3F1EC"),
        "presets": [
            pal("#E65A38", "#D8C7A8", "#0B0B0D", "#141418", "#F3F1EC", "Argentique ambre"),
            pal("#D4AF37", "#ECEAE4", "#0C0C0E", "#161619", "#F5F3EE", "Cinéma or"),
            pal("#111111", "#E65A38", "#F5F4F0", "#FFFFFF", "#111111", "Tirage blanc"),
        ],
        "sections": ["gallery", "about", "services", "area", "hours", "links", "contact"],
    },
    {
        "code": "prisme",
        "name": "Galerie Blanche",
        "category": "evenementiel_photo",
        "layout": "split_photo",
        "font_pair": "bricolage",
        "corners": "soft",
        "order": 300,
        "premium": False,
        "cta_label": "Vérifier mes disponibilités",
        "description": "Portfolio lumineux façon livre d'exposition : colonne photo fixe, blanc pur et "
        "accents graphiques rouge studio.",
        "palette": pal("#171717", "#E04F33", "#F7F6F2", "#FFFFFF", "#171717"),
        "presets": [
            pal("#171717", "#E04F33", "#F7F6F2", "#FFFFFF", "#171717", "Papier galerie"),
            pal("#1E293B", "#3B82F6", "#F4F6FA", "#FFFFFF", "#0F172A", "Lumière froide"),
            pal("#E04F33", "#F4EFE6", "#121214", "#1C1C20", "#F4F3EF", "Noir expo"),
        ],
        "sections": ["gallery", "services", "about", "area", "hours", "links", "contact"],
    },
    {
        "code": "campus",
        "name": "Campus Pro",
        "category": "education",
        "layout": "split_photo",
        "font_pair": "archivo",
        "corners": "soft",
        "order": 310,
        "premium": False,
        "cta_label": "S'inscrire au programme",
        "description": "Clair et structuré : bleu académique vibrant, ambre, chiffres clés et programme "
        "détaillé pour formateurs et écoles.",
        "palette": pal("#3728B8", "#FF9F1C", "#F5F4FC", "#FFFFFF", "#161330"),
        "presets": [
            pal("#3728B8", "#FF9F1C", "#F5F4FC", "#FFFFFF", "#161330", "Campus indigo"),
            pal("#0F766E", "#FBBF24", "#F2F7F6", "#FFFFFF", "#0E2320", "Sciences"),
            pal("#9D174D", "#F59E0B", "#FAF3F6", "#FFFFFF", "#2A101B", "Lettres"),
        ],
        "sections": ["services", "about", "hours", "area", "gallery", "links", "contact"],
    },
    {
        "code": "academia",
        "name": "Chaire & Mentor",
        "category": "education",
        "layout": "editorial",
        "font_pair": "fraunces",
        "corners": "sharp",
        "order": 320,
        "premium": True,
        "cta_label": "Demander un accompagnement",
        "description": "Prestige universitaire : lie-de-vin profond, or académique et serif éditorial. Idéal "
        "pour coachs, conférenciers et mentors.",
        "palette": pal("#5B1F35", "#D4A853", "#F8F4EF", "#FFFFFF", "#231219"),
        "presets": [
            pal("#5B1F35", "#D4A853", "#F8F4EF", "#FFFFFF", "#231219", "Bordeaux & or"),
            pal("#1B3B2B", "#C9A15B", "#F5F4EF", "#FFFFFF", "#13231B", "Vert oxford"),
            pal("#D4A853", "#F4EFE6", "#161114", "#21191D", "#F4EEE8", "Soirée de gala"),
        ],
        "sections": ["about", "services", "hours", "area", "gallery", "links", "contact"],
    },
]


def load_expansion(apps, schema_editor):
    Theme = apps.get_model("themes", "Theme")
    for data in NEW_THEMES:
        Theme.objects.update_or_create(
            code=data["code"],
            defaults={
                "name": data["name"],
                "category": data["category"],
                "description": data["description"],
                "layout": data["layout"],
                "palette": data["palette"],
                "palette_presets": data["presets"],
                "font_pair": data["font_pair"],
                "corners": data["corners"],
                "sections": data["sections"],
                "cta_label": data["cta_label"],
                "is_active": True,
                "is_premium": data["premium"],
                "order": data["order"],
            },
        )


def unload_expansion(apps, schema_editor):
    Theme = apps.get_model("themes", "Theme")
    ProfileTheme = apps.get_model("themes", "ProfileTheme")
    used = set(ProfileTheme.objects.values_list("theme__code", flat=True))
    Theme.objects.filter(code__in=[t["code"] for t in NEW_THEMES]).exclude(code__in=used).delete()


class Migration(migrations.Migration):
    dependencies = [("themes", "0005_user_templates_and_style_options")]

    operations = [
        migrations.AlterField(
            model_name="profiletheme",
            name="hero_variant",
            field=models.CharField(blank=True, choices=LAYOUT_CHOICES, max_length=16, verbose_name="en-tête"),
        ),
        migrations.AlterField(
            model_name="theme",
            name="layout",
            field=models.CharField(
                choices=LAYOUT_CHOICES, default="cover_color", max_length=16, verbose_name="mise en page"
            ),
        ),
        migrations.RunPython(load_expansion, unload_expansion),
    ]
