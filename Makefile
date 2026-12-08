.PHONY: lint test assets

BRAND_COMMIT := $(shell sed -n 's/^ARG BRAND_COMMIT=//p' Dockerfile)
BRAND_URL := https://raw.githubusercontent.com/libre-bots/.github/$(BRAND_COMMIT)/brand
SHARED_EMOJIS := back edit error language open reset success toggle_off toggle_on warning

lint:
	uv run --locked ruff check .
	uv run --locked ruff format --check .
	uv run --locked pyright
	actionlint

test:
	uv run --locked pytest

assets:
	mkdir -p src/tools/assets/emojis
	curl -fsSL -o src/tools/assets/avatar.png $(BRAND_URL)/tools/logo.png
	curl -fsSL -o src/tools/assets/banner.gif $(BRAND_URL)/tools/banner.gif
	for name in $(SHARED_EMOJIS); do curl -fsSL -o src/tools/assets/emojis/$$name.png $(BRAND_URL)/emojis/$$name.png || exit 1; done
