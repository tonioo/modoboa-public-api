"""Dashboard tests (run from the host project: manage.py test dashboard)."""

import datetime
from unittest import mock

from django.test import RequestFactory, TestCase
from django.utils import timezone

from modoboa_public_api import factories, models

from . import views


class DashboardCountersTestCase(TestCase):

    def get_context(self):
        view = views.DashboardView()
        view.setup(RequestFactory().get("/dashboard/"))
        with mock.patch.object(views.tools, "parse_access_logs",
                               return_value=({}, None)):
            return view.get_context_data()

    def test_counters_only_sum_active_instances(self):
        ext = factories.ModoboaExtensionFactory(name="modoboa-amavis")
        old = timezone.now() - datetime.timedelta(days=60)
        # Same instance seen from two IP addresses: only its latest row counts.
        stale = factories.ModoboaInstanceFactory(
            hostname="mail.a.com", ip_address="1.1.1.1", mailbox_counter=100)
        latest = factories.ModoboaInstanceFactory(
            hostname="mail.a.com", ip_address="2.2.2.2", mailbox_counter=10,
            domain_counter=1, alias_counter=2)
        dead = factories.ModoboaInstanceFactory(
            hostname="mail.b.com", mailbox_counter=1000)
        for instance in (stale, latest, dead):
            instance.extensions.add(ext)
        models.ModoboaInstance.objects.filter(pk=dead.pk).update(last_request=old)
        models.ModoboaInstance.objects.filter(pk=stale.pk).update(
            last_request=latest.last_request - datetime.timedelta(days=1))

        context = self.get_context()
        self.assertEqual(context["counters"], {
            "domain_counter": 1, "mailbox_counter": 10, "alias_counter": 2,
            "total": 3})
        self.assertEqual(context["active_instances"], 1)
        self.assertEqual(context["extension_counters"], [["modoboa-amavis", 1]])

    def test_counters_without_active_instance(self):
        self.assertEqual(self.get_context()["counters"]["mailbox_counter"], 0)
