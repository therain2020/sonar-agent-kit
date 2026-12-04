FROM python:3.12-slim

COPY dist/*.whl /tmp/sak/
RUN pip install --no-cache-dir /tmp/sak/*.whl && rm -rf /tmp/sak

RUN useradd --create-home --shell /usr/sbin/nologin sak
USER sak
WORKDIR /home/sak

ENTRYPOINT ["sak"]
