import os
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def data_dict_bin() -> str:
    path = Path(os.path.expanduser("~/.cargo/bin/data-dict"))
    if not path.exists():
        pytest.skip("data-dict CLI not installed at ~/.cargo/bin/data-dict")
    return str(path)


def run_validate_spec(dd_yaml_text: str, data_dict_bin: str) -> tuple[bool, str]:
    """Write the YAML to a temp file and run `data-dict validate-spec` on it."""
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as fh:
        fh.write(dd_yaml_text)
        tmp = fh.name
    try:
        proc = subprocess.run(
            [data_dict_bin, "validate-spec", tmp],
            capture_output=True, text=True,
        )
        return proc.returncode == 0, proc.stdout + proc.stderr
    finally:
        os.unlink(tmp)
