"""Controller-initiated Carrier 16 DNC transfers over a serial port."""
import argparse
import os
import re
import tempfile
import time
from pathlib import Path



def frame(body):
    value = (-sum(body)) & 127
    checksum = value + (64 if value <= 32 else 0) - 1
    return body + bytes([checksum, 13])


def records(path):
    raw = path.read_bytes()
    if re.search(rb"[^ -~\r\n]", raw):
        raise ValueError("C1M must contain printable ASCII and line endings.")
    lines = [line for line in raw.splitlines() if line]
    if not lines or any(len(line) > 1000 for line in lines):
        raise ValueError("Empty program or oversized line.")
    return lines


def receive_frame(port, deadline):
    buf = bytearray()
    while time.monotonic() < deadline:
        b = port.read(1)
        if b == b'\r':
            if buf.startswith(b'AB'):
                return bytes(buf)
            buf.clear()
        elif b:
            buf.extend(b)
            if len(buf) > 2048:
                raise ValueError("Oversized controller frame")
            if len(buf) <= 2 and not b'AB'.startswith(buf):
                buf[:] = b'A' if b == b'A' else b''
    raise TimeoutError("Controller response timed out. Transfer incomplete.")


def folder_programs(directory):
    """Map controller names to safe, unambiguous files in the selected folder."""
    programs = {}
    for path in directory.iterdir():
        if path.suffix.upper() != ".C1M" or path.is_symlink() or not path.is_file():
            continue
        if not re.fullmatch(r"[A-Za-z0-9 _-]+", path.stem):
            continue
        name = path.stem.upper().encode("ascii")
        # A controller request is case-insensitive, even on a case-sensitive PC.
        programs[name] = path if name not in programs else None
    available = {name: path for name, path in programs.items() if path is not None}
    if not available:
        raise ValueError("Folder contains no unambiguous C1M program names.")
    return available


def exchange(port, path, mode, timeout=30):
    programs = None
    if mode == "serve-folder":
        programs = folder_programs(path)
        mode = "send"
        names = set()
        lines = []
    else:
        if path.suffix.upper() != ".C1M":
            raise ValueError("Select a .C1M file.")
        lines = records(path) if mode == "send" else []
        if mode == "receive" and path.exists():
            raise FileExistsError(path)
        names = {name.upper().encode("ascii") for name in (path.name, path.stem)}
    active = False
    index = 0
    errors = 0
    last = b'DA'
    temp = None
    temp_path = None

    def reply(body):
        packet = frame(b'AA' + body)
        if port.write(packet) != len(packet):
            raise IOError("Incomplete serial write.")
        port.flush()

    try:
        while True:
            raw = receive_frame(port, time.monotonic() + timeout)
            cmd = raw[2:4]
            # Original parser recognises AK/NK before evaluating a checksum.
            if cmd in (b'AK', b'NK') and raw in (b'AB'+cmd, frame(b'AB'+cmd)[:-1]):
                payload = b''
            elif len(raw) >= 5 and frame(raw[:-1])[:-1] == raw:
                payload = raw[4:-1]
            else:
                reply(b'NK')
                errors += 1
                if errors > 5:
                    raise ValueError("Repeated invalid checksums.")
                continue

            if not active and cmd == b'TS' and not payload:
                reply(b'TS')
            elif not active and cmd in (b'SE', b'ST'):
                request = payload.upper()
                source = programs.get(request.removesuffix(b".C1M")) if programs is not None else None
                if cmd != (b'SE' if mode == 'send' else b'ST') or (source is None and request not in names):
                    reply(b'AK01' if cmd == b'SE' else b'AK03')
                    continue
                if source is not None:
                    try:
                        if source.is_symlink():
                            raise ValueError("The requested file is now a symbolic link.")
                        lines = records(source)
                    except (OSError, ValueError) as exc:
                        reply(b'AK01')
                        print(f"Cannot serve {source.name}: {exc}", flush=True)
                        continue
                    print(f"Serving {source.name}", flush=True)
                if mode == 'receive':
                    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
                    temp_path = Path(temp.name)
                active = True
                reply(b'AK')
                if mode == 'send':
                    time.sleep(0.010)
                    reply(last)
            elif active and mode == 'send' and cmd == b'AK' and not payload:
                errors = 0
                if index == len(lines):
                    reply(b'EF')
                    return index
                last = b'DA' + lines[index]
                reply(last)
                index += 1
            elif active and mode == 'send' and cmd == b'NK' and not payload:
                errors += 1
                if errors > 5:
                    raise ValueError("Controller repeatedly rejected the same frame.")
                reply(last)
            elif active and mode == 'receive' and cmd == b'DA':
                if re.search(rb'[^ -~]', payload):
                    raise ValueError("Non-ASCII data in program.")
                temp.write(payload + b'\r\n')
                index += 1
                reply(b'AK')
                errors = 0
            elif active and mode == 'receive' and cmd == b'EF' and not payload:
                temp.close()
                os.link(temp_path, path)
                reply(b'AK')
                return index
            elif active:
                raise ValueError(f"Unexpected controller message {cmd!r}; transfer stopped.")
    finally:
        if temp:
            temp.close()
            temp_path.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('mode', choices=['send', 'serve-folder', 'receive'])
    p.add_argument('path', type=Path)
    p.add_argument('--port', default='COM1')
    p.add_argument('--baud', type=int, default=4800)
    p.add_argument('--parity', choices=['N','E','O'], default='N')
    p.add_argument('--data-bits', type=int, choices=[7, 8], default=8)
    p.add_argument('--stop-bits', type=int, choices=[1, 2], default=1)
    p.add_argument('--timeout', type=float, default=60)
    args = p.parse_args()
    try:
        import serial
    except ImportError:
        p.exit(1, "Install pyserial in the external Python environment (py -3 -m pip install pyserial==3.5).\n")
    try:
        with serial.Serial(args.port, args.baud, bytesize=args.data_bits, parity=args.parity,
                           stopbits=args.stop_bits, timeout=.1, write_timeout=5) as port:
            if args.mode == "serve-folder":
                print(f"{port.port} open. Request one C1M program by name from {args.path}.", flush=True)
            else:
                action = "send" if args.mode == "receive" else "request"
                print(f"{port.port} open. Use the controller to {action} {args.path.stem}.", flush=True)
            count = exchange(port, args.path, args.mode, args.timeout)
            print(f"{count} data records. End-of-file exchanged." if args.mode == 'receive'
                  else f"{count} data records acknowledged. End-of-file sent; check the controller directory.")
    except (OSError, ValueError) as exc:
        p.exit(1, f"Error: {exc}\n")


if __name__ == '__main__':
    main()
