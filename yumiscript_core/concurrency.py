"""Safe concurrency for YumiScript programs: tasks, queues, limits, deadlines, shutdown.

Model (documented in CONCURRENCY.md): YumiScript code runs under ONE interpreter
lock.  A thread gives the lock up only inside blocking library calls (sleep,
HTTP, process, database network I/O, waiting for another task, socket writes).
Those calls are the only switch points, like `await` points in JavaScript.  A
statement that contains no blocking call is never interleaved with another
YumiScript thread, so shared module state cannot be corrupted by two requests.
Cancellation and deadlines are cooperative: they are checked at the same
switch points.  A pure CPU loop cannot be interrupted in AST mode
(use `yumiscript run --vm --max-steps` for a step budget).
"""
from contextlib import contextmanager
from functools import wraps
import datetime
import json
import os
import queue
import re
import sys
import threading
import time



class Cancelled(BaseException):
    """Raised at a switch point inside a cancelled task (not catchable by YumiScript catch)."""


class Deadline(Exception):
    """The request/task deadline passed (not catchable by YumiScript catch, like Cancelled)."""
    def __init__(self, message="operation timed out"):
        super().__init__(message)


class _InterpreterLock:
    def __init__(self):
        self.cond = threading.Condition(threading.Lock())
        self.owner = None
        self.depth = 0

    def acquire(self):
        me = threading.get_ident()
        with self.cond:
            if self.owner == me:
                self.depth += 1
                return
            while self.owner is not None:
                self.cond.wait()
            self.owner, self.depth = me, 1

    def release(self):
        with self.cond:
            if self.owner != threading.get_ident():
                raise RuntimeError("interpreter lock is not held by this thread")
            self.depth -= 1
            if self.depth == 0:
                self.owner = None
                self.cond.notify()

    def held(self):
        return self.owner == threading.get_ident()

    def suspend(self):
        with self.cond:
            if self.owner != threading.get_ident():
                return 0
            depth, self.owner, self.depth = self.depth, None, 0
            self.cond.notify()
            return depth

    def resume(self, depth):
        if not depth:
            return
        me = threading.get_ident()
        with self.cond:
            while self.owner is not None:
                self.cond.wait()
            self.owner, self.depth = me, depth


LOCK = _InterpreterLock()
SHUTDOWN = threading.Event()
_local = threading.local()


class Context:
    def __init__(self, deadline=None, name=""):
        self.cancel = threading.Event()
        self.deadline = deadline
        self.name = name


def current():
    return getattr(_local, "ctx", None)


@contextmanager
def context(deadline=None, name=""):
    """Install a cancellation/deadline context; nested contexts inherit both limits."""
    previous = current()
    ctx = Context(deadline, name)
    if previous is not None:
        ctx.cancel = previous.cancel
        if previous.deadline is not None and (deadline is None or previous.deadline < deadline):
            ctx.deadline = previous.deadline
    _local.ctx = ctx
    try:
        yield ctx
    finally:
        _local.ctx = previous


def checkpoint():
    ctx = current()
    if ctx is None:
        return
    if ctx.cancel.is_set():
        raise Cancelled()
    if ctx.deadline is not None and time.monotonic() >= ctx.deadline:
        raise Deadline()


def enter():
    """Make the calling thread an owner of the interpreter lock (idempotent)."""
    if not LOCK.held():
        LOCK.acquire()


@contextmanager
def running():
    """Hold the interpreter lock while a worker thread executes YumiScript code."""
    LOCK.acquire()
    try:
        yield
    finally:
        LOCK.release()


@contextmanager
def waiting():
    """Release the interpreter lock around a blocking operation."""
    checkpoint()
    depth = LOCK.suspend()
    try:
        yield
    finally:
        LOCK.resume(depth)
    checkpoint()


def blocking(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        with waiting():
            return fn(*args, **kwargs)
    return call


def sleep(seconds):
    if type(seconds) not in (int, float) or not 0 <= seconds <= 86400:
        raise ValueError("sleep seconds must be between 0 and 86400")
    end = time.monotonic() + seconds
    ctx = current()
    with waiting():
        while True:
            left = end - time.monotonic()
            if left <= 0:
                break
            slice_ = min(left, .25)
            if ctx is not None:
                if ctx.cancel.wait(slice_):
                    break
                if ctx.deadline is not None and time.monotonic() >= ctx.deadline:
                    break
            elif SHUTDOWN.wait(slice_):
                break


def log_error(name, error):
    text = str(error) or type(error).__name__
    print(json.dumps({"level": "error", "message": f"{name}: {text[:500]}"}, ensure_ascii=False),
          file=sys.stderr, flush=True)


# ---------------------------------------------------------------- tasks
_registry = set()
_registry_lock = threading.Lock()


class Task:
    def __init__(self, fn, name, args=(), timeout=None):
        self.fn, self.args, self.name = fn, tuple(args), name or getattr(fn, "__name__", "task")
        self.result = self.error = None
        self.finished = threading.Event()
        self.cancelled = False
        deadline = None if timeout is None else time.monotonic() + timeout
        self.ctx = Context(deadline, self.name)
        self.thread = threading.Thread(target=self.run, name="yumiscript-" + self.name, daemon=True)
        with _registry_lock:
            _registry.add(self)
        self.thread.start()

    def run(self):
        _local.ctx = self.ctx
        try:
            with running():
                self.result = self.fn(*self.args)
        except Cancelled:
            self.cancelled = True
        except BaseException as exc:  # background errors never crash the process
            self.error = exc
            log_error("task " + self.name, exc)
        finally:
            self.finished.set()
            with _registry_lock:
                _registry.discard(self)

    def cancel(self):
        self.ctx.cancel.set()

    def __repr__(self):
        state = "done" if self.finished.is_set() else "running"
        return f"<task {self.name} {state}>"


def _check_callable(fn):
    if not callable(fn):
        raise ValueError("expected a function")


def spawn(fn, args=None, name=None, timeout=None):
    _check_callable(fn)
    enter()
    if args is not None and not isinstance(args, list):
        raise ValueError("task arguments must be a list")
    if timeout is not None and (type(timeout) not in (int, float) or timeout <= 0):
        raise ValueError("task timeout must be positive")
    if len(_registry) >= 1000:
        raise ValueError("too many running tasks")
    return Task(fn, name, args or (), timeout)


def wait(task, timeout=None):
    if isinstance(task, Periodic):          # until somebody stops it
        with waiting():
            task.thread.join(timeout)
        if task.thread.is_alive():
            raise ValueError("task wait timed out")
        return None
    if not isinstance(task, Task):
        raise ValueError("expected a task")
    with waiting():
        done = task.finished.wait(timeout)
    if not done:
        raise ValueError("task wait timed out")
    if task.cancelled:
        raise ValueError("task was cancelled")
    if task.error is not None:
        if isinstance(task.error, Deadline):
            raise ValueError("task timed out")
        raise ValueError("task failed: " + (str(task.error) or type(task.error).__name__))
    return task.result


def cancel(task):
    if isinstance(task, Task):
        task.cancel()
    elif isinstance(task, (Queue, Periodic)):
        task.stop(0)
    else:
        raise ValueError("expected a task, queue or periodic job")


def done(task):
    if not isinstance(task, Task):
        raise ValueError("expected a task")
    return task.finished.is_set()


def failed(task):
    if not isinstance(task, Task):
        raise ValueError("expected a task")
    return task.error is not None and task.finished.is_set()


class Queue:
    """Bounded work queue with a fixed number of worker threads."""

    def __init__(self, fn, workers, size, name):
        self.fn, self.name = fn, name
        self.items = queue.Queue(size)
        self.closed = False
        self.errors = self.processed = 0
        self.pending = 0
        self.idle = threading.Condition(threading.Lock())
        self.threads = [threading.Thread(target=self.work, name=f"yumiscript-{name}-{i}", daemon=True)
                        for i in range(workers)]
        self.cancel = threading.Event()
        with _registry_lock:
            _registry.add(self)
        for thread in self.threads:
            thread.start()

    def work(self):
        while True:
            try:
                item = self.items.get(timeout=.25)
            except queue.Empty:
                if self.closed or self.cancel.is_set():
                    return
                continue
            ctx = Context(None, self.name)
            ctx.cancel = self.cancel
            _local.ctx = ctx
            try:
                if not self.cancel.is_set():
                    with running():
                        self.fn(item)
                self.processed += 1
            except Cancelled:
                pass
            except BaseException as exc:
                self.errors += 1
                log_error("queue " + self.name, exc)
            finally:
                with self.idle:
                    self.pending -= 1
                    self.idle.notify_all()

    def submit(self, item):
        if self.closed:
            raise ValueError("queue is closed")
        with self.idle:
            self.pending += 1
        try:
            self.items.put_nowait(item)
        except queue.Full:
            with self.idle:
                self.pending -= 1
            raise ValueError("queue is full") from None

    def drain(self, timeout=None):
        end = None if timeout is None else time.monotonic() + timeout
        with waiting():
            with self.idle:
                while self.pending:
                    left = None if end is None else end - time.monotonic()
                    if left is not None and left <= 0:
                        return False
                    self.idle.wait(left)
        return True

    def stop(self, timeout=10):
        self.closed = True
        if timeout == 0:
            self.cancel.set()
        ok = True
        end = time.monotonic() + timeout
        with waiting():
            for thread in self.threads:
                thread.join(max(0, end - time.monotonic()))
                ok = ok and not thread.is_alive()
        if not ok:
            self.cancel.set()
        with _registry_lock:
            _registry.discard(self)
        return ok

    def __repr__(self):
        return f"<queue {self.name} pending={self.pending}>"


def make_queue(fn, workers=2, size=100, name="queue"):
    _check_callable(fn)
    enter()
    if type(workers) is not int or not 1 <= workers <= 32 or type(size) is not int or not 1 <= size <= 100000:
        raise ValueError("queue needs 1..32 workers and size 1..100000")
    return Queue(fn, workers, size, str(name))


def submit(target, item):
    if not isinstance(target, Queue):
        raise ValueError("expected a queue")
    target.submit(item)


def drain(target, timeout=None):
    if not isinstance(target, Queue):
        raise ValueError("expected a queue")
    return target.drain(timeout)


def stats(target):
    if not isinstance(target, Queue):
        raise ValueError("expected a queue")
    return {"pending": target.pending, "processed": target.processed, "errors": target.errors}


class Periodic:
    def __init__(self, seconds, fn, name, immediately):
        self.seconds, self.fn, self.name = seconds, fn, name
        self.stopped = threading.Event()
        self.runs = self.errors = 0
        self.thread = threading.Thread(target=self.loop, args=(immediately,), name="yumiscript-" + name, daemon=True)
        with _registry_lock:
            _registry.add(self)
        self.thread.start()

    def loop(self, immediately):
        ctx = Context(None, self.name)
        ctx.cancel = self.stopped
        _local.ctx = ctx
        first = immediately
        while not self.stopped.is_set() and not SHUTDOWN.is_set():
            if not first and self.stopped.wait(self.seconds):
                break
            first = False
            try:
                with running():
                    self.fn()
                self.runs += 1
            except Cancelled:
                break
            except BaseException as exc:
                self.errors += 1
                log_error("periodic " + self.name, exc)
        with _registry_lock:
            _registry.discard(self)

    def stop(self, timeout=5):
        self.stopped.set()
        if timeout:
            with waiting():
                self.thread.join(timeout)

    def __repr__(self):
        return f"<every {self.seconds}s {self.name} runs={self.runs} errors={self.errors}>"


def every(seconds, fn, name=None, immediately=False):
    _check_callable(fn)
    enter()
    if type(seconds) not in (int, float) or not .01 <= seconds <= 86400 * 7:
        raise ValueError("period must be between 0.01 seconds and 7 days")
    return Periodic(seconds, fn, str(name or getattr(fn, "__name__", "job")), bool(immediately))


DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SHORT_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_memories = set()


def _minute(text):
    m = re.fullmatch(r"(\d{1,4}):(\d\d)", text, re.A)
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValueError(f'a time is written "09:00", not {text!r}')
    return int(m[1]) * 60 + int(m[2])


def _field(text, low, high, what, names=(), base=0):
    """one field of cron: *, 5, 1-5, */15, 10-20/2, a list with commas"""
    out = set()

    def one(word):
        if word in names:
            return list(names).index(word) + base
        if not re.fullmatch(r"\d{1,4}", word, re.A) or not low <= int(word) <= high:
            raise ValueError(f"{what} is {low} to {high}, not {word!r}")
        return int(word)
    for piece in text.lower().split(","):
        step, bad = piece.split("/"), ValueError(f"{what}: {piece!r} is not understood")
        if len(step) > 2 or (len(step) == 2 and (not re.fullmatch(r"\d{1,4}", step[1], re.A) or int(step[1]) < 1)):
            raise bad
        ends, first, last = step[0].split("-"), low, high
        if step[0] != "*":
            first = one(ends[0])
            last = one(ends[1]) if len(ends) == 2 else high if len(step) == 2 else first
        if len(ends) > 2 or first > last:
            raise bad
        out.update(range(first, last + 1, int(step[1]) if len(step) == 2 else 1))
    return out


def _plan(times, days, zone):
    """-> (minutes of the day, fits(date), zone); the same rules and texts as selfhost/std/_when.yus"""
    from yumiscript_core import stdlib
    stdlib._place(zone)
    if isinstance(times, str) and len(times.split()) == 5:
        if days is not None:
            raise ValueError("the days stand in the line of cron already")
        f = times.split()
        minutes, hours = _field(f[0], 0, 59, "the minute"), _field(f[1], 0, 23, "the hour")
        dates, months = _field(f[2], 1, 31, "the day of the month"), _field(f[3], 1, 12, "the month", SHORT_MONTHS, 1)
        week = {n % 7 for n in _field(f[4], 0, 7, "the day of the week", ["sun", "mon", "tue", "wed", "thu", "fri", "sat"])}
        either = f[2][0] != "*" and f[4][0] != "*"
        return sorted(h * 60 + m for h in hours for m in minutes), lambda d: d.month in months and (any if either else all)((d.day in dates, d.isoweekday() % 7 in week)), zone
    given = times.split(",") if isinstance(times, str) else times
    if not isinstance(given, list) or not given:
        raise ValueError('a time is written "09:00", several ["09:00", "18:30"], a line of cron "*/15 9-18 * * 1-5"')
    for one in given:
        if not isinstance(one, str):
            raise ValueError(f'a time is written "09:00", not {one!r}')
    minutes = sorted({_minute(one.strip()) for one in given})
    if days is None:
        return minutes, lambda d: True, zone
    wanted = days if isinstance(days, list) else [days]
    if not wanted:
        raise ValueError('days is a list such as ["Monday", "Friday"] or [1, 15]')
    for d in wanted:
        if not (d in DAYS or (type(d) is int and (1 <= d <= 31 or d == -1))):
            raise ValueError(f'a day is "Monday" ... "Sunday", or its number in the month, 1 to 31 and -1 for the last one, not {d!r}')
    return minutes, lambda d: DAYS[d.weekday()] in wanted or d.day in wanted or (-1 in wanted and (d + datetime.timedelta(1)).day == 1), zone


def _next(plan, after):
    from yumiscript_core import stdlib
    minutes, fits, zone = plan
    start = stdlib._moment(stdlib._local(after, zone))
    for n in range(3000):
        day = start.date() + datetime.timedelta(n)
        if fits(day):
            for t in minutes:
                if n == 0 and t < start.hour * 60 + start.minute - 120:
                    continue
                at = stdlib._timestamp(stdlib._clock(f"{day} {t // 60:02}:{t % 60:02}", zone))
                if at > after:
                    return at
    raise ValueError("such a day never comes")


def _remembered(file):
    if not os.path.exists(file):
        return {}
    try:
        with open(file, encoding="utf-8") as f:
            out = json.load(f)
    except ValueError:
        out = None
    if not isinstance(out, dict):
        raise ValueError(file + " is not a file of this function: name another one")
    return out


def _remember(file, label, moment):
    with open(file + ".new", "w", encoding="utf-8") as f:
        json.dump({**_remembered(file), label: moment}, f)
    os.replace(file + ".new", file)


class Clock(Periodic):
    def __init__(self, plan, first, memory, fn, name):
        self.plan, self.due, self.memory = plan, first, memory
        super().__init__(0, fn, name, False)

    def loop(self, immediately):
        ctx = Context(None, self.name)
        ctx.cancel = self.stopped
        _local.ctx = ctx
        while not self.stopped.is_set() and not SHUTDOWN.is_set() and os.environ.get("YUMI_WORKER_INDEX", "0") == "0":
            left = self.due - time.time()
            if left > 0:
                self.stopped.wait(min(20.0, left))
                continue
            if self.memory:
                _remember(self.memory, self.name, time.time())
            try:
                with running():
                    self.fn()
                self.runs += 1
            except Cancelled:
                break
            except BaseException as exc:
                self.errors += 1
                log_error("job " + self.name, exc)
            self.due = _next(self.plan, max(self.due, time.time()))
        with _registry_lock:
            _registry.discard(self)


def at(times, fn, zone=None, days=None, memory=None, name=None):
    _check_callable(fn)
    enter()
    plan, now = _plan(times, days, zone), time.time()
    first = _next(plan, now)
    label = str(name) if name else "at " + (times if isinstance(times, str) else ", ".join(times))
    if memory is not None:
        if not isinstance(memory, str) or not memory:
            raise ValueError('memory is the name of a file, for example "jobs.json"')
        if (memory, label) in _memories:
            raise ValueError(f'two jobs with the name {label!r} in {memory}: give each a name of its own, name = "news"')
        _memories.add((memory, label))
        last = _remembered(memory).get(label)
        if last is None:
            _remember(memory, label, now)
        else:
            first = min(first, _next(plan, last))
    return Clock(plan, first, memory, fn, label)


at.yumiscript_names = True


def stop(target, timeout=10):
    if isinstance(target, Queue):
        return target.stop(timeout)
    if isinstance(target, Periodic):
        target.stop(timeout)
        return True
    if isinstance(target, Task):
        target.cancel()
        with waiting():
            return target.finished.wait(timeout)
    raise ValueError("expected a task, queue or periodic job")


def gather(fns, limit=4, timeout=None):
    """Run zero-argument functions concurrently (bounded) and return results in order."""
    if not isinstance(fns, list) or not all(callable(f) for f in fns):
        raise ValueError("expected a list of functions")
    if type(limit) is not int or not 1 <= limit <= 64:
        raise ValueError("limit must be 1..64")
    enter()
    slots = threading.Semaphore(limit)
    results = [None] * len(fns)
    tasks = []

    def runner(index, fn):
        with waiting():
            slots.acquire()
        try:
            results[index] = fn()
        finally:
            slots.release()

    for index, fn in enumerate(fns):
        tasks.append(Task(runner, f"gather-{index}", (index, fn), timeout))
    for task in tasks:
        wait(task, None if timeout is None else timeout + 1)
    return results


def map_items(items, fn, limit=4, timeout=None):
    """Like gather, but applies fn to each item.  map(fn, items), the order before 1.0, is the same call."""
    if callable(items) and not callable(fn):
        fn, items = items, fn
    if not callable(fn) or not isinstance(items, list):
        raise ValueError("expected a list and a function")
    return gather([(lambda item=item: fn(item)) for item in items], limit, timeout) if items else []


def run_with_timeout(fn, seconds):
    if not callable(fn) or type(seconds) not in (int, float) or seconds <= 0:
        raise ValueError("expected a function and positive seconds")
    with context(time.monotonic() + seconds):
        result = fn()
        checkpoint()
        return result


def shutdown(timeout=10):
    """Cancel all tasks, queues and periodic jobs and wait for them to stop."""
    SHUTDOWN.set()
    with _registry_lock:
        items = list(_registry)
    for item in items:
        if isinstance(item, Task):
            item.cancel()
        elif isinstance(item, Queue):
            item.closed = True
            item.cancel.set()
        else:
            item.stopped.set()
    end = time.monotonic() + timeout
    with waiting():
        for item in items:
            thread = item.thread if hasattr(item, "thread") else None
            for t in ([thread] if thread else getattr(item, "threads", [])):
                t.join(max(0, end - time.monotonic()))
    with _registry_lock:
        return len(_registry)


def reset_shutdown():
    SHUTDOWN.clear()


BINDINGS = {"spawn": spawn, "wait": wait, "cancel": cancel, "done": done, "failed": failed,
            "queue": make_queue, "submit": submit, "drain": drain, "stats": stats,
            "every": every, "at": at, "stop": stop, "gather": gather, "map": map_items, "sleep": sleep,
            "timeout": run_with_timeout, "shutdown": shutdown}
