"""Run the explicit, provider-free native Voice server checks; skips fail."""
from importlib import metadata
from pathlib import Path
import sys


PINS = {"pipecat-ai": "1.12.0", "aiortc": "1.17.0", "av": "19.0.2"}
CHECKS = (
    "test_native_marker_gate.py",
    "native_reference_sender_checks.py",
    "native_reference_server_hop_checks.py",
)


def outbound_fence(event, _args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise PermissionError("native reference server checks do not permit network connections")


def main():
    for package, expected in PINS.items():
        try:
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            print(f"BLOCKED: missing {package}=={expected}", file=sys.stderr)
            return 1
        if version != expected:
            print(f"BLOCKED: expected {package}=={expected}; found {version}", file=sys.stderr)
            return 1

    sys.addaudithook(outbound_fence)
    import pytest

    class RequireExecutedChecks:
        def pytest_sessionfinish(self, session):
            reporter = session.config.pluginmanager.get_plugin("terminalreporter")
            if reporter is None or reporter.stats.get("skipped"):
                session.exitstatus = pytest.ExitCode.TESTS_FAILED

    directory = Path(__file__).resolve().parent
    return pytest.main(
        ["-q", "-p", "no:cacheprovider", *(str(directory / path) for path in CHECKS)],
        plugins=[RequireExecutedChecks()],
    )


if __name__ == "__main__":
    raise SystemExit(main())
