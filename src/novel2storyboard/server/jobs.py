"""任务占用先于报价复核；工作线程持有作品上下文直到核心运行结束。"""

from collections.abc import Callable
from threading import Lock, RLock, Thread

from novel2storyboard.observations.context import EmptyBatch, record_job
from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.llm import LLMClient
from novel2storyboard.pipeline.runner import rerun, run
from novel2storyboard.pipeline.store import RunStore
from novel2storyboard.server.client import make_server_client
from novel2storyboard.server.diagnostics import report as report_diagnostic
from novel2storyboard.server.dto import Issue
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.job_confirmation import Attempt, check_binding
from novel2storyboard.server.job_store import TERMINAL, JobRecord, JobStore
from novel2storyboard.server.models import JobSnapshot
from novel2storyboard.server.project_access import EXAMPLE_ID
from novel2storyboard.server.quotes import QuoteService

# 同进程即使意外创建两个管理器也不能并发付费；生产只有一个本地后端。
_PAID_SLOT = Lock()
_RUN_FAILED_MESSAGE = "本次运行未完成，请检查模型服务、费用上限和作品状态后重新报价。"


class JobManager:
    def __init__(
        self,
        quotes: QuoteService,
        *,
        client_factory: Callable[[PipelineConfig], LLMClient] = make_server_client,
    ):
        self.quotes = quotes
        self.quotes.is_busy = _PAID_SLOT.locked
        self.client_factory = client_factory
        self.on_boundary: Callable[[str], None] = lambda project_id: None
        self.store = JobStore(quotes.projects.root / "jobs", project_cost=self._project_cost)
        self._guard = RLock()
        self._attempts: dict[str, Attempt] = {}
        self._active: Attempt | None = None

    def _project_cost(self, project_id: str) -> float:
        index = self.quotes.projects.index
        return RunStore(index.directory(index.record(project_id))).total_cost()

    def start(self, project_id: str, quote_id: str, request_id: str, force: bool) -> JobSnapshot:
        return self._confirmation(project_id, quote_id, request_id, force, resolve_only=False)

    def resolve(self, project_id: str, quote_id: str, request_id: str, force: bool) -> JobSnapshot:
        """回执丢失后查证原请求；只找回已有作业，未登记时原子撤回旧报价。"""
        return self._confirmation(project_id, quote_id, request_id, force, resolve_only=True)

    def _confirmation(
        self, project_id: str, quote_id: str, request_id: str, force: bool, *, resolve_only: bool
    ) -> JobSnapshot:
        if project_id == EXAMPLE_ID:
            raise ServiceError(
                403, "read_only_example", "projectId", "示例作品只供浏览，不能修改或运行。"
            )
        if not request_id.strip() or len(request_id) > 200:
            raise ServiceError(
                422, "invalid_request_id", "requestId", "请求编号不能为空或超过 200 字符。"
            )
        with self._guard:
            pending = self._attempts.get(request_id)
            if pending is not None:
                check_binding(pending, project_id, quote_id, force)
            else:
                saved = self.store.confirmed_snapshot(request_id, project_id, quote_id, force)
                if saved is not None:
                    return saved
                if resolve_only:
                    self.quotes.withdraw(quote_id, project_id)
                    raise ServiceError(
                        409, "job_not_started", "requestId", "本次任务未启动，请重新报价。"
                    )
                if not _PAID_SLOT.acquire(blocking=False):
                    raise ServiceError(
                        409, "job_busy", "requestId", "已有任务正在运行，请结束后再开始。"
                    )
                pending = Attempt(project_id, quote_id, force)
                self._attempts[request_id] = pending
                self._active = pending
                try:
                    Thread(target=self._work, args=(request_id, pending), daemon=True).start()
                except BaseException:
                    self._attempts.pop(request_id)
                    self._active = None
                    _PAID_SLOT.release()
                    raise
        # 只等待报价复核和初始快照落盘，不等待任何模型请求。
        pending.ready.wait()
        if pending.error:
            raise pending.error
        return self.snapshot(pending.job_id)

    def _work(self, request_id: str, attempt: Attempt) -> None:
        created, batch = False, EmptyBatch()
        final_changes = None
        try:
            request = self.quotes.request_for(attempt.quote_id, attempt.project_id)
            with self.quotes.validate(
                attempt.quote_id, attempt.project_id, request, force=attempt.force
            ) as confirmed:
                self._publish_boundary(attempt.project_id)
                before = confirmed.store.total_cost()
                snapshot = JobSnapshot(
                    job_id=attempt.job_id,
                    project_id=attempt.project_id,
                    action=request.action,
                    state="starting",
                    current_key=None,
                    last_seq=0,
                    ran=[],
                    skipped=[],
                    spent_yuan=0,
                    stopped_at=None,
                    message="已确认报价，准备运行。",
                    issues=[],
                )
                self.store.add(
                    JobRecord(
                        request_id=request_id,
                        quote_id=attempt.quote_id,
                        force=attempt.force,
                        snapshot=snapshot,
                        spent_before=before,
                    )
                )
                created = True
                attempt.ready.set()
                try:
                    with record_job(self.quotes.projects.root, snapshot) as batch:
                        client = self.client_factory(confirmed.config)
                        batch.start_for_client(client)
                        progress = lambda key, phase: self._progress(
                            attempt, key, phase, confirmed.store.total_cost() - before
                        )
                        options = {
                            "approve_cost": confirmed.approve_cost,
                            "on_progress": progress,
                            "should_cancel": attempt.stop.is_set,
                        }
                        if request.action == "run":
                            report = run(
                                confirmed.store,
                                client,
                                confirmed.config,
                                estimate_scope="next_gate",
                                **options,
                            )
                        else:
                            report = rerun(
                                confirmed.store,
                                request.key,
                                client,
                                confirmed.config,
                                force=attempt.force,
                                **options,
                            )
                        if report.stopped_at == "cancelled":
                            state, message = "cancelled", "已在当前产物保存后停止。"
                        elif (
                            request.action == "run"
                            and report.stopped_at in {"review1", "review2", "done"}
                        ) or (request.action == "rerun" and request.key in report.ran):
                            state, message = "finished", "本次运行已完成，已生成内容可供审核。"
                        else:
                            state, message = "failed", _RUN_FAILED_MESSAGE
                    issues = (
                        []
                        if state != "failed"
                        else [Issue(code="run_failed", where="jobId", message=message)]
                    )
                    final_changes = {
                        "state": state,
                        "current_key": None,
                        "ran": report.ran,
                        "skipped": report.skipped,
                        "spent_yuan": confirmed.store.total_cost() - before,
                        "stopped_at": report.stopped_at,
                        "message": message,
                        "issues": issues,
                    }
                except Exception as exc:  # noqa: BLE001 — 后台线程异常转固定中文并释放占用。
                    report_diagnostic("job_failed")
                    issues = (
                        exc.issues
                        if isinstance(exc, ServiceError)
                        else [
                            Issue(
                                code="run_failed",
                                where="jobId",
                                message="运行中发生问题，已保存的产物和费用保留，请检查后重新报价。",
                            )
                        ]
                    )
                    final_changes = {
                        "state": "failed",
                        "current_key": None,
                        "spent_yuan": confirmed.store.total_cost() - before,
                        "message": issues[0].message,
                        "issues": issues,
                    }
                finally:
                    self._publish_boundary(attempt.project_id)
        except Exception as exc:  # noqa: BLE001 — 后台线程异常转固定中文并释放占用。
            if not isinstance(exc, ServiceError):
                report_diagnostic("job_failed")
            if not created:
                attempt.error = (
                    exc
                    if isinstance(exc, ServiceError)
                    else ServiceError(
                        500, "job_start_failed", "jobId", "无法启动任务，请检查应用数据后重新报价。"
                    )
                )
            final_changes = None
        finally:
            with self._guard:
                # 终态发布前释放作品锁和付费占用；新任务等发布完毕，重复请求可查原记录。
                _PAID_SLOT.release()
                try:
                    if created:
                        self._publish_terminal(attempt.job_id, final_changes)
                        batch.finish_job(lambda: self.snapshot(attempt.job_id))
                finally:
                    self._attempts.pop(request_id, None)
                    self._active = None
                    attempt.done.set()
                    attempt.ready.set()

    def _publish_terminal(self, job_id: str, changes: dict | None) -> None:
        if changes is not None:
            try:
                self.store.update(job_id, changes["state"], **changes)
                return
            except Exception:  # noqa: BLE001, S110 — 终态无法落盘时仍需通知订阅者。
                pass
        self.store.interrupt_in_memory(job_id)

    def _publish_boundary(self, project_id: str) -> None:
        try:
            self.on_boundary(project_id)
        except Exception:  # noqa: BLE001, S110 — 只读快照故障不能中断生成或改变任务结果。
            pass

    def _progress(self, attempt: Attempt, key: str, phase: str, spent: float) -> None:
        if phase == "done":
            self._publish_boundary(attempt.project_id)
        with self.store.lock:
            snapshot = self.snapshot(attempt.job_id)
            state = "stop_requested" if attempt.stop.is_set() else "running"
            ran = snapshot.ran + ([key] if phase == "done" else [])
            self.store.update(
                attempt.job_id,
                phase,
                state=state,
                current_key=key if phase == "start" else None,
                ran=ran,
                spent_yuan=spent,
                message="当前产物已保存。" if phase == "done" else "正在生成当前产物。",
            )

    def snapshot(self, job_id: str) -> JobSnapshot:
        return self.store.get(job_id).snapshot

    def current(self, project_id: str) -> JobSnapshot | None:
        with self.store.lock:
            return next(
                (
                    r.snapshot.model_copy(deep=True)
                    for r in self.store.records.values()
                    if r.snapshot.project_id == project_id and r.snapshot.state not in TERMINAL
                ),
                None,
            )

    def cancel(self, job_id: str) -> JobSnapshot:
        with self._guard, self.store.lock:
            snapshot = self.snapshot(job_id)
            if snapshot.state in TERMINAL or snapshot.state == "stop_requested":
                return snapshot
            if self._active is not None and self._active.job_id == job_id:
                self._active.stop.set()
                return self.store.update(
                    job_id,
                    "stop_requested",
                    state="stop_requested",
                    message="已请求停止，当前产物完成并保存后停下。",
                )
            return snapshot

    def wait(self, job_id: str, *, timeout: float = 5) -> JobSnapshot:
        """测试和后续退出协调使用；超时不改变任务，也不会自动重跑。"""
        with self._guard:
            attempt = self._active
        if attempt is not None and attempt.job_id == job_id and not attempt.done.wait(timeout):
            raise TimeoutError("任务尚未结束。")
        return self.snapshot(job_id)
