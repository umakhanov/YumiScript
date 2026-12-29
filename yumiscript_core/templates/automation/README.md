# YumiScript automation

## Quick start (5 lines)

1. `yumiscript init myjob --template automation`, then `cd myjob`.
2. `yumiscript test` runs the test of the template; it must end with `1/1 passed`.
3. `yumiscript run` runs `src/main.yus` once and prints the result (`7`).
4. Put your own work into `src/task.yus`; `src/main.yus` decides what is run.
5. No variables are needed. To repeat the job on a schedule, call `yumiscript run` from `cron`.

Run with `yumiscript run` and test with `yumiscript test`.
