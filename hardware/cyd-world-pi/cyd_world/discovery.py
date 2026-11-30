"""Advertise the HTTP service and follow LAN address changes."""

import ipaddress
import logging
import socket
from threading import Event, Thread

from zeroconf import IPVersion, ServiceInfo, Zeroconf

SERVICE_TYPE = "_cyd-world._tcp.local."
LOGGER = logging.getLogger(__name__)


def local_ipv4():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
    except OSError:
        return None


def service_info(world_id, address, port):
    label = f"cyd-world-{world_id}"
    return ServiceInfo(
        SERVICE_TYPE,
        f"{label}.{SERVICE_TYPE}",
        addresses=[ipaddress.IPv4Address(address).packed],
        port=port,
        properties={"protocol": "1", "api": "/api/v1", "world_id": world_id},
        server=f"{label}.local.",
    )


class Discovery:
    def __init__(self, world_id, port, address=None):
        self.world_id = world_id
        self.port = port
        self.address = address
        self.stop = Event()
        self.worker = Thread(target=self._run, name="cyd-discovery", daemon=True)

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *_exc):
        self.stop.set()
        self.worker.join()

    def _run(self):
        advertiser = None
        advertised_address = None
        try:
            while not self.stop.is_set():
                address = self.address or local_ipv4()
                if address != advertised_address:
                    if advertiser:
                        advertiser.close()
                        advertiser = None
                    advertised_address = None
                    if address:
                        try:
                            info = service_info(self.world_id, address, self.port)
                            advertiser = Zeroconf(interfaces=[address], ip_version=IPVersion.V4Only)
                            advertiser.register_service(info)
                            advertised_address = address
                            LOGGER.info("Advertising %s on %s:%s", info.name, address, self.port)
                        except Exception:
                            LOGGER.exception("Could not advertise the CYD world at %s", address)
                            if advertiser:
                                advertiser.close()
                                advertiser = None
                self.stop.wait(5)
        finally:
            if advertiser:
                advertiser.close()
