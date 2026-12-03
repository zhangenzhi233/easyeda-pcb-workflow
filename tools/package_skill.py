"""Build the three PCB Skill distributions from the same source and verify every member."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
NAME = "easyeda-pcb-workflow"
PROFILE = "assets/team-profile.json"
DISTRIBUTIONS = {"auto": f"{NAME}.zip", "codex-only": f"{NAME}-codex-only.zip",
                 "with-deepseek": f"{NAME}-with-deepseek.zip"}


def package(source, dist):
    files = {p.relative_to(source).as_posix(): p.read_bytes()
             for p in sorted(source.rglob("*"))
             if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"}
    if json.loads(files[PROFILE]) != {"default_mode": "auto"}:
        raise ValueError("The canonical Skill must default to auto")
    dist.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dist) as temporary:
        for mode, name in DISTRIBUTIONS.items():
            archive = Path(temporary) / name
            content = dict(files)
            if mode != "auto":
                content[PROFILE] = (json.dumps({"default_mode": mode}, indent=2) + "\n").encode()
            with ZipFile(archive, "w") as z:
                for key, blob in content.items():
                    member = ZipInfo(f"{NAME}/{key}", date_time=(1980, 1, 1, 0, 0, 0))
                    member.compress_type = ZIP_DEFLATED
                    z.writestr(member, blob)
            with ZipFile(archive) as z:
                if len(z.namelist()) != len(content) or z.testzip() is not None:
                    raise ValueError(f"Incomplete archive: {name}")
                for key, blob in content.items():
                    if z.read(f"{NAME}/{key}") != blob:
                        raise ValueError(f"Packaging mismatch: {name}, {key}")
        for name in DISTRIBUTIONS.values():
            (Path(temporary) / name).replace(dist / name)
    print(f"{len(DISTRIBUTIONS)} packages verified, {len(files)} files per package")


if __name__ == "__main__":
    package(ROOT / "skills" / NAME, ROOT / "dist")
