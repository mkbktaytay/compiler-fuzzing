ARG BASE_IMAGE=compiler-fuzzing:v1
FROM ${BASE_IMAGE}
USER root
COPY docker/worker.py /opt/worker.py
USER 65534:65534
