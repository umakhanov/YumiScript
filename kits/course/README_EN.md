# Testing the course "A website in seven days" with people

There is one question: can a person who has never programmed make their own website in seven days, 1–2 hours a day, and make it again from memory after one day and after one week. There is no answer yet: **no beginner has gone through the course yet**.

## Who to invite

Ten people. People who have not written programs (they answer 1 or 2 to "how much did you program before"). Of different ages, with Windows and with Mac. Fewer than ten will show where people trip, but not how many people can do it.

## How it goes

1. Give the person YumiScript, the [course](../../docs/course/en/README.md) and this folder. Say: "We are testing the course, not you. It is fine to get stuck."
2. Each day they do one lesson, then run `yumiscript run trial.yus` and answer five short questions. The first time, the program gives them a number: they must write it down.
3. On day seven, one day later (day 8) and one week later (day 14) the same program asks them to make a page **from memory**, starts a timer and checks by itself that everything is there: a title, three cards, a button, a form, motion.
4. At the end the person sends you the file `course-NUMBER.json`.

You may help only with installing. For everything else answer: "Read what YumiScript wrote", and write down where they stopped.

## What is recorded

The number, the date, experience from 1 to 5, minutes, difficulty, one line about "where I got stuck", time and number of tries. No name, no text of the website. **Nothing is sent anywhere:** the program only asks the website on this same computer, `127.0.0.1`.

## How to count

Put the files into this folder and run `yumiscript run summary.yus`.

| What we decide in advance | Limit |
|---|---|
| the course works | 8 out of 10 reached the end of day seven |
| the website was remembered | 7 out of 10 made the page from memory after a day, 6 out of 10 after a week |
| a day is too hard | half of the people gave it 4 or 5, or got stuck in the same place |

The limits were written down before the first person, so that they cannot be changed to fit the answer. People who quit are counted too: they did not reach the end. A place where two people got stuck is fixed in the language, the hint or the lesson, and after that **other** people take the course.

To compare with another language you need two groups of ten people, a course of the same length and a random choice of group. Without this we do not say "easier than…".
