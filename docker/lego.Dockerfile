FROM compiler-fuzzing:metrics-v1
USER root
RUN apt-get update && apt-get install -y --no-install-recommends llvm-18-dev libclang-18-dev clang-tools-18 nlohmann-json3-dev ninja-build python3-venv && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/lego-python && /opt/lego-python/bin/pip install --no-cache-dir diopter==0.0.31 tqdm==4.67.1 PyYAML==6.0.2
USER 65534:65534
