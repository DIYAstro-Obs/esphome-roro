"""Test client for the simulated roof controller (ESPHome host platform program + native API)."""
import asyncio
import os
import re
import shutil
import signal
import time

import aioesphomeapi

PORT = 6053
PINS = 16  # relays of the simulated board


def _domain(cls_name: str, suffix: str) -> str:
    """BinarySensorInfo -> binary_sensor, SelectState -> select."""
    base = cls_name[: -len(suffix)]
    return re.sub(r"(?<!^)(?=[A-Z])", "_", base).lower()


# relay pairs of one roof half that must never be on at the same time (H-bridge short circuit)
INTERLOCKED_RELAYS = ((0, 1), (2, 3), (9, 10), (11, 12))  # open / close of one drive


class Roro:
    def __init__(self, programs: dict, default_build: tuple, workdir):
        self.programs = programs  # build (roof_mode, control, limit_logic, layout) -> compiled program
        self.build = default_build
        self.program = programs[default_build]
        self.workdir = workdir
        self.proc = None
        self.started_at = 0.0
        self.client = None
        self.infos: dict[tuple[str, str], object] = {}  # (domain, name) -> entity info
        self.states: dict[tuple[str, int], object] = {}  # (domain, key) -> last state
        self.events: list[tuple[float, str, str, object]] = []  # (t, domain, name, value)
        self.violations: list[str] = []
        self._by_key: dict[tuple[str, int], str] = {}
        self._relay_on: dict[int, bool] = {}
        self._unsub = None
        self._log = None

    # ---- process / connection ------------------------------------------------------------
    async def start(self, **extra_env):
        self.started_at = time.monotonic()  # events after this come from this run of the program
        env = dict(os.environ)
        env["ESPHOME_PREFDIR"] = str(self.workdir / "prefs")
        env.update({k: str(v) for k, v in extra_env.items()})
        (self.workdir / "prefs").mkdir(exist_ok=True)
        self._log = open(self.workdir / "program.log", "ab")
        self.proc = await asyncio.create_subprocess_exec(
            self.program, env=env, stdout=self._log, stderr=asyncio.subprocess.STDOUT
        )
        await self.connect()

    async def connect(self):
        """Connect like Home Assistant does: read the entities and subscribe to their states."""
        self.client = aioesphomeapi.APIClient("127.0.0.1", PORT, None)
        last = None
        for _ in range(100):
            if self.proc.returncode is not None:
                raise RuntimeError(f"simulation exited early (code {self.proc.returncode})\n{self.log_tail()}")
            try:
                await self.client.connect(login=True)
                break
            except Exception as exc:  # program not listening yet
                last = exc
                await asyncio.sleep(0.1)
        else:
            raise RuntimeError(f"cannot connect to simulation: {last}\n{self.log_tail()}")

        entities, _ = await self.client.list_entities_services()
        self.infos.clear()
        self._by_key.clear()
        self.states.clear()
        for info in entities:
            domain = _domain(type(info).__name__, "Info")
            self.infos[(domain, info.name)] = info
            self._by_key[(domain, info.key)] = info.name
        self._unsub = self.client.subscribe_states(self._on_state)
        await asyncio.sleep(1.0)  # let the initial states arrive

    async def disconnect(self):
        """Home Assistant is gone, the program runs on (connect() brings it back)."""
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self.client:
            try:
                await self.client.disconnect()
            except Exception:
                pass
            self.client = None

    def running(self) -> bool:
        """Whether the program still runs (a reboot of the controller ends it)."""
        return self.proc is not None and self.proc.returncode is None

    async def wait_reboot(self, timeout: float) -> float:
        """Wait until the controller reboots by itself; returns the seconds it took."""
        t0 = time.monotonic()
        try:
            await asyncio.wait_for(self.proc.wait(), timeout)
        except asyncio.TimeoutError:
            raise AssertionError(f"no reboot within {timeout}s\n--- program log ---\n{self.log_tail()}") from None
        return time.monotonic() - t0

    async def stop(self):
        await self.disconnect()
        if self.proc and self.proc.returncode is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                await asyncio.wait_for(self.proc.wait(), 5)
            except asyncio.TimeoutError:
                self.proc.kill()
                await self.proc.wait()
        if self._log:
            self._log.close()
            self._log = None

    async def use(self, profile):
        """Run the program that has the roof mode, drive, limit logic and wiring of `profile` compiled in."""
        if profile.build == self.build:
            return
        await self.stop()
        shutil.rmtree(self.workdir / "prefs", ignore_errors=True)  # a different device: no stored settings
        self.build = profile.build
        self.program = self.programs[self.build]
        self.events.clear()
        self._relay_on.clear()
        await self.start()

    async def restart(self, **extra_env):
        """Reboot the controller; persisted configuration is kept, RORO_SIM_POS may preset the roof."""
        await asyncio.sleep(1.5)  # preferences are written 1 s after a change
        await self.stop()
        await self.start(**extra_env)

    def log_tail(self, lines: int = 40) -> str:
        try:
            text = (self.workdir / "program.log").read_text(errors="replace")
        except OSError:
            return ""
        return "\n".join(re.sub(r"\x1b\[[0-9;]*m", "", line) for line in text.splitlines()[-lines:])

    def log_mark(self) -> int:
        """The current end of the program's log, for logic_log()."""
        return (self.workdir / "program.log").stat().st_size

    def logic_log(self, mark: int = 0) -> list:
        """The log lines of the roof logic after `mark` as "<level letter> <text>"."""
        text = (self.workdir / "program.log").read_bytes()[mark:].decode(errors="replace")
        text = re.sub(r"\x1b\[[0-9;]*m", "", text)
        found = re.findall(r"\]\[([EWIDC])\]\[(?:roof|input|safety|watchdog)(?::\d+)?\]: (.*)", text)
        return [f"{level} {message.strip()}" for level, message in found]

    # ---- state ---------------------------------------------------------------------------
    def _on_state(self, state):
        domain = _domain(type(state).__name__, "State")
        name = self._by_key.get((domain, state.key))
        self.states[(domain, state.key)] = state
        if name is None:
            return
        value = state if domain == "cover" else getattr(state, "state", None)
        self.events.append((time.monotonic(), domain, name, value))
        m = re.fullmatch(r"Hardware Relay (\d+)", name)
        if domain == "switch" and m:
            self._relay_on[int(m.group(1))] = bool(value)
            for a, b in INTERLOCKED_RELAYS:
                if self._relay_on.get(a) and self._relay_on.get(b):
                    self.violations.append(f"relays {a} and {b} on at the same time")

    def value(self, domain: str, name: str):
        info = self.infos[(domain, name)]
        state = self.states.get((domain, info.key))
        if state is None or getattr(state, "missing_state", False):
            return None
        return state if domain == "cover" else state.state

    def status(self):
        return self.value("text_sensor", "Observatory Status")

    def alarm(self):
        return self.value("text_sensor", "Alarm Status")

    def cover_operation(self) -> str:
        """Current operation of the cover entity: IDLE, IS_OPENING or IS_CLOSING."""
        return self.value("cover", "Observatory Roof").current_operation.name

    def cover_operations(self, after: float = 0.0) -> list:
        """Operations the cover entity reported after `after`, consecutive duplicates removed."""
        history = []
        for t, domain, n, value in self.events:
            if t >= after and domain == "cover" and n == "Observatory Roof":
                op = value.current_operation.name
                if not history or history[-1] != op:
                    history.append(op)
        return history

    def relay(self, n: int) -> bool:
        return bool(self.value("switch", f"Hardware Relay {n}"))

    def all_relays_off(self) -> bool:
        return not any(self.relay(n) for n in range(PINS))

    def has(self, domain: str, name: str) -> bool:
        """Whether the controller has this entity (an unwired function does not exist)."""
        return (domain, name) in self.infos

    def position(self, half: int) -> float:
        return float(self.value("sensor", f"Sim Position H{half}") or 0.0)

    def first_on(self, name: str, after: float = 0.0):
        """Monotonic time of the first switch-on event of a switch after `after`, or None."""
        for t, domain, n, value in self.events:
            if t >= after and domain == "switch" and n == name and value is True:
                return t
        return None

    def status_history(self, after: float = 0.0):
        """Observatory Status values published after `after`, consecutive duplicates removed."""
        history = []
        for t, domain, n, value in self.events:
            if t >= after and domain == "text_sensor" and n == "Observatory Status":
                if not history or history[-1] != value:
                    history.append(value)
        return history

    def ever(self, domain: str, name: str, value, after: float = 0.0) -> bool:
        """Whether an entity reported `value` at any time after `after`."""
        return any(
            t >= after and d == domain and n == name and v == value for t, d, n, v in self.events
        )

    def when(self, domain: str, name: str, value, after: float = 0.0):
        """Monotonic time of the first report of `value` after `after`, or None."""
        for t, d, n, v in self.events:
            if t >= after and d == domain and n == name and v == value:
                return t
        return None

    def pulses(self, name: str, after: float = 0.0):
        """(on, off) times of the on/off cycles of a switch after `after`; off is None while it is on."""
        result = []
        on_time = None
        for t, domain, n, value in self.events:
            if domain != "switch" or n != name or t < after:
                continue
            if value is True and on_time is None:
                on_time = t
            elif value is False and on_time is not None:
                result.append((on_time, t))
                on_time = None
        if on_time is not None:
            result.append((on_time, None))
        return result

    async def wait_for(self, domain, name, predicate, timeout=15.0, what=""):
        deadline = time.monotonic() + timeout
        while True:
            current = self.value(domain, name)
            if predicate(current):
                return current
            if time.monotonic() > deadline:
                raise AssertionError(
                    f"timeout after {timeout}s waiting for {what or name}; {name} = {current!r}\n"
                    f"status={self.status()!r} alarm={self.alarm()!r}\n--- program log ---\n{self.log_tail()}"
                )
            await asyncio.sleep(0.05)

    async def wait_status(self, expected, timeout=15.0):
        return await self.wait_for(
            "text_sensor", "Observatory Status", lambda v: v == expected, timeout, f"status {expected!r}"
        )

    async def wait_stopped(self, timeout=5.0):
        """Roof halted outside a limit. "STOPPED" is only transient: the cover logic replaces it with
        "INTERMEDIATE" as soon as it runs, so both count (waiting for exactly one is a race)."""
        return await self.wait_for(
            "text_sensor",
            "Observatory Status",
            lambda v: v in ("STOPPED", "INTERMEDIATE"),
            timeout,
            "stopped roof (STOPPED or INTERMEDIATE)",
        )

    async def wait_alarm(self, expected, timeout=15.0):
        return await self.wait_for(
            "text_sensor", "Alarm Status", lambda v: v == expected, timeout, f"alarm {expected!r}"
        )

    async def settle(self, seconds: float):
        await asyncio.sleep(seconds)

    # ---- commands ------------------------------------------------------------------------
    def _key(self, domain, name):
        try:
            return self.infos[(domain, name)].key
        except KeyError:
            raise KeyError(f"no {domain} named {name!r}") from None

    async def select(self, name, option):
        self.client.select_command(self._key("select", name), option)
        await self.wait_for("select", name, lambda v: v == option, 3.0, f"select {name}={option}")

    async def number(self, name, value):
        self.client.number_command(self._key("number", name), float(value))
        await self.wait_for("number", name, lambda v: v is not None and abs(v - value) < 1e-6, 3.0, f"number {name}={value}")

    async def switch(self, name, on: bool):
        self.client.switch_command(self._key("switch", name), on)
        await self.wait_for("switch", name, lambda v: v is on, 3.0, f"switch {name}={on}")

    def switch_command(self, name, on: bool):
        """Send a switch command without waiting for the new state (a manual motor switch waits for its power relay)."""
        self.client.switch_command(self._key("switch", name), on)

    async def press(self, name):
        self.client.button_command(self._key("button", name))
        await asyncio.sleep(0.2)

    def cover_open(self):
        self.client.cover_command(self._key("cover", "Observatory Roof"), position=1.0)

    def cover_close(self):
        self.client.cover_command(self._key("cover", "Observatory Roof"), position=0.0)

    def cover_stop(self):
        self.client.cover_command(self._key("cover", "Observatory Roof"), stop=True)

    async def sim_input(self, n: int, on: bool):
        await self.switch(f"Sim Input {n}", on)
