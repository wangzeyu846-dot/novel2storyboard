"""登记报价并在作品占用内复核；金额始终来自核心，客户端只提交报价 ID。"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Lock
from uuid import uuid4

from pydantic import TypeAdapter

from novel2storyboard.pipeline.config import PipelineConfig
from novel2storyboard.pipeline.cost import CostEstimate, estimate_cost, estimate_unit_cost
from novel2storyboard.pipeline.runner import human_changes
from novel2storyboard.pipeline.staleness import CHANGED_NOTE, REMOVED_NOTE, stale_units
from novel2storyboard.pipeline.store import RunStore, Status
from novel2storyboard.server.dto import Issue
from novel2storyboard.server.errors import ServiceError
from novel2storyboard.server.labels import artifact_label, human_change_labels
from novel2storyboard.server.models import CostQuote, QuoteLine, QuoteRequest
from novel2storyboard.server.projects import ProjectService
from novel2storyboard.server.quote_context import (
    ALLOWED_KEY_NAMES,
    QuoteContext,
    content_stamp,
    read_context,
)

_REQUEST = TypeAdapter(QuoteRequest)


def changed_quote() -> ServiceError:
    return ServiceError(409, "quote_changed", "quoteId", "作品或运行配置已变化，请重新报价并确认。")


@dataclass
class ConfirmedQuote:
    store: RunStore
    config: PipelineConfig
    quote: CostQuote

    def approve_cost(self, estimate: CostEstimate) -> bool:
        # 核心真正运行时再比较一次原始数值；小于一分钱的变化也不能被舍入吞掉。
        if (
            estimate.max_cost != self.quote.max_cost_yuan
            or estimate.expected_cost != self.quote.expected_cost_yuan
            or estimate.calls != self.quote.calls
            or estimate.max_calls != self.quote.max_calls
        ):
            raise changed_quote()
        return True


@dataclass
class _RegisteredQuote:
    quote: CostQuote
    stamp: str


class QuoteService:
    def __init__(self, projects: ProjectService, *, available_keys: frozenset[str] = frozenset()):
        self.projects = projects
        # 只接收启动方提供的存在性，不保存或读取密钥明文，也不按配置读取任意环境变量。
        self.available_keys = available_keys & ALLOWED_KEY_NAMES
        self._registered: dict[str, _RegisteredQuote] = {}
        self._guard = Lock()
        self.is_busy: Callable[[], bool] = lambda: False

    def _build(self, project_id: str, request: QuoteRequest) -> tuple[CostQuote, str, QuoteContext]:
        context = read_context(self.projects, project_id)
        store, source, config = context.store, context.source, context.config
        blocked: list[Issue] = []
        if request.action == "rerun":
            if request.key not in context.first_keys + context.second_keys:
                raise ServiceError(422, "invalid_artifact", "key", "请选择当前作品的有效产物。")
            if request.key in context.second_keys and not context.review1_current:
                blocked.append(
                    Issue(
                        code="review1_not_current",
                        where="projectId",
                        message="请先检查并确认审核点 1，再重新生成本集。",
                    )
                )
            estimate = estimate_unit_cost(source, config, request.key, store)
            keys, scope = [request.key], "unit"
        else:
            estimate = estimate_cost(source, store, config, scope="next_gate")
            scope = "review2" if context.review1_current else "review1"
            keys = context.first_keys + (context.second_keys if context.review1_current else [])
            keys = [
                key
                for key in keys
                if not store.exists(key) or store.state(key).status == Status.FAILED
            ]
        episode_ids = {k.split("/")[1] for k in keys if k.startswith(("n4/", "n5/"))}
        changes = [
            change
            for key in keys
            for change in human_change_labels(
                store,
                key,
                human_changes(store, key),
                include_episode=len(episode_ids) > 1,
            )
        ]
        detail = [estimate.detail]
        if scope == "review1":
            detail.append(
                "本次只到审核点 1：包含章节理解、设定库合并、剧情压缩与分集；不含免费预处理、人工确认、剧本、分镜、出图或评测。"
            )
        if not estimate.calls:
            scope = "none"
            message = (
                "当前没有待生成产物；已有过期产物需单独选择重新生成。"
                if context.review1_current
                else "第一段已完成，等待审核点 1 确认。"
            )
            detail.append(message)
            blocked.append(Issue(code="nothing_to_run", where="projectId", message=message))
        required = {config.model_for(line.node).api_key_env for line in estimate.lines}
        if required - self.available_keys:
            blocked.append(
                Issue(
                    code="missing_key",
                    where="settings",
                    message="请先在设置中填写所需模型服务的密钥，再确认运行。",
                )
            )
        for key, reason in stale_units(store):
            if key in context.second_keys:
                safe_reason = (
                    reason if reason in (CHANGED_NOTE, REMOVED_NOTE) else "上游内容或运行配置已变化"
                )
                detail.append(
                    f"{artifact_label(key)} 已过期：{safe_reason}。往下运行不会自动重新生成已有产物。"
                )
        detail.append(
            "最多调用次数只包含内容重试，不包含网络传输重试；费用为估算，不是供应商账单保证。"
        )
        if estimate.max_cost > config.max_cost_per_run:
            detail.append(
                "本次预计可能在到达审核点前因费用上限停止；最后一次已发生的调用仍可能使累计费用超过上限。"
            )
        quote = CostQuote(
            quote_id=str(uuid4()),
            project_id=project_id,
            request=request,
            scope=scope,
            calls=estimate.calls,
            max_calls=estimate.max_calls,
            expected_cost_yuan=estimate.expected_cost,
            max_cost_yuan=estimate.max_cost,
            run_limit_yuan=config.max_cost_per_run,
            lines=[
                QuoteLine(
                    node=line.node,
                    label=line.label,
                    model=line.model,
                    calls=line.calls,
                    max_calls=line.max_calls,
                    expected_cost_yuan=line.expected_cost,
                    max_cost_yuan=line.max_cost,
                )
                for line in estimate.lines
            ],
            detail="\n".join(detail),
            human_changes=changes,
            can_start=not blocked,
            blocked_issues=blocked,
        )
        return quote, content_stamp(store), context

    def estimate(self, project_id: str, request: QuoteRequest) -> CostQuote:
        request = _REQUEST.validate_python(request)
        with self.projects.access.write(project_id), self.projects.index.lock:
            quote, stamp, _ = self._build(project_id, request)
            with self._guard:
                self._registered[quote.quote_id] = _RegisteredQuote(
                    quote.model_copy(deep=True), stamp
                )
            # 忙态只影响对外展示；内部复核时任务已经持有自己的全局占用。
            if self.is_busy():
                quote.can_start = False
                quote.blocked_issues.append(
                    Issue(
                        code="job_busy",
                        where="projectId",
                        message="已有任务正在运行，请结束后再开始。",
                    )
                )
            return quote

    def request_for(self, quote_id: str, project_id: str) -> QuoteRequest:
        """运行操作仅从本实例已登记的报价读取，不接受页面另传动作。"""
        with self._guard:
            registered = self._registered.get(quote_id)
            if registered is None or registered.quote.project_id != project_id:
                raise changed_quote()
            return registered.quote.request.model_copy(deep=True)

    def withdraw(self, quote_id: str, project_id: str) -> None:
        """已查明任务尚未登记时，撤回报价，防止更迟到达的开始请求扣费。"""
        with self._guard:
            registered = self._registered.get(quote_id)
            if registered and registered.quote.project_id == project_id:
                del self._registered[quote_id]

    @contextmanager
    def validate(
        self, quote_id: str, project_id: str, request: QuoteRequest, *, force: bool = False
    ) -> Iterator[ConfirmedQuote]:
        """后续任务管理器须在此上下文中启动并完成运行，复核与执行之间不能释放作品占用。"""
        request = _REQUEST.validate_python(request)
        with self.projects.access.write(project_id):
            with self.projects.index.lock:
                with self._guard:
                    registered = self._registered.get(quote_id)
                if (
                    registered is None
                    or registered.quote.project_id != project_id
                    or registered.quote.request != request
                ):
                    raise changed_quote()
                current, stamp, context = self._build(project_id, request)
                original = registered.quote
                if (
                    stamp != registered.stamp
                    or current.max_cost_yuan != original.max_cost_yuan
                    or current.expected_cost_yuan != original.expected_cost_yuan
                    or current.human_changes != original.human_changes
                ):
                    raise changed_quote()
                if current.blocked_issues:
                    issue = current.blocked_issues[0]
                    raise ServiceError(409, issue.code, issue.where, issue.message)
                if original.human_changes and not force:
                    raise ServiceError(
                        409,
                        "human_changes",
                        "force",
                        "重新生成会覆盖已展示的人工修改，请确认后再运行。",
                    )
                confirmed = ConfirmedQuote(
                    context.store, context.config, original.model_copy(deep=True)
                )
            # 执行期间只保留同作品占用，不锁住其他作品的索引读取。
            yield confirmed
