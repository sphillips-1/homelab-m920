"""Reconcile Folio's confidential OIDC provider in the authentik worker."""
import json

from django.core.cache import cache
from django.db import transaction

from authentik.core.api.applications import user_app_cache_key
from authentik.core.models import Application, Group
from authentik.policies.models import PolicyBinding
from authentik.providers.oauth2.models import OAuth2Provider, RedirectURI, ScopeMapping

with transaction.atomic():
    template = OAuth2Provider.objects.get(name="Audiobookshelf OIDC")
    group, created = Group.objects.get_or_create(name="folio-users")
    if created:
        owners = [
            user for user in Group.objects.get(name="bambu-users").users.filter(
                is_active=True, sources__slug="google"
            ).distinct() if user.is_superuser
        ]
        if len(owners) != 1:
            raise RuntimeError("Expected one existing Google-linked M920 administrator for initial Folio access.")
        group.users.add(owners[0])

    provider, _ = OAuth2Provider.objects.update_or_create(
        name="Folio OIDC",
        defaults={
            "authentication_flow": template.authentication_flow,
            "authorization_flow": template.authorization_flow,
            "invalidation_flow": template.invalidation_flow,
            "client_type": "confidential",
            "grant_types": ["authorization_code"],
            "signing_key": template.signing_key,
            "include_claims_in_id_token": True,
        },
    )
    if not provider.client_id or not provider.client_secret or not provider.signing_key:
        raise RuntimeError("Folio OIDC requires generated client credentials and a signing key.")
    provider.redirect_uris = [
        RedirectURI(
            matching_mode="strict",
            url="https://booksnatch.shelfgoblin.dev/api/auth/authentik/callback",
            redirect_uri_type="authorization",
        )
    ]
    provider.save()
    admin_scope, _ = ScopeMapping.objects.update_or_create(
        name="Folio administrator",
        defaults={
            "scope_name": "folio_admin",
            "description": "Access to Folio storage administration",
            "expression": 'return {"folio_admin": request.user.is_superuser}',
        },
    )
    provider.property_mappings.set([
        admin_scope,
        ScopeMapping.objects.get(managed="goauthentik.io/providers/oauth2/scope-openid")
    ])
    app, _ = Application.objects.update_or_create(
        slug="folio",
        defaults={
            "name": "Booksnatch", "provider": provider, "group": "Media",
            "meta_launch_url": "https://booksnatch.shelfgoblin.dev/",
            "meta_icon": "fa://fa-book-open", "meta_hide": False, "policy_engine_mode": "all",
        },
    )
    PolicyBinding.objects.update_or_create(
        target=app, order=0,
        defaults={
            "group": group, "policy": None, "user": None, "enabled": True,
            "negate": False, "failure_result": False,
        },
    )

for user in group.users.all():
    cache.delete_many([
        user_app_cache_key(user.pk, page, launch)
        for page in [None, *range(1, Application.objects.count() + 2)]
        for launch in (False, True)
    ])

print("FOLIO_OIDC_CONFIG=" + json.dumps({
    "client_id": provider.client_id, "client_secret": provider.client_secret,
}))
