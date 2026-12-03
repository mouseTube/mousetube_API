"""A title for each news, with the ones of the news of 0019."""

from django.db import migrations, models

TITLES = {
    "2026-12-03": "Special issue on ultrasonic communication in rodents",
    "2026-10-09": "MouseTube in The Biologist",
    "2026-06-10": "Two new annotated datasets",
}


def add_titles(apps, schema_editor):
    News = apps.get_model("mousetube_api", "News")
    for date, title in TITLES.items():
        News.objects.filter(date=date, title="").update(title=title)


class Migration(migrations.Migration):
    dependencies = [("mousetube_api", "0020_newssettings")]

    operations = [
        migrations.AddField(
            model_name="news",
            name="title",
            field=models.CharField(default="", max_length=200),
            preserve_default=False,
        ),
        migrations.RunPython(add_titles, migrations.RunPython.noop),
    ]
