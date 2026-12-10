"""Rename the six catalogue themes whose code, name or palette names borrowed real brands or studios.

Theme names are shown to visitors (canvas HUD) and to professionals (gallery); codes appear in thumbnail
URLs and exported manifests (`base_theme`). ProfileTheme points to Theme by primary key, so renaming the
code never detaches a page from its theme.
"""

from django.db import migrations, models

LAYOUT_CHOICES = [
    ("split_photo", "Studio — colonne image fixe"),
    ("cover_color", "Signature — typographie XXL"),
    ("centered", "Bento — grille de tuiles"),
    ("card", "Carte — luxe épuré"),
    ("editorial", "Éditorial — serif magazine"),
    ("magazine", "Vitrine — grande image"),
    ("canvas", "Canvas — immersif spatial"),
    ("swiss", "Index — architectural Studio"),
]

# old code -> (new code, new name, {old preset name: new preset name}, (old text, new text) for description)
RENAMES = {
    "lusion": ("cobalt", "Cobalt Spatial", {"Cobalt Lusion": "Cobalt"}, None),
    "obys": ("index", "Index Vermillon", {"Vermillon Obys": "Vermillon", "Noir Freight": "Noir d'encre"}, None),
    "linear": ("obsidienne", "Obsidienne", {}, ("Mode nuit obsidienne façon Linear", "Mode nuit obsidienne")),
    "freight": ("grille", "Grille Studio", {}, None),
    "aesop": ("botanique", "Botanique", {}, None),
    "jacquemus": ("soleil", "Soleil & Lin", {}, None),
}


def _apply(apps, mapping):
    Theme = apps.get_model("themes", "Theme")
    for old, (new, name, presets, desc) in mapping.items():
        theme = Theme.objects.filter(code=old).first()
        if theme is None or Theme.objects.filter(code=new).exists():
            continue
        theme.code = new
        theme.name = name
        theme.palette_presets = [
            {**p, "name": presets.get(p.get("name"), p.get("name"))} if p.get("name") else p
            for p in (theme.palette_presets or [])
        ]
        if desc:
            theme.description = theme.description.replace(desc[0], desc[1])
        theme.save(update_fields=["code", "name", "palette_presets", "description"])


def forwards(apps, schema_editor):
    _apply(apps, RENAMES)
    # Visitor-facing buttons speak in the visitor's voice ("mon projet"), never "ton".
    Theme = apps.get_model("themes", "Theme")
    Theme.objects.filter(cta_label="Discuter de ton produit").update(cta_label="Discuter de mon produit")


def backwards(apps, schema_editor):
    Theme = apps.get_model("themes", "Theme")
    for old, (new, *_rest) in RENAMES.items():
        Theme.objects.filter(code=new).update(code=old)


class Migration(migrations.Migration):
    dependencies = [("themes", "0006_catalogue_expansion_and_layouts")]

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
        migrations.RunPython(forwards, backwards),
    ]
