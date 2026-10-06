FROM python:3.11-slim
WORKDIR /app
LABEL org.triad-bluff.protocol="1.0" org.triad-bluff.runtime="2" \
      org.triad-bluff.cpu="1" org.triad-bluff.ram-bytes="2147483648" \
      org.triad-bluff.scratch-bytes="134217728" \
      org.triad-bluff.gpu="true" org.triad-bluff.gpu-bytes="1073741824"
RUN pip install --no-cache-dir torch==2.6.0 --index-url https://download.pytorch.org/whl/cu124
COPY src/ ./src/
COPY train.py ./
RUN python train.py
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 HOME=/tmp
USER 10000:10000
ENTRYPOINT ["python", "src/agent.py"]
