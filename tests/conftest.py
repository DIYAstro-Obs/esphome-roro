import pathlib
import subprocess
import sys

import pytest
import pytest_asyncio

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, str(pathlib.Path(__file__).parent / "sim"))

import build_sim  # noqa: E402
from roro import Roro  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[1]
BUILD_DIR = REPO / ".sim-build"  # gitignored; keeps the ESPHome build cache between runs


@pytest.fixture(scope="session")
def sim_program():
    """Compile the simulation (host platform) once per session and return the program path."""
    if not sys.platform.startswith("linux"):
        pytest.skip("the ESPHome host platform only builds on Linux (use WSL or CI)")
    build_sim.build(BUILD_DIR)
    result = subprocess.run(
        [sys.executable, "-m", "esphome", "compile", "sim.yaml"],
        cwd=BUILD_DIR,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail("compiling the simulation failed:\n" + result.stdout[-4000:] + result.stderr[-2000:])
    program = BUILD_DIR / ".esphome/build" / build_sim.DEVICE / ".pioenvs" / build_sim.DEVICE / "program"
    assert program.exists(), program
    return str(program)


@pytest_asyncio.fixture
async def roro(sim_program, tmp_path):
    """A freshly started controller with empty preferences (all cfg_* at their defaults)."""
    r = Roro(sim_program, tmp_path)
    await r.start()
    try:
        yield r
    finally:
        await r.stop()
    assert not r.violations, "interlock violated: " + "; ".join(r.violations)
