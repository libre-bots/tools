FROM ghcr.io/astral-sh/uv:0.13.10 AS uv

FROM python:3.15-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
ARG BRAND_COMMIT=bf463980c0c105ba016eaf3ca3486ecf1de67dd7
ARG BRAND_URL=https://raw.githubusercontent.com/libre-bots/.github/${BRAND_COMMIT}/brand
ADD --chmod=644 ${BRAND_URL}/tools/logo.png src/tools/assets/avatar.png
ADD --chmod=644 ${BRAND_URL}/tools/banner.gif src/tools/assets/banner.gif
ADD --chmod=644 \
    ${BRAND_URL}/emojis/back.png \
    ${BRAND_URL}/emojis/edit.png \
    ${BRAND_URL}/emojis/error.png \
    ${BRAND_URL}/emojis/language.png \
    ${BRAND_URL}/emojis/open.png \
    ${BRAND_URL}/emojis/reset.png \
    ${BRAND_URL}/emojis/success.png \
    ${BRAND_URL}/emojis/toggle_off.png \
    ${BRAND_URL}/emojis/toggle_on.png \
    ${BRAND_URL}/emojis/warning.png \
    src/tools/assets/emojis/
ARG VERSION=0.0.0
# The new version makes uv.lock stale for the project itself; the step above already checked the dependencies with --locked.
RUN uv version "$VERSION" --frozen && uv sync --frozen --no-dev --no-editable

FROM python:3.15-slim
RUN useradd --system --uid 10001 --no-create-home bot
COPY --from=build /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER bot
ENTRYPOINT ["python", "-m", "tools"]
