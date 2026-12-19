FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements-replay.txt ./
# O worker executa inferência em CPU.
RUN python -m pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu 'torch==2.11.0' \
    && python -m pip install --no-cache-dir -r requirements-replay.txt \
    && python -m pip check

COPY src/libellula/ src/libellula/
COPY data/raw/EUR_USD.csv data/raw/EUR_USD.csv
COPY notebooks/Predictive_TFT_model/tft_model.pth notebooks/Predictive_TFT_model/tft_model.pth
COPY notebooks/modelo_RL_gestao_banca/resultados/agent_checkpoint.pt notebooks/modelo_RL_gestao_banca/resultados/agent_checkpoint.pt

# Um volume nomeado preserva o SQLite entre execuções do contêiner.
RUN groupadd --gid 10001 libellula \
    && useradd --uid 10001 --gid 10001 --no-create-home libellula \
    && install -d -o libellula -g libellula /app/.libellula
USER 10001:10001

ENTRYPOINT ["python", "-m", "src.libellula.shadow"]
CMD ["--provider", "twelvedata", "--once"]
