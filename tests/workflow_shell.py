"""How GitHub runs a workflow step's script, for tests that run one."""
import subprocess
import tempfile
from pathlib import Path


def run_step(script: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    """Run script as a Linux runner runs a run step that sets no shell:
    GitHub writes the script to a file and runs bash -e on that file, so
    a command that fails stops the step but a pipeline's status is its
    last command's. The file is outside the step's TMPDIR."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "step.sh"
        path.write_text(script, encoding="utf-8")
        return subprocess.run(["bash", "-e", str(path)], env=env,
                              capture_output=True, text=True, check=False)
