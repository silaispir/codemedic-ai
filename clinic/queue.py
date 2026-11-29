import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID


def canonical_id(value: str) -> bool:
    try:
        return UUID(value).hex == value
    except (ValueError, AttributeError, TypeError):
        return False


def write_json(path: Path, value: dict) -> None:
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as file:
        tmp = Path(file.name)
        try:
            json.dump(value, file)
        except BaseException:
            file.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as file:
        value = json.load(file)
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value
