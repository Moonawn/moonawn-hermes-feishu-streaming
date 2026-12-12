"""Verify the built plugin with the real Hermes manager, without live access."""
from pathlib import Path
import json
import subprocess
import argparse

ROOT = Path(__file__).resolve().parents[1]
(ROOT / "artifacts").mkdir(exist_ok=True)
IMAGES = {
    "1.0.2": "nousresearch/hermes-agent:v1.0.2@sha256:08cb9e4a747055943ab6e7d9c3940c1a622cd032e7bf2f0c63cf9afcb080158a",
    "0.22.1": "nousresearch/hermes-agent:v0.22.1@sha256:861c9756ed6c558530c73d5c27860343b00c0d5efd6997a1d8ec6416c8a2b485",
    "0.23.5": "nousresearch/hermes-agent:v0.23.5@sha256:bc79a80fc9cb97521f4380c5d5b2ad88e2469e50fc1d5027339bbb42cc206854",
}
parser = argparse.ArgumentParser()
parser.add_argument("--release-dir", type=Path, default=ROOT / "dist")
parser.add_argument("--hermes-version", choices=tuple(IMAGES), default="0.22.1")
parser.add_argument("--feishu-package", type=Path)
args = parser.parse_args()
image = IMAGES[args.hermes_version]
relative_release = args.release_dir.resolve().relative_to(ROOT)
extra = []
if args.hermes_version == "1.0.2":
    if not args.feishu_package or not (args.feishu_package / "adapter.py").is_file():
        parser.error("1.0.2 requires --feishu-package pointing at the official Feishu 2.0.1 package")
    extra = ["--mount", f"type=bind,src={args.feishu_package.resolve()},dst=/opt/starflow_official,readonly",
             "-e", "PYTHONPATH=/opt"]
result = subprocess.run([
    "docker", "run", "--rm", "--pull=never", "--network", "none", "--read-only",
    "--tmpfs", "/tmp:mode=1777", "--mount", f"type=bind,src={ROOT},dst=/work,readonly",
    "--workdir", "/work", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "HERMES_HOME=/tmp/moonawn-host-smoke",
    *extra, "--entrypoint", "/opt/hermes/.venv/bin/python", image, "-B", "scripts/host_smoke.py", "/work/" + str(relative_release),
], capture_output=True, text=True, timeout=900)
if result.returncode:
    report = {"passed": False, "image": image, "output": (result.stdout + result.stderr).strip()}
else:
    report = json.loads(result.stdout.strip().splitlines()[-1])
    report["image"] = image
name = "host-verification.json" if args.hermes_version == "0.22.1" else f"host-verification-{args.hermes_version}.json"
(ROOT / "artifacts" / name).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
print(json.dumps(report, ensure_ascii=False, indent=2))
raise SystemExit(result.returncode)
