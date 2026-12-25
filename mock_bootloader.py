#!/usr/bin/env python3
"""
In-memory mock bootloaders for end-to-end flash testing without hardware.

The real flashers (:mod:`flash_firmware` for the KDH protocol, :mod:`flash_btf`
for the .BTF / BOOTLOADER_V3 protocol) open a ``serial.Serial`` port and drive a
full handshake → announce → stream → finalize sequence over the wire. Until now
the test suite only exercised packet *framing* in isolation; the actual
send/receive state machine — chunk counting, sequence numbers, retry-on-error,
ordering enforcement — was only ever validated against a physical radio.

This module provides a fake serial endpoint that speaks each protocol back to
the flasher, so the whole sequence can be driven in a unit test:

    engine = KDHBootloader()
    with patch_serial(flash_firmware, engine=engine):
        flash_firmware.flash_to_port("/dev/mock", firmware)
    assert engine.finished
    assert engine.reassembled_firmware() == expected_padded_bytes

The engines are deliberately strict state machines: they answer 0xE5
("command error") when the flasher sends a command out of order, so a flasher
regression that streamed data before announcing the chunk count would be caught
here rather than on someone's radio. They also support fault injection
(``chunk_nak_once``, ``chunk_fatal``, ``bad_handshake``, ``model_mismatch``) so
the retryable/fatal error branches can be exercised deterministically.

Nothing here imports :mod:`serial` — the fake module shim supplies the handful
of attributes the flashers touch (``Serial``, ``PARITY_NONE``, ``STOPBITS_ONE``,
``SerialException``), so these tests run on any machine, in CI, with no pyserial
and no hardware.
"""

import contextlib

import flash_firmware as _kdh
import flash_btf as _btf

crc16_ccitt = _kdh.crc16_ccitt

ACK = 0x06


# --------------------------------------------------------------------------- #
# Fake serial transport
# --------------------------------------------------------------------------- #
class MockSerial:
    """A minimal drop-in for ``serial.Serial`` backed by a bootloader engine.

    Bytes written by the flasher are fed to ``engine`` as soon as a complete
    packet is buffered; the engine's framed response is queued for the flasher
    to read back. Everything is synchronous — by the time ``write()`` returns,
    the response is already sitting in the read buffer — so no threads or real
    timing are involved.
    """

    def __init__(self, engine, port=None, **kwargs):
        self.engine = engine
        self.port = port
        self._rx = bytearray()   # bytes waiting for the flasher to read()
        self._tx = bytearray()   # partial inbound packet from the flasher
        self.is_open = True
        # Modem-control lines the flashers set; stored so assignment works.
        self.dtr = False
        self.rts = False
        self.name = port
        # Config + readable modem-status lines the diagnostics probe inspects.
        # Stored/defaulted so a diagnostic_probe reads them like real pyserial
        # (baudrate echoes the constructor kwarg; cts/dsr/cd/ri default low).
        self.baudrate = kwargs.get("baudrate")
        self.cts = False
        self.dsr = False
        self.cd = False
        self.ri = False

    # -- context manager -------------------------------------------------- #
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        self.is_open = False

    # -- buffer management ------------------------------------------------ #
    @property
    def in_waiting(self):
        return len(self._rx)

    def reset_input_buffer(self):
        self._rx.clear()

    def reset_output_buffer(self):
        self._tx.clear()

    def flush(self):
        pass

    # -- I/O -------------------------------------------------------------- #
    def write(self, data):
        self._tx.extend(data)
        self._pump()
        return len(data)

    def read(self, n=1):
        out = bytes(self._rx[:n])
        del self._rx[:n]
        return out

    def _pump(self):
        """Extract whole packets from the tx buffer and queue engine replies."""
        while self._tx:
            kind, size = self.engine.try_extract(self._tx)
            if kind is None:
                break                       # need more bytes
            if kind == "drop":
                del self._tx[:size]         # resync past a stray byte
                continue
            packet = bytes(self._tx[:size])
            del self._tx[:size]
            resp = self.engine.handle(packet)
            if resp:
                self._rx.extend(resp)


class _FakeSerialModule:
    """Stand-in for the ``serial`` module the flashers import.

    A ``registry`` maps port name → engine (for batch/multi-port flows); a bare
    ``engine`` is used for any port not in the registry.
    """

    PARITY_NONE = "N"
    STOPBITS_ONE = 1
    EIGHTBITS = 8

    class SerialException(Exception):
        pass

    def __init__(self, engine=None, registry=None):
        self.engine = engine
        self.registry = dict(registry or {})
        self.opened = []               # (port, MockSerial) for assertions

    def Serial(self, port=None, **kwargs):
        eng = self.registry.get(port, self.engine)
        if eng is None:
            raise self.SerialException(f"no mock bootloader registered for {port!r}")
        ser = MockSerial(eng, port=port, **kwargs)
        self.opened.append((port, ser))
        return ser


@contextlib.contextmanager
def patch_serial(*modules, engine=None, registry=None):
    """Temporarily point ``module.serial`` at a fake backed by mock engines.

    Usage::

        with patch_serial(flash_firmware, engine=my_engine):
            flash_firmware.flash_to_port(...)

    Restores the original ``serial`` attribute (often ``None`` in a
    pyserial-free environment) on exit.
    """
    fake = _FakeSerialModule(engine=engine, registry=registry)
    saved = [(m, getattr(m, "serial", None)) for m in modules]
    try:
        for m in modules:
            m.serial = fake
        yield fake
    finally:
        for m, old in saved:
            m.serial = old


# --------------------------------------------------------------------------- #
# KDH bootloader (flash_firmware protocol)
# --------------------------------------------------------------------------- #
class KDHBootloader:
    """Simulates a radio in KDH bootloader mode.

    State machine: idle → handshaked → counted → done. Each response is a real
    framed packet whose ``args`` byte is ACK (0x06) on success or an error code
    (0xE1..0xE5) on failure, matching what ``flash_firmware.send_command``
    inspects.

    Fault injection:
      * ``bad_handshake``     — answer 0xE1 to CMD_HANDSHAKE.
      * ``chunk_nak_once``    — iterable of seq numbers that NAK (0xE2,
                                retryable) on their first attempt then ACK.
      * ``chunk_fatal``       — ``(seq, code)`` returning a fatal error (0xE4)
                                for that chunk on every attempt.
      * ``corrupt_reply_once`` — seq numbers whose first reply has a bad CRC
                                (the chunk IS written; the flasher must abort).
      * ``corrupt_all_replies`` — every reply has a bad CRC.
      * ``corrupt_handshake_once`` — the first handshake reply has a bad CRC.

    A resend of the chunk just written (same seq, back to back) rewrites it
    instead of appending: the model assumes the radio writes by sequence
    number. That assumption is unverified on hardware.
    """

    HEADER = 0xAA
    TRAILER = 0xEF

    def __init__(self, *, bad_handshake=False, chunk_nak_once=None,
                 chunk_fatal=None, corrupt_reply_once=None,
                 corrupt_all_replies=False, corrupt_handshake_once=False):
        self.corrupt_handshake_once = corrupt_handshake_once
        self.corrupt_reply_once = set(corrupt_reply_once or ())
        self.corrupt_all_replies = corrupt_all_replies
        self._corrupted = set()
        self._last_seq = None
        self.bad_handshake = bad_handshake
        self.chunk_nak_once = set(chunk_nak_once or ())
        self.chunk_fatal = chunk_fatal
        self.state = "idle"
        self.expected_chunks = None
        self.received_chunks = []      # payloads ACK'd, in order
        self.transcript = []           # (cmd, seed, data_len) per received pkt
        self.finished = False
        self._naked = set()

    # -- framing ---------------------------------------------------------- #
    def try_extract(self, buf):
        if not buf:
            return None, 0
        if buf[0] != self.HEADER:
            return "drop", 1
        if len(buf) < 5:
            return None, 0
        data_len = (buf[3] << 8) | buf[4]
        total = data_len + 8           # 0xAA + 4 hdr + data + crc(2) + trailer
        if len(buf) < total:
            return None, 0
        return "packet", total

    def _resp(self, cmd, status):
        # args byte carries ACK or the error code; flash_firmware reads buf[2].
        return _kdh.build_packet(cmd, status)

    def handle(self, packet):
        resp = self._handle(packet)
        cmd, seed = packet[1], packet[2]
        corrupt = self.corrupt_all_replies or (
            cmd == _kdh.CMD_UPDATE and seed in self.corrupt_reply_once
            and seed not in self._corrupted) or (
            cmd == _kdh.CMD_HANDSHAKE and self.corrupt_handshake_once
            and "hs" not in self._corrupted)
        if corrupt and cmd == _kdh.CMD_HANDSHAKE:
            self._corrupted.add("hs")
        if corrupt and resp:
            if cmd == _kdh.CMD_UPDATE:
                self._corrupted.add(seed)
            resp = bytearray(resp)
            resp[-2] ^= 0xFF                   # break the CRC low byte
            resp = bytes(resp)
        return resp

    def _handle(self, packet):
        cmd = packet[1]
        seed = packet[2]
        data_len = (packet[3] << 8) | packet[4]
        data = packet[5:5 + data_len]
        self.transcript.append((cmd, seed, data_len))

        # Integrity check — a corrupt frame is a retryable verification error.
        crc_recv = (packet[5 + data_len] << 8) | packet[6 + data_len]
        crc_calc = crc16_ccitt(packet[1:5 + data_len])
        if packet[-1] != self.TRAILER or crc_recv != crc_calc:
            return self._resp(cmd, 0xE2)

        if cmd == _kdh.CMD_HANDSHAKE:
            if self.bad_handshake or data != b"BOOTLOADER":
                return self._resp(cmd, 0xE1)
            self.state = "handshaked"
            return self._resp(cmd, ACK)

        if cmd == _kdh.CMD_UPDATE_DATA_PACKAGES:
            if self.state not in ("handshaked", "counted"):
                return self._resp(cmd, 0xE5)
            self.expected_chunks = data[0] if data else 0
            self.received_chunks = []
            self.state = "counted"
            return self._resp(cmd, ACK)

        if cmd == _kdh.CMD_UPDATE:
            if self.state != "counted":
                return self._resp(cmd, 0xE5)
            seq = seed
            if self.chunk_fatal and seq == self.chunk_fatal[0]:
                return self._resp(cmd, self.chunk_fatal[1])
            if seq in self.chunk_nak_once and seq not in self._naked:
                self._naked.add(seq)
                return self._resp(cmd, 0xE2)   # retryable; chunk not stored
            if seq == self._last_seq and self.received_chunks:
                self.received_chunks[-1] = data    # resend: rewrite same seq
            else:
                self.received_chunks.append(data)
            self._last_seq = seq
            return self._resp(cmd, ACK)

        if cmd == _kdh.CMD_UPDATE_END:
            if self.state != "counted":
                return self._resp(cmd, 0xE5)
            self.state = "done"
            self.finished = True
            return self._resp(cmd, ACK)

        return self._resp(cmd, 0xE5)           # unknown command

    # -- assertions helpers ---------------------------------------------- #
    def reassembled_firmware(self):
        return b"".join(self.received_chunks)

    def commands_seen(self):
        return [t[0] for t in self.transcript]


# --------------------------------------------------------------------------- #
# BTF bootloader (flash_btf / BOOTLOADER_V3 protocol)
# --------------------------------------------------------------------------- #
class BTFBootloader:
    """Simulates a radio in .BTF (AT32F403A) bootloader mode.

    State machine: idle → probed → versioned → modeled → counted → done.
    Responses are the fixed 9-byte form
    ``[0xAA][cmd][0x00][result][0x00][0x00][crcH][crcL][0x55]`` that
    ``flash_btf.parse_response`` decodes (result at index 3).

    Fault injection:
      * ``model_mismatch`` — answer 0xE6 to CMD_MODEL.
      * ``chunk_nak_once`` — seqs that NAK (0xE2, retryable) once then ACK.
      * ``chunk_fatal``    — ``(seq, code)`` fatal error for that chunk.
      * ``end_status``     — override the CMD_END result (default ACK).
    """

    HEADER = 0xAA
    TRAILER = 0x55

    def __init__(self, *, model_mismatch=False, chunk_nak_once=None,
                 chunk_fatal=None, end_status=ACK, silent_at=None):
        # silent_at: (cmd, seq-or-None) — from that command on, never reply
        # (radio dropped out of bootloader mode / cable pulled).
        self.silent_at = silent_at
        self._silent = False
        self.model_mismatch = model_mismatch
        self.chunk_nak_once = set(chunk_nak_once or ())
        self.chunk_fatal = chunk_fatal
        self.end_status = end_status
        self.state = "idle"
        self.expected_chunks = None
        self.received_chunks = []
        self.transcript = []           # (cmd, args, data_len)
        self.model_sig = None
        self.finished = False
        self._naked = set()

    def try_extract(self, buf):
        if not buf:
            return None, 0
        if buf[0] != self.HEADER:
            return "drop", 1
        if len(buf) < 6:
            return None, 0
        data_len = (buf[4] << 8) | buf[5]
        total = data_len + 9           # 0xAA + 5 hdr + data + crc(2) + trailer
        if len(buf) < total:
            return None, 0
        return "packet", total

    def _resp(self, cmd, result):
        payload = bytes([cmd, 0x00, result, 0x00, 0x00])
        crc = crc16_ccitt(payload)
        return bytes([self.HEADER]) + payload + bytes([(crc >> 8) & 0xFF,
                                                       crc & 0xFF]) + bytes([self.TRAILER])

    def handle(self, packet):
        cmd = packet[1]
        args = (packet[2] << 8) | packet[3]
        data_len = (packet[4] << 8) | packet[5]
        data = packet[6:6 + data_len]
        self.transcript.append((cmd, args, data_len))

        crc_recv = (packet[6 + data_len] << 8) | packet[7 + data_len]
        crc_calc = crc16_ccitt(packet[1:6 + data_len])
        if packet[-1] != self.TRAILER or crc_recv != crc_calc:
            return self._resp(cmd, 0xE2)

        if self.silent_at and cmd == self.silent_at[0] and (
                self.silent_at[1] is None or args == self.silent_at[1]):
            self._silent = True
        if self._silent:
            return b""

        if cmd == _btf.CMD_PROBE:
            self.state = "probed"
            return self._resp(cmd, ACK)

        if cmd == _btf.CMD_VERSION:
            if data != _btf.VERSION_STRING:
                return self._resp(cmd, 0xE5)
            self.state = "versioned"
            return self._resp(cmd, ACK)

        if cmd == _btf.CMD_MODEL:
            if self.state not in ("versioned", "probed"):
                return self._resp(cmd, 0xE5)
            if self.model_mismatch:
                return self._resp(cmd, 0xE6)
            self.model_sig = data
            self.state = "modeled"
            return self._resp(cmd, ACK)

        if cmd == _btf.CMD_PKG_COUNT:
            if self.state != "modeled":
                return self._resp(cmd, 0xE5)
            self.expected_chunks = ((data[0] << 8) | data[1]) + 1 if len(data) >= 2 else 0
            self.received_chunks = []
            self.state = "counted"
            return self._resp(cmd, ACK)

        if cmd == _btf.CMD_DATA:
            if self.state != "counted":
                return self._resp(cmd, 0xE5)
            seq = args
            if self.chunk_fatal and seq == self.chunk_fatal[0]:
                return self._resp(cmd, self.chunk_fatal[1])
            if seq in self.chunk_nak_once and seq not in self._naked:
                self._naked.add(seq)
                return self._resp(cmd, 0xE2)
            self.received_chunks.append(data)
            return self._resp(cmd, ACK)

        if cmd == _btf.CMD_END:
            self.state = "done"
            self.finished = True
            return self._resp(cmd, self.end_status)

        return self._resp(cmd, 0xE5)

    def reassembled_firmware(self):
        return b"".join(self.received_chunks)

    def commands_seen(self):
        return [t[0] for t in self.transcript]


# --------------------------------------------------------------------------- #
# Fake clone-mode (normal mode) radio, for version-read tests
# --------------------------------------------------------------------------- #
class FakeCloneRadio:
    """Serial-like fake of a radio in normal ("clone") mode.

    Unlike the bootloader engines above this is *not* a state machine for
    flashing: it only answers the read-only subset (ident magic, handshake
    probes, read-block, ACK) and is deliberately paranoid. It carries its own
    allow-list, written out per family here and not derived from radios.json
    or radio_version.py, so an enforcement bug in the code under test cannot
    hide. Any byte string outside the list is recorded in ``violations`` (and
    raises AssertionError so a direct call fails loudly). ``assert_clean()``
    additionally requires that the exit byte arrived last.
    """

    ACK = b"\x06"

    def __init__(self, *, magic, handshake, exit_byte=b"E", memory=None,
                 block_size=0x40, read_cmd=b"S", reply_hdr=b"X",
                 silent=False, truncate_reply=None):
        self.magic = magic
        self.handshake = dict(handshake)   # send bytes -> reply bytes
        self.exit_byte = exit_byte
        self.memory = dict(memory or {})   # addr -> bytes (block_size long)
        self.block_size = block_size
        self.read_cmd = read_cmd
        self.reply_hdr = reply_hdr
        self.silent = silent
        self.truncate_reply = truncate_reply
        self.rx = bytearray()
        self.writes = []
        self.violations = []
        self.timeout = None
        self.closed = False
        self.in_program_mode = False
        allowed = {magic, exit_byte, self.ACK, *self.handshake}
        for addr in self.memory:
            allowed.add(self._frame(addr))
        self.allowed = frozenset(allowed)

    # ---- family factories -------------------------------------------------
    @classmethod
    def uv17pro(cls, magic=b"PROGRAMBF5RTECHU", version=b"V0.53",
                block_addr=0x1EC0, dummy_addr=0x1E80, **kw):
        block = bytearray(0x40)
        block[48:48 + len(version)] = version
        return cls(magic=magic,
                   handshake={b"\x46": b"\x01" * 16, b"\x4d": b"\x02" * 15},
                   memory={dummy_addr: bytes(0x40), block_addr: bytes(block)},
                   **kw)

    @classmethod
    def jc8810(cls, magic=b"PROGRAMJC81U", fingerprint=bytes.fromhex(
            "000000 3A 00 20 E8 04".replace(" ", "")), **kw):
        return cls(magic=magic, handshake={b"F": fingerprint}, **kw)

    # ---- helpers ------------------------------------------------------------
    def _frame(self, addr):
        import struct
        return struct.pack(">cHB", self.read_cmd, addr, self.block_size)

    def _queue(self, data):
        if self.truncate_reply is not None:
            data = data[:self.truncate_reply]
        self.rx += data

    # ---- serial-like API ----------------------------------------------------
    def reset_input_buffer(self):
        self.rx.clear()

    def close(self):
        self.closed = True

    def write(self, data):
        import struct
        data = bytes(data)
        self.writes.append(data)
        if data not in self.allowed:
            self.violations.append(data)
            raise AssertionError("non-allow-listed bytes written: " + data.hex())
        if data == self.exit_byte:
            self.in_program_mode = False
            return len(data)
        if self.silent:
            return len(data)
        if data == self.magic:
            self.in_program_mode = True
            self._queue(self.ACK)
        elif data in self.handshake and self.in_program_mode:
            self._queue(self.handshake[data])
        elif data == self.ACK and self.in_program_mode:
            self._queue(self.ACK)
        elif len(data) == 4 and data[:1] == self.read_cmd and self.in_program_mode:
            addr = struct.unpack(">H", data[1:3])[0]
            self._queue(self.reply_hdr + data[1:4] + self.memory[addr])
        return len(data)

    def read(self, n=1):
        out = bytes(self.rx[:n])
        del self.rx[:n]
        return out

    # ---- assertions ---------------------------------------------------------
    def assert_clean(self):
        """Fail unless only allow-listed bytes were seen and exit came last."""
        if self.violations:
            raise AssertionError("violations: %r" % self.violations)
        if not self.writes or self.writes[-1] != self.exit_byte:
            raise AssertionError("exit byte missing or not last: %r" % self.writes)
        if self.in_program_mode:
            raise AssertionError("radio left in program mode")
