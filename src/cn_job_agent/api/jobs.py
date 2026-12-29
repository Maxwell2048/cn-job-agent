"""Background work for the web API: job-graph runs and collections run in a
small thread pool, and every node update is kept as an event the browser
follows over Server-Sent Events."""
import threading
from collections import defaultdict
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from ..agents import collect as collect_module
from ..agents import discover as discover_module
from ..agents import explore as explore_module
from ..agents import runner
from ..agents import suggest as suggest_module


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def summarize_update(node, update):
    """A small, JSON-safe event for one graph node update."""
    event = {"node": node, "at": _now()}
    if node == "__interrupt__":
        values = [getattr(i, "value", i) for i in (update or ())]
        first = values[0] if values else {}
        event["question"] = first.get("question", "") if isinstance(first, dict) else str(first)
        return event
    update = update or {}
    if node == "rule_screen":
        event["flags"] = len(update.get("rule_flags", []))
    elif node == "extract":
        extraction = update.get("extraction") or {}
        event["requirements"] = len(extraction.get("requirements", []))
        event["failed_batches"] = len(extraction.get("failed_batches", []))
    elif node == "decide":
        event["decision"] = (update.get("screening") or {}).get("decision")
    elif node == "human_review":
        event["approved"] = update.get("approved")
    elif node == "match_one":
        match = (update.get("matches") or [{}])[0]
        event.update(requirement_id=match.get("requirement_id"), verdict=match.get("verdict"),
                     text=(match.get("text") or "")[:80])
    elif node == "summarize":
        summary = update.get("summary") or {}
        event.update(score=summary.get("score"), label=summary.get("label"))
    elif node == "finalize":
        event["report_path"] = update.get("report_path")
    for item in update.get("trace", []) if isinstance(update.get("trace"), list) else []:
        if item.get("node") == node and "seconds" in item:
            event["seconds"] = item["seconds"]
    return event


class JobManager:
    def __init__(self, settings, toolkit, checkpointer_factory, collect_options=None, workers=2):
        self.settings = settings
        self.toolkit = toolkit
        self.checkpointer_factory = checkpointer_factory
        self.collect_options = collect_options or {}
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="cn-agent-job")
        self.events = defaultdict(list)
        self.finished = set()
        self.futures = {}
        self.lock = threading.Lock()
        self.batch = None                   # {"key", "total", "auto_approve"} while a batch runs
        self.stopping = set()

    # ---------------------------------------------------------------- events
    def emit(self, key, event):
        with self.lock:
            self.events[key].append(event)

    def events_since(self, key, index):
        with self.lock:
            return list(self.events.get(key, [])[index:]), key in self.finished

    def known(self, key):
        """Whether this process started (or resumed) the run or collection."""
        with self.lock:
            return key in self.events

    def _finish(self, key):
        with self.lock:
            self.events[key].append({"node": "__end__", "at": _now()})
            self.finished.add(key)

    def _restart(self, key):
        with self.lock:
            self.finished.discard(key)

    def wait(self, key, timeout=60):
        """For tests and scripts: block until the background job for `key` has finished."""
        future = self.futures.get(key)
        if future:
            future.result(timeout=timeout)

    # ---------------------------------------------------------------- job graph
    def _graph_event(self, run_id, node, update):
        self.emit(run_id, summarize_update(node, update))

    def _execute(self, run_id, payload):
        try:
            with self.checkpointer_factory() as saver:
                runner.execute(self.toolkit, saver, run_id, payload, on_event=self._graph_event)
        except Exception as exc:  # noqa: BLE001 - e.g. the checkpoint database is unreachable
            runner._mark(self.toolkit.database_url, run_id, status="failed",
                         error=f"{exc.__class__.__name__}: {exc}")
        finally:
            self._finish(run_id)

    def run_posting(self, posting_id, force=False, auto_approve=False):
        run_id, payload = runner.create_run(self.toolkit, posting_id, force, auto_approve)
        self.emit(run_id, {"node": "__start__", "at": _now()})
        self.futures[run_id] = self.executor.submit(self._execute, run_id, payload)
        return run_id

    def resume(self, run_id, approve=None):
        payload = runner.prepare_resume(self.toolkit, run_id, approve)
        self._restart(run_id)
        self.emit(run_id, {"node": "__resume__", "at": _now(), "approved": approve})
        self.futures[run_id] = self.executor.submit(self._execute, run_id, payload)
        return run_id

    # ---------------------------------------------------------------- collections
    def _collection_event(self, collection_id, kind, data):
        self.emit(collection_id, {"node": kind, "at": _now(), **data})

    def _collect(self, collection_id, mode):
        try:
            collect_module.collect(self.settings, mode=mode, database_url=self.toolkit.database_url,
                                   run_id=collection_id, on_event=self._collection_event,
                                   **{k: v for k, v in self.collect_options.items() if k != "discover"})
        finally:
            self._finish(collection_id)

    def start_collection(self, mode="auto"):
        if mode not in ("auto", "agent", "rules"):
            raise ValueError("mode 必须是 auto、agent 或 rules")
        collection_id = collect_module.new_collection_id()
        # The row exists before this returns: the page that opens next must find it even while the work waits.
        collect_module.open_run(self.toolkit.database_url, collection_id, mode)
        self.emit(collection_id, {"node": "__start__", "at": _now(), "mode": mode})
        self.futures[collection_id] = self.executor.submit(self._collect, collection_id, mode)
        return collection_id

    def _discover(self, collection_id, request, mode):
        try:
            # Tests pass {"discover": {"http": ..., "builtin": ...}} to keep the skill off the network.
            options = {k: v for k, v in self.collect_options.items() if k in ("chat_model", "max_saves")}
            options.update(self.collect_options.get("discover") or {})
            discover_module.discover(self.settings, request, mode=mode, database_url=self.toolkit.database_url,
                                     run_id=collection_id, on_event=self._collection_event, **options)
        finally:
            self._finish(collection_id)

    def start_discovery(self, request, mode="auto"):
        """The campus-source discovery skill for one request ("食品科学校招"), as a collection."""
        if mode not in ("auto", "agent", "rules"):
            raise ValueError("mode 必须是 auto、agent 或 rules")
        if not (request or "").strip():
            raise ValueError("请说明要找哪个方向的校招，例如「食品科学校招」")
        collection_id = collect_module.new_collection_id()
        collect_module.open_run(self.toolkit.database_url, collection_id, f"discover-{mode}"[:16],
                                {"discovery": {"query": request.strip()}})
        self.emit(collection_id, {"node": "__start__", "at": _now(), "mode": f"discover-{mode}"})
        self.futures[collection_id] = self.executor.submit(self._discover, collection_id, request.strip(), mode)
        return collection_id

    # ---------------------------------------------------------------- jobs from the seeker's own experiences
    def _suggest(self, key):
        try:
            profile = collect_module.load_profile(self.toolkit.database_url)
            result = suggest_module.suggest(self.settings, self.toolkit.get_llm(), profile, self.toolkit.outputs_dir)
            self.emit(key, {"node": "suggested", "at": _now(), "directions": result["directions"]})
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            text = str(exc) if isinstance(exc, ValueError) else f"{exc.__class__.__name__}: {exc}"
            self.emit(key, {"node": "__error__", "at": _now(), "error": text})
        finally:
            self._finish(key)

    def start_suggestion(self):
        """Read the experiences library and propose job directions; returns the event key."""
        collect_module.load_profile(self.toolkit.database_url)          # no profile yet: say so now
        key = f"s-{datetime.now(timezone.utc):%Y%m%d%H%M%S%f}"
        self.emit(key, {"node": "__start__", "at": _now()})
        self.futures[key] = self.executor.submit(self._suggest, key)
        return key

    def _explore(self, collection_id, directions, mode):
        try:
            options = {k: v for k, v in self.collect_options.items() if k in ("chat_model", "max_saves")}
            options.update(self.collect_options.get("discover") or {})
            explore_module.explore(self.settings, directions, mode=mode, database_url=self.toolkit.database_url,
                                   get_llm=self.toolkit.get_llm, run_id=collection_id,
                                   outputs_dir=self.toolkit.outputs_dir, on_event=self._collection_event, **options)
        finally:
            self._finish(collection_id)

    def start_exploration(self, directions=None, mode="auto", add_to_profile=False):
        """Find companies and postings for these directions (None: propose them first), as a collection."""
        if mode not in explore_module.MODES:
            raise ValueError("mode 必须是 auto、agent 或 rules")
        url = self.toolkit.database_url
        directions = explore_module.normalize(directions, collect_module.load_profile(url))
        if add_to_profile and directions:
            suggest_module.add_to_profile(url, directions)
        collection_id = collect_module.new_collection_id()
        collect_module.open_run(url, collection_id, f"explore-{mode}", {"directions": directions})
        self.emit(collection_id, {"node": "__start__", "at": _now(), "mode": f"explore-{mode}"})
        self.futures[collection_id] = self.executor.submit(self._explore, collection_id, directions, mode)
        return collection_id

    # ---------------------------------------------------------------- materials
    def _materials(self, key, run_id):
        from ..agents import materials
        try:
            result = materials.build(self.settings, run_id, self.toolkit.get_llm(),
                                     database_url=self.toolkit.database_url, outputs_dir=self.toolkit.outputs_dir)
            self.emit(key, {"node": "materials", "at": _now(), "folder": Path(result.folder).name,
                            "warnings": len(result.warnings)})
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            self.emit(key, {"node": "__error__", "at": _now(), "error": f"{exc.__class__.__name__}: {exc}"})
        finally:
            self._finish(key)

    def _interview(self, key, run_id):
        from ..agents import interview
        try:
            result = interview.build(self.settings, run_id, self.toolkit.get_llm(),
                                     database_url=self.toolkit.database_url, outputs_dir=self.toolkit.outputs_dir)
            self.emit(key, {"node": "interview", "at": _now(), "warnings": len(result["warnings"])})
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            self.emit(key, {"node": "__error__", "at": _now(), "error": f"{exc.__class__.__name__}: {exc}"})
        finally:
            self._finish(key)

    def generate_interview(self, run_id):
        """Start the interview-prep agent for a finished run; returns the event key."""
        self._check_done(run_id)
        key = f"i-{run_id}-{datetime.now(timezone.utc):%H%M%S%f}"
        self.emit(key, {"node": "__start__", "at": _now()})
        self.futures[key] = self.executor.submit(self._interview, key, run_id)
        return key

    def _check_done(self, run_id):
        from ..db.models import AgentRun
        from ..db.session import session_scope
        with session_scope(self.toolkit.database_url) as s:
            run = s.get(AgentRun, run_id)
            if run is None:
                raise LookupError(f"没有编号为 {run_id} 的运行")
            if run.status != "done":
                raise ValueError("只有完成了证据匹配的运行才能生成面试准备、申请材料或重新判断")

    def generate_materials(self, run_id):
        """Start the materials agent for a finished run; returns the event key."""
        from ..db.models import AgentRun
        from ..db.session import session_scope
        with session_scope(self.toolkit.database_url) as s:
            run = s.get(AgentRun, run_id)
            if run is None:
                raise LookupError(f"没有编号为 {run_id} 的运行")
            if run.status != "done":
                raise ValueError("只有完成了证据匹配的运行才能生成申请材料")
        key = f"m-{run_id}-{datetime.now(timezone.utc):%H%M%S%f}"
        self.emit(key, {"node": "__start__", "at": _now()})
        self.futures[key] = self.executor.submit(self._materials, key, run_id)
        return key

    def _rejudge(self, key, run_id):
        try:
            result = runner.rejudge(self.toolkit, run_id,
                                    on_event=lambda event: self.emit(key, {**event, "at": _now()}))
            self.emit(key, {"node": "rejudged", "at": _now(), **result})
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            self.emit(key, {"node": "__error__", "at": _now(), "error": f"{exc.__class__.__name__}: {exc}"})
        finally:
            self._finish(key)

    def rejudge(self, run_id):
        """Judge again the requirements whose evidence judgment failed; returns the event key."""
        self._check_done(run_id)
        if not runner.failed_count(self.toolkit.database_url, run_id):
            raise ValueError("这次运行没有判断失败的要求")
        key = f"j-{run_id}-{datetime.now(timezone.utc):%H%M%S%f}"
        self.emit(key, {"node": "__start__", "at": _now()})
        self.futures[key] = self.executor.submit(self._rejudge, key, run_id)
        return key

    # ---------------------------------------------------------------- batches of new postings
    def _posting_brief(self, posting_id):
        from ..db.models import JobPosting
        from ..db.session import session_scope
        with session_scope(self.toolkit.database_url) as s:
            p = s.get(JobPosting, posting_id)
            return (p.status, p.title, p.company_name or "") if p else (None, "", "")

    def _run_outcome(self, run_id):
        from ..db.models import AgentRun
        from ..db.session import session_scope
        with session_scope(self.toolkit.database_url) as s:
            run = s.get(AgentRun, run_id)
            return run.status, (run.summary or {}).get("score")

    def _batch(self, key, posting_ids, auto_approve):
        counts, done, stopped = {}, 0, False
        try:
            for posting_id in posting_ids:
                if key in self.stopping:
                    stopped = True
                    break
                status, title, company = self._posting_brief(posting_id)
                if status != "new":                       # run meanwhile by hand, or deleted
                    done += 1
                    continue
                self.emit(key, {"node": "batch_posting", "at": _now(), "posting_id": posting_id, "title": title,
                                "company": company, "done": done, "total": len(posting_ids)})
                run_id, payload = runner.create_run(self.toolkit, posting_id, False, auto_approve)
                self.emit(run_id, {"node": "__start__", "at": _now()})
                self._execute(run_id, payload)
                status, score = self._run_outcome(run_id)
                counts[status] = counts.get(status, 0) + 1
                done += 1
                self.emit(key, {"node": "batch_result", "at": _now(), "posting_id": posting_id, "title": title,
                                "run_id": run_id, "status": status, "score": score, "done": done,
                                "total": len(posting_ids)})
        except Exception as exc:  # noqa: BLE001 - shown in the UI
            self.emit(key, {"node": "__error__", "at": _now(), "error": f"{exc.__class__.__name__}: {exc}"})
        finally:
            self.emit(key, {"node": "batch_done", "at": _now(), "done": done, "total": len(posting_ids),
                            "counts": counts, "stopped": stopped})
            with self.lock:
                self.batch = None
                self.stopping.discard(key)
            self._finish(key)

    def start_batch(self, limit=None, auto_approve=False):
        """Run the job graph on postings nobody has run yet, oldest first, one after another:
        `limit` of them, or all when None. One batch at a time; returns the batch state."""
        with self.lock:
            if self.batch:
                raise ValueError("已经有一批岗位在运行；等它结束或先停止")
        pending = runner.pending_postings(self.toolkit.database_url, limit if limit else 1_000_000)
        if not pending:
            raise LookupError("没有还没运行的岗位")
        key = f"b-{datetime.now(timezone.utc):%Y%m%d%H%M%S%f}"
        with self.lock:
            self.batch = {"key": key, "total": len(pending), "auto_approve": auto_approve}
        self.emit(key, {"node": "__start__", "at": _now(), "total": len(pending)})
        self.futures[key] = self.executor.submit(self._batch, key, pending, auto_approve)
        return dict(self.batch)

    def current_batch(self):
        with self.lock:
            return dict(self.batch, stopping=self.batch["key"] in self.stopping) if self.batch else None

    def stop_batch(self):
        """Stop after the posting being run now; returns whether a batch was running."""
        with self.lock:
            if not self.batch:
                return False
            self.stopping.add(self.batch["key"])
            return True

    def shutdown(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
