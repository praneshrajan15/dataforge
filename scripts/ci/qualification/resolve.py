"""Create candidate dependency pins on the hosted runner, using metadata only."""

import hashlib
import subprocess
import sys
import tomllib
from pathlib import Path

requirements = {
    "build",
    "setuptools>=75",
    "wheel",
    "pytest>=9.0.3",
    "pyarrow>=16",
    "ruff>=0.16.2,<0.17",
    "jsonschema>=4.20",
    "idna>=3.15",
    "dbt-duckdb>=1.12,<2",
    "dbt-core>=1.11.17,<1.12",
    "sqlparse>=0.6.1",
}
for directory in [Path("."), Path("dataforge-mcp"), *Path("packages").iterdir()]:
    config = directory / "pyproject.toml"
    if not config.is_file():
        continue
    project = tomllib.loads(config.read_text())["project"]
    requirements.update(d for d in project["dependencies"] if not d.startswith("dataforge_"))
    requirements.update(project.get("optional-dependencies", {}).get("standing", []))
house = Path(sys.argv[1])
subprocess.run(
    [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--only-binary=:all:",
        "-d",
        str(house),
        *sorted(requirements),
    ],
    check=True,
)
for file in sorted(house.glob("*.whl")):
    name, version, *_ = file.name.split("-")
    with file.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"PIN {name}=={version} --hash=sha256:{digest}")
