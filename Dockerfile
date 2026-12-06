# Zero third-party dependencies: the pinned interpreter image is the whole supply chain.
FROM python:3.13.7-slim
WORKDIR /app
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
COPY src ./src
COPY tests ./tests
RUN python -m unittest discover -s tests -t .
CMD ["python", "-m", "fairband", "demo", "--out", "/app/out"]
