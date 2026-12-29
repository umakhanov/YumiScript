# Login with Google, Apple and Telegram

`web.login_with` does the whole login; the button on the page is a plain link to `/login/google`. The function `done` gets the person whom the service has confirmed. After the login the session is a new one. In Russian: [GUIDE_STD_RU.md](GUIDE_STD_RU.md).

```yumiscript check
let app = web.app()
web.about(app, "https://cakes.example")
fn enter(req, person) { web.session_set(req, "user", person["service"] + ":" + person["id"]) }
web.login_with(app, "google", id = secrets.env("GOOGLE_ID"), secret = secrets.env("GOOGLE_SECRET"), done = enter)
web.login_with(app, "telegram", id = secrets.env("TELEGRAM_ID"), secret = secrets.env("TELEGRAM_SECRET"), done = enter)
web.login_with(app, "apple", id = "com.cakes.site", secret = web.apple_secret("TEAM123456", "KEY1234567", secrets.env("APPLE_KEY")), done = enter)
web.get(app, "/", fn(req) => web.page(ui.html("Login", [
    ui.link("Login with Google", "/login/google?to=/orders"),
    ui.link("Login with Telegram", "/login/telegram"),
    ui.link("Login with Apple", "/login/apple")
])))
```

`person` has `service`, `id`, `name`, `email`, `picture`, and from Telegram also `username` and `phone`. The mail address is there only when the service has confirmed it. Keep `service` and `id`: a name and an address can change.

Where `id` and `secret` come from:

- **Google:** the settings of the OAuth client. The way back is `https://cakes.example/login/google/back`.
- **Telegram:** @BotFather, your bot, Login Widget. `id` is the number of the bot, `secret` stands beside it (it is not the token of the bot). Allowed URLs: `https://cakes.example` and `https://cakes.example/login/telegram/back`. Leave the signature at RS256.
- **Apple:** a paid developer account. The Services ID is `id`; give it the domain and `https://cakes.example/login/apple/back`. The key for Sign in with Apple can be downloaded once (`AuthKey_….p8`), its number stands beside it, the number of the team in the profile. `web.apple_secret(team, key number, file or text of the key)` signs a secret for five minutes at every login. Apple sends the name only at the very first login of a person: keep it then. It is what the browser said, not a proved fact.

Another service with OpenID Connect: a name of your own and `options = {"issuer": "https://id.example"}`. RS256 is taken, and ES256 when the service declares it.

Tried against imitators that lie in dozens of ways. **Not tried** with the real Google, Telegram and Apple. The addresses and fields of Telegram were compared with its page of 27 December 2026; the pages of Google and Apple were not.
