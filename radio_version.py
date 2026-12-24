"""
Installed-firmware-version detection and the flash/rollback comparison policy.

No wx import: everything here is testable without a display or a radio.

SAFETY CONTRACT (this tool can brick radios)
--------------------------------------------
Talking to a radio in normal ("clone") mode is strictly read-only.

* Every byte string written to the port must be in an exact allow-list built
  from the radio's ``clone`` entry in radios.json: the ident magic, the
  handshake probe bytes, the read-block frames for the two specific addresses,
  the ACK byte, and the exit byte. ``GuardedPort.write`` raises
  ``ReadOnlyViolation`` for anything else *before* the data reaches the port.
* The exit byte is sent in a ``finally`` on every path (success, timeout,
  garbage, exception) and the port is closed afterwards.
* At most ``MAX_ATTEMPTS`` ident attempts and ``TIME_BUDGET`` seconds in total.
* The radio is never put into bootloader mode here, and DTR/RTS are not
  toggled.
* Every clone method ships with ``version_read_verified: false`` in
  radios.json. ``read_installed_version`` refuses to open the port for an
  unverified method unless the caller passes ``experimental=True`` (the
  explicit "Read version (experimental)" control). The default flash path
  therefore never sends clone-mode bytes.

Unknown values are never guessed: an unmapped fingerprint, an unparseable
field or a missing reply all yield ``None``.
"""

import re
import struct
import time
from dataclasses import dataclass

import firmware_version as fv

# Sources and confidence labels of an InstalledVersion.
SOURCE_RADIO = "radio"
SOURCE_USER = "user"
SOURCE_LAST_FLASHED = "last_flashed"

CONF_READ = "read"          # field read from the radio
CONF_TABLE = "table"        # fingerprint mapped through a table
CONF_ENTERED = "entered"    # typed by the user
CONF_RECORDED = "recorded"  # this app flashed it

# Limits for any clone-mode query.
MAX_ATTEMPTS = 3
TIME_BUDGET = 3.0   # seconds, whole query including the exit byte

ACK = b"\x06"
DEFAULT_EXIT = b"E"

METHODS = ("clone_ident", "clone_block")

# Policy outcomes (see decide()).
PROCEED = "proceed"            # selected is newer: normal flash
SAME = "same"                  # equal: block by default, "Flash anyway"
OLDER = "older"                # downgrade: rollback confirmation
INCOMPARABLE = "incomparable"  # different numbering schemes: no claim
UNKNOWN = "unknown"            # nothing known about the installed version


class ReadOnlyViolation(ValueError):
    """Raised when code tries to write a byte string outside the allow-list."""


@dataclass(frozen=True)
class InstalledVersion:
    """What we believe is installed on a radio, and how we know."""
    version: str
    source: str            # SOURCE_RADIO / SOURCE_USER / SOURCE_LAST_FLASHED
    confidence: str        # CONF_*
    raw: str = ""          # hex of what was read, for logs and bug reports
    unconfirmed: bool = False  # True for results of unverified methods


# ---------------------------------------------------------------------------
# Spec parsing (radios.json "clone" object)
# ---------------------------------------------------------------------------

def _hex_bytes(value):
    return bytes.fromhex(value.replace(" ", ""))


def _int(value):
    return int(value, 0) if isinstance(value, str) else int(value)


class CloneSpec:
    """Validated clone-mode parameters for one radio."""

    def __init__(self, method, magic, baud, handshake, exit_byte,
                 block=None, fingerprints=None):
        self.method = method
        self.magic = magic
        self.baud = baud
        self.handshake = handshake          # list of (send_bytes, reply_len)
        self.exit_byte = exit_byte
        self.block = block                  # dict or None
        self.fingerprints = fingerprints or {}

    @classmethod
    def from_radio(cls, radio):
        """Build a spec from a radios.json entry, or None if absent/malformed."""
        try:
            method = radio.get("version_read", "none")
            if method not in METHODS:
                return None
            c = radio["clone"]
            magic = c["magic"].encode("ascii")
            baud = int(c["baud"])
            handshake = [(_hex_bytes(h["send"]), int(h["reply_len"]))
                         for h in c.get("handshake", [])]
            exit_byte = _hex_bytes(c["exit"]) if c.get("exit") else DEFAULT_EXIT
            if not magic or baud <= 0 or len(exit_byte) != 1:
                return None
            block = None
            fps = {}
            if method == "clone_block":
                b = c["block"]
                block = {
                    "read_cmd": _hex_bytes(b["read_cmd"]),
                    "reply_hdr": _hex_bytes(b["reply_hdr"]),
                    "size": _int(b["size"]),
                    "addr": _int(b["addr"]),
                    "dummy_addr": (_int(b["dummy_addr"])
                                   if b.get("dummy_addr") else None),
                    "offset": _int(b["offset"]),
                    "length": _int(b["length"]),
                }
                if (len(block["read_cmd"]) != 1 or len(block["reply_hdr"]) != 1
                        or not 0 < block["size"] <= 255
                        or block["offset"] < 0 or block["length"] <= 0
                        or block["offset"] + block["length"] > block["size"]):
                    return None
                if not handshake:
                    return None
            else:
                fps = {k.replace(" ", "").upper(): str(v)
                       for k, v in c["fingerprints"].items()}
                if not handshake:
                    return None
            return cls(method, magic, baud, handshake, exit_byte, block, fps)
        except (KeyError, ValueError, TypeError, AttributeError):
            return None

    def block_frame(self, addr):
        b = self.block
        return struct.pack(">cHB", b["read_cmd"], addr, b["size"])

    def allowed_writes(self):
        """Exact byte strings this spec may ever write. Nothing else."""
        allowed = {self.magic, self.exit_byte}
        allowed.update(send for send, _ in self.handshake)
        if self.block:
            allowed.add(self.block_frame(self.block["addr"]))
            if self.block["dummy_addr"] is not None:
                allowed.add(self.block_frame(self.block["dummy_addr"]))
            allowed.add(ACK)
        return frozenset(allowed)


class GuardedPort:
    """Wraps a serial-like object so only allow-listed writes get through."""

    def __init__(self, io, allowed):
        self._io = io
        self._allowed = frozenset(allowed)
        self.sent = []

    def write(self, data):
        data = bytes(data)
        if data not in self._allowed:
            raise ReadOnlyViolation(
                "refusing to write non-allow-listed bytes: " + data.hex())
        self.sent.append(data)
        return self._io.write(data)

    def read(self, n):
        return self._io.read(n)

    def set_timeout(self, seconds):
        try:
            self._io.timeout = seconds
        except Exception:
            pass

    def reset_input_buffer(self):
        fn = getattr(self._io, "reset_input_buffer", None)
        if fn:
            fn()


# ---------------------------------------------------------------------------
# Querying
# ---------------------------------------------------------------------------

_VERSION_FIELD_RE = re.compile(r'[Vv]?(\d+\.\d+(?:\.\d+)?[A-Za-z]?)')


def _parse_version_field(data):
    """Extract a version from a raw block field; None if it is not clearly one."""
    text = bytes(data).replace(b"\x00", b" ").decode("ascii", "ignore").strip()
    if not text or not all(32 <= ord(ch) < 127 for ch in text):
        return None
    m = _VERSION_FIELD_RE.search(text)
    if not m:
        return None
    return m.group(1) if fv._part_count(m.group(1)) else None


class _Query:
    def __init__(self, spec, port, clock, sleep, log):
        self.spec = spec
        self.port = port
        self.clock = clock
        self.sleep = sleep
        self.log = log or (lambda msg: None)
        self.deadline = clock() + TIME_BUDGET

    def expired(self):
        return self.clock() >= self.deadline

    def read(self, n):
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            return b""
        self.port.set_timeout(max(0.05, min(1.0, remaining)))
        return self.port.read(n) or b""

    def enter(self):
        """Magic -> ACK, up to MAX_ATTEMPTS times within the time budget."""
        for attempt in range(MAX_ATTEMPTS):
            if self.expired():
                break
            self.port.reset_input_buffer()
            self.port.write(self.spec.magic)
            if self.read(1) == ACK:
                return True
            self.sleep(0.05)
        return False

    def handshake(self):
        last = b""
        for send, n in self.spec.handshake:
            if self.expired():
                return None
            self.port.write(send)
            last = self.read(n)
            if len(last) != n:
                return None
        return last

    def read_block(self, addr):
        b = self.spec.block
        if self.expired():
            return None
        self.port.write(self.spec.block_frame(addr))
        resp = self.read(4 + b["size"])
        hdr = b["reply_hdr"] + struct.pack(">HB", addr, b["size"])
        if len(resp) != 4 + b["size"] or resp[:4] != hdr:
            return None
        self.port.write(ACK)
        self.read(1)  # radio's ACK; content not needed
        return resp[4:]


def _open_serial(port, baud):
    import serial
    try:
        return serial.Serial(port, baud, timeout=1.0, write_timeout=1.0,
                             rtscts=False, dsrdtr=False, xonxoff=False)
    except serial.SerialException as e:
        if "ermission" in str(e):
            raise PermissionError(str(e))
        raise


def read_installed_version(radio, port, io=None, log=None, experimental=False,
                           clock=time.monotonic, sleep=time.sleep):
    """Read the installed firmware version from a radio in normal mode.

    Returns an InstalledVersion or None (unknown). Never raises on timeout or
    a bad reply; raises PermissionError (same contract as probe_port) and
    ReadOnlyViolation (a programming error, never expected in production).

    Without ``experimental=True`` only radios whose radios.json entry has
    ``version_read_verified: true`` are queried; otherwise this returns None
    without touching the port.
    """
    log = log or (lambda msg: None)
    spec = CloneSpec.from_radio(radio)
    if spec is None:
        return None
    verified = bool(radio.get("version_read_verified", False))
    if not verified and not experimental:
        return None

    opened_here = io is None
    if io is None:
        try:
            io = _open_serial(port, spec.baud)
        except PermissionError:
            raise
        except Exception as e:
            log(f"version read: cannot open {port}: {e}")
            return None

    guard = GuardedPort(io, spec.allowed_writes())
    q = _Query(spec, guard, clock, sleep, log)
    result = None
    try:
        if not q.enter():
            log("version read: radio did not answer the ident")
        else:
            reply = q.handshake()
            if reply is None:
                log("version read: incomplete handshake reply")
            elif spec.method == "clone_ident":
                result = _from_fingerprint(spec, reply, verified, log)
            else:
                result = _from_block(spec, q, verified, log)
    except (ReadOnlyViolation, PermissionError):
        raise
    except Exception as e:
        log(f"version read: {type(e).__name__}: {e}")
        result = None
    finally:
        # Exit byte on every path, then close what we opened.
        try:
            guard.write(spec.exit_byte)
        except ReadOnlyViolation:
            raise
        except Exception:
            pass
        if opened_here:
            try:
                io.close()
            except Exception:
                pass
    return result


def _from_fingerprint(spec, reply, verified, log):
    raw = reply.hex().upper()
    version = spec.fingerprints.get(raw)
    if not version:
        log(f"version read: unmapped fingerprint {raw}")
        return None
    return InstalledVersion(version, SOURCE_RADIO, CONF_TABLE, raw,
                            unconfirmed=not verified)


def _from_block(spec, q, verified, log):
    b = spec.block
    if b["dummy_addr"] is not None:
        q.read_block(b["dummy_addr"])  # some firmwares need a priming read
    data = q.read_block(b["addr"])
    if data is None:
        log("version read: block read failed")
        return None
    field = data[b["offset"]:b["offset"] + b["length"]]
    version = _parse_version_field(field)
    if not version:
        log(f"version read: field is not a version: {field.hex()}")
        return None
    return InstalledVersion(version, SOURCE_RADIO, CONF_READ, field.hex(),
                            unconfirmed=not verified)


# ---------------------------------------------------------------------------
# Known-version resolution and comparison policy
# ---------------------------------------------------------------------------

def resolve_installed(radio_id, from_radio=None):
    """Best known installed version: radio read > user entry > last flashed.

    Returns an InstalledVersion or None.
    """
    if from_radio is not None and from_radio.version:
        return from_radio
    import firmware_manifest as fm
    entered = fm.get_user_version(radio_id)
    if entered:
        return InstalledVersion(entered, SOURCE_USER, CONF_ENTERED)
    last = fm.get_last_flashed(radio_id)
    if last and last.get("version"):
        return InstalledVersion(last["version"], SOURCE_LAST_FLASHED,
                                CONF_RECORDED)
    return None


def clean_user_version(text):
    """Validate a version the user typed. Returns it stripped, or None when
    it is not a version firmware_version can parse (e.g. 0.53, V2.13A)."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if not text or len(text) > 16 or fv._part_count(text) is None:
        return None
    return text


def decide(selected_version, installed):
    """Comparison policy: map (selected, installed) to a policy outcome.

    ``installed`` is an InstalledVersion, a version string or None.
    Unparseable strings on either side are incomparable, never older/newer.
    """
    inst = getattr(installed, "version", installed)
    if not inst or not selected_version:
        return UNKNOWN
    if fv._part_count(inst) is None or fv._part_count(selected_version) is None:
        return INCOMPARABLE
    cmp = fv.compare_versions(selected_version, inst)
    if cmp is None:
        return INCOMPARABLE
    return {1: PROCEED, 0: SAME, -1: OLDER}[cmp]


def screen_hint_key(radio):
    """i18n key for the per-radio 'where to find the version' text."""
    hint = radio.get("version_screen_hint") if radio else None
    return f"version.hint.{hint}" if hint else "version.hint.generic"


def can_read(radio):
    """True when the radio declares a usable clone read method."""
    return bool(radio) and CloneSpec.from_radio(radio) is not None
