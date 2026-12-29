"""The local publish action: the container image tagged with the commit of
pypa/gh-action-pypi-publish v1.14.3, pinned by digest.

pypa's action is a composite that writes a docker action naming
ghcr.io/pypa/gh-action-pypi-publish:<ref>, a tag the registry can point at a
new image, so pinning the action to a commit does not pin the code that gets
the PyPI token. .github/actions/pypi-publish runs the same image by digest,
with the inputs and defaults the composite passes on.
"""
import yaml

from tests.paths import REPO_ROOT

ACTION_FILE = REPO_ROOT / ".github" / "actions" / "pypi-publish" / "action.yml"
ACTION_TEXT = ACTION_FILE.read_text(encoding="utf-8")
ACTION = yaml.safe_load(ACTION_TEXT)
# The image ghcr.io/pypa/gh-action-pypi-publish:<commit>, tagged with the
# release's commit, which is what the composite pulls when it is pinned to
# that commit. The image tagged v1.14.3 is a separate build.
COMMIT = "7245906fb61fa33a13554f9d5fb856fe61758086"
IMAGE = ("docker://ghcr.io/pypa/gh-action-pypi-publish@sha256:"
         "411241df99067c98b6d08fd8e26d14e86740a22460599c2af571e6dc26e27ffc")


def test_it_runs_pypas_image_by_digest_with_its_own_entrypoint():
    assert ACTION["runs"] == {"using": "docker", "image": IMAGE}


def test_it_names_the_release_the_image_belongs_to():
    assert "v1.14.3" in ACTION_TEXT
    assert COMMIT in ACTION_TEXT


def test_it_takes_the_inputs_pypas_composite_passes_with_its_defaults():
    """The composite at that commit passes these nine on to the container,
    falling back to its deprecated snake_case aliases' defaults where the
    kebab-case input has none."""
    defaults = {name: spec.get("default")
                for name, spec in ACTION["inputs"].items()}
    assert defaults == {
        "user": "__token__",
        "password": None,
        "repository-url": "https://upload.pypi.org/legacy/",
        "packages-dir": "dist",
        "verify-metadata": "true",
        "skip-existing": "false",
        "verbose": "true",
        "print-hash": "true",
        "attestations": "true",
    }
    for name, spec in ACTION["inputs"].items():
        assert spec["required"] is False, name
