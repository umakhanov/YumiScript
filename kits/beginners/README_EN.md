# The kit for living testers

Five small tasks, a clock, a few questions and one file with the result. The language is tested, not the person. По-русски: [README_RU.md](README_RU.md).

## What you need

- a computer where the command `yumiscript` works (`yumiscript version` prints a number);
- any text editor;
- about an hour. With Python for comparison about two.

## How it goes

1. Read or leaf through ["The language of the first day"](../../docs/FIRST_DAY_EN.md). You may look into it all the time.
2. Open a terminal in this folder and say `yumiscript run kit.yus`.
3. The program shows a task and names a file, for example `work/task1.yus`. Open it in the editor and write the program.
4. Save the file and press Enter in the terminal. The kit runs your program, types an example and says what is missing. Check as often as you like.
5. It does not work out? Write `give up`. That is a useful answer too.
6. After the five tasks come six questions. The result is in the file `result-NUMBER.json`.

You can stop at any moment with Ctrl+C. What is solved is already written.

## What is written down and what is not

Written: a random number, the date, the system, your experience as a digit from 1 to 5, the time of every task, the number of checks, the first line of every error, your answers. Your name, your address and the text of your programs are not in it. An error may hold names of your program, so keep private things out of it.

**Nothing is sent anywhere.** The kit opens no connection. The file is plain text: open it and read it. Whether you hand it over is your decision.

## For the one who collects the results

Put the files `result-*.json` into this folder and say `yumiscript run summary.yus`: a table of the tasks and all answers.

- Do not help or explain while the clock runs; note where the person stopped.
- With Python beside YumiScript, chance decides the order of the languages and the variant of a task, so that no language gets a solution for nothing.
- Somebody who knows Python well is faster with it. Look at those who answered 1 or 2 to "how well do you know Python".
- Fewer than five people show where they stumble. They cannot show which language is easier.
