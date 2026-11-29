FROM compiler-fuzzing:lego-native-v1
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libgmp-dev libmpfr-dev libmpc-dev flex bison binutils zstd python3-dev && rm -rf /var/lib/apt/lists/*
RUN /opt/lego-python/bin/pip install --no-cache-dir numpy==2.2.6 sysv_ipc==1.1.0
USER 65534:65534
