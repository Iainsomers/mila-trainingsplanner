import csv
from datetime import date

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import RaceEvent, RaceEventDistance


class Command(BaseCommand):
    help = "Preview or import race meetings from a CSV with date, name, tier, women and men columns."

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument("--owner", required=True, help="Exact coach username")
        scope = parser.add_mutually_exclusive_group()
        scope.add_argument("--limit", type=int, default=3)
        scope.add_argument("--all", action="store_true", dest="all_rows")
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        if options["limit"] < 1:
            raise CommandError("--limit must be positive.")
        users = get_user_model().objects.filter(username__iexact=options["owner"], is_staff=True)
        try:
            owner = users.get()
        except (get_user_model().DoesNotExist, get_user_model().MultipleObjectsReturned) as exc:
            raise CommandError("Specify the username of one existing coach account.") from exc

        with open(options["csv_file"], encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not {"date", "name", "tier", "women", "men"}.issubset(reader.fieldnames or []):
                raise CommandError("Required columns: date, name, tier, women, men.")
            meetings = list(reader)
        if not options["all_rows"]:
            meetings = meetings[:options["limit"]]

        tiers = {"gold": "race_gold", "silver": "race_silver", "bronze": "race_bronze",
                 "other": "race_other", "championship": "championship"}
        presets = {value for value, _ in RaceEventDistance.DISTANCE_CHOICES if value.isdecimal()}
        events = distances = 0
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=owner.pk)
            for row_number, row in enumerate(meetings, 2):
                try:
                    day = date.fromisoformat(row["date"])
                    end_day = date.fromisoformat(row["end_date"]) if row.get("end_date") else None
                    name = row["name"].strip()
                    tier = tiers[row["tier"].strip().lower()]
                    women, men = ({int(value) for value in (row[column] or "").split(";") if value.strip()}
                                  for column in ("women", "men"))
                    if not name or len(name) > 160 or (end_day and end_day < day) or any(meters < 1 for meters in women | men):
                        raise ValueError
                except (KeyError, TypeError, ValueError, AttributeError) as exc:
                    raise CommandError(f"Invalid event or distance on CSV row {row_number}.") from exc
                race, created = RaceEvent.objects.get_or_create(
                    owner=owner, date=day, name=name, defaults={"race_type": tier, "end_date": end_day},
                )
                events += created
                labels = []
                for meters in sorted(women | men):
                    category = "" if meters in women and meters in men else "V" if meters in women else "M"
                    code = str(meters) if str(meters) in presets else "custom"
                    same = race.distances.filter(distance=code, custom_distance_m=meters if code == "custom" else None)
                    if same.exclude(category=category).filter(category__in=("",) if category else ("V", "M")).exists():
                        raise CommandError(f"{day} {name}: existing {meters}m categories overlap the import.")
                    distance, created = race.distances.get_or_create(
                        distance=code, custom_distance_m=meters if code == "custom" else None, category=category,
                    )
                    distances += created
                    labels.append(distance.display_category_distance)
                note = f" [{row['note']}]" if row.get("note") else ""
                date_label = f"{day} to {end_day}" if end_day else str(day)
                self.stdout.write(f"{date_label} {name} | {', '.join(labels) or 'Distances TBC'}{note}")
            if not options["apply"]:
                transaction.set_rollback(True)
        mode = "Imported" if options["apply"] else "Preview only"
        self.stdout.write(f"{mode} for {owner.username}: {events} new meetings, {distances} new distance entries.")
