# ---- Stage 1: build a trimmed Java 21 runtime ----
FROM alpine:3.21 AS jre-build

RUN apk add --no-cache \
    openjdk21-jdk \
    ca-certificates-bundle \
    binutils

ARG JLINK_MODULES=java.base,java.desktop,java.instrument,java.logging,java.management,java.naming,java.net.http,java.scripting,java.sql,java.xml,jdk.crypto.cryptoki,jdk.crypto.ec,jdk.net,jdk.unsupported,jdk.zipfs

RUN mkdir -p /rootfs/opt/java /rootfs/automorph/tools && \
    jlink \
    --add-modules ${JLINK_MODULES} \
    --strip-debug \
    --no-man-pages \
    --no-header-files \
    --compress=zip-9 \
    --output /rootfs/opt/java/runtime

RUN KEYSTORE=$(find /usr/lib/jvm -name cacerts | head -n 1) && \
    test -n "$KEYSTORE" && \
    cp -L "$KEYSTORE" /rootfs/opt/java/runtime/lib/security/cacerts && \
    test -s /rootfs/opt/java/runtime/lib/security/cacerts && \
    /rootfs/opt/java/runtime/bin/java -version && \
    /rootfs/opt/java/runtime/bin/java --list-modules | grep -q '^java\.net\.http@'


# ---- Stage 2: app image ----
FROM python:3.12-alpine3.21

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JAVA_HOME=/opt/java/runtime \
    BASE_URL_DELIVERY=http://localhost:8081
ENV PATH="${JAVA_HOME}/bin:${PATH}"

COPY --from=jre-build /rootfs/ /

WORKDIR /automorph

COPY requirements.txt .

RUN apk add --no-cache libxml2 libxslt && \
    apk add --no-cache --virtual .python-build-deps build-base libxml2-dev libxslt-dev && \
    pip install --no-cache-dir -r requirements.txt && \
    apk del .python-build-deps && \
    python -c "from lxml import etree"

COPY . .

EXPOSE 8080 8081

CMD ["python", "-m", "web.backend.serve"]
