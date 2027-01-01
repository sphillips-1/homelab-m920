#!/usr/bin/env python3
"""Reconcile the video qBittorrent gateway inside authentik-server."""
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.db import transaction
from django.core.cache import cache
from authentik.core.api.applications import user_app_cache_key
from authentik.core.models import Application, Group
from authentik.outposts.models import Outpost
from authentik.policies.models import PolicyBinding
from authentik.providers.proxy.models import ProxyProvider

with transaction.atomic():
    template = ProxyProvider.objects.get(name='Status Proxy')
    group = Group.objects.get(name='torrent-users')
    provider, _ = ProxyProvider.objects.update_or_create(name='Video qBittorrent Proxy', defaults={
        'authentication_flow': template.authentication_flow,
        'authorization_flow': template.authorization_flow,
        'invalidation_flow': template.invalidation_flow,
        'mode': 'forward_single',
        'external_host': 'https://video-torrents.shelfgoblin.dev',
        'internal_host': 'http://holyarrs-qbittorrent-video-1:8089',
        'skip_path_regex': '', 'basic_auth_enabled': False,
    })
    provider.set_oauth_defaults()
    provider.save()
    app, _ = Application.objects.update_or_create(slug='video-qbittorrent', defaults={
        'name': 'Video qBittorrent', 'provider': provider, 'group': 'Administration',
        'meta_launch_url': 'https://video-torrents.shelfgoblin.dev',
        'meta_icon': 'fa://fa-download', 'meta_hide': False, 'policy_engine_mode': 'all',
    })
    PolicyBinding.objects.update_or_create(target=app, order=0, defaults={
        'group': group, 'policy': None, 'user': None, 'enabled': True,
        'negate': False, 'failure_result': False,
    })
    Outpost.objects.get(name='authentik Embedded Outpost').providers.add(provider)

for user in group.users.all():
    cache.delete_many([
        user_app_cache_key(user.pk, page, launch)
        for page in [None, *range(1, Application.objects.count() + 2)]
        for launch in (False, True)
    ])

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

opener = build_opener(NoRedirect)
# The embedded outpost can take over a minute to reload a new provider.
deadline = monotonic() + 240
for path in ('/', '/api/v2/torrents/info'):
    request = Request('http://holyarrs-qbittorrent-video-1:8089' + path, headers={
        'Host': 'video-torrents.shelfgoblin.dev',
    })
    while True:
        try:
            with opener.open(request, timeout=5):
                pass
        except HTTPError as error:
            if error.code in (302, 303) and '/outpost.goauthentik.io/' in error.headers.get('Location', ''):
                break
        except URLError:
            pass
        if monotonic() >= deadline:
            raise RuntimeError(f'Video qBittorrent SSO did not gate {path}')
        sleep(2)

print('Video qBittorrent SSO reconciled; anonymous UI and API access denied.')
