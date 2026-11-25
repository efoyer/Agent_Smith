FROM python:3.10-slim

RUN mkdir -p /testbed
ENV TESTBED_PATH=/testbed
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv \
    && uv pip install --system --no-cache "mcp<2.0.0" pytest "flake8>=7.4.1"

COPY src/mcp_tools_mbpp.py src/mcp_tools_swebench.py /app/

CMD [ "python", "mcp_tools_swebench.py" ]
