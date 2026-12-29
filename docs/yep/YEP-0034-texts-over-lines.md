# YEP-0034: texts over several lines / Тексты в несколько строк

**Status:** Accepted · **Author:** YumiScript project · **Created:** 2026-12-29

## Summary
A text between three quotes may go over several lines, with an `f` before it values stand inside. The indentation of the program is no part of the text.

```yumiscript
fn letter(name, sum) {
    return f"""
        Dear $name,

          your order costs ${sum:.2f} euros.
        Thank you!
        """
}
print(letter("Ann", 12.5))
```

prints

```text
Dear Ann,

  your order costs 12.50 euros.
Thank you!
```

## Motivation
HTML, SQL, a question to a language model, a letter and a message of a bot have several lines. Until now they were glued together from pieces, or `"""` was used, which had no values inside and took the
spaces of the program into the text.

## Specification
* `"""` ... `"""` or `'''` ... `'''`. With `f` before it `$name`, `${...}`, a format and `$$` mean the same as in a text on one line ([0007](YEP-0007-expressions-in-texts.md)). A `${...}` itself stands on one line.
* **Nothing behind the first three quotes on their line**: the text begins on the next line.
  * The spaces that all lines have in common at their left do not belong to the text. The line of the closing quotes counts, so it can only make this less: put it further to the left to keep spaces in front of
    every line. The line with the smallest indentation decides; a line that begins further to the left than the closing quotes loses nothing.
  * An empty line, or one of spaces only, stays an empty line and does not count.
  * When the closing quotes stand alone on their line, the end of the line before them does not belong to the text. For a line end at the end of the text leave an empty line.
* **Something behind the first three quotes**: every character is taken as it stands, spaces and line ends too.
* Some lines begin with a tab and others with spaces at the same place: an error with the line, `the lines of this text begin some with tabs and some with spaces: use the same for all of them`. A guess would be wrong
  in half of the cases.
* `\n`, `\t`, `\\` and the other signs with `\` work as always; they are looked at after the indentation, so `\n` never changes it. A `\` at the end of a line joins it with the next one.
* Three quotes inside of the text: write the first one `\"`, or use the other kind outside: `''' he wrote """yes""" '''`.
* A file with the line ends of Windows gives the same text as one with those of Linux.
* The formatter moves the lines of such a text together with the line where it begins; the text stays the same.

## Compatibility
`"""` was there before 1.0, without `f`. A text that began on the next line had this line end, the indentation and the last line end in it, and no longer has. All 33 places of the repository with three quotes
were read by the old and by the new lexer (2026-12-29). Values changed in three programs: a script in JavaScript and two pieces of YumiScript code, where an empty line at the ends means nothing, and the levels of a game, which
were trimmed before their lines were taken apart. Four texts inside of tests changed too, their tests do not look at the ends. Whoever wants the old text
begins it right behind the quotes with `\n`: `"""\n` and the first line.

## Rejected
Backquotes as in JavaScript: a second kind of quotes beside two that beginners already mix up, and hard to find on many keyboards. An error for a line further to the left than the closing quotes, as in Swift: people paste
text, and an error for something that has one clear meaning helps nobody. A function `dedent`: everybody forgets it once.

## Tests
`tests/fixtures/text_lines.yus` on every machine and every target (`tests/test_short_forms.py`), the errors and their places in the three parsers, the formatters, a file with line ends of Windows; `scripts/dev/fuzz_whole.py`.
