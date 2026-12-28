# Whisplay Pi-hole dashboard

This proof of concept uses the PiSugar Whisplay LCD and button on Pi-hole 1
(`192.168.4.75`, Raspberry Pi Zero 2 W). The first view probes local DNS and
Pi-hole 2 (`192.168.4.44`) every 15 seconds and shows response time or no answer.
The button switches to a view with CPU temperature and uptime. The service
collects no DNS history and does not record audio. With audio installed, each
button press also plays a 350 ms test tone and displays the speaker setting.
Playback targets the Whisplay card at 20%.

## Hardware preparation

Shut down the Pi and disconnect all power, including the X306 UPS battery,
before fitting the HAT. Check header orientation, clearance and the X306 pogo
contacts before powering it back up. The Whisplay button faces the Pi's USB
ports. The existing enclosure may need modification. Keep Pi-hole 2 available
for DNS during physical work. The dashboard requires SPI device
`/dev/spidev0.0`. If SPI is disabled, enable it in a planned maintenance window
and reboot during an approved maintenance window. The workflow's manual
`reboot_for_spi` option enables SPI and schedules a reboot after checking the
secondary resolver. Normal deployments never reboot the Pi or change DNS settings.

## Deployment

The **Whisplay Pi-hole dashboard** GitHub Actions workflow validates changes on
pull requests and deploys on `main` through the M920 runner. It also supports a
manual run from `main`. It copies the pinned manufacturer Python driver and its
license, installs missing OS packages, and enables the dedicated systemd unit.
Normal deployments leave the audio driver and boot settings unchanged.
The service starts only when the SPI device exists. An absent SPI device causes
normal deployments to report that maintenance is required. After an approved
SPI reboot, run the workflow again with the default options to verify startup.

The manual `audio_probe` option reads ALSA device and mixer information.
The `install_audio` option builds the pinned PiSugar machine driver, installs
its overlay, and enables I2C and I2S in the boot configuration. It backs up
the boot configuration and any existing driver files under
`/var/backups/whisplay-pihole-audio`. The `reboot_for_audio` option schedules
an approved reboot after checking Pi-hole 2 DNS. The installation avoids the
vendor's automatic microphone warmup and leaves the system ALSA default alone.
After reboot, run `audio_probe` and press the HAT button to verify audible output.
Kernel upgrades may require reinstalling the driver for the running kernel.

The runner needs trusted SSH access to Pi-hole 1 and the dedicated receiver.
Configure `PIHOLE1_SSH_USER` as a repository variable if the user differs from
`admin`. The optional Actions secrets `PIHOLE1_SSH_PRIVATE_KEY` and
`PIHOLE1_SSH_KNOWN_HOSTS` supply a dedicated private key and a verified host-key
entry. Without them the runner's existing SSH identity and known hosts are used.
The one-time `bootstrap-sudo.sh` setup installs the root-owned receiver and a
sudoers entry for that exact command. It restricts the Actions key to the
receiver. The receiver validates archive names and sizes before running the
installer. The deployment key remains root-equivalent through its ability to
install code. Bootstrap requires an interactive sudo prompt. No sudo password
is stored in GitHub. Supply `HELPER_BASE64` as the base64-encoded contents of
`receive-deployment.py` when invoking the bootstrap script as `admin` over SSH.
Verify the host key independently before adding it. Never commit credentials.

After deployment, check `systemctl status whisplay-pihole` and
`journalctl -u whisplay-pihole -n 50` on the Pi. Verify the LCD and button in
person and confirm DNS still answers. The service can be disabled with
`sudo systemctl disable --now whisplay-pihole` during maintenance. No Pi-hole
configuration is changed by the service.

The driver is pinned to
[`7b78285`](https://github.com/PiSugar/Whisplay/tree/7b78285cc195ab9149f941b69067cb72014b20f6).
The runtime directly owns the HAT GPIO and SPI, so do not run the vendor
Whisplay daemon alongside it. A local preview can be generated with
`python3 dashboard.py --preview /tmp/whisplay-preview.png` after installing
Pillow.
