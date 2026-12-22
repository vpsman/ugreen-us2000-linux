#!/usr/bin/env python3
"""Local US2000 TB diagnostics and optional unofficial Debian 13 updater."""
import argparse
import ctypes
import fcntl
import hashlib
import io
import json
import lzma
import os
from pathlib import Path
import platform
import select
import signal
import subprocess
import sys
import tempfile
import time
import zipfile

USB = Path('/sys/bus/usb/devices')
CACHE = Path(__file__).resolve().parent / 'us2000-files'
FW = 'US2000_TB_V1.2.bin'
TOOL = 'us3000_tb_ota'
HASH = {
    FW: '99ea9115eda90a88bceabb6a499c5b8838acf596636d778a68047f1519a98a25',
    TOOL: 'cb10fa7ff2b709752ab80d933fda3b1fdedcf96822f1292e46979a9a741aecfc',
    'package': 'a23250593503183e9a4bb33e65211e0ef582ad3ed08bfb22c693db15189ac965',
    'block': 'e47bc72a67d903c47e3d365fde1f8fb45790f506cb2bf412fb7a12c592058e74',
}
# DXP2800 1.17.0.0095, rootfs-base.squashfs, usr/sbin/us3000_tb_ota
START, SIZE = 428516352 + 627778874, 659408


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def verified(name, data):
    require(hashlib.sha256(data).hexdigest() == HASH[name],
            f'{name} SHA-256 mismatch. Refusing this file.')
    return data


def verify_files():
    files = {}
    for name, size in [(FW, 53020), (TOOL, 37328)]:
        path = CACHE / name
        require(path.is_file() and path.stat().st_size == size,
                f'{name} missing or wrong size. Run prepare with both official downloads first.')
        files[name] = verified(name, path.read_bytes())
    return files


def prepare(args):
    require(os.geteuid() != 0, 'Run prepare without sudo.')
    print('Verifying UGREEN US2000 firmware package...', flush=True)
    require(args.package.stat().st_size == 37202, 'Expected the original US2000 V1.2 package.')
    package = verified('package', args.package.read_bytes())
    with zipfile.ZipFile(io.BytesIO(package)) as z:
        prefix = 'ups_firmware_20260828111637/'
        item, = json.loads(z.read(prefix + 'ups.json'))['firmwares']
        require((item['model'], item['supplier'], item['version'], item['filename'])
                == ('US2000', 'tb', 'V1.2', FW), 'Unexpected firmware manifest.')
        image = verified(FW, z.read(prefix + FW))
    print('Verifying UGREEN TB updater from DXP2800 UGOS 1.17.0.0095...', flush=True)
    with args.ugos.open('rb') as f:
        f.seek(START)
        block = verified('block', f.read(SIZE))
    exe = verified(TOOL, lzma.decompress(block)[874198:874198+37328])
    CACHE.mkdir(mode=0o700, exist_ok=True)
    for name, data in [(FW, image), (TOOL, exe)]:
        target = CACHE / name
        if target.exists():
            verified(name, target.read_bytes())
        else:
            with target.open('xb') as out:
                out.write(data)
    print(f'Both files verified in {CACHE}. No USB access or firmware change.')


def attr(path, key):
    try:
        return (path / key).read_text().strip()
    except FileNotFoundError:
        return ''


def identify():
    devices = [p for p in USB.glob('*') if attr(p, 'idVendor') == '2b89'
               and attr(p, 'idProduct') == 'ffff']
    require(len(devices) == 1,
            f'Found {len(devices)} USB devices with ID 2b89:ffff. Connect exactly one US2000 via USB data.')
    dev = devices[0]
    require(attr(dev, 'product') == 'US2000' and attr(dev, 'serial') == 'DC200',
            'The device does not match the US2000 TB identity (US2000, DC200).')
    return dev, Path('/dev/bus/usb/%03d/%03d' % (int(attr(dev, 'busnum')), int(attr(dev, 'devnum'))))


def interface(dev):
    matches = [p for p in dev.glob(dev.name + ':*') if attr(p, 'bInterfaceNumber') == '00'
               and attr(p, 'bInterfaceClass') == '03']
    require(len(matches) == 1, 'Expected one USB HID interface 0.')
    return matches[0]


def hid_node(port):
    nodes = list(port.glob('*/hidraw/hidraw*'))
    require(len(nodes) == 1, 'No unique hidraw device. Check whether NUT owns the USB interface.')
    return Path('/dev') / nodes[0].name


def feature(fd, number, size):
    buf = bytearray(size)
    buf[0] = number
    # Linux HIDIOCGFEATURE, including report ID. No SET_REPORT requests.
    n = fcntl.ioctl(fd, 0xc0004807 | (size << 16), buf, True)
    require(n == size and buf[0] == number, f'Unexpected HID response for report {number:#x}.')
    return buf


def status(fd):
    # UGOS uses the first outlet identifier, encoded in decimal tenths.
    version = feature(fd, 11, 11)[3]
    flags = feature(fd, 1, 4)[1]
    charge = feature(fd, 6, 6)[1]
    require(0 < version < 100 and charge <= 100, 'Implausible USB readings.')
    return version, bool(flags & 1), charge


def describe(state):
    v, online, percent = state
    return f'US2000 TB   V{v//10}.{v%10}   {"mains" if online else "battery"}   battery {percent}%'


def decode(frame):
    if len(frame) != 64 or frame[:2] != b'\x71\x01':
        return None
    vin, vout, ma = (int.from_bytes(frame[i:i+2], 'big') for i in (15, 9, 11))
    require(vin <= 30000 and vout <= 20000 and ma <= 12000, 'Unsupported telemetry frame.')
    return tuple(frame[2:6]), vin, vout, ma


def reading(fd):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        if not select.select([fd], [], [], max(0, end - time.monotonic()))[0]:
            break
        frame = os.read(fd, 64)
        require(frame, 'UPS disconnected.')
        result = decode(frame)
        if result:
            return result
    raise RuntimeError('No US2000 telemetry in 5 seconds. Check for another USB monitor.')


def check(watch):
    dev, bus = identify()
    node = hid_node(interface(dev))
    with node.open('rb', buffering=0) as f:
        fd = f.fileno()
        state = status(fd)
        print(f'{bus}   {node}   {describe(state)}')
        if state[0] == 12:
            print('Matches the pinned V1.2 release. No update needed for that release.')
        elif state[0] in (10, 11):
            print('Older than V1.2. Read the update precautions before deciding to flash.')
        else:
            print('Unsupported or newer version. Do not flash.')
        if not watch:
            return
        print('USB estimates only. Current below 500 mA can be inaccurate. Ctrl+C stops.')
        while True:
            header, vin, vout, ma = reading(fd)
            state = status(fd)
            source = f'{vin/1000:.2f} V' if state[1] else 'battery'
            print(time.strftime('%FT%T%z'), describe(state), f'input {source}   '
                  f'output {vout/1000:.2f} V   ~{ma} mA', flush=True)


def safe(state, sample):
    version, ac, charge = state
    header, vin, vout, ma = sample
    require(version in (10, 11), 'Only an older TB V1.0 or V1.1 is eligible. No reflash or downgrade.')
    require(header[:2] == divmod(version, 10) and header[2:] == (3, 0),
            'Telemetry and expected TB version do not agree. Do not force the update.')
    require(ac and charge >= 50 and 11400 <= vin <= 12600, 'Need stable 12 V mains input and at least 50% battery.')
    require(ma == 0, 'UPS reports load current. Disconnect DC OUT and power the host separately.')


def unused(*nodes):
    for fd in Path('/proc').glob('[0-9]*/fd/*'):
        try:
            target = fd.readlink()
        except FileNotFoundError:
            continue
        if target in nodes:
            raise RuntimeError(f'{target} in use by PID {fd.parts[2]}. Close other UPS software first.')


def update():
    require(os.geteuid() == 0 and platform.machine() == 'x86_64',
            'Flash requires sudo on Debian amd64.')
    require(sys.stdin.isatty() and sys.stdout.isatty(), 'Use a local interactive terminal.')
    try:
        ctypes.CDLL('libusb-1.0.so.0')
    except OSError as e:
        raise RuntimeError('Install libusb-1.0-0 with apt first.') from e
    data = verify_files()
    dev, bus = identify()
    port = interface(dev)
    driver = Path('/sys/bus/usb/drivers/usbhid')
    require((port / 'driver').resolve() == driver.resolve(), 'Expected the standard usbhid driver.')
    node = hid_node(port)
    unused(node, bus)
    with node.open('rb', buffering=0) as f:
        state = status(f.fileno())
        print(describe(state))
        safe(state, reading(f.fileno()))
    print('Unofficial firmware write. An interruption could permanently disable the UPS.')
    print('Use independent host power. Disconnect DC OUT. Keep DC IN and USB connected.')
    print('Do not suspend, unplug, change USB devices, or interrupt the update.')
    require(input('To confirm these conditions and install TB V1.2 type FLASH US2000: ')
            == 'FLASH US2000', 'Cancelled before writing.')
    with tempfile.TemporaryDirectory(dir='/var/tmp', prefix='us2000-') as tmp:
        work = Path(tmp)
        for name, content in data.items():
            (work / name).write_bytes(content)
        (work / TOOL).chmod(0o700)
        require(identify() == (dev, bus) and hid_node(port) == node, 'USB device changed.')
        unused(node, bus)
        with node.open('rb', buffering=0) as f:
            for _ in range(3):
                sample = reading(f.fileno())
                current = status(f.fileno())
                require(current[0] == state[0], 'Device version changed.')
                safe(current, sample)
        unused(node, bus)
        require(identify() == (dev, bus), 'Device changed. Aborting.')
        print('Starting vendor updater. Leave power and USB connected.', flush=True)
        saved = {sig: signal.signal(sig, signal.SIG_IGN)
                 for sig in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM)}
        try:
            (driver / 'unbind').write_text(port.name)
            try:
                require(identify() == (dev, bus), 'Device changed before update.')
                # The vendor uses "lsof" to find and terminate other clients.
                # No external commands are available in this private PATH.
                result = subprocess.run([str(work / TOOL), str(work / FW)], cwd=work,
                                        env={'PATH': tmp, 'LC_ALL': 'C'}, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT)
            finally:
                if port.exists() and not (port / 'driver').exists() and bus.exists():
                    try:
                        (driver / 'bind').write_text(port.name)
                    except OSError as error:
                        print(f'USB driver did not reattach automatically ({error}).', file=sys.stderr)
        finally:
            for sig, handler in saved.items():
                signal.signal(sig, handler)
    print(result.stdout.decode(errors='replace'))
    require(result.returncode == 0 and b'Run END --------------------------OK:' in result.stdout,
            'Update unconfirmed. Keep power connected. Do not retry blindly. Contact UGREEN.')
    print('Transfer reported complete. After the UPS settles, follow the power-cycle steps in the guide.')
    print('Run check again to confirm V1.2. Transfer success alone does not verify installation.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action')
    commands.add_parser('check', help='read firmware, power source and charge (default)')
    commands.add_parser('watch', help='print live readings without writing to the UPS')
    commands.add_parser('verify', help='verify files produced by prepare without accessing USB')
    prep = commands.add_parser('prepare', help='extract and verify files from two local UGREEN downloads')
    prep.add_argument('--package', type=Path, required=True, help='official US2000_V1.2.bin package')
    prep.add_argument('--ugos', type=Path, required=True, help='official DXP2800 1.17.0.0095 .img')
    commands.add_parser('flash', help='interactive, irreversible firmware write, see guide first')
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args)
    elif args.action == 'verify':
        verify_files()
        print('Verified both UGREEN files against pinned SHA-256 digests. No device accessed.')
    elif args.action == 'flash':
        update()
    else:
        check(args.action == 'watch')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError, ValueError, EOFError, zipfile.BadZipFile, lzma.LZMAError) as exc:
        sys.exit(f'Stopped: {exc}')
