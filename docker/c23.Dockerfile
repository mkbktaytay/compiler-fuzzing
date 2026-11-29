FROM compiler-fuzzing:v1
USER root
RUN apt-get update && apt-get install -y --no-install-recommends gcc-14 g++-14 && rm -rf /var/lib/apt/lists/*
COPY pipeline /opt/framework/pipeline
USER 65534:65534
