FROM compiler-fuzzing:v1
USER root
RUN apt-get update && apt-get install -y --no-install-recommends ninja-build lld-18 llvm-18 && rm -rf /var/lib/apt/lists/*
USER 65534:65534
