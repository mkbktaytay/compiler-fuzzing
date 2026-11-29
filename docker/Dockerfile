ARG BASE_IMAGE=mcr.microsoft.com/mirror/docker/library/ubuntu:24.04
FROM ${BASE_IMAGE}
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends gcc g++ clang libclang-rt-18-dev python3 python3-yaml creduce make cmake git ca-certificates && rm -rf /var/lib/apt/lists/*
RUN apt-get update && apt-get install -y --no-install-recommends indent m4 flex && rm -rf /var/lib/apt/lists/*
RUN ln -s /usr/bin/clang-format-17 /usr/bin/clang-format
COPY docker/worker.py /opt/worker.py
COPY pipeline /opt/framework/pipeline
COPY scripts/interesting.py /opt/framework/scripts/interesting.py
RUN chmod -R a+rX /opt/framework && mkdir -p /work /src /tools
WORKDIR /work
USER 65534:65534
