# The most frequent words of a file.  words FILE [--top=N] [--min=LENGTH]
import re
from collections import Counter
from pathlib import Path
from typing import Annotated

import typer


def words(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    top: int = 3,
    shortest: Annotated[int, typer.Option("--min")] = 1,
):
    text = file.read_text(encoding="utf-8").lower()
    count = Counter(word for word in re.findall(r"\w+", text) if len(word) >= shortest)
    rows = sorted(count.items(), key=lambda pair: (-pair[1], pair[0]))
    for word, times in rows[:top]:
        print(word, times)


typer.run(words)
