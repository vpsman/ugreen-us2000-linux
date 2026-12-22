# UGREEN US2000 on Debian 13 and Proxmox VE

The US2000 can power a low-power single-board computer (SBC) that accepts 12 V DC. Check the [connector, polarity and power ratings](docs/field-notes.md#solid-white-led-no-dc-output) before connecting DC OUT to the board. Connect the UPS's USB-C data port to the Linux host. No UGREEN NAS is required.

**Tested on** LattePanda IOTA and ZimaBoard 2.

- **Monitoring** — Network UPS Tools (NUT) reports battery charge and switches between online (`OL`) and on battery (`OB`).
- **Clean shutdown** — In testing, Proxmox shut down near the configured 20% battery reserve.
- **Automatic restart** — A shutdown hook tells the UPS to cut DC after Linux shuts down and restore it when mains returns. The board must support starting when power is applied.

## A. Check and update the firmware

**You can [configure NUT](#b-configure-nut) without flashing the UPS.** Consider V1.2 if an older US2000 TB cuts power while a board is idle on mains. According to [UGREEN's release notes](https://ai-uk.ugreen.com/pages/downloads), V1.2 keeps DC OUT on even with no load on mains. On battery, the five-minute cutoff applies only when the UPS detects no load. A low-power board might look like no load, but the cause of the [original cutout](docs/field-notes.md) was never confirmed.

### Check your version first

Run commands from the repository root as a regular user with sudo access. For a read-only check, the UPS can keep powering the board. Connect USB directly. No firmware downloads are needed.

If NUT already owns USB, note which services are running. On the single-host setup below, pause them for the check. **Automatic shutdown protection is suspended while NUT is stopped.** Skip this block on a new installation.

```sh
systemctl is-active nut-monitor nut-server nut-driver@ugreen-ups.service
sudo systemctl stop nut-monitor nut-server nut-driver@ugreen-ups.service
```

```sh
sudo python3 -I us2000.py check
```

If `check` reports `No unique hidraw device` after stopping NUT, confirm the driver has stopped. Leave DC connected, unplug and reconnect **only the USB data cable**, then retry `check`. If it still fails, [restore monitoring](#restart-nut) and stop here. Never disconnect USB during a firmware transfer.

- **TB V1.0 or V1.1** — Eligible for the optional update below.
- **V1.2** — Already matches this release. Skip the update.
- **Anything else** — Stop here. Do not force a flash or downgrade.

[Restore monitoring](#restart-nut) after checking, including if the check fails. You can download and prepare files with NUT running.

### Get both files from UGREEN

Open [UGREEN's Download Centre](https://ai-uk.ugreen.com/pages/downloads) and use **Select model** twice. Save the original files in your Downloads directory. Neither file is included in this repository.

1. Choose **UPS → US2000 → UPS Firmware**. Find **1.2_3.0** (7 September 2026) and click **Download**. Keep `US2000_V1.2.bin` intact (37,202 bytes). It contains the TB V1.2 firmware.
2. Choose **NAS → DXP2800 → System Firmware**. Find **1.17.0.0095** (1 July 2026) and download the Intel amd64 `.img` named below. This image contains UGREEN's Linux USB updater. You do not need to own a NAS, install UGOS or boot the image.

If either version is missing, use **Technical Support** on the [Download Centre](https://ai-uk.ugreen.com/pages/downloads) to request the exact release. A different UGOS build can store the updater at a different location. Do not substitute the newest image.

On the computer you will use for the update, run these commands **without sudo**. Adjust the paths if necessary.

```sh
python3 -I us2000.py prepare \
  --package "$HOME/Downloads/US2000_V1.2.bin" \
  --ugos "$HOME/Downloads/release_20260624-firmware_image-1.17.0.95-intel_release_amd64_6.12.30+.img"
python3 -I us2000.py verify
```

[`prepare`](us2000.py) checks the package and the required block of the NAS image, then extracts the firmware and updater into `us2000-files/`. `verify` checks both extracted files against pinned SHA-256 hashes. Stop on any mismatch. The [firmware notes](docs/firmware.md#prepare-the-vendor-files-offline) explain the updater's `us3000_tb_ota` filename.

### Flash and confirm V1.2

**This unofficial procedure runs UGREEN's updater as root. An interrupted write can permanently disable the UPS.** Review the [precautions](docs/firmware.md#before-a-write) first. UGREEN also documents a [supported NAS procedure](https://support.ugnas.com/detail/article/en-US/704).

1. Use a local terminal on an **independently powered Debian 13 amd64 computer**. Install `libusb-1.0-0` if necessary. Prevent sleep and automatic reboots.
2. Pause NUT as above and close other UPS software. Shut down the attached host cleanly before changing its power source. **Physically disconnect everything from UPS DC OUT.**
3. Keep DC IN on stable 12 V mains power with at least 50% battery charge. Connect only this UPS directly to the update computer by USB. Run `sudo python3 -I us2000.py check` again and confirm TB V1.0 or V1.1.
4. Run the interactive command below. Review the displayed model and version before confirming. Leave power and USB connected throughout the transfer.

```sh
sudo python3 -I us2000.py flash
```

**If the transfer fails, hangs or is uncertain**, keep the UPS powered and the load disconnected. Contact UGREEN before retrying or power-cycling.

After a **successful** transfer, wait for the UPS to settle. Leave DC OUT disconnected, unplug USB and DC IN, then hold the UPS button for ten seconds. Reconnect DC IN and USB. Run `sudo python3 -I us2000.py check` and confirm **V1.2** before reconnecting the load.

### Restart NUT

Once normal wiring is safe to restore, restart only the services that were previously active. For the full setup below, run these on the monitored host and look for `OL` on mains once the driver initialises.

```sh
sudo systemctl start nut-driver@ugreen-ups.service nut-server nut-monitor
/usr/local/ups/bin/upsc ugreen-ups@localhost ups.status
```

## B. Configure NUT

These instructions use one local UPS named `ugreen-ups` on the physical host. Keep its USB connection on the host. If you already have working telemetry, [check the hook requirements](#why-the-extra-shutdown-hook-matters) before changing anything.

### Install NUT and grant USB access

The examples use a source build under `/usr/local/ups`. Check for [existing packages, units and configuration](docs/nut.md) first. Back up existing files privately. The installation commands below are for a fresh host and can overwrite files.

<details>
<summary>Build the NUT revision used on Debian 13</summary>

The working build reported `2.8.5.2210-2210+g425175de1`. For a fresh install, these commands pin that revision and leave systemd units, the shutdown hook and udev rules to this guide. See [build details](docs/nut.md#build-from-source) for the original flags and library paths.

```sh
sudo apt update
sudo apt install --yes \
  build-essential git autoconf automake libtool pkg-config \
  libusb-1.0-0-dev libssl-dev libsystemd-dev libudev-dev python3

(
  set -e
  git clone https://github.com/networkupstools/nut.git "$HOME/nut-us2000-build"
  cd "$HOME/nut-us2000-build"
  git checkout --detach 425175de1641ad86d6c6d7e03df4ff22f4003dfe
  ./autogen.sh
  ./configure --with-usb --with-user=nut --with-group=nut \
    --prefix=/usr/local/ups --with-confdir=/usr/local/ups/etc \
    --with-drvpath=/usr/local/ups/bin --with-statepath=/var/state/ups \
    --with-systemdsystemunitdir=no --with-systemdshutdowndir=no --without-udev-dir
  make -j"$(nproc)"
  getent group nut >/dev/null || sudo groupadd --system nut
  getent passwd nut >/dev/null || sudo useradd --system --gid nut --no-create-home --shell /usr/sbin/nologin nut
  sudo make install
  sudo ldconfig
)
```

</details>

Check that the driver and client run. Install the [udev rules](nut/52-nut-ugreen.rules) so the `nut` group can access the USB and hidraw devices.

```sh
/usr/local/ups/bin/usbhid-ups -V
/usr/local/ups/bin/upsc -V
sudo udevadm verify nut/52-nut-ugreen.rules
sudo install -m 0644 nut/52-nut-ugreen.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

Reconnect only the USB data cable to apply the rules. Leave DC connected.

### Set the shutdown reserve

The [driver configuration](nut/examples/ups.conf.example) selects the Arduino subdriver for USB ID `2b89:ffff`. The renderer in the next step supplies this file.

```ini
maxretry = 3

[ugreen-ups]
driver = usbhid-ups
port = auto
vendorid = 2b89
productid = ffff
subdriver = Arduino
desc = "UGREEN US2000 UPS"
pollinterval = 2
ignorelb
override.battery.charge.low = 20
sdcommands = shutdown.return
```

`ignorelb` tells the driver to calculate low battery from the reported values. At this [NUT revision](https://github.com/networkupstools/nut/blob/425175de1641ad86d6c6d7e03df4ff22f4003dfe/drivers/dstate.c#L2224-L2242), charge below 20% or runtime below its reported low threshold can trigger low battery. Choose a reserve that leaves enough time to stop every guest and the host.

Generate the five [configuration files](nut/examples/) as a regular user. The renderer creates a private `nut-config/` directory and puts the same random password in `upsd.users` and `upsmon.conf`. The server listens on loopback. Keep those files private.

```sh
python3 -I nut/render.py
```

Review the generated files and adjust `nut-config/ups.conf` if needed. On a fresh installation with no existing `/etc/nut`, link the source build's configuration directory and create the driver's state directory.

```sh
(
  set -e
  sudo install -d -o root -g nut -m 0750 /usr/local/ups/etc
  sudo ln -sT /usr/local/ups/etc /etc/nut
  sudo install -o root -g nut -m 0640 nut-config/* /etc/nut/
  sudo install -d -o nut -g nut -m 0750 /var/state/ups
)
```

### Start monitoring at boot

Enable **both targets** along with the three services. With these [custom units](nut/systemd/), enabling only the services left NUT idle after reboot.

```sh
sudo install -m 0644 nut/systemd/*.service nut/systemd/*.target /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now nut.target nut-driver.target \
  nut-driver@ugreen-ups.service nut-server.service nut-monitor.service
systemctl is-active nut-driver@ugreen-ups.service nut-server nut-monitor
/usr/local/ups/bin/upsc ugreen-ups@localhost
```

Expect three active services, `ups.status: OL` on mains and a plausible `battery.charge`. Check `battery.charge.low` and any runtime threshold. Repeat the [boot checks](docs/nut.md#start-at-boot) after the next reboot.

### Why the extra shutdown hook matters

Linux can shut down cleanly while the UPS keeps supplying 12 V. When mains returns, the board still has DC power, so its auto power-on feature never sees power return. Enable **power on when DC is applied** on your board and arrange for the UPS to cycle its output.

1. When the UPS is on battery and reports low charge, `upsmon` writes a flag and uses [`SHUTDOWNCMD`](nut/examples/upsmon.conf.example) to request an orderly host shutdown. The flag records that NUT requested UPS power-off.
2. After guest and service shutdown, [systemd](https://manpages.debian.org/trixie/systemd/systemd-shutdown.8.en.html) runs [`nut-ugreen`](nut/nut-ugreen). The hook acts only on `poweroff` when `upsmon -K` validates the flag. Ordinary reboots and unflagged poweroffs leave the UPS alone.
3. The hook calls `upsdrvctl` for `ugreen-ups`. The driver's `sdcommands = shutdown.return` tells the UPS to cut DC and restore it when mains returns. The board can now start automatically.

### Check and install the hook

The generated files already contain these settings. If you have a working source install, merge any missing lines into the indicated files. Keep your existing credentials.

```ini
# /etc/nut/ups.conf inside [ugreen-ups]
sdcommands = shutdown.return

# /etc/nut/upsmon.conf
POWERDOWNFLAG /run/nut-ugreen-powerdown
```

Verify the local primary monitor, UPS name and executable paths against the examples. If you changed these files, restart the affected services during maintenance and recheck monitoring. The hook assumes `/etc/nut` and `/usr/local/ups`. Use **one** UPS shutdown hook. Check for an existing one and ensure the configuration, binaries and libraries remain accessible late in shutdown.

```sh
/usr/local/ups/bin/upscmd -l ugreen-ups@localhost
ls -la /usr/lib/systemd/system-shutdown/
sudo sh nut/nut-ugreen check
```

Confirm that the command list includes `shutdown.return`. The directory may be absent on a fresh install. The [dry run](https://networkupstools.org/docs/man/upsdrvctl.html) should print `Testing mode` and show `usbhid-ups -a ugreen-ups -k`. **Never run that printed command manually. It can cut power immediately.** If the checks pass and no other UPS hook is installed, install and check the hook.

```sh
sudo install -D -m 0755 nut/nut-ugreen /usr/lib/systemd/system-shutdown/nut-ugreen
sudo /usr/lib/systemd/system-shutdown/nut-ugreen check
```

The dry run confirms command selection only. For a [planned outage test](docs/nut.md#verify-with-a-planned-outage), back up the guests, arrange downtime and use a local console. Check `OB` on battery and `OL` on mains first. For the full test, allow a clean low-battery shutdown and wait for DC OUT to switch off before restoring mains. Verify the board boots and NUT starts again.

## Tests and licence

Run `python3 -B -m unittest -v` on Linux with Python 3.11 or newer. The tests use simulated USB data and temporary configuration. They do not operate the UPS.

[MIT](LICENSE) covers the original scripts and notes. NUT and UGREEN software have their own terms. The repository excludes vendor binaries, firmware and private configuration.
