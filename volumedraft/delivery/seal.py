"""向复核端封存各站交付的同版评分资料。

支持两种物理形态，复核端都能离线读取：

- 单文件归档包 ``archive.json``：``{"schema", "version", "materials": [...], "seal": {...}}``；
- 目录归档：``manifest.json`` + ``materials/<material_id>.json``。

封存只做确定性 SHA-256 完整性链（标准库、无外部依赖）；可选 HMAC 密钥。
复核端持有的原始查询与登记信息不进入归档信任链，归档只负责资料本身。
"""

from __future__ import annotations

import hmac
import json
from pathlib import Path
from typing import Any, Mapping

from .canonical import canonical_dumps, canonical_hash, iso_now, sha256_bytes
from .materials import MATERIAL_SCHEMA, verify_material_hash

ARCHIVE_SCHEMA = "volumedraft.seal-archive/v1"
MANIFEST_NAME = "manifest.json"
MATERIALS_DIR = "materials"


def _material_ref(envelope: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "material_id": envelope.get("material_id"),
        "station_id": envelope.get("station_id"),
        "block_id": envelope.get("block_id"),
        "version": envelope.get("version"),
        "sha256": envelope.get("content_sha256"),
    }


def seal_archive(
    materials: list[Mapping[str, Any]],
    registry_version: str,
    *,
    created_at: str | None = None,
    hmac_key: str | bytes | None = None,
) -> dict[str, Any]:
    """把各站资料封成归档包字典（自动补齐缺失的内容哈希）。"""
    sealed_materials: list[dict[str, Any]] = []
    for envelope in materials:
        env = dict(envelope)
        if not env.get("content_sha256"):
            from .materials import seal_material

            env = seal_material(env)
        sealed_materials.append(env)

    created_at = created_at or iso_now()
    refs = [_material_ref(env) for env in sealed_materials]
    seal_payload = {
        "schema": ARCHIVE_SCHEMA,
        "registry_version": registry_version,
        "created_at": created_at,
        "material_refs": refs,
    }
    archive_sha256 = canonical_hash(seal_payload)
    seal: dict[str, Any] = {"archive_sha256": archive_sha256}
    if hmac_key is not None:
        key = hmac_key.encode("utf-8") if isinstance(hmac_key, str) else hmac_key
        seal["hmac_sha256"] = hmac.new(key, canonical_dumps(seal_payload).encode("utf-8"), "sha256").hexdigest()

    return {
        "schema": ARCHIVE_SCHEMA,
        "version": registry_version,
        "created_at": created_at,
        "materials": sealed_materials,
        "seal": seal,
    }


def verify_archive_seal(archive: Mapping[str, Any], *, hmac_key: str | bytes | None = None) -> list[dict[str, str]]:
    """校验归档清单链与每份资料的自哈希；返回问题列表（空=完好）。"""
    problems: list[dict[str, str]] = []
    materials = archive.get("materials")
    if not isinstance(materials, list):
        return [{"code": "archive_invalid", "message": "archive has no materials list"}]

    seal = archive.get("seal") if isinstance(archive.get("seal"), Mapping) else {}
    refs = [_material_ref(env) for env in materials if isinstance(env, Mapping)]
    payload = {
        "schema": archive.get("schema", ARCHIVE_SCHEMA),
        "registry_version": archive.get("version"),
        "created_at": archive.get("created_at"),
        "material_refs": refs,
    }
    expected_archive_hash = canonical_hash(payload)
    if seal.get("archive_sha256") and seal["archive_sha256"] != expected_archive_hash:
        problems.append({"code": "archive_seal_mismatch", "message": "archive manifest hash mismatch"})

    if hmac_key is not None and seal.get("hmac_sha256"):
        key = hmac_key.encode("utf-8") if isinstance(hmac_key, str) else hmac_key
        expected_hmac = hmac.new(key, canonical_dumps(payload).encode("utf-8"), "sha256").hexdigest()
        if not hmac.compare_digest(expected_hmac, str(seal["hmac_sha256"])):
            problems.append({"code": "archive_hmac_mismatch", "message": "archive HMAC mismatch"})

    for envelope in materials:
        if not isinstance(envelope, Mapping):
            problems.append({"code": "material_invalid", "message": "non-object material entry"})
            continue
        mid = str(envelope.get("material_id"))
        if envelope.get("schema") != MATERIAL_SCHEMA:
            problems.append({"code": "material_schema_mismatch", "material_id": mid,
                             "message": f"unexpected material schema {envelope.get('schema')!r}"})
        if envelope.get("content_sha256") and not verify_material_hash(envelope):
            problems.append({"code": "block_hash_invalid", "material_id": mid,
                             "block_id": str(envelope.get("block_id")),
                             "message": "material content hash mismatch"})
        declared = next((ref["sha256"] for ref in refs if ref["material_id"] == envelope.get("material_id")), None)
        if declared and envelope.get("content_sha256") and declared != envelope.get("content_sha256"):
            problems.append({"code": "archive_ref_mismatch", "material_id": mid,
                             "message": "manifest reference hash differs from material hash"})
    return problems


def write_archive(archive: Mapping[str, Any], path: str | Path) -> Path:
    """把归档包写成单个 JSON 文件。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(dict(archive), ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return target


def write_archive_dir(archive: Mapping[str, Any], directory: str | Path) -> Path:
    """把归档写成目录形态（manifest + 每份资料一个文件）。"""
    root = Path(directory)
    materials_dir = root / MATERIALS_DIR
    materials_dir.mkdir(parents=True, exist_ok=True)
    refs: list[dict[str, Any]] = []
    for envelope in archive.get("materials", []):
        mid = str(envelope.get("material_id") or canonical_hash(envelope)[:16])
        filename = f"{mid}.json"
        (materials_dir / filename).write_text(
            json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        refs.append({**_material_ref(envelope), "path": f"{MATERIALS_DIR}/{filename}"})
    manifest = {
        "schema": ARCHIVE_SCHEMA,
        "version": archive.get("version"),
        "created_at": archive.get("created_at"),
        "seal": archive.get("seal", {}),
        "materials": refs,
    }
    (root / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return root


def load_archive(path: str | Path) -> dict[str, Any]:
    """加载单文件归档或目录归档；目录中也兼容直接存放的信封 JSON。"""
    target = Path(path)
    if target.is_file():
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("materials"), list):
            return data
        if isinstance(data, dict) and data.get("block_id") and data.get("gram"):
            return seal_archive([data], version=str(data.get("version")))
        raise ValueError(f"unrecognized archive file: {target}")

    if target.is_dir():
        manifest_path = target / MANIFEST_NAME
        if manifest_path.exists():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            materials: list[dict[str, Any]] = []
            for ref in manifest.get("materials", []):
                rel = ref.get("path") or f"{MATERIALS_DIR}/{ref.get('material_id')}.json"
                material_file = target / rel
                if not material_file.exists():
                    material_file = target / MATERIALS_DIR / f"{ref.get('material_id')}.json"
                materials.append(json.loads(material_file.read_text(encoding="utf-8")))
            return {
                "schema": ARCHIVE_SCHEMA,
                "version": manifest.get("version"),
                "created_at": manifest.get("created_at"),
                "materials": materials,
                "seal": manifest.get("seal", {}),
            }
        # 无清单目录：把目录下（含 materials/ 子目录）的 *.json 全部当信封。
        envelopes: list[dict[str, Any]] = []
        for json_file in sorted(target.rglob("*.json")):
            data = json.loads(json_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("gram") is not None:
                envelopes.append(data)
        if not envelopes:
            raise ValueError(f"no block materials found in archive directory: {target}")
        version = envelopes[0].get("version")
        return seal_archive(envelopes, registry_version=str(version))

    raise FileNotFoundError(f"archive path not found: {target}")


def archive_materials(archive: Mapping[str, Any]) -> list[dict[str, Any]]:
    materials = archive.get("materials")
    return [dict(item) for item in materials if isinstance(item, Mapping)] if isinstance(materials, list) else []
