FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 BOT_DATA_DIR=/var/lib/pushups PUSHUP_POSE_MODEL=/opt/model/pose.task PUSHUP_HEAVY_POSE_MODEL=/opt/model/pose-heavy.task
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 libportaudio2 libsndfile1 git curl ca-certificates && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN mkdir -p /opt/model && curl -fsSL --retry 3 https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task -o /opt/model/pose.task && echo '59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a  /opt/model/pose.task' | sha256sum -c -
RUN curl -fsSL --retry 3 https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_heavy/float16/1/pose_landmarker_heavy.task -o /opt/model/pose-heavy.task && echo '64437af838a65d18e5ba7a0d39b465540069bc8aae8308de3e318aad31fcbc7b  /opt/model/pose-heavy.task' | sha256sum -c -
RUN useradd --system --uid 10001 --create-home counter && install -d -o counter -g counter /var/lib/pushups
RUN apt-get update && apt-get install -y --no-install-recommends libegl1 libgles2 && rm -rf /var/lib/apt/lists/*
COPY --chown=counter:counter bot bot
COPY --chown=counter:counter tests /checks
USER counter
RUN ffmpeg -v error -f lavfi -i color=gray:s=256x256:d=2 -y /tmp/smoke.mp4 && python -c "from pushup_counter import count_video; r = count_video('/tmp/smoke.mp4'); assert not r.get('technical_errors'), r.get('technical_errors')" && rm /tmp/smoke.mp4
CMD ["python", "-m", "bot"]
