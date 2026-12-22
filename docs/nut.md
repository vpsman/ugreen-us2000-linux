# Network UPS Tools on Proxmox VE and Debian 13

This walkthrough is for a fresh installation on the physical host. Keep the UPS USB interface on the host. Use one local NUT primary and one US2000. If telemetry already works, skip to [power return](#restore-power-after-an-outage).

**Before installing**, check for existing Debian packages, locally installed NUT services and shutdown hooks. Back up any configuration privately. The install commands below can replace files. Stop here if another installation manages this UPS and reconcile the two setups first.

```sh
dpkg -l 'nut*'
systemctl list-unit-files 'nut*' 'upsd*' 'upsmon*'
ls -ld /etc/nut /usr/local/ups /usr/lib/systemd/system-shutdown/
```

Missing paths are normal on a clean host. Run the commands from the repository root as a regular user with sudo access. On Proxmox, use an administrative shell for the privileged steps if sudo is unavailable. Check each step before continuing.

## Build from source

The working host reported `2.8.5.2210-2210+g425175de1`. It was built from a Git checkout with `./configure --with-usb --with-systemd --with-user=nut --with-group=nut`. The package list, account setup and build sequence below come from that installation.

For reproduction, the commands pin the [matching development revision](https://github.com/networkupstools/nut/tree/425175de1641ad86d6c6d7e03df4ff22f4003dfe) and set paths explicitly. They use the [revision's installation switches](https://github.com/networkupstools/nut/blob/425175de1641ad86d6c6d7e03df4ff22f4003dfe/docs/configure.txt) to leave unit files, the shutdown hook and udev rules to this guide. These adjustments are for fresh installs. Review upstream fixes before adopting a pinned build long term.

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

The subshell returns you to this repository. Check that the installed driver and clients run. The source prefix often needs adding to the shell's `PATH` in each new session.

```sh
export PATH="/usr/local/ups/bin:/usr/local/ups/sbin:$PATH"
command -v upsc upscmd upsdrvctl usbhid-ups
/usr/local/ups/sbin/upsdrvctl -V
/usr/local/ups/bin/upsc -V
```

If the loader cannot find a NUT library, check `ldd /usr/local/ups/bin/upsc` and the installed library directory under the prefix. Add the actual directory to the system loader configuration and rerun `sudo ldconfig` before continuing.

## Grant USB access

The [two rules](../nut/52-nut-ugreen.rules) are the ones used on the host. They give members of `nut` read/write access to matching USB and hidraw nodes. Limit group membership and attach only one matching UPS.

```sh
sudo udevadm verify nut/52-nut-ugreen.rules
sudo install -m 0644 nut/52-nut-ugreen.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

Connect the USB data cable or unplug and reinsert just that cable. Leave DC input and output connected. The original setup used `udevadm trigger` after reloading. Reconnecting USB limits the change to this device.

## Create private configuration

The original host linked `/etc/nut` to `/usr/local/ups/etc` and used the upstream `upsd.conf.sample`. This example explicitly [binds the server to loopback](../nut/examples/upsd.conf.example). Omit the IPv6 listener on hosts with IPv6 disabled. The [monitor](../nut/examples/upsmon.conf.example) and [user](../nut/examples/upsd.users.example) retain the working `master` spelling for the primary role.

Review [ups.conf](../nut/examples/ups.conf.example) before starting. The working setup forces the Arduino subdriver, polls every two seconds and uses `ignorelb` with `override.battery.charge.low = 20`. The [driver logic at this revision](https://github.com/networkupstools/nut/blob/425175de1641ad86d6c6d7e03df4ff22f4003dfe/drivers/dstate.c#L2224-L2242) checks for charge **below** the threshold. A reported low runtime can also trigger it. Confirm that charge and any runtime readings are credible before relying on this policy.

```sh
python3 -I nut/render.py
```

The renderer creates a private `nut-config/` directory, generates a random password shared by the monitor and server, and refuses to overwrite an existing directory. Keep this directory private. Install only on a fresh system with no existing `/etc/nut` or active configuration.

```sh
(
  set -e
  sudo install -d -o root -g nut -m 0750 /usr/local/ups/etc
  sudo ln -sT /usr/local/ups/etc /etc/nut
  sudo install -o root -g nut -m 0640 nut-config/* /etc/nut/
  sudo install -d -o nut -g nut -m 0750 /var/state/ups
)
```

The driver needs its state directory before the server starts. Protect the installed password files and keep a private backup.

## Start at boot

The [units](../nut/systemd/) follow the working setup with both rate-limit keys in `[Unit]`. The original `StartLimitIntervalSec` in `[Service]` produced a parser warning. The actual boot problem was that both targets were disabled.

```sh
sudo install -m 0644 nut/systemd/*.service nut/systemd/*.target /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now nut.target nut-driver.target \
  nut-driver@ugreen-ups.service nut-server.service nut-monitor.service
```

Check now and again after the next scheduled reboot. Expect five enabled units, three running services, an `OL` status on mains and a plausible charge.

```sh
systemctl is-enabled nut.target nut-driver.target nut-driver@ugreen-ups.service nut-server.service nut-monitor.service
systemctl list-dependencies --plain nut.target
systemctl is-active nut-driver@ugreen-ups.service nut-server.service nut-monitor.service
/usr/local/ups/bin/upsc ugreen-ups@localhost
sudo journalctl -b -u nut-driver@ugreen-ups.service -u nut-server -u nut-monitor --no-pager -n 70
```

Use `-b -1` for the previous boot if its journal is available. For USB permission errors check the `nut` group, reload the rules and reconnect USB data. If a second driver owns the interface, identify which service launched it before stopping anything.

## Restore power after an outage

A host can finish shutting down while the UPS continues supplying DC. In that state, reconnecting mains may leave the board off. For automatic restart, the SBC must boot when DC power returns. Check your board’s documentation and enable this feature if it is configurable. The shutdown hook below tells the UPS to cycle its output.

1. On battery at low charge, [upsmon](https://networkupstools.org/docs/man/upsmon.conf.html) initiates shutdown and records `POWERDOWNFLAG /run/nut-ugreen-powerdown`.
2. Proxmox stops the guests and the host shuts down. [systemd](https://manpages.debian.org/trixie/systemd/systemd-shutdown.8.en.html) runs the executable shutdown hooks late in poweroff.
3. [nut-ugreen](../nut/nut-ugreen) acts only on `poweroff` with a flag validated by `upsmon -K`. It calls the driver controller for `ugreen-ups`. The [configured command](https://networkupstools.org/docs/man/ups.conf.html) is `shutdown.return`. Ordinary reboots and unflagged poweroffs leave the UPS alone.
4. The UPS cuts DC and can restore it when mains returns. The board's auto power-on then takes effect.

Check command support, delays and existing hooks before installing anything. The host reported a 20-second shutdown delay and 30-second start delay. These are device readings, separate from the time needed for guests to exit.

```sh
/usr/local/ups/bin/upscmd -l ugreen-ups@localhost
/usr/local/ups/bin/upsc ugreen-ups@localhost | grep -E '^ups\.(delay|timer)\.'
ls -la /usr/lib/systemd/system-shutdown/
sudo sh nut/nut-ugreen check
```

Look for `shutdown.return` in the command list. The hook's `check` uses [upsdrvctl testing mode](https://networkupstools.org/docs/man/upsdrvctl.html). Expect `Testing mode` and a line ending in `/usr/local/ups/bin/usbhid-ups -a ugreen-ups -k`. **Do not execute that printed line.** It can cut power. The dry run checks configuration and command selection only.

Use a single UPS shutdown hook. If the directory is missing, `install -D` creates it. The NUT executables, libraries, configuration and flag must remain accessible during late shutdown. Check this especially if `/usr/local` is a separate mount.

```sh
sudo install -D -m 0755 nut/nut-ugreen /usr/lib/systemd/system-shutdown/nut-ugreen
sudo /usr/lib/systemd/system-shutdown/nut-ugreen check
```

## Verify with a planned outage

Use a maintenance window with current backups, a local console and a charged UPS. Make sure guest shutdown works first. A cluster or shared-storage installation needs its own coordinated shutdown plan.

1. With monitoring active, remove mains from the UPS adapter, leaving USB and DC OUT connected. Verify `OB` with `upsc`. Restore mains and verify `OL` for a short test.
2. For a full test, plan for downtime. Watch charge and allow the host to shut down normally on battery. Restore mains early if reserve looks inadequate.
3. Wait for DC OUT to actually turn off before restoring mains. Allow for the restart delay. Check host and guest recovery and repeat the boot checks. Early mains return is a separate case to test before relying on unattended recovery.

Never invoke the hook's `poweroff` action, a forced shutdown or a load-off command as a live diagnostic. To disable just this custom power-return integration during maintenance, move the installed hook **outside** the shutdown directory. The host can still shut down on low battery, but may then need a manual restart.
