"""Dashboard views."""

import collections
import datetime

from dateutil.relativedelta import relativedelta

from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone
from django.views import generic

from django.contrib.auth import mixins as auth_mixins

from modoboa_public_api import models

from . import tools

MONTH_FORMAT = "%m%Y"

# Instances older than this one do not report any statistic.
MIN_STATS_VERSION = (1, 6, 0)

# Release series shown on the version chart, the others are summed up.
MAX_VERSION_SERIES = 5


class DashboardView(auth_mixins.LoginRequiredMixin, generic.TemplateView):
    """Dashboard view."""

    template_name = "dashboard/base.html"

    def get_requested_month(self, now):
        """Return the month to display, ignoring an invalid GET parameter."""
        raw_month = self.request.GET.get("month")
        if raw_month:
            try:
                month = datetime.datetime.strptime(raw_month, MONTH_FORMAT)
            except ValueError:
                pass
            else:
                # Keep the value in a range relativedelta can safely walk.
                if 2000 <= month.year <= now.year + 1:
                    return month
        return datetime.datetime(now.year, now.month, 1)

    def get_context_data(self, **kwargs):
        """Add data to context."""
        context = super().get_context_data(**kwargs)
        now = timezone.now()
        month = self.get_requested_month(now)
        # "Active instance" is defined once, by the model manager. An instance
        # that changed IP address is registered again under the same hostname,
        # so count hostnames, each one through its latest row.
        latest_pk_by_hostname = dict(
            models.ModoboaInstance.objects.active()
            .order_by("last_request")
            .values_list("hostname", "pk")
        )
        active = models.ModoboaInstance.objects.filter(
            pk__in=latest_pk_by_hostname.values())
        version_counts = collections.Counter(
            active.values_list("known_version", flat=True))
        active_instances = len(latest_pk_by_hostname)
        # Group patch releases by series: counted one by one, the releases
        # of a recent series split its instances and drop out of the top.
        series_counts = collections.Counter()
        for version, count in version_counts.items():
            series_counts[tools.version_series(version)] += count
        top_series = series_counts.most_common(MAX_VERSION_SERIES)
        instances_per_version = [
            [label, count] for label, count in sorted(
                top_series, key=lambda item: tools.version_tuple(item[0]),
                reverse=True)
        ]
        # Without the remaining instances, the pie shares would be computed
        # against the top series only.
        other_instances = active_instances - sum(
            count for label, count in top_series)
        if other_instances:
            instances_per_version.append(["others", other_instances])
        # known_version is free-form text, so versions must be compared as
        # tuples: "1.10.0" >= "1.6.0" is false for a plain string comparison.
        instances_sending_stats = sum(
            count for version, count in version_counts.items()
            if tools.version_tuple(version) >= MIN_STATS_VERSION
        )

        from_datetime = timezone.make_aware(month)
        end_date = min(
            (from_datetime + relativedelta(months=1, days=-1)).date(),
            now.date())
        day_counts = dict(
            models.ModoboaInstance.objects
            .filter(created__gte=from_datetime, created__date__lte=end_date)
            .annotate(day=TruncDate("created"))
            .values("day")
            .annotate(day_count=Count("id"))
            .values_list("day", "day_count")
        )
        new_instances_per_day = {}
        cur_date = from_datetime.date()
        while cur_date <= end_date:
            new_instances_per_day[cur_date.isoformat()] = (
                day_counts.get(cur_date, 0))
            cur_date += relativedelta(days=1)
        new_instances_this_month = sum(day_counts.values())
        prev_month = (month - relativedelta(months=1)).strftime("%m%Y")
        next_month = (month + relativedelta(months=1)).strftime("%m%Y")
        # Dead instances and stale rows keep their last values forever, so
        # only active instances are summed; "total" stays all-time.
        counters = active.aggregate(
            domain_counter=Sum("domain_counter", default=0),
            mailbox_counter=Sum("mailbox_counter", default=0),
            alias_counter=Sum("alias_counter", default=0),
        )
        counters["total"] = models.ModoboaInstance.objects.count()

        extension_counters = []
        extensions = models.ModoboaExtension.objects.extensions().annotate(
            total=Count("modoboainstance", filter=Q(
                modoboainstance__in=latest_pk_by_hostname.values())))
        for extension in extensions:
            extension_counters.append([str(extension.name), extension.total])

        services, period = tools.parse_access_logs()
        hits_by_service = []
        ips_by_service = []
        total_hits = 0
        for service, stats in services.items():
            total_hits += stats["total"]
            hits_by_service.append([service, stats["total"]])
            ips_by_service.append([service, len(stats["ips"])])
        duration = (period[1] - period[0]).total_seconds() if period else 0
        # A duration of 0 means every hit happened within the same second.
        hits_by_second = total_hits / duration if duration else total_hits
        # The daily serie is inclusive on both ends, hence the + 1.
        nb_days = max((end_date - from_datetime.date()).days + 1, 1)
        context.update({
            "month": month.strftime("%b %Y"),
            "prev_month": prev_month,
            "next_month": next_month,
            "counters": counters,
            "active_instances": active_instances,
            "instances_sending_stats": instances_sending_stats,
            "new_instances_this_month": new_instances_this_month,
            "average_instance_per_day": new_instances_this_month / nb_days,
            "instances_per_version": instances_per_version,
            "new_instances_per_day": new_instances_per_day,
            "extension_counters": extension_counters,
            "hits_by_service": hits_by_service,
            "ips_by_service": ips_by_service,
            "hits_by_second": hits_by_second,
            "logs_period": period
        })
        return context
