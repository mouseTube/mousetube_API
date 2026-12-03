"""The news that were written in the home page of the website, now kept in the database."""

from django.db import migrations

NEWS = [
    (
        "2026-12-03",
        (
            "The Behavioural and Brain Research special issue focusing on Ultrasonic communication "
            "in rodents has been released. This special issue provides an overview on recent "
            "developments and questions of interest in the field, mainly in mice and rats, but also "
            "on other less common rodent species, to broaden the evolutionary perspective "
            "([Editorial](https://www.sciencedirect.com/science/article/pii/S016643282600553X)). "
            "These recent studies highlight the benefits of diversifying recording methods, "
            "including both the emitter and the receiver perspectives, and using vocal utterances "
            "as a readout in rodent models of mental disorders."
        ),
        "https://www.sciencedirect.com/special-issue/10S30DFBT53",
    ),
    (
        "2026-10-09",
        (
            "A publication in The Biologist, the magazine from the Royal Society of Biology (RSB), "
            "presents the original framework of MouseTube and its perspectives. Read how mouseTube "
            "integrates into the scientific landscape."
        ),
        "https://biologist.rsb.org.uk/can_you_squeak_up_please.html",
    ),
    (
        "2026-06-10",
        (
            "Two datasets were added: one with mouse vocalisation recordings and one with rat "
            "vocalisation recordings. These recordings are manually annotated by two experts and "
            "automatically analysed by six algorithms with basic settings (DeepSqueak, Avisoft "
            "SASLab Pro, Sonotrack, LMT USV Toolbox, UsvSeg, RatRec). Annotations and segmentations "
            "are available for benchmarking or to challenge your own application."
        ),
        "",
    ),
]


def add_news(apps, schema_editor):
    News = apps.get_model("mousetube_api", "News")
    News.objects.bulk_create(
        News(date=date, text=text, link=link) for date, text, link in NEWS
    )


class Migration(migrations.Migration):
    dependencies = [("mousetube_api", "0018_news")]

    operations = [migrations.RunPython(add_news, migrations.RunPython.noop)]
