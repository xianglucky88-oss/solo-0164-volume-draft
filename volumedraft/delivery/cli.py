"""送标服务命令行（仅标准库）。

子命令覆盖完整离线协议：

- ``station``  站内用原始坐标切片生成并封存块资料；
- ``seal``     把各站交付物封存为复核归档（单文件或目录）；
- ``score``    评分端按登记与归档资料成批评分；
- ``review``   复核端仅凭原始查询、登记、归档、报告离线逐项核验；
- ``run``      从单个场景 JSON 跑通全流水线；
- ``acceptance`` 运行内置三条验收与等价性检查。

所有子命令都把 JSON 结果写到 stdout（``--out`` 可选同时落盘）。
``review`` 在发现错项时以退出码 2 结束，用法错误为 1，通过为 0。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from .acceptance import run_acceptance
from .materials import build_block_material
from .registry import load_registry, registry_from_dict
from .report import score_batch
from .review import review_batch
from .scenario import run_scenario
from .seal import load_archive, seal_archive, write_archive, write_archive_dir


def _load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _dump_json(obj: Any, out: str | Path | None) -> str:
    text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=False)
    if out is not None:
        target = Path(out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text + "\n", encoding="utf-8")
    return text


def _material_files(paths: Sequence[str], material_dir: str | None) -> list[Path]:
    files: list[Path] = [Path(p) for p in paths]
    if material_dir:
        directory = Path(material_dir)
        files.extend(sorted(directory.rglob("*.json")))
    # 去重并保持顺序。
    seen: set[Path] = set()
    result: list[Path] = []
    for file in files:
        resolved = file.resolve()
        if resolved not in seen and file.is_file():
            seen.add(resolved)
            result.append(file)
    return result


def _cmd_acceptance(args: argparse.Namespace) -> int:
    result = run_acceptance()
    text = _dump_json(result, args.out)
    print(text)
    return 0 if result["ok"] else 2


def _cmd_station(args: argparse.Namespace) -> int:
    registry = load_registry(args.registry)
    coords_doc = _load_json(args.coordinates)
    if isinstance(coords_doc, dict) and isinstance(coords_doc.get("coordinates"), dict):
        coordinates = coords_doc["coordinates"]
    else:
        coordinates = coords_doc
    envelope = build_block_material(
        registry,
        args.block,
        coordinates,
        station_id=args.station,
        issued_at=args.issued_at,
        expires_at=args.expires_at,
        padding=bool(args.padding),
        material_id=args.material_id,
    )
    print(_dump_json(envelope, args.out))
    return 0


def _cmd_seal(args: argparse.Namespace) -> int:
    registry = load_registry(args.registry)
    files = _material_files(args.material or [], args.materials_dir)
    if not files:
        raise SystemExit("seal: no material files provided (use --material or --materials-dir)")
    materials = [_load_json(path) for path in files]
    archive = seal_archive(materials, registry.version, hmac_key=args.hmac_key)
    if args.archive_dir:
        root = write_archive_dir(archive, args.archive_dir)
        print(json.dumps({"ok": True, "archive_dir": str(root), "materials": len(materials)},
                         ensure_ascii=False, indent=2))
    else:
        out = args.out or "review-archive.json"
        write_archive(archive, out)
        print(_dump_json(archive, None))
        print(f"# archive written to {out}", file=sys.stderr)
    return 0


def _load_materials_for_score(args: argparse.Namespace) -> Any:
    if args.archive:
        return load_archive(args.archive)
    if args.materials_dir:
        return load_archive(args.materials_dir)
    if args.material:
        return [_load_json(path) for path in args.material]
    raise SystemExit("score: provide --archive, --materials-dir or --material")


def _cmd_score(args: argparse.Namespace) -> int:
    registry = load_registry(args.registry)
    queries = _load_json(args.queries)
    materials = _load_materials_for_score(args)
    batch = score_batch(registry, queries, materials, as_of=args.as_of, batch_id=args.batch_id)
    print(_dump_json(batch, args.out))
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    registry = load_registry(args.registry)
    queries = _load_json(args.queries)
    reports = _load_json(args.reports)
    archive = load_archive(args.archive) if args.archive else (
        load_archive(args.materials_dir) if args.materials_dir else None
    )
    if archive is None:
        raise SystemExit("review: provide --archive or --materials-dir")
    review = review_batch(reports, queries, registry, archive, as_of=args.as_of, hmac_key=args.hmac_key)
    print(_dump_json(review, args.out))
    return 0 if review["verified"] else 2


def _cmd_run(args: argparse.Namespace) -> int:
    scenario = _load_json(args.scenario)
    result = run_scenario(scenario, hmac_key=args.hmac_key)
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "archive.json").write_text(
        json.dumps(result["archive"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (outdir / "reports.json").write_text(
        json.dumps(result["reports"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (outdir / "review.json").write_text(
        json.dumps(result["review"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {
        "ok": result["review"]["verified"],
        "outdir": str(outdir),
        "reports": result["reports"]["summary"],
        "review": result["review"]["summary"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if result["review"]["verified"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -B -m volumedraft.delivery",
        description="坐标块分片的送标精确多样性评分与离线复核",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_acc = sub.add_parser("acceptance", help="运行内置验收场景")
    p_acc.add_argument("--out", help="把完整 JSON 结果同时写入文件")
    p_acc.set_defaults(func=_cmd_acceptance)

    p_st = sub.add_parser("station", help="站内生成坐标块 Gram 资料")
    p_st.add_argument("--registry", required=True)
    p_st.add_argument("--block", required=True)
    p_st.add_argument("--station")
    p_st.add_argument("--coordinates", required=True, help="行 id -> 块内坐标整数列表的 JSON")
    p_st.add_argument("--issued-at")
    p_st.add_argument("--expires-at")
    p_st.add_argument("--padding", action="store_true", help="标记为填充资料（不计入）")
    p_st.add_argument("--material-id")
    p_st.add_argument("--out")
    p_st.set_defaults(func=_cmd_station)

    p_seal = sub.add_parser("seal", help="封存各站交付资料为复核归档")
    p_seal.add_argument("--registry", required=True)
    p_seal.add_argument("--material", action="append", default=[], help="资料 JSON 文件（可重复）")
    p_seal.add_argument("--materials-dir", help="递归收集目录下全部 JSON 资料")
    p_seal.add_argument("--out", default="review-archive.json", help="单文件归档输出路径")
    p_seal.add_argument("--archive-dir", help="改为写出目录形态归档")
    p_seal.add_argument("--hmac-key")
    p_seal.set_defaults(func=_cmd_seal)

    p_score = sub.add_parser("score", help="成批候选查询评分")
    p_score.add_argument("--registry", required=True)
    p_score.add_argument("--queries", required=True)
    p_score.add_argument("--archive", help="封存归档 JSON 或归档目录")
    p_score.add_argument("--materials-dir", help="直接从资料目录摄入")
    p_score.add_argument("--material", action="append", default=[])
    p_score.add_argument("--as-of")
    p_score.add_argument("--batch-id")
    p_score.add_argument("--out")
    p_score.set_defaults(func=_cmd_score)

    p_rev = sub.add_parser("review", help="复核端离线逐项核验报告")
    p_rev.add_argument("--registry", required=True)
    p_rev.add_argument("--queries", required=True)
    p_rev.add_argument("--reports", required=True)
    p_rev.add_argument("--archive")
    p_rev.add_argument("--materials-dir")
    p_rev.add_argument("--as-of")
    p_rev.add_argument("--hmac-key")
    p_rev.add_argument("--out")
    p_rev.set_defaults(func=_cmd_review)

    p_run = sub.add_parser("run", help="从场景 JSON 跑通全流水线并落盘三件套")
    p_run.add_argument("--scenario", required=True)
    p_run.add_argument("--outdir", default="delivery-out")
    p_run.add_argument("--hmac-key")
    p_run.set_defaults(func=_cmd_run)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (FileNotFoundError, json.JSONDecodeError, ValueError, SystemExit) as exc:
        if isinstance(exc, SystemExit):
            raise
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"},
                         ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
