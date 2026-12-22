# ESP32 deployment through GitHub Actions

The existing `self-hosted`, `linux`, `x64`, `m920` runner flashes the
connected display over USB or updates a provisioned CYD over Wi-Fi.
GitHub-hosted runners build and test the
[Waveshare Shelf Goblin](../hardware/esp32-monitor/README.md) and
[CYD M920Q status display](../hardware/cyd-status/README.md).

## Run a deployment

Firmware and deployment changes pushed to main deploy the Waveshare by
default. Pushes that change the CYD status project without changing the
monitor project deploy the CYD. To deploy manually, open the **ESP32 firmware** workflow
in GitHub Actions, select **Run workflow** on **main**, and choose
`waveshare-s3-touch-169`, `cyd` (M920 Services), `cyd-ant` (M920 Vitals)
or `cyd-cat` (M920 Storage). With `auto`, Vitals or Storage uses OTA when its own
host variable is set and USB otherwise. Check the [MAC and lease](network-inventory.md)
before choosing a target. Pull requests build and package firmware. Deployment uses the existing `infrastructure`
environment and approval policy. Deployments run one at a time and reject
builds that predate a newer firmware change on main.

The runner downloads the selected board's artifact from the same run. The
manifest identifies its chip, flash size, offsets, checksums and source commit.
The workflow verifies those fields before flashing.

## Enable Wi-Fi updates on a CYD

1. Generate a random 32-byte key as 64 lowercase hexadecimal characters
   (for example, with `openssl rand -hex 32`). Save it as the
   `CYD_OTA_KEY` secret in the GitHub Actions `infrastructure` environment.
2. Connect the CYD to the M920Q over USB. Run **ESP32 firmware** on **main**
   with target `cyd` and transport `usb`. The job verifies the board's MAC,
   backs up its flash, installs the two-slot partition table, and provisions
   the key over serial into the CYD's NVS. Wait for the USB job to pass.
3. Verify the CYD's current lease against its MAC, reserve that LAN address
   in DHCP, and set the `CYD_OTA_HOST` Actions variable to that IPv4 address.
   See the [network inventory](network-inventory.md) for the last observed lease.
4. Run the workflow with target `cyd` and transport `ota` to verify the
   wireless path. The M920Q sends an authenticated ArduinoOTA request to
   UDP 3232 on the CYD. The CYD connects back to TCP 3233 on the runner's
   LAN address for the transfer. Keep both paths on the trusted LAN.

The CYD listens only after provisioning and while connected to Wi-Fi with
the setup portal closed. USB provisioning is required to change the key.
Keep the Actions secret, device NVS, and USB flash backups private.

OTA writes the app image to the inactive 1,280 KiB slot and preserves NVS.
The workflow reports when ArduinoOTA acknowledges the upload. Check the
display after the automatic reboot. OTA does not take a full flash backup
or verify the application after reboot. Select `usb` for recovery or to
change the partition layout.

### Vitals CYD

Choose `cyd-ant` with `usb` for the first flash. The job uses
`CYD_ANT_SERIAL_DEVICE`, checks Vitals's factory MAC against the network
inventory, and provisions the dedicated `CYD_ANT_OTA_KEY` environment
secret. Use USB `by-path` links when multiple CH340 adapters share a
`by-id` link.

For any CYD, enable **provision_wifi** on a manual **usb** deployment to
load `CYD_WIFI_SSID` and `CYD_WIFI_PASSWORD` from the protected Actions
environment. The job sends them over USB after verifying the board and
flashing the firmware. The ESP32 saves them in its Wi-Fi settings and the
job reports its assigned IPv4 address. A failed Wi-Fi join triggers the
same full-flash restore as a failed serial boot check. Keep both credentials
in environment secrets and use a network that offers 2.4 GHz Wi-Fi.

Hold BOOT for five seconds and release to join `M920-Vitals-Setup`.
Open `192.168.4.1` to enter the LAN Wi-Fi credentials. Vitals shows offline while disconnected. Once it joins, set
`CYD_ANT_OTA_HOST` to its verified IPv4 address and run `cyd-ant`
with transport `ota`. Vitals deployments are dispatched manually.

### Storage CYD

Choose `cyd-cat` with `usb` for Storage's first flash. The job checks Storage's
factory MAC on `CYD_CAT_SERIAL_DEVICE` and provisions `CYD_CAT_OTA_KEY`.
Hold BOOT for five seconds and release to open `M920-Storage-Setup`.
Once Storage joins Wi-Fi, set `CYD_CAT_OTA_HOST` to its verified IPv4 address
and dispatch `cyd-cat` with transport `ota`.

### M920 dashboards

M920 Services (`cyd`, USB port 5) shows running/total, non-running and unhealthy
container counts and host uptime. Non-running containers may be intentional.
Its PlatformIO project shares the Vitals and Storage sources with a GPIO 21
backlight. Automatic transport uses USB for Services. Only select OTA after
verifying its current DHCP lease and setting CYD_OTA_HOST.


The deployment IDs `cyd-ant` (M920 Vitals) and `cyd-cat` (M920 Storage) retain their original MAC bindings and secrets. Disk alerts show percent used, orange at 85% and red at 95%. Both displays use a 240 x 320 portrait layout. Both targets build from `hardware/cyd-pets`. Vitals shows CPU load, CPU temperature
and memory. Storage shows media and system disk usage, running/total containers
and unhealthy containers. Both use the shared M920Q health thresholds.
They poll http://192.168.4.27:8091/status every five seconds and clear readings
on failure or after 20 seconds without a change to sampled_at. The USB serial
log reports each successful sample. Pet saves remain in NVS.

Press BOOT briefly to toggle the display. Hold BOOT for five seconds and
release to open that board's Wi-Fi setup.
## USB device binding

| Target | USB device link | MAC | Flash |
| --- | --- | --- | --- |
| Waveshare ESP32-S3 (observed November 15, 2026) | `usb-Espressif_USB_JTAG_serial_debug_unit_28:84:85:55:4C:1C-if00` | `28:84:85:55:4c:1c` | 16 MB |
| M920 Services | `by-path/pci-0000:00:14.0-usb-0:5:1.0-port0` | `48:9d:31:c0:27:5c` | 4 MB |

To replace a board, set the repository variables `WAVESHARE_SERIAL_DEVICE`
and `WAVESHARE_MAC` for the Waveshare or `ESP32_SERIAL_DEVICE` and
`ESP32_MAC` for the CYD. For CYDs use the full `/dev/serial/by-path/...` path because the three UARTs share an ID. For the Waveshare use the full
`/dev/serial/by-id/...` path. The flasher checks the chip and MAC before
backing up or writing.

Both targets use a network-disabled Docker flasher with esptool 5.6.0. The
CYD receives its USB UART device directly. The Waveshare uses its stable
by-id link through a read-only host device mount with a device cgroup rule
limited to ACM serial devices. The link follows the same USB identity if
Linux changes its tty number during a reset.

## Preservation and recovery

Before every flash, the job reads the complete device flash (16 MB for Waveshare, 4 MB for CYD) to:

`/srv/homelab/backups/esp32/<UTC timestamp>-<commit>/previous-flash.bin`

Directories and files are private to root (0700/0600). Flash backups can contain
Wi-Fi credentials. They are never committed, logged, or uploaded to Actions.
Keep them within the homelab's private backup and retention policy; the workflow
does not delete old backups. Each uses approximately the size of the device flash. A neighboring
`deployment.json` records the backup checksum, target manifest and result.

Writes cover the bootloader, partition table, OTA boot selector and app0 only.
The NVS range `0x9000–0xDFFF` is preserved on both boards. This includes the
Waveshare Goblin's XP and touch calibration and the CYD status display's
Wi-Fi credentials. The Waveshare's current form is derived from its saved XP.
The job verifies the written images and checks serial output for known crash
markers. The Waveshare reports that its firmware loop is running, and the CYD
reports ROM boot entry. Physical screen and touch checks are done at the device.

On a flash, verification or boot-check failure, the job attempts to restore and
verify the full pre-flash image, then still fails the Actions run. The record
distinguishes `rolled-back` from `rollback-failed`. A cable disconnect, power
loss, forced cancellation or runner failure can interrupt both flashing and
recovery. Reconnect the device and rerun Actions. If auto-reset cannot enter the
bootloader, physical BOOT/reset assistance may be necessary. Preserve the
private backup for recovery. Never expose the serial port publicly.
