"""chaos / workflow 命令行入口。"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from . import FRAMEWORK_HOME, __version__
from .checks import run_gate
from .config import load_bundle
from .events import EventLog
from .git_worktree import WorktreeManager, is_git_repo
from .policy.artifact_validator import extract_section
from .report import write as write_report
from .schema_check import BACKEND as SCHEMA_BACKEND
from .schema_check import load_schema, validate as validate_schema
from .task_manager import TaskManager, TransitionRefused
from .util import ChaosError, write_yaml

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2


# ---------------------------------------------------------------- 输出
def _emit(payload, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2))


class Ctx:
    def __init__(self, args):
        self.args = args
        self.root = Path(args.root or os.environ.get("CHAOS_FLOW_PROJECT_ROOT") or Path.cwd()).resolve()
        self.json = bool(getattr(args, "json", False))

    def bundle(self):
        return load_bundle(self.root)

    def manager(self) -> TaskManager:
        return TaskManager(self.bundle())


# ---------------------------------------------------------------- init
def cmd_init(ctx: Ctx) -> int:
    args = ctx.args
    root = ctx.root if not args.path else Path(args.path).resolve()
    created: list[str] = []
    for rel in (".workflow/tasks", ".workflow/state", ".workflow/logs", ".workflow/reports"):
        path = root / rel
        path.mkdir(parents=True, exist_ok=True)
        created.append(rel)

    project_cfg = root / ".workflow/project.yaml"
    if project_cfg.exists() and not args.force:
        print(f"{project_cfg} 已存在，跳过（--force 覆盖）")
    else:
        data = {
            "project": {
                "id": args.project_id or root.name,
                "name": args.name or root.name,
                "type": args.project_type or "application",
            },
            "workflow": {"autonomous": True, "git": {"auto_commit": False, "auto_push": False, "auto_merge": False}},
            "memory": {"enabled": True, "project_isolation": True, "auto_retrieve": True, "auto_extract": True},
        }
        write_yaml(project_cfg, data)
        created.append(".workflow/project.yaml")

    if args.with_codex_templates:
        tpl = FRAMEWORK_HOME / "project-templates"
        for src in tpl.rglob("*"):
            if src.is_dir():
                continue
            rel_path = src.relative_to(tpl)
            dest = root / rel_path
            if dest.exists() and not args.force:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            created.append(str(rel_path))

    _emit({"root": str(root), "created": created}, ctx.json)
    return EXIT_OK


# ---------------------------------------------------------------- new
def cmd_new(ctx: Ctx) -> int:
    args = ctx.args
    mgr = ctx.manager()
    factors = {}
    for item in args.factor or []:
        key, _, value = item.partition("=")
        if not key or not value:
            raise ChaosError(f"--factor 需要 key=value 形式，收到 {item!r}")
        factors[key.strip()] = value.strip()
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]
    criteria = [c.strip() for c in (args.criteria or "").split(";") if c.strip()]
    mitigations = [m.strip() for m in (args.mitigation or []) if m.strip()]
    task = mgr.create(
        args.title,
        task_type=args.type,
        description=args.description,
        tags=tags,
        factors=factors or None,
        acceptance_criteria=criteria,
        mitigation=mitigations,
        agent=args.agent,
    )
    payload = mgr.summary(task)
    if ctx.json:
        _emit(payload, True)
        return EXIT_OK
    risk = payload["risk"]
    print(f"已创建 {task.id}：{task.title}")
    print(f"  目录：{task.dir}")
    print(f"  风险：{risk['level']}（score {risk['score']}）" + ("  需要人工审批" if risk.get("approval_required") else ""))
    for line in payload["next"]:
        print(f"  下一步：{line}")
    return EXIT_OK


# ---------------------------------------------------------------- list / status
def cmd_list(ctx: Ctx) -> int:
    mgr = ctx.manager()
    tasks = mgr.list(status=ctx.args.status)
    rows = [
        {
            "id": t.id,
            "status": t.status,
            "type": t.type,
            "risk": (t.risk or {}).get("level"),
            "score": (t.risk or {}).get("score"),
            "title": t.title,
        }
        for t in tasks
    ]
    if ctx.json:
        _emit(rows, True)
        return EXIT_OK
    if not rows:
        print("没有任务。用 `chaos new \"标题\"` 创建。")
        return EXIT_OK
    print(f"{'ID':<10}{'状态':<16}{'风险':<6}{'得分':<7}{'类型':<20}标题")
    for r in rows:
        print(f"{r['id']:<10}{r['status']:<16}{str(r['risk']):<6}{str(r['score']):<7}{r['type']:<20}{r['title']}")
    return EXIT_OK


def cmd_status(ctx: Ctx) -> int:
    mgr = ctx.manager()
    task = mgr.load(ctx.args.task_id)
    payload = mgr.summary(task)
    payload["checkpoints"] = [
        {"state": (g).get("after"), "name": name}
        for name, g in (mgr.bundle.workflow.get("gates") or {}).items()
    ]
    payload["approval"] = mgr.approvals.load(task.id)
    payload["events"] = len(mgr.events.read(task.id))
    if ctx.json:
        _emit(payload, True)
        return EXIT_OK
    print(f"{task.id} · {task.title}")
    print(f"  状态：{task.status}   类型：{task.type}")
    print(f"  风险：{(task.risk or {}).get('level')}（score {(task.risk or {}).get('score')}）")
    approval = payload["approval"]
    if approval:
        print(f"  审批：{approval.get('status')} — {approval.get('reason')}")
    print(f"  产物：{', '.join(payload['artifacts']) or '（暂无）'}")
    if payload["execution"].get("history"):
        print("  轨迹：")
        for item in payload["execution"]["history"]:
            print(f"    {item.get('at')} {item.get('from')} → {item.get('to')} ({item.get('reason') or '-'})")
    for line in payload["next"]:
        print(f"  下一步：{line}")
    return EXIT_OK


# ---------------------------------------------------------------- transition / next
def cmd_transition(ctx: Ctx) -> int:
    args = ctx.args
    mgr = ctx.manager()
    try:
        task, result = mgr.transition(args.task_id, args.state, agent=args.agent, reason=args.reason)
    except TransitionRefused as exc:
        if ctx.json:
            _emit({"task_id": args.task_id, "allowed": False, **exc.result.to_dict()}, True)
        else:
            print(str(exc))
        return EXIT_FAIL
    if ctx.json:
        _emit({"task_id": task.id, "status": task.status, "allowed": True, "reasons": result.reasons}, True)
    else:
        print(f"{task.id}：{args.task_id == task.id and ''}{task.status}  ✔ {', '.join(result.reasons) or 'ok'}")
        for line in mgr.next_actions(task):
            print(f"  下一步：{line}")
    return EXIT_OK


def cmd_next(ctx: Ctx) -> int:
    args = ctx.args
    mgr = ctx.manager()
    task = mgr.load(args.task_id)
    flow_next = mgr.state_machine.flow_next(task.type, task.status)
    if task.status == "WAITING_APPROVAL" and mgr.approvals.is_pending(task.id):
        print("审批尚未结束，先 `chaos approve` 再推进。")
        return EXIT_FAIL
    if not flow_next:
        print(f"{task.id} 当前 {task.status}，按 {task.type} 流程没有下一阶段。")
        for line in mgr.next_actions(task):
            print(f"  {line}")
        return EXIT_OK
    if not args.apply:
        print(f"{task.id}：{task.status} → {flow_next}")
        for line in mgr.next_actions(task):
            print(f"  {line}")
        print("  加 --apply 执行流转。")
        return EXIT_OK
    try:
        task, result = mgr.transition(task.id, flow_next, agent=args.agent, reason=args.reason)
    except TransitionRefused as exc:
        print(str(exc))
        return EXIT_FAIL
    if ctx.json:
        _emit({"task_id": task.id, "status": task.status, "reasons": result.reasons}, True)
    else:
        print(f"{task.id} → {task.status}  ✔")
        for line in mgr.next_actions(task):
            print(f"  下一步：{line}")
    return EXIT_OK


# ---------------------------------------------------------------- gate
def cmd_gate(ctx: Ctx) -> int:
    args = ctx.args
    mgr = ctx.manager()
    task = mgr.load(args.task_id)
    gates = mgr.bundle.workflow.get("gates") or {}
    if args.gate:
        names = [args.gate]
    else:
        names = [name for name, g in gates.items() if g.get("after") == task.status]
    if not names:
        print(f"{task.id} 当前状态 {task.status} 上没有配置门禁。")
        return EXIT_OK

    ok_all = True
    payload = []
    for name in names:
        try:
            passed, results = run_gate(task, mgr, name)
        except KeyError as exc:
            print(str(exc))
            return EXIT_USAGE
        ok_all = ok_all and passed
        payload.append({"gate": name, "passed": passed, "checks": [r.to_dict() for r in results]})
        if not ctx.json:
            print(f"门禁 {name}：{'PASS' if passed else 'FAIL'}")
            for r in results:
                mark = "✔" if r.passed else ("△" if r.advisory else "✘")
                tag = "（报告项，不拦截）" if r.advisory else ""
                print(f"  {mark} {r.name}: {r.detail}{tag}")
        mgr.events.append(
            "gate.passed" if passed else "gate.failed",
            task_id=task.id,
            agent=args.agent,
            stage=task.status,
            risk_level=task.risk.get("level"),
            result="success" if passed else "failure",
            details={"gate": name, "checks": [r.to_dict() for r in results]},
        )
    if ctx.json:
        _emit(payload, True)
    return EXIT_OK if ok_all else EXIT_FAIL


# ---------------------------------------------------------------- quality
def cmd_quality(ctx: Ctx) -> int:
    """统一运行 ruff/mypy/coverage，CI 与 gate 同口径。"""
    from .quality import reason, run_coverage, run_tool

    quality = ctx.bundle().workflow.get("quality") or {}
    if not quality:
        print("错误：workflow.quality 未配置", file=sys.stderr)
        return EXIT_USAGE
    cwd = ctx.root

    action = ctx.args.quality_action
    if action in ("lint", "type"):
        run = run_tool(action, quality, cwd=cwd)
        code = EXIT_OK if run.available and run.returncode == 0 else EXIT_FAIL
        payload = {
            "tool": run.tool,
            "argv": list(run.argv),
            "returncode": run.returncode,
            "available": run.available,
            "reason": reason(run),
            "stdout": run.stdout,
            "stderr": run.stderr,
        }
        if ctx.json:
            _emit(payload, True)
        else:
            print(f"{run.tool}: {'PASS' if code == EXIT_OK else 'FAIL'} (rc={run.returncode})")
            if run.stdout:
                print(run.stdout.rstrip())
            if run.stderr:
                print(run.stderr.rstrip(), file=sys.stderr)
        return code

    if action == "coverage":
        run, report = run_coverage(quality, cwd=cwd)
        ok = run.available and run.returncode == 0 and report.available and report.returncode == 0
        payload = {
            "run": {"argv": list(run.argv), "returncode": run.returncode,
                    "available": run.available, "reason": reason(run),
                    "stdout": run.stdout, "stderr": run.stderr},
            "report": {"argv": list(report.argv), "returncode": report.returncode,
                       "available": report.available, "reason": reason(report),
                       "stdout": report.stdout, "stderr": report.stderr},
        }
        if ctx.json:
            _emit(payload, True)
        else:
            print(run.stdout.rstrip())
            print(report.stdout.rstrip())
            if report.stderr:
                print(report.stderr.rstrip(), file=sys.stderr)
        return EXIT_OK if ok else EXIT_FAIL

    print(f"未知 quality 子命令 {action}", file=sys.stderr)
    return EXIT_USAGE


# ---------------------------------------------------------------- panel
def cmd_panel(ctx: Ctx) -> int:
    """启动本地可视化面板（薄壳：只做参数转发，逻辑在 panel 包）。"""
    from .panel import run_panel

    return run_panel(
        ctx.root,
        examples=bool(ctx.args.examples),
        host=str(ctx.args.host),
        port=int(ctx.args.port),
        open_browser=not ctx.args.no_open,
    )


# ---------------------------------------------------------------- risk
def cmd_risk(ctx: Ctx) -> int:
    args = ctx.args
    mgr = ctx.manager()
    if args.task_id:
        task = mgr.load(args.task_id)
        base_tags = list(task.data["request"].get("tags") or [])
        base_factors = dict(task.risk.get("factors") or {})
    else:
        task = None
        base_tags, base_factors = [], {}
    factors = dict(base_factors)
    for item in args.factor or []:
        key, _, value = item.partition("=")
        if not key or not value:
            raise ChaosError(f"--factor 需要 key=value，收到 {item!r}")
        factors[key.strip()] = value.strip()
    tags = base_tags + [t.strip() for t in (args.tag or []) if t.strip()]
    mitigations = [m.strip() for m in (args.mitigation or []) if m.strip()]
    if not mitigations and task:
        mitigations = list(task.risk.get("mitigation") or [])
    assessment = mgr.risk_engine.assess(
        factors=factors or None, tags=tags, reasons=args.reason or None, mitigation=mitigations
    )
    payload = assessment.to_dict()
    if task and args.write:
        task.data["risk"].update(
            {
                "level": assessment.level,
                "score": assessment.score,
                "factors": assessment.factors,
                "reasons": assessment.reasons,
                "approval_required": assessment.approval_required,
                "approval": assessment.approval,
                "mitigation": assessment.mitigation,
            }
        )
        mgr.save(task)
        mgr.events.append(
            "risk.assessed",
            task_id=task.id,
            agent=args.agent or "risk-engine",
            stage=task.status,
            risk_level=assessment.level,
            details={"score": assessment.score, "tags": tags},
        )
        payload["written"] = str(task.dir / "task.yaml")
    if ctx.json:
        _emit(payload, True)
        return EXIT_OK
    print(f"风险等级：{assessment.level}  得分：{assessment.score}")
    print("因子：" + "、".join(f"{k}={v}" for k, v in assessment.factors.items()))
    for reason in assessment.reasons:
        print(f"  · {reason}")
    print(f"审批：{'需要' if assessment.approval_required else '不需要'} — {assessment.approval.get('reason')}")
    return EXIT_OK


# ---------------------------------------------------------------- approve
def cmd_approve(ctx: Ctx) -> int:
    args = ctx.args
    if not (args.grant or args.reject):
        raise ChaosError("必须指定 --grant 或 --reject")
    mgr = ctx.manager()
    status = "GRANTED" if args.grant else "REJECTED"
    record = mgr.decide_approval(args.task_id, status, by=args.by, note=args.note)
    if ctx.json:
        _emit(record, True)
        return EXIT_OK
    print(f"{args.task_id}：{record['status']}（{record.get('decided_by')}）")
    if record.get("note"):
        print(f"  备注：{record['note']}")
    print("  继续：chaos next " + args.task_id + " --apply")
    return EXIT_OK


# ---------------------------------------------------------------- report / events
def cmd_report(ctx: Ctx) -> int:
    args = ctx.args
    mgr = ctx.manager()
    task = mgr.load(args.task_id)
    path = write_report(task, mgr, Path(args.out) if args.out else None)
    if ctx.json:
        _emit({"path": str(path)}, True)
    else:
        print(f"报告已写入 {path}")
        print(path.read_text(encoding="utf-8"))
    return EXIT_OK


def cmd_events(ctx: Ctx) -> int:
    args = ctx.args
    mgr = ctx.manager()
    log = EventLog(mgr.logs_dir / "events.jsonl")
    if args.stats:
        _emit(log.stats(), ctx.json)
        return EXIT_OK
    records = log.read(args.task_id)
    if ctx.json:
        _emit(records, True)
        return EXIT_OK
    for r in records:
        print(f"{r.get('timestamp')}  {r.get('task_id')}  {r.get('event_type'):<18}{r.get('result'):<8}{r.get('agent') or '-'}")
    if not records:
        print("（无事件）")
    return EXIT_OK


# ---------------------------------------------------------------- validate
def cmd_validate(ctx: Ctx) -> int:
    problems: list[str] = []
    notes: list[str] = []
    try:
        bundle = ctx.bundle()
    except ChaosError as exc:
        print(f"配置加载失败：{exc}")
        return EXIT_USAGE
    problems.extend(bundle.warnings if bundle.root is None else [w for w in bundle.warnings if "未找到" not in w])

    tpl_dir = FRAMEWORK_HOME / "templates"
    for state, artifacts in bundle.artifact_requirements().items():
        for name in artifacts:
            tpl = tpl_dir / name
            if not tpl.exists():
                problems.append(f"缺少模板 templates/{name}（{state} 阶段的必需产物）")
                continue
            text = tpl.read_text(encoding="utf-8")
            for section in bundle.artifact_sections().get(name, []):
                sec = extract_section(text, section)
                if sec.code != "ok":
                    problems.append(
                        f"templates/{name} 的章节「{section}」{sec.code}，但门禁要求它"
                    )
    for schema_file in sorted((FRAMEWORK_HOME / "schemas").glob("*.json")):
        try:
            load_schema(schema_file.name.replace(".schema.json", ""))
        except ChaosError as exc:
            problems.append(str(exc))

    if bundle.root and (bundle.root / ".workflow/tasks").exists():
        mgr = TaskManager(bundle)
        for task in mgr.list():
            for err in validate_schema(task.data, "task", label=task.id):
                problems.append(f"{task.id} task.yaml: {err}")
        notes.append(f"已校验 {len(mgr.list())} 个任务的 task.yaml")

    notes.insert(0, f"JSON Schema 后端：{SCHEMA_BACKEND}")
    notes.insert(1, f"框架目录：{FRAMEWORK_HOME}")
    payload = {"ok": not problems, "problems": problems, "notes": notes}
    if ctx.json:
        _emit(payload, True)
    else:
        for note in notes:
            print(f"· {note}")
        if problems:
            print("发现问题：")
            for p in problems:
                print(f"  ✘ {p}")
        else:
            print("✔ 配置、模板、schema、任务文件自洽")
    return EXIT_OK if not problems else EXIT_FAIL


def cmd_template(ctx: Ctx) -> int:
    name = ctx.args.name
    if not name.endswith(".md"):
        name += ".md"
    path = FRAMEWORK_HOME / "templates" / name
    if not path.exists():
        available = sorted(p.name for p in (FRAMEWORK_HOME / "templates").glob("*.md"))
        raise ChaosError(f"没有模板 {name}。可用：{', '.join(available)}")
    text = path.read_text(encoding="utf-8")
    if ctx.args.out:
        out = Path(ctx.args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"已写入 {out}")
    else:
        sys.stdout.write(text)
    return EXIT_OK


# ---------------------------------------------------------------- memory
def _memory_service(ctx: Ctx):
    os.environ.setdefault("CHAOS_FLOW_PROJECT_ROOT", str(ctx.root))
    from .memory.server import MemoryService

    return MemoryService(ctx.root)


def cmd_memory(ctx: Ctx) -> int:
    args = ctx.args
    service = _memory_service(ctx)
    if args.mem_action == "search":
        hits = service.search_engine.search(
            service.project_id,
            args.query,
            limit=args.limit,
            types=list(args.types or []) or None,
            include_superseded=args.include_superseded,
        )
        payload = [h.to_dict() for h in hits]
        if ctx.json:
            _emit(payload, True)
            return EXIT_OK
        if not hits:
            print("没有命中记忆。")
            return EXIT_OK
        for hit in hits:
            mem = hit.memory
            print(f"[{hit.score:.3f}] {mem['type']} · {mem['title']}  ({mem['status']}, id={mem['id']})")
            print(f"       {mem['content'][:160].replace(chr(10), ' ')}…")
        return EXIT_OK
    if args.mem_action == "get":
        mem = service.db.get(args.id)
        if mem is None:
            raise ChaosError(f"记忆 {args.id} 不存在")
        mem["feedback"] = service.db.feedback_for(args.id)
        _emit(mem, True)
        return EXIT_OK
    if args.mem_action == "create":
        result = service.curator.propose(
            project_id=service.project_id,
            type=args.type,
            title=args.title,
            content=args.content,
            confidence=args.confidence,
            importance=args.importance,
            source_task_id=args.source_task_id,
            source_file=args.source_file,
            tags=[t.strip() for t in (args.tags or "").split(",") if t.strip()],
        )
        _emit(result.to_dict(), ctx.json)
        return EXIT_OK
    if args.mem_action == "update":
        fields = {k: v for k, v in (("title", args.title), ("content", args.content), ("status", args.status)) if v}
        mem = service.db.update(args.id, **fields)
        if args.tags:
            service.db.set_tags(args.id, [t.strip() for t in args.tags.split(",") if t.strip()])
            mem = service.db.get(args.id) or mem
        if args.note:
            service.db.add_feedback(args.id, "update", args.note)
        _emit(mem, True)
        return EXIT_OK
    if args.mem_action == "supersede":
        _emit(service.curator.supersede(args.id, by_id=args.by, reason=args.reason), True)
        return EXIT_OK
    if args.mem_action == "invalidate":
        _emit(service.curator.invalidate(args.id, reason=args.reason), True)
        return EXIT_OK
    if args.mem_action == "verify":
        _emit(service.curator.verify(args.id, note=args.note), True)
        return EXIT_OK
    if args.mem_action == "feedback":
        fid = service.curator.feedback(args.id, args.action, args.reason)
        _emit({"feedback_id": fid}, True)
        return EXIT_OK
    if args.mem_action == "list":
        rows = service.db.list(
            project_id=service.project_id, type=args.type, status=args.status, limit=args.limit
        )
        if ctx.json:
            _emit(rows, True)
            return EXIT_OK
        for mem in rows:
            print(f"{mem['id']}  {mem['status']:<11}{mem['type']:<14}{mem['title']}")
        if not rows:
            print("（无记忆）")
        return EXIT_OK
    if args.mem_action == "export":
        out = Path(args.out) if args.out else service.export_dir
        path = service.curator.export_markdown(service.project_id, out)
        print(f"已导出 {path}")
        return EXIT_OK
    if args.mem_action == "stats":
        _emit(service.db.stats(service.project_id), ctx.json)
        return EXIT_OK
    raise ChaosError(f"未知 memory 子命令 {args.mem_action}")


# ---------------------------------------------------------------- worktree
def cmd_worktree(ctx: Ctx) -> int:
    args = ctx.args
    bundle = ctx.bundle()
    base_dir = Path(args.base_dir) if args.base_dir else bundle.path_for("worktrees_dir", ".workflow/worktrees")
    wm = WorktreeManager(ctx.root, base_dir)
    if args.wt_action == "create":
        if not is_git_repo(ctx.root):
            raise ChaosError(f"{ctx.root} 不是 git 仓库")
        wt = wm.create(args.task_id, args.role, base_branch=args.base_branch)
        _emit({"path": str(wt.path), "branch": wt.branch}, ctx.json)
        return EXIT_OK
    if args.wt_action == "list":
        _emit(wm.list(), ctx.json)
        return EXIT_OK
    if args.wt_action == "remove":
        wm.remove(args.task_id, args.role, delete_branch=args.delete_branch)
        print(f"已移除 {args.task_id}-{args.role}")
        return EXIT_OK
    raise ChaosError(f"未知 worktree 子命令 {args.wt_action}")


# ---------------------------------------------------------------- install
def cmd_install(ctx: Ctx) -> int:
    args = ctx.args
    codex_home = Path(args.codex_home).expanduser() if args.codex_home else Path.home() / ".codex"
    agents_skills = Path(args.skills_home).expanduser() if args.skills_home else Path.home() / ".agents" / "skills"
    plan: list[tuple[Path, Path]] = [
        (FRAMEWORK_HOME / "codex/global/AGENTS.md", codex_home / "AGENTS.md"),
        (FRAMEWORK_HOME / "codex/global/config.toml", codex_home / "config.toml"),
    ]
    for agent in sorted((FRAMEWORK_HOME / "codex/global/agents").glob("*.toml")):
        plan.append((agent, codex_home / "agents" / agent.name))
    for skill_dir in sorted((FRAMEWORK_HOME / "codex/skills").iterdir()):
        if skill_dir.is_dir():
            plan.append((skill_dir / "SKILL.md", agents_skills / skill_dir.name / "SKILL.md"))

    if args.dry_run:
        for src, dest in plan:
            print(f"{src.relative_to(FRAMEWORK_HOME)} -> {dest}")
        return EXIT_OK

    copied = []
    skipped = []
    for src, dest in plan:
        if dest.exists() and not args.force:
            skipped.append(str(dest))
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        copied.append(str(dest))
    payload = {"copied": copied, "skipped": skipped}
    if ctx.json:
        _emit(payload, True)
    else:
        print(f"已安装 {len(copied)} 个文件；跳过 {len(skipped)} 个已存在文件（--force 覆盖）")
        for path in skipped:
            print(f"  跳过 {path}")
    return EXIT_OK


# ---------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chaos",
        description=f"chaos-flow {__version__} · 自主受控的软件研发工作流",
    )
    parser.add_argument("--root", help="项目根目录（默认 $CHAOS_FLOW_PROJECT_ROOT 或当前目录）")
    parser.add_argument(
        "--json",
        action="store_true",
        default=None,
        help="机器可读输出（放在子命令前后都可以）",
    )
    parser.add_argument("--version", action="version", version=f"chaos-flow {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="在项目里初始化 .workflow")
    p.add_argument("--path")
    p.add_argument("--project-id")
    p.add_argument("--name")
    p.add_argument("--project-type", default="application")
    p.add_argument("--with-codex-templates", action="store_true", help="同时铺开项目级 AGENTS.md/.codex/.agents")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("new", help="创建研发任务")
    p.add_argument("title")
    p.add_argument("--type", default="feature", choices=["feature", "bugfix", "refactor", "architecture", "debugging", "dependency_upgrade", "chore"])
    p.add_argument("--description")
    p.add_argument("--tags", help="逗号分隔，用于触发风险硬规则")
    p.add_argument("--criteria", help="验收条件，分号分隔")
    p.add_argument("--factor", action="append", help="风险因子 key=low|medium|high，可重复")
    p.add_argument("--mitigation", action="append", help="缓解措施，可重复；R2/R3 必须有")
    p.add_argument("--agent", default="orchestrator")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("list", help="列出任务")
    p.add_argument("--status")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("status", help="查看任务详情与下一步")
    p.add_argument("task_id")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("transition", help="状态流转（受门禁约束）")
    p.add_argument("task_id")
    p.add_argument("state")
    p.add_argument("--reason")
    p.add_argument("--agent")
    p.set_defaults(func=cmd_transition)

    p = sub.add_parser("next", help="按任务类型的流程推进到下一阶段")
    p.add_argument("task_id")
    p.add_argument("--apply", action="store_true", help="真正执行流转")
    p.add_argument("--reason")
    p.add_argument("--agent")
    p.set_defaults(func=cmd_next)

    p = sub.add_parser("gate", help="运行质量门禁")
    p.add_argument("task_id")
    p.add_argument("--gate", help="门禁名（默认跑当前状态上的门禁）")
    p.add_argument("--agent")
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("quality", help="运行质量工具（lint/type/coverage）")
    qs = p.add_subparsers(dest="quality_action", required=True)
    qs.add_parser("lint", help="ruff check")
    qs.add_parser("type", help="mypy")
    qs.add_parser("coverage", help="coverage run + report")
    p.set_defaults(func=cmd_quality)

    p = sub.add_parser("panel", help="本地可视化面板（只读，仅绑定回环地址）")
    p.add_argument("--examples", action="store_true", help="使用 examples/ 演示数据源（与 --root 同给时优先）")
    p.add_argument("--host", default="127.0.0.1", help="绑定地址：仅允许 127.0.0.1/::1/localhost")
    p.add_argument("--port", type=int, default=8765, help="端口（0 = 系统随机分配）")
    p.add_argument("--no-open", action="store_true", help="不自动打开浏览器")
    p.set_defaults(func=cmd_panel)

    p = sub.add_parser("risk", help="评估/重评风险")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--factor", action="append")
    p.add_argument("--tag", action="append")
    p.add_argument("--reason", action="append")
    p.add_argument("--mitigation", action="append", help="缓解措施，可重复")
    p.add_argument("--write", action="store_true", help="把结果写回 task.yaml")
    p.add_argument("--agent")
    p.set_defaults(func=cmd_risk)

    p = sub.add_parser("approve", help="批准或驳回")
    p.add_argument("task_id")
    p.add_argument("--grant", action="store_true")
    p.add_argument("--reject", action="store_true")
    p.add_argument("--note")
    p.add_argument("--by", default="user")
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("report", help="生成任务报告")
    p.add_argument("task_id")
    p.add_argument("--out")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("events", help="查看执行日志")
    p.add_argument("task_id", nargs="?")
    p.add_argument("--stats", action="store_true")
    p.set_defaults(func=cmd_events)

    p = sub.add_parser("validate", help="自检配置/模板/schema/任务文件")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("template", help="输出文档模板")
    p.add_argument("name")
    p.add_argument("--out")
    p.set_defaults(func=cmd_template)

    p = sub.add_parser("memory", help="项目记忆")
    mem_sub = p.add_subparsers(dest="mem_action", required=True)
    q = mem_sub.add_parser("search")
    q.add_argument("query")
    q.add_argument("--limit", type=int, default=8)
    q.add_argument("--types", action="append")
    q.add_argument("--include-superseded", action="store_true")
    q = mem_sub.add_parser("get")
    q.add_argument("id")
    q = mem_sub.add_parser("create")
    q.add_argument("--type", required=True, choices=["Architecture", "Decision", "Convention", "Bug", "Solution", "Constraint", "Lesson", "Environment"])
    q.add_argument("--title", required=True)
    q.add_argument("--content", required=True)
    q.add_argument("--confidence", type=float, default=0.5)
    q.add_argument("--importance", type=int, default=3)
    q.add_argument("--tags")
    q.add_argument("--source-task-id")
    q.add_argument("--source-file")
    q = mem_sub.add_parser("update")
    q.add_argument("id")
    q.add_argument("--title")
    q.add_argument("--content")
    q.add_argument("--status", choices=["PROPOSED", "VERIFIED", "SUPERSEDED", "INVALID"])
    q.add_argument("--tags")
    q.add_argument("--note")
    q = mem_sub.add_parser("supersede")
    q.add_argument("id")
    q.add_argument("--by")
    q.add_argument("--reason")
    q = mem_sub.add_parser("invalidate")
    q.add_argument("id")
    q.add_argument("--reason")
    q = mem_sub.add_parser("verify")
    q.add_argument("id")
    q.add_argument("--note")
    q = mem_sub.add_parser("feedback")
    q.add_argument("id")
    q.add_argument("action")
    q.add_argument("--reason")
    q = mem_sub.add_parser("list")
    q.add_argument("--type")
    q.add_argument("--status")
    q.add_argument("--limit", type=int, default=50)
    q = mem_sub.add_parser("export")
    q.add_argument("--out")
    q = mem_sub.add_parser("stats")
    p.set_defaults(func=cmd_memory)

    p = sub.add_parser("worktree", help="Git worktree 隔离")
    wt_sub = p.add_subparsers(dest="wt_action", required=True)
    q = wt_sub.add_parser("create")
    q.add_argument("task_id")
    q.add_argument("role")
    q.add_argument("--base-branch", default="main")
    q.add_argument("--base-dir")
    q = wt_sub.add_parser("list")
    q.add_argument("--base-dir")
    q = wt_sub.add_parser("remove")
    q.add_argument("task_id")
    q.add_argument("role")
    q.add_argument("--base-dir")
    q.add_argument("--delete-branch", action="store_true")
    p.set_defaults(func=cmd_worktree)

    p = sub.add_parser("install", help="把 Codex 资产安装到 ~/.codex 与 ~/.agents/skills")
    p.add_argument("--codex-home")
    p.add_argument("--skills-home")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_install)

    return parser


def _reconfigure_stdio() -> None:
    """入口一次性把 stdout/stderr 切到 UTF-8（Windows cp1252 产品级修复）。

    Windows 本地控制台默认 cp1252，print 中文/符号字符（✔ · ✘ 等）会抛
    UnicodeEncodeError 直接崩溃——CI 上已有 PYTHONIOENCODING=utf-8 兜底
    （双保险保留），本地用户没有这层，所以在这里修。errors="replace" 保证
    极端终端也不再因单字符失败。reconfigure 自 3.7 可用（requires-python
    >=3.10 无碍）；stdout 被测试/重定向换成 StringIO 等无该方法的对象时
    静默跳过。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass  # 流已关闭或环境不支持：保持原状，不阻断 CLI


def main(argv: list[str] | None = None) -> int:
    _reconfigure_stdio()
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    # --json 是全局选项：允许写在子命令之后，先把它提到前面再交给 argparse
    if "--json" in raw:
        raw = ["--json"] + [token for token in raw if token != "--json"]
    args = parser.parse_args(raw)
    ctx = Ctx(args)
    try:
        return int(args.func(ctx))
    except ChaosError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
