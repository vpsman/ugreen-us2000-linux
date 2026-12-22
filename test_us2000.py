"""No USB access or execution of the vendor tool."""
from pathlib import Path
import hashlib
import io
import json
import lzma
import os
from types import SimpleNamespace
import zipfile
import tempfile
import unittest
from unittest.mock import patch
import us2000 as u


class Tests(unittest.TestCase):
    def test_missing_or_changed_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(u, "CACHE", Path(tmp)):
            with self.assertRaisesRegex(RuntimeError, "missing"):
                u.verify_files()
            (Path(tmp) / u.FW).write_bytes(bytes(53020))
            with self.assertRaisesRegex(RuntimeError, "mismatch"):
                u.verify_files()

    def test_offline_prepare(self):
        # Synthetic ZIP and compressed fragment exercise the same offsets.
        image, tool = b"A" * 53020, b"B" * 37328
        manifest = {"firmwares": [{"model": "US2000", "supplier": "tb",
                                    "version": "V1.2", "filename": u.FW}]}
        buf = io.BytesIO()
        prefix = "ups_firmware_20260828111637/"
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr(prefix + "ups.json", json.dumps(manifest))
            z.writestr(prefix + u.FW, image)
        archive = buf.getvalue().ljust(37202, b"\0")
        block = lzma.compress(bytes(874198) + tool)
        payloads = {u.FW: image, u.TOOL: tool, "block": block, "package": archive}
        hashes = {key: hashlib.sha256(value).hexdigest() for key, value in payloads.items()}
        with tempfile.TemporaryDirectory() as tmp:
            args = SimpleNamespace(ugos=Path(tmp) / "os", package=Path(tmp) / "package")
            args.package.write_bytes(archive)
            args.ugos.write_bytes(b"123" + block)
            with (patch.object(u, "START", 3), patch.object(u, "CACHE", Path(tmp) / "out"),
                  patch.dict(u.HASH, hashes), patch.object(u.os, "geteuid", return_value=1000),
                  patch("sys.stdout", new=io.StringIO())):
                u.prepare(args)
                self.assertEqual(u.verify_files(), {u.FW: image, u.TOOL: tool})
                args.ugos.write_bytes(b"wrong image")
                with self.assertRaisesRegex(RuntimeError, "block SHA-256 mismatch"):
                    u.prepare(args)

    def test_read_only(self):
        responses = {11: '0b 04 04 0c 02 1e 04 05 06 07 08',
                     1: '01 21 00 00', 6: '06 60 ff ff 00 00'}
        def ioctl(fd, op, b, mutate):
            self.assertEqual(op, 0xc0004807 | (len(b) << 16))
            b[:] = bytes.fromhex(responses[b[0]])
            return len(b)
        with patch.object(u.fcntl, 'ioctl', ioctl):
            self.assertEqual(u.status(73), (12, True, 96))
            responses[11] = '0b 04'
            with self.assertRaises(RuntimeError):
                u.status(73)

    def test_telemetry(self):
        frame = bytearray(64)
        frame[:6] = bytes.fromhex('71 01 01 02 03 00')
        frame[9:13] = bytes.fromhex('2e e0 01 f4')
        frame[15:17] = bytes.fromhex('2f 44')
        self.assertEqual(u.decode(frame), ((1,2,3,0), 12100, 12000, 500))
        self.assertIsNone(u.decode(frame[:32]))
        for subtype in [2,3]:
            frame[1] = subtype
            self.assertIsNone(u.decode(frame))

    def test_preflight(self):
        state = (11, True, 98)
        sample = ((1,1,3,0), 12000, 12000, 0)
        u.safe(state, sample)
        for bad in [(12, True, 99), (13, True, 99), (11, False, 90), (11, True, 49)]:
            with self.assertRaises(RuntimeError):
                u.safe(bad, sample)
        for bad in [((1,0,3,0), 12000, 12000, 0), ((1,1,3,0), 9800, 12000, 0),
                    ((1,1,3,0), 12000, 12000, 50)]:
            with self.assertRaises(RuntimeError):
                u.safe(state, bad)

    def test_usb_model_gate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(u, 'USB', Path(tmp)):
            dev = Path(tmp) / '1-2'
            dev.mkdir()
            for k, v in dict(idVendor='2b89', idProduct='ffff', product='US2000',
                             serial='DC200', busnum='1', devnum='7').items():
                (dev / k).write_text(v + '\n')
            interface = dev / '1-2:1.0'
            (interface / '0003:2B89:FFFF.0011/hidraw/hidraw3').mkdir(parents=True)
            (interface / 'bInterfaceNumber').write_text('00')
            (interface / 'bInterfaceClass').write_text('03')
            self.assertEqual(u.identify(), (dev, Path('/dev/bus/usb/001/007')))
            self.assertEqual(u.hid_node(u.interface(dev)), Path('/dev/hidraw3'))
            (dev / 'serial').write_text('DC600')
            with self.assertRaises(RuntimeError):
                u.identify()
            (dev / 'product').write_text('US3000')
            with self.assertRaises(RuntimeError):
                u.identify()
            (Path(tmp) / '1-3').symlink_to(dev)
            with self.assertRaisesRegex(RuntimeError, 'Found 2'):
                u.identify()

    def test_busy(self):
        # Search /proc for real, but keep only this process. CI may deny access to others.
        pid, glob = os.getpid(), Path.glob

        def own(path, pattern):
            return [fd for fd in glob(path, pattern) if fd.parts[2] == str(pid)]

        with tempfile.NamedTemporaryFile() as opened, patch.object(Path, 'glob', own):
            u.unused(Path(opened.name + '.other'))
            with self.assertRaisesRegex(RuntimeError, f'in use by PID {pid}'):
                u.unused(Path(opened.name))


if __name__ == '__main__':
    unittest.main()
