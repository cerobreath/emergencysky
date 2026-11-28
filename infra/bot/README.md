# Bot in Docker Compose

The compose file reads settings from `app/threatmap/.env`. Copy `app/threatmap/.env.example` there and fill in `BOT_TOKEN`; the live mode also needs `TG_API_ID`, `TG_API_HASH`, `TG_SESSION_STRING` and `SOURCES`. Point `THREATMAP_ENV` at another file to keep secrets outside the checkout.

```sh
cd infra/bot
docker compose build
docker compose --profile demo run --rm demo
docker compose up -d bot
docker compose logs -f bot
```

- `demo` replays the synthetic raid in `app/threatmap/examples/synthetic-raid` at 10x speed. Everyone who pressed /start in your bot receives the warnings.
- `bot` is the live mode: it reads the sources you listed in `SOURCES` and sends warnings.
- One Telegram session cannot serve two clients at once. Running the live bot and another client on the same session revokes it with `AUTH_KEY_DUPLICATED`.
