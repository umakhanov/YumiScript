# YEP-0015: `parallel.map`, work on all cores / Работа на всех ядрах

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-23

## Summary
One call uses all cores of the machine. The results come in the order of the items.

```yumiscript native
fn heavy(n) {
    var sum = 0
    for i in range(n) { sum = (sum + i * i) % 1000003 }
    return sum
}
print(parallel.map(heavy, [1000, 2000, 3000]))
```

## Motivation
`tasks` is for waiting (network, timers): its tasks share one core. Calculations need processes. Threads with shared memory bring data races, and a beginner cannot find one.

## Specification
* `parallel.map(items, f, workers = null)` (up to 0.8.0: `(f, items)`, which goes on working): `f(item)` for every item, a list of the results. `items` is anything that `for` can go over. `workers`: 1..256, by default one per core that the program may use. `parallel.cores()` is that number.
* The workers are processes made from the running program (`fork`), so `f` may read every variable. Nothing is shared: what `f` changes stays in its worker, and no lock is needed. One worker works on several items, so `f` should not count on what it changed before.
* An error of an item is raised in the caller, with its value and its place; of several errors the one of the earliest item. The remaining items are not started.
* Results are sent back as copies: numbers, texts, lists, maps, sets, tuples and objects of classes. Clear errors: `std.parallel.map: a function cannot be sent back from a worker process`, the same for `an open connection` (objects of `std.database`, `std.api` ...), a builder, and `a value that is nested more than 1000 deep or holds itself`.
* A worker starts without the open files, connections and databases of the program: open them inside `f`. A plain number that names a connection (`std.net`) is only a number for the other side.
* A worker that ends early (`system.exit`, killed) is an error: `a worker process ended with status 3 before its work was done`.
* The workers end when the program ends, however it ends, and when the call is cancelled or its deadline passes (`tasks.spawn(..., timeout = 5)`).
* In a server the other requests are answered while the workers run.

| System | |
|---|---|
| Linux | processes |
| macOS | processes; `cores()` asks `sysconf`. Checked under a model of macOS, never run on a Mac |
| Windows, WebAssembly | one item after another in the program itself: the same results, no gain; what `f` changes stays changed |

It is worth it when the work takes longer than about a millisecond per worker: that is what the start of the processes costs.

## Implementation
`selfhost/std/parallel.yus` and `selfhost/native/rt/par.yus`. The numbers of the parts wait in one pipe (16 parts per worker, so quick workers take more), every worker answers through a pipe of its own, the caller waits for them like for any connection.

## Compatibility
New module, no change of the language. The bytecode machines do not have it, like `std.tasks`.

## Tests
`tests/test_native_parallel.py`: values and errors also with the collector at every allocation, the end of the workers with the program and at a deadline, a server that goes on answering, Windows (Wine) and WebAssembly (node).
