# Three REST programs: 0.8.0, 0.9.0 and Python

What [YEP-0022](../../docs/yep/YEP-0022-the-address-names-nothing.md) changes. Goal of the owner: 5 to 15 lines. Measured on 2026-12-24.

| Program | | 0.8.0 | with YEP-0022 | Python (FastAPI) | Goal |
|---|---|---|---|---|---|
| `books`: list with a filter, add with a check, read, delete | lines | 17 | **13** | 30 | met |
| | words and signs | 195 | 178 | 236 | |
| `links`: make a short address, follow it, count, delete | lines | 20 | **15** | 28 | met |
| | words and signs | 203 | 184 | 203 | |
| `todos`: the public task of todobackend.com, 6 addresses | lines | 24 | **17** | 40 | **not met** |
| | words and signs | 282 | 232 | 293 | |

* Measured again on 2026-12-24 with the language after `yumiscript fix`: `books` and `links` have the same lines.
* Lines without empty ones and comments; the rules stand in `benchmarks/pairs/measure.py`. A line may be long: with lines of 88 signs the programs have 14, 15 and 19.
* `books` is the pair on which the form was designed. `links` and `todos` were written after the form was fixed, and the form was not changed for them.
* Not all of it is due to the change: `books` can be written in 14 lines with 0.8.0 when the deletion is `{ books.remove(find(id)["id"]) }`. The change saves the function `find` and the need to know why it is called.
* `todos` had 19 lines and 266 words and signs until 2026-12-24: a partial change asked for every field whether it came. Now it adds the map of the fields that came, `todos[id] += req["valid"]["body"]`: the map was there since 0.4.5, joining maps with `+` is new ([YEP-0028](../../docs/yep/YEP-0028-join-maps.md)). Only fields that the handler names are in it, so nobody can send an `id`.
* It stays above 15: six addresses, the store, the number and the start are nine lines, the new thing takes four more and the change three.
* Seen while writing: a redirect to another site has no short form, `web.redirect` allows only addresses of the same site (on purpose). The author wrote `url.starts_with` instead of `url.starts` once; `yumiscript check` finds it, `yumic build` alone does not.
* One author wrote all programs. Nothing here says that it is easier to learn.

```sh
PYTHON -m unittest -v benchmarks/rest/test_rest.py     # the same steps and answers for all nine programs
PYTHON benchmarks/rest/test_rest.py --table            # the numbers
```
