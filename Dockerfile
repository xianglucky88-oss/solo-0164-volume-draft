ARG PYTHON_IMAGE=python:3.11.2-slim-bullseye
FROM ${PYTHON_IMAGE}
WORKDIR /opt/volumedraft
ENV PYTHONDONTWRITEBYTECODE=1
COPY volumedraft/ volumedraft/
RUN python -c 'import sys; assert sys.version_info[:3] == (3, 11, 2)' \
    && python -m compileall -q volumedraft
ENTRYPOINT ["python", "-B", "-m", "volumedraft"]
CMD ["greedy"]
