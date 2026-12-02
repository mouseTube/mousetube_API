"""Reset the two-factor authentication of an administrator who lost their phone and recovery codes.

    python manage.py reset_two_factor <username>

They set it up again at their next sign-in.
"""

from django.core.management.base import BaseCommand, CommandError

from mousetube_api.models import TwoFactor


class Command(BaseCommand):
    help = "Reset the two-factor authentication of a user."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, **options):
        count, _ = TwoFactor.objects.filter(user__username=options["username"]).delete()
        if not count:
            raise CommandError("No two-factor set up for this user.")
        self.stdout.write("Reset: it is set up again at the next sign-in.")
