FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /repo
COPY app/camf /repo/app/camf
COPY app/threatmap /repo/app/threatmap
RUN pip install --no-cache-dir -e "/repo/app/threatmap[live,model]"
WORKDIR /repo/app/threatmap
ENV PYTHONUNBUFFERED=1 TZ=Europe/Kyiv
ENTRYPOINT ["threatmap"]
CMD ["run", "--log-file", "var/log/live.log"]
