FROM python:3.10-slim

RUN mkdir -p /testbed
ENV TESTBED_PATH=/testbed
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN pip install "mcp<2.0.0" "flake8>=7.4.1"

COPY mcp_tools_mbpp.py /app/
COPY mcp_tools_swebench.py /app/

CMD [ "python", "mcp_tools_swebench.py" ]
