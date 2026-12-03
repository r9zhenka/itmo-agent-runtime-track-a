FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOME=/tmp XDG_CACHE_HOME=/tmp/cache OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
# Official package/oracles, minimal pinned evaluation-only imports; no model SDKs.
RUN --mount=type=cache,target=/root/.cache/pip pip install --no-deps evalplus==0.3.1 && \
    pip install appdirs==1.4.4 wget==3.2 tempdir==0.7.1 \
      multipledispatch==1.0.0 numpy==1.26.4 psutil==6.1.1 tqdm==4.67.1 \
      termcolor==2.5.0 rich==13.9.4 tree-sitter==0.23.2 tree-sitter-python==0.23.6 datasets==2.21.0 pyarrow==17.0.0 pandas==2.2.3 \
      huggingface-hub==0.24.7 python-dateutil==2.9.0.post0 \
      markdown-it-py==3.0.0 pygments==2.19.1 mdurl==0.1.2
RUN python -c 'from evalplus.evaluate import get_groundtruth, check_correctness; from importlib.metadata import version; assert version("evalplus")=="0.3.1"' && \
    mkdir -p /input /trusted /opt/external_benchmarks
COPY __init__.py humaneval_data.py humaneval_grader.py /opt/external_benchmarks/
WORKDIR /tmp
USER 1000:1000
ENTRYPOINT ["python", "-I", "/opt/external_benchmarks/humaneval_grader.py", "--worker"]
CMD []
