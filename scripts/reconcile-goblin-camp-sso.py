#!/usr/bin/env python3
"""Reconcile Goblin Camp in the embedded Authentik proxy outpost."""

from django.db import transaction

from authentik.core.models import Application, Group
from authentik.outposts.models import Outpost
from authentik.policies.models import PolicyBinding
from authentik.providers.proxy.models import ProxyProvider


ORIGIN = "https://goblin.shelfgoblin.dev"

with transaction.atomic():
    template = ProxyProvider.objects.get(name="Status Proxy")
    admins = Group.objects.get(name="authentik Admins")
    players, _ = Group.objects.get_or_create(name="goblin-camp-users")
    provider, _ = ProxyProvider.objects.update_or_create(
        name="Goblin Camp Proxy",
        defaults={
            "authentication_flow": template.authentication_flow,
            "authorization_flow": template.authorization_flow,
            "invalidation_flow": template.invalidation_flow,
            "mode": "proxy",
            "external_host": ORIGIN,
            "internal_host": "http://172.18.0.1:8000",
            "skip_path_regex": "",
            "basic_auth_enabled": False,
        },
    )
    provider.set_oauth_defaults()
    provider.save()
    app, _ = Application.objects.update_or_create(
        slug="goblin-camp",
        defaults={
            "name": "Goblin Camp",
            "provider": provider,
            "group": "Games",
            "meta_launch_url": ORIGIN,
            "meta_icon": "fa://fa-gamepad",
            "meta_hide": False,
            "policy_engine_mode": "any",
        },
    )
    for order, group in enumerate((admins, players)):
        PolicyBinding.objects.update_or_create(
            target=app,
            order=order,
            defaults={
                "group": group,
                "policy": None,
                "user": None,
                "enabled": True,
                "negate": False,
                "failure_result": False,
            },
        )
    Outpost.objects.get(name="authentik Embedded Outpost").providers.add(provider)

print("Goblin Camp SSO reconciled. Assign goblin-camp-users to grant player access.")
