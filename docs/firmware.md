# US2000 TB USB diagnostics and optional firmware update

[us2000.py](../us2000.py) runs locally on Debian 13 amd64 with Python's standard library. The default action, `check`, reads USB only. The firmware update is **unofficial and optional**. A failed write can permanently disable the UPS. UGREEN documents a [NAS-based procedure](https://support.ugnas.com/detail/article/en-US/704). Contact UGREEN for supported options if you cannot use it.

## Pause NUT if it owns USB

For routine status checks, leave NUT running and use `upsc`. The direct USB commands `check`, `watch` and `flash` need exclusive access. The script never stops or restarts NUT for you. Pausing monitoring also suspends automatic shutdown protection. Schedule downtime if clients depend on this UPS.

For the [single-host setup](nut.md), record which services are active, then stop the monitor, server and driver. Skip this section if none are installed.

```sh
systemctl is-active nut-monitor nut-server nut-driver@ugreen-ups.service
sudo systemctl stop nut-monitor nut-server nut-driver@ugreen-ups.service
systemctl is-active nut-monitor nut-server nut-driver@ugreen-ups.service
```

Three inactive results and a nonzero exit status are expected after stopping. If hidraw is unavailable, reconnect just the USB data cable before the check. Restore monitoring when finished, including after a failed preflight.

## Read the UPS

Connect the USB-C data port directly to the computer. The load can remain connected for **read-only** use. Run the following from the repository root.

```sh
sudo python3 -I us2000.py check
```

This reports model, firmware version, mains state and charge. If you see V1.2, the device already matches the release covered here. Leave newer or unrecognised versions alone.

To watch input voltage, output voltage and estimated current, use an independently powered computer if you want the log to survive a loss of DC OUT.

```sh
sudo python3 -I us2000.py watch | tee us2000.log
```

Stop with Ctrl+C. Sampling may miss brief drops. Treat current readings below 500 mA with caution. A zero reading cannot establish that DC OUT is physically disconnected. [Restart NUT](#restore-monitoring) when done.

## Optional TB V1.2 update

One user reported success with the Debian procedure. Hardware revisions and failure recovery have not been systematically tested. There is no evidence that every unexpected power loss requires an update.

### Prepare the vendor files offline

Obtain the two exact downloads directly from [UGREEN's Download Centre](https://ai-uk.ugreen.com/pages/downloads) or UGREEN support. Availability of historical releases may change.

| Product | Required download |
| --- | --- |
| US2000 | `US2000_V1.2.bin`, package 1.2_3.0 dated 7 September 2026, 37,202 bytes |
| DXP2800 | UGOS 1.17.0.0095, `release_20260624-firmware_image-1.17.0.95-intel_release_amd64_6.12.30+.img` |

Keep the downloads outside the repository. As an ordinary user, substitute your actual file paths. These operations work with NUT running and need no USB connection.

```sh
python3 -I us2000.py prepare \
  --package /path/to/US2000_V1.2.bin \
  --ugos /path/to/release_20260624-firmware_image-1.17.0.95-intel_release_amd64_6.12.30+.img
python3 -I us2000.py verify
```

`prepare` checks the package and manifest, extracts `US2000_TB_V1.2.bin` and reads one compressed block of the NAS image for the AMD64 TB updater `us3000_tb_ota`. That filename is used for the TB supplier. This guide covers only US2000. The helper neither installs nor boots UGOS.

The script pins SHA-256 digests for the package, compressed block and both extracted files. It does not authenticate the entire NAS image. `verify` rechecks both files in the ignored `us2000-files/` directory. If a check fails or a download is unavailable, stop there. Do not substitute a different build, change the hashes or run the executable directly.

### Before a write

- Use an independently powered Debian 13 amd64 computer and a local interactive terminal. Install `libusb-1.0-0` if needed. Review the script before running it as root. The vendor utility will also run as root.
- [Pause NUT](#pause-nut-if-it-owns-usb) and close other USB monitors. Shut down any host powered by the UPS before changing its power source. **Physically disconnect everything from UPS DC OUT.**
- Keep the UPS on a stable, suitable 12 V input, with at least 50% charge and preferably a full battery. Keep USB connected directly. Disconnect other UPS USB devices and prevent sleep and automatic reboot.
- Run `check` again. Only TB versions V1.0 and V1.1 are eligible. The wrapper checks the USB identity, available telemetry, input voltage, charge and reported load. These checks cannot verify the physical wiring.

### Write and confirm

Only after meeting all the conditions above, run the interactive command and review the displayed version before confirming.

```sh
sudo python3 -I us2000.py flash
```

Keep power and USB connected throughout the transfer. The wrapper temporarily detaches the HID interface and attempts to reattach it afterwards. It restricts the vendor program's command search path to prevent its external process lookup. The utility may print `lsof: not found`.

**If the write fails, hangs or its outcome is uncertain**, leave power connected, keep the load disconnected and contact UGREEN with the output. Do not retry blindly or interrupt a transfer.

After a reported successful transfer, wait for the UPS to settle. With DC OUT still disconnected, unplug USB and DC IN, hold the button for ten seconds, then restore DC IN and USB. Run `sudo python3 -I us2000.py check`. Confirm V1.2 before reconnecting the load. Transfer completion alone cannot verify installation.

## Restore monitoring

Restore the normal wiring when safe and restart only the services that were previously active. For the complete local setup use

```sh
sudo systemctl start nut-driver@ugreen-ups.service nut-server nut-monitor
/usr/local/ups/bin/upsc ugreen-ups@localhost ups.status
```

Allow the driver to initialise. Look for `OL` on mains and check the monitor journal for login or communication failures.

## Implementation notes

The tool requires a single USB device with ID `2b89:ffff`, product `US2000` and USB serial field `DC200`. The ID alone is shared across models. The version comes from HID feature report `0x0B`, interpreting the first outlet identifier in tenths. Unsupported report layouts stop the operation.

See also [reklrekl's USB research](https://github.com/reklrekl/ugreen-ups-re/blob/main/findings/protocol.md) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) and the [NUT UGREEN HID driver](https://github.com/networkupstools/nut/blob/425175de1641ad86d6c6d7e03df4ff22f4003dfe/drivers/ugreen-hid.c). The offline tests use synthetic data. They cannot confirm physical USB transfers or power recovery.
