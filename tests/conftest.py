import concurrent.futures
import os
import pathlib
import subprocess
import sys

import pytest
import pytest_asyncio

sys.path.insert(0, str(pathlib.Path(__file__).parent))
sys.path.insert(0, str(pathlib.Path(__file__).parent / "sim"))

import build_sim  # noqa: E402
from profiles import BUILDS, DEFAULT_BUILD, QUICK, QUICK_BUILDS  # noqa: E402
from roro import Roro  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[1]
BUILD_DIR = REPO / ".sim-build"  # gitignored; one project per build, keeps the ESPHome build cache


def build_dir(build: tuple) -> pathlib.Path:
    return BUILD_DIR / "-".join(build)


def program_path(build: tuple) -> pathlib.Path:
    return build_dir(build) / ".esphome/build" / build_sim.DEVICE / ".pioenvs" / build_sim.DEVICE / "program"


def compile_build(build: tuple) -> str:
    """Write and compile the simulation of one configuration; returns an error text or ''."""
    directory = build_dir(build)
    build_sim.build(directory, *build)
    result = subprocess.run(
        [sys.executable, "-m", "esphome", "compile", "sim.yaml"],
        cwd=directory,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return f"build {build} failed:\n" + result.stdout[-3000:] + result.stderr[-1500:]
    if not program_path(build).exists():
        return f"build {build}: program missing"
    return ""


class Programs(dict):
    """build -> compiled program. A build that is asked for and not compiled yet is compiled on the spot."""

    def __missing__(self, build):
        error = compile_build(build)
        if error:
            pytest.fail("compiling the simulation failed:\n" + error)
        self[build] = str(program_path(build))
        return self[build]


# a run with at least this many tests compiles all builds up front, in parallel; a smaller run (-k ...)
# compiles only the builds its tests ask for
WARM_UP_TESTS = 40


@pytest.fixture(scope="session")
def sim_programs(request):
    """The compiled simulation programs of all builds the tests use (cached between runs)."""
    if not sys.platform.startswith("linux"):
        pytest.skip("the ESPHome host platform only builds on Linux (use WSL or CI)")
    programs = Programs()
    # the quick run builds only its two installations, a full run all builds, a small run (-k ...) none up front
    warm_up = QUICK_BUILDS if QUICK else (BUILDS if len(request.session.items) >= WARM_UP_TESTS else [])
    if warm_up:
        # every compile needs a gigabyte or two (g++ on a 600 KB main.cpp): a dozen at once exhausts a 16 GB VM
        workers = max(1, min(len(warm_up), int(os.environ.get("RORO_BUILD_JOBS", "4"))))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            errors = [e for e in pool.map(compile_build, warm_up) if e]
        if errors:
            pytest.fail("compiling the simulation failed:\n" + "\n".join(errors))
        programs.update({build: str(program_path(build)) for build in warm_up})
    return programs


@pytest_asyncio.fixture
async def roro(sim_programs, tmp_path):
    """A freshly started controller (default build) with empty preferences; apply_profile() switches
    to the build a scenario needs."""
    r = Roro(sim_programs, DEFAULT_BUILD, tmp_path)
    await r.start()
    try:
        yield r
    finally:
        await r.stop()
    assert not r.violations, "interlock violated: " + "; ".join(r.violations)
