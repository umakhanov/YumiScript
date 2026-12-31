# A hundred small tasks: YumiScript and Python

What there is to write for a hundred tasks that beginners get: numbers, texts, lists, files, a database, a page. All programs: [tests/beginner/tasks](../tests/beginner/tasks/compare.py); that both languages print the same is checked by `tests/beginner/test_tasks.py`.

| tasks | YumiScript: lines, pieces, signs | Python: lines, pieces, signs | fewer signs in YumiScript | in Python |
|---|---|---|---|---|
| numbers, conditions, loops (25) | 73, 608, 1720 | 86, 547, 1727 | 10 | 13 |
| texts (12) | 17, 307, 970 | 28, 265, 1002 | 6 | 5 |
| lists and dictionaries (21) | 47, 760, 1941 | 70, 658, 1947 | 10 | 10 |
| errors, classes, files, dates and the rest (32) | 95, 1014, 2893 | 165, 1102, 3562 | 23 | 8 |
| databases, several things at once (4) | 17, 317, 980 | 33, 240, 1206 | 4 | 0 |
| sites (6) | 47, 362, 1009 | 119, 331, 2627 | 6 | 0 |
| all without the sites (94) | 249, 3006, 8504 | 382, 2812, 9444 | 53 | 36 |
| all (100) | 296, 3368, 9513 | 501, 3143, 12071 | 59 | 36 |

the median of signs, YumiScript to Python, without the sites: 0.96

**What it says.** With numbers, texts and lists there is no real difference: YumiScript needs fewer lines, Python fewer pieces. With files, classes, dates and databases YumiScript needs about a fifth less. A site needs less than half, because its HTML and CSS are not written.

**Where Python is shorter.** `any` and `all`, capital letters in a text (`title`), exchanging rows and columns (`zip(*rows)`).

**How far to trust it.** The tasks were chosen by the authors of YumiScript, and they wrote its programs. The programs in Python were written afterwards by somebody who saw only the tasks and was asked for what a good teacher would show; no person outside of the project has looked at them. 87 of the 94 programs with an output ran at the first try, by somebody who knows the language; three names of functions were guessed wrongly, and `text.reverse()` was added because of a task. Two programs that count words were written longer than needed and shortened later (`counts.add(word)`, `counts.top(2)`). Fewer signs do not show that more is remembered: only people can show that, the method is in [kits/beginners](../kits/beginners/README_EN.md).

A piece is a name, a number, a text or a sign, as the tokenizer counts; a text is one piece whatever stands in it, so for the sites the pieces of Python say nothing.
